#!/usr/bin/env python3
"""Isolated, append-only shadow inference for the official racer-term contract.

The shadow path never writes a production prediction, formal snapshot, database
row, Web response, or Strict Forward record.  Database access is supplied by a
read-only adapter and all observations are first-write files outside Web roots.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

from course4_tenkai_official_term_activation import OfficialTermActivationContract

REPO = Path(__file__).resolve().parent.parent
CAPABILITIES = REPO / "config" / "course4_tenkai_venue_capabilities_v1.json"
DEFAULT_ROOT = Path("/var/lib/boatrace/course4-tenkai-official-term-shadow/v1")
JST = timezone(timedelta(hours=9))
RACE_RE = re.compile(r"^(\d{8})([A-Z0-9]{3})(0[1-9]|1[0-2])$")
SAFE_INFERENCE_VALUE_ERRORS = {
    "EXHIBITION_NOT_COMPLETE",
    "NON_WAKUNARI",
    "ENTRY_MAPPING_INCOMPLETE",
    "MISSING_REQUIRED_FEATURE",
    "NONFINITE_INPUT",
    "FEATURE_ORDER_MISMATCH",
    "INFERENCE_FEATURE_ORDER_MISMATCH",
    "INFERENCE_NONFINITE_INPUT",
    "INFERENCE_ARTIFACT_LOAD_ERROR",
    "INFERENCE_INVALID_PROBABILITY",
    "LEDGER_NOT_AVAILABLE_AT_CUTOFF",
}


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def payload_hash(value: dict) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def finite(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def exhibition_readiness_reasons(source: dict, variant: str) -> list[str]:
    """Validate the DB-only exhibition payload before a model is loaded.

    The frozen inference cores correctly reject incomplete exhibition data, but
    this shadow runner must classify that normal data-readiness state as a
    retryable BLOCKED attempt rather than as an inference implementation error.
    """
    static = source.get("static_input") or {}
    lanes = static.get("lanes") or {}
    rows = source.get("exhibition_rows") or []
    expected_lanes = {str(number) for number in range(1, 7)}
    if set(lanes) != expected_lanes or not isinstance(rows, list) or len(rows) != 6:
        return ["EXHIBITION_NOT_COMPLETE"]

    expected_players = {str(lanes[str(number)].get("player_id", "")).strip() for number in range(1, 7)}
    if "" in expected_players or len(expected_players) != 6:
        return ["ENTRY_MAPPING_INCOMPLETE"]

    by_course = {}
    actual_players = set()
    required = ("start_timing", "exhibition_time", "lap_time", "around_time")
    for row in rows:
        player_id = str(row.get("player_id", "")).strip()
        course_value = finite(row.get("entry_course"))
        if not player_id or course_value is None or int(course_value) != course_value or not 1 <= int(course_value) <= 6:
            return ["EXHIBITION_NOT_COMPLETE"]
        course = int(course_value)
        if course in by_course or any(finite(row.get(name)) is None for name in required):
            return ["EXHIBITION_NOT_COMPLETE"]
        if variant == "FULL" and finite(row.get("straight_time")) is None:
            return ["EXHIBITION_NOT_COMPLETE"]
        by_course[course] = row
        actual_players.add(player_id)

    if set(by_course) != set(range(1, 7)) or actual_players != expected_players:
        return ["ENTRY_MAPPING_INCOMPLETE"]
    if any(str(by_course[number].get("player_id")).strip() != str(lanes[str(number)].get("player_id")).strip()
           for number in range(1, 7)):
        return ["NON_WAKUNARI"]
    return []


class ShadowSource(Protocol):
    def load(self, race_code: str, observed_at: datetime) -> dict: ...


class ShadowInference(Protocol):
    def predict(self, source: dict, variant: str) -> dict: ...


class ShadowObservationStore:
    """Append-only store with one canonical eligible record per race.

    Blocked/error attempts are kept separately so a race that is not ready yet
    can be retried before its deadline.  An eligible record is immutable and
    prevents all further inference for that race.
    """

    def __init__(self, root: Path = DEFAULT_ROOT):
        self.root = Path(root)

    def path(self, race_code: str) -> Path:
        return self.root / "observations" / race_code[:8] / f"{race_code}.json"

    def attempt_path(self, record: dict) -> Path:
        observed = str(record.get("observed_at", "unknown")).replace(":", "").replace("+", "p")
        digest = payload_hash({key: value for key, value in record.items() if key != "record_sha256"})[:12]
        return self.root / "attempts" / record["race_code"][:8] / record["race_code"] / f"{observed}-{digest}.json"

    def read(self, race_code: str):
        path = self.path(race_code)
        if not path.exists():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        stored = payload.get("record_sha256")
        body = {key: value for key, value in payload.items() if key != "record_sha256"}
        if stored != payload_hash(body):
            raise ValueError("SHADOW_RECORD_HASH_MISMATCH")
        return payload

    def _secure_directory(self, path: Path):
        current = self.root
        current.mkdir(parents=True, exist_ok=True, mode=0o700)
        if current.stat().st_mode & 0o077: raise PermissionError("SHADOW_STORE_DIRECTORY_NOT_PRIVATE")
        for part in path.relative_to(self.root).parts:
            current = current / part
            current.mkdir(exist_ok=True, mode=0o700)
            if current.stat().st_mode & 0o077: raise PermissionError("SHADOW_STORE_DIRECTORY_NOT_PRIVATE")

    def first_write(self, record: dict) -> dict:
        race_code = record["race_code"]
        path = self.path(race_code) if record.get("status") == "ELIGIBLE" else self.attempt_path(record)
        self._secure_directory(path.parent)
        body = dict(record)
        body.pop("record_sha256", None)
        encoded_record = {**body, "record_sha256": payload_hash(body)}
        encoded = (canonical_json(encoded_record) + "\n").encode("utf-8")
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            if record.get("status") == "ELIGIBLE":
                existing = self.read(race_code)
            else:
                existing = json.loads(path.read_text(encoding="utf-8"))
            return {"saved": False, "duplicate": True, "path": str(path), "record": existing}
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            path.unlink(missing_ok=True)
            raise
        saved = self.read(race_code) if record.get("status") == "ELIGIBLE" else json.loads(path.read_text(encoding="utf-8"))
        if saved != encoded_record:
            raise RuntimeError("SHADOW_RECORD_READBACK_MISMATCH")
        return {"saved": True, "duplicate": False, "path": str(path), "record": saved}


class OfficialTermShadowRunner:
    """Runs once for one race using the server clock as the immutable cutoff."""

    def __init__(self, source: ShadowSource, inference: ShadowInference, *, store=None,
                 contract=None, clock=None, capabilities_path: Path = CAPABILITIES):
        self.source = source
        self.inference = inference
        self.store = store or ShadowObservationStore()
        self.contract = contract or OfficialTermActivationContract()
        self.clock = clock or (lambda: datetime.now(JST))
        self.capabilities = json.loads(Path(capabilities_path).read_text(encoding="utf-8"))

    def _variant(self, venue: str) -> str:
        item = self.capabilities.get("venues", {}).get(venue, self.capabilities["default"])
        if item.get("supported") is False or item.get("model_variant") == "UNSUPPORTED":
            return "UNSUPPORTED"
        return item.get("model_variant", self.capabilities["default"]["model_variant"])

    def run(self, race_code: str) -> dict:
        race_code = str(race_code).upper().strip()
        match = RACE_RE.fullmatch(race_code)
        if not match:
            return {"status": "BLOCKED", "race_code": race_code, "missing_reason": ["INVALID_RACE_CODE"]}
        existing = self.store.read(race_code)
        if existing is not None:
            return {"status": "DUPLICATE", "race_code": race_code, "record": existing, "missing_reason": []}
        observed_at = self.clock()
        if observed_at.tzinfo is None:
            return {"status": "BLOCKED", "race_code": race_code, "missing_reason": ["SHADOW_CLOCK_TIMEZONE_REQUIRED"]}
        observed_at = observed_at.astimezone(JST)
        race_date = date.fromisoformat(f"{match.group(1)[:4]}-{match.group(1)[4:6]}-{match.group(1)[6:8]}")
        variant = self._variant(match.group(2))
        reasons = list(self.contract.validate_declaration())
        if race_date != observed_at.date():
            reasons.append("SHADOW_NOT_SAME_DAY_FUTURE_OBSERVATION")
        if variant == "UNSUPPORTED":
            reasons.append("MODEL_VARIANT_UNSUPPORTED")
        source = {}
        if not reasons:
            try:
                source = self.source.load(race_code, observed_at)
            except Exception as error:
                source = {"missing_reason": [f"SOURCE_LOAD_FAILED:{type(error).__name__}"]}
        reasons.extend(source.get("missing_reason", []))
        deadline = None
        if source.get("official_deadline"):
            try:
                deadline = datetime.fromisoformat(source["official_deadline"])
                if deadline.tzinfo is None:
                    raise ValueError
                deadline = deadline.astimezone(JST)
            except ValueError:
                reasons.append("OFFICIAL_DEADLINE_INVALID")
        else:
            reasons.append("OFFICIAL_DEADLINE_UNAVAILABLE")
        if deadline is not None and observed_at >= deadline:
            reasons.append("DEADLINE_PASSED")
        if source and source.get("read_only") is not True:
            reasons.append("SOURCE_NOT_READ_ONLY")
        static = source.get("static_input", {})
        signal = "wall_no_straight" if variant == "NO_STRAIGHT" else "wall_full"
        if static:
            snapshot = {
                **self.contract.declaration["snapshot_contract"],
                "model_contract_id": self.contract.declaration["models"][signal]["model_contract_id"],
                "logic_id": self.contract.declaration["logic_id"],
                "race_date": static.get("race_date"), "term_info": static.get("term_info"),
                "lanes": static.get("lanes"),
            }
            reasons.extend(self.contract.validate_snapshot(snapshot, signal))
        else:
            reasons.append("STATIC_SOURCE_NOT_READY")
        reasons.extend(exhibition_readiness_reasons(source, variant))
        predictions = {}
        if not reasons:
            try:
                inference_source = {**source, "target_race_code": race_code,
                                    "prediction_cutoff": observed_at.isoformat(),
                                    "observed_at": observed_at.isoformat()}
                predictions = self.inference.predict(inference_source, variant)
            except Exception as error:
                detail = str(error)
                # Only carry forward a bounded, code-like reason.  This makes
                # input/model failures diagnosable without putting data values,
                # connection details, or a traceback into append-only records.
                if detail not in SAFE_INFERENCE_VALUE_ERRORS:
                    detail = type(error).__name__
                reasons.append(f"SHADOW_INFERENCE_FAILED:{detail}")
        expected = ["wall_no_straight", "attack_type_no_straight"] if variant == "NO_STRAIGHT" else ["wall_full", "a5_full", "attack_type_full"]
        if not reasons:
            for name in expected:
                item = predictions.get(name, {})
                model = self.contract.declaration["models"][name]
                if not item.get("prediction_available"):
                    reasons.extend(item.get("missing_reason") or [f"PREDICTION_NOT_AVAILABLE:{name}"])
                if item.get("artifact_sha256") != model["artifact_sha256"]:
                    reasons.append(f"ARTIFACT_HASH_MISMATCH:{name}")
                if item.get("model_contract_id") != model["model_contract_id"]:
                    reasons.append(f"MODEL_CONTRACT_MISMATCH:{name}")
                if item.get("logic_id") != self.contract.declaration["logic_id"]:
                    reasons.append(f"LOGIC_ID_MISMATCH:{name}")
                if tuple(item.get("feature_schema", ())) != tuple(model["feature_schema"]):
                    reasons.append(f"FEATURE_SCHEMA_MISMATCH:{name}")
        status = "ELIGIBLE" if not reasons else "BLOCKED"
        record = {
            "schema_version": "course4-tenkai-official-term-shadow-observation/v1",
            "candidate_id": self.contract.declaration["candidate_id"],
            "race_code": race_code, "race_date": race_date.isoformat(), "venue": match.group(2),
            "variant": variant, "observed_at": observed_at.isoformat(),
            "prediction_cutoff": observed_at.isoformat(),
            "official_deadline": deadline.isoformat() if deadline else None,
            "status": status, "missing_reason": sorted(set(reasons)),
            "validation_status": "PASS" if not reasons else "BLOCKED",
            "term_info": static.get("term_info"),
            "term_policy_version": static.get("term_policy_version"),
            "input_contract_version": self.contract.declaration["input_contract_version"],
            "logic_id": self.contract.declaration["logic_id"],
            "declaration_sha256": hashlib.sha256(self.contract.path.read_bytes()).hexdigest(),
            "source_read_only": source.get("read_only") is True,
            "source_input_sha256": source.get("input_sha256"),
            "signals": predictions if status == "ELIGIBLE" else {},
            "formal_prediction_saved": False, "formal_snapshot_saved": False,
            "strict_forward_written": False, "persisted": False,
        }
        try:
            write = self.store.first_write(record)
        except Exception as error:
            return {"status": "ERROR", "race_code": race_code, "missing_reason": [f"SHADOW_STORE_FAILED:{type(error).__name__}"]}
        return {"status": status if write["saved"] else "DUPLICATE", "race_code": race_code,
                "path": write["path"], "record": write["record"], "missing_reason": record["missing_reason"]}


class PostgresReadOnlyShadowSource:
    """Production adapter; every DB transaction is explicitly READ ONLY."""

    STATIC_SQL = """
      SELECT re.lane_number,re.player_id::text,re.motor_number,re.boat_number,
             rr.player_id::text,rr.average_start,rr.course3_entry,rr.course3_average_start,
             rr.course3_average_rank,rr.course4_entry,rr.course4_average_start,rr.course4_average_rank,
             ps.national_win_rate,ps.local_win_rate,ps.national_exacta_rate,ps.local_exacta_rate,
             es.motor_exacta_rate,es.boat_exacta_rate
      FROM boat_race.race_entry re
      LEFT JOIN boat_race.racer_results rr ON rr.term_info::text=%s AND rr.player_id=re.player_id
      LEFT JOIN boat_race.player_stats ps ON ps.race_code=re.race_code AND ps.player_id=re.player_id
      LEFT JOIN boat_race.engine_specs es ON es.race_code=re.race_code AND es.motor_number=re.motor_number
      WHERE re.race_code=%s ORDER BY re.lane_number
    """
    EXHIBITION_SQL = """
      SELECT DISTINCT ON (e.player_id) e.player_id::text,e.entry_course,e.start_timing,e.exhibition_time,
             e.lap_time,e.around_time,e.straight_time,e.created_date
      FROM boat_race.exhibition_live e
      WHERE e.race_code=%s AND e.created_date<=%s
      ORDER BY e.player_id,e.created_date DESC NULLS LAST,e.entry_course
    """

    def __init__(self, connect, deadline_root=Path("/tmp/boatrace_official_deadlines")):
        self.connect = connect
        self.deadline_root = Path(deadline_root)

    def _deadline(self, race_code):
        path = self.deadline_root / f"deadlines_{race_code[:8]}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        raw = data.get("deadlines", {}).get(race_code)
        return datetime.fromisoformat(f"{race_code[:4]}-{race_code[4:6]}-{race_code[6:8]}T{raw}:00+09:00")

    def load(self, race_code: str, observed_at: datetime) -> dict:
        from racer_term_policy import POLICY_VERSION, term_for_race_date
        race_date = date.fromisoformat(f"{race_code[:4]}-{race_code[4:6]}-{race_code[6:8]}")
        term = term_for_race_date(race_date)
        connection = self.connect()
        try:
            connection.set_session(readonly=True, autocommit=False, isolation_level="REPEATABLE READ")
            with connection.cursor() as cursor:
                cursor.execute("SHOW transaction_read_only")
                if str(cursor.fetchone()[0]).lower() not in ("on", "true"):
                    raise RuntimeError("READ_ONLY_TRANSACTION_NOT_CONFIRMED")
                cursor.execute(self.STATIC_SQL, (term, race_code)); rows = cursor.fetchall()
                cutoff = observed_at.astimezone(JST).replace(tzinfo=None)
                cursor.execute(self.EXHIBITION_SQL, (race_code, cutoff)); exhibition_rows = cursor.fetchall()
            connection.rollback()
        finally:
            connection.close()
        lanes = {}
        for row in rows:
            lane = int(row[0]); course = row[6:9] if lane == 3 else (row[9:12] if lane == 4 else (None, None, None))
            lanes[str(lane)] = {
                "player_id": str(row[1]).strip(), "motor_number": row[2], "boat_number": row[3],
                "racer_term_present": row[4] is not None, "overall_average_st": finite(row[5]),
                "course_entry_count": finite(course[0]), "course_average_st": finite(course[1]),
                "course_average_rank": finite(course[2]), "national_win_rate": finite(row[12]),
                "local_win_rate": finite(row[13]), "national_2ren_rate": finite(row[14]),
                "local_2ren_rate": finite(row[15]), "motor_2ren_rate": finite(row[16]),
                "boat_2ren_rate": finite(row[17]),
            }
        missing = []
        if set(lanes) != {str(i) for i in range(1, 7)}:
            missing.append("ENTRY_INCOMPLETE")
        if any(not lanes.get(str(i), {}).get("racer_term_present") for i in range(1, 7)):
            missing.append("STATIC_SOURCE_NOT_READY")
        exhibition = [{"player_id": row[0], "entry_course": row[1], "start_timing": finite(row[2]),
                       "exhibition_time": finite(row[3]), "lap_time": finite(row[4]),
                       "around_time": finite(row[5]), "straight_time": finite(row[6]),
                       "created_date": row[7].isoformat() if row[7] else None} for row in exhibition_rows]
        body = {"race_code": race_code, "race_date": race_date.isoformat(), "term_info": term,
                "term_policy_version": POLICY_VERSION, "lanes": lanes, "exhibition_rows": exhibition}
        return {"read_only": True, "official_deadline": self._deadline(race_code).isoformat(),
                "static_input": {key: body[key] for key in ("race_date", "term_info", "term_policy_version", "lanes")},
                "exhibition_rows": exhibition, "missing_reason": sorted(set(missing)),
                "input_sha256": payload_hash(body)}


class OfficialTermShadowInference:
    """Applies frozen artifacts to official-term inputs entirely in memory."""

    def __init__(self, contract=None):
        self.contract = contract or OfficialTermActivationContract()
        from course4_attack_a5_live_input_provider import AttackA5LiveInputProvider
        from course4_attack_type_live_input_provider import AttackTypeLiveInputProvider
        self.a5_provider = AttackA5LiveInputProvider()
        self.attack_provider = AttackTypeLiveInputProvider()

    @staticmethod
    def _fake_binary(artifact_sha, feature_order, vector, contract_version):
        class Provider:
            def build(self, race_code, cutoff, mode):
                return {"feature_available": True, "feature_order": list(feature_order), "feature_vector": vector,
                        "artifact_identity": {"sha256": artifact_sha}, "input_sha256": payload_hash({"vector": vector}),
                        "contract_version": contract_version}
        return Provider()

    @staticmethod
    def _fake_attack(feature_order, vector):
        class Provider:
            def build(self, race_code, cutoff, mode, input_contract_version):
                return {"prediction_available": True, "feature_order": list(feature_order), "feature_vector": vector,
                        "input_sha256": payload_hash({"vector": vector})}
        return Provider()

    @staticmethod
    def _wall_vector(c3, c4, ex3, ex4, straight):
        def smooth(row):
            base, course, count = (finite(row.get(key)) for key in ("overall_average_st", "course_average_st", "course_entry_count"))
            weight = None if count is None else count / (count + 30.0)
            return (None if base is None or course is None or weight is None else base + weight * (course - base)), weight
        def sub(a, b): return None if a is None or b is None else a - b
        s3, w3 = smooth(c3); s4, w4 = smooth(c4)
        values = [sub(s3, s4), sub(ex3["start_timing"], ex4["start_timing"]),
                  sub(finite(c3.get("course_average_rank")), finite(c4.get("course_average_rank"))),
                  None if w3 is None or w4 is None else w4 - w3,
                  sub(ex3["exhibition_time"], ex4["exhibition_time"]), sub(ex3["lap_time"], ex4["lap_time"]),
                  sub(ex3["around_time"], ex4["around_time"])]
        if straight: values.append(sub(ex3["straight_time"], ex4["straight_time"]))
        return values

    def _decorate(self, signal, response):
        model = self.contract.declaration["models"][signal]
        return {**response, "model_id": model["model_id"], "model_contract_id": model["model_contract_id"],
                "input_contract_id": model["input_contract_id"], "logic_id": self.contract.declaration["logic_id"],
                "feature_schema": list(model["feature_schema"]),
                "strict_forward_eligible": False, "persisted": False}

    def predict(self, source: dict, variant: str) -> dict:
        race_code = source["static_input"].get("race_code") or source.get("race_code")
        # Source adapters used by tests may omit race_code from static_input.
        race_code = race_code or source.get("target_race_code", "")
        cutoff = source.get("observed_at") or source.get("prediction_cutoff")
        static = source["static_input"]; lanes = static["lanes"]
        ex_rows = source["exhibition_rows"]
        by_course = {int(row["entry_course"]): row for row in ex_rows if row.get("entry_course") is not None}
        if set(by_course) != set(range(1, 7)):
            raise ValueError("EXHIBITION_NOT_COMPLETE")
        player_lane = {str(item["player_id"]): int(lane) for lane, item in lanes.items()}
        if any(player_lane.get(str(row["player_id"])) != int(row["entry_course"]) for row in ex_rows):
            raise ValueError("NON_WAKUNARI")
        c3, c4, ex3, ex4 = lanes["3"], lanes["4"], by_course[3], by_course[4]
        straight = variant == "FULL"
        wall_signal = "wall_full" if straight else "wall_no_straight"
        wall_model = self.contract.declaration["models"][wall_signal]
        wall_vector = self._wall_vector(c3, c4, ex3, ex4, straight)
        if any(value is None for value in wall_vector): raise ValueError("MISSING_REQUIRED_FEATURE")
        if straight:
            from course34_wall_live import WallRLiveInferenceCore as WallCore
        else:
            from course34_wall_no_straight_live import WallRNoStraightLiveInferenceCore as WallCore
        wall = WallCore(provider=self._fake_binary(wall_model["artifact_sha256"], wall_model["feature_schema"], wall_vector, wall_model["input_contract_id"])).predict(race_code, cutoff)
        results = {wall_signal: self._decorate(wall_signal, wall)}
        target_date = date.fromisoformat(static["race_date"])
        history, history_audit = self.attack_provider._history(c4["player_id"], target_date, datetime.fromisoformat(cutoff), "LIVE")
        if history is None: raise ValueError(history_audit["reason"])
        attack_signal = "attack_type_full" if straight else "attack_type_no_straight"
        attack_model = self.contract.declaration["models"][attack_signal]
        attack_vector = [float(history["course4_history_n"]), history["course4_history_makuri_rate_pct"], history["course4_history_makurizashi_rate_pct"],
                         ex4["start_timing"], ex4["exhibition_time"], ex4["lap_time"], ex4["around_time"]]
        if straight: attack_vector.append(ex4["straight_time"])
        if any(value is None for value in attack_vector): raise ValueError("MISSING_REQUIRED_FEATURE")
        if straight:
            from course4_attack_type_live import AttackTypeLiveInferenceCore as AttackCore
        else:
            from course4_attack_type_no_straight_live import AttackTypeNoStraightLiveInferenceCore as AttackCore
        attack = AttackCore(provider=self._fake_attack(attack_model["feature_schema"], attack_vector)).predict(race_code, cutoff)
        results[attack_signal] = self._decorate(attack_signal, attack)
        if straight:
            a5_model = self.contract.declaration["models"]["a5_full"]
            a5_history = self.a5_provider._history(c4["player_id"], target_date)
            exhibit = {"course4_ex_st": ex4["start_timing"], "course4_exhibition_time": ex4["exhibition_time"],
                       "course4_lap_time": ex4["lap_time"], "course4_around_time": ex4["around_time"],
                       "course4_straight_time": ex4["straight_time"]}
            a5_vector = self.a5_provider._static_vector(c4, exhibit, a5_history)
            if any(value is None for value in a5_vector): raise ValueError("MISSING_REQUIRED_FEATURE")
            from course4_attack_a5_live import AttackA5LiveInferenceCore
            a5 = AttackA5LiveInferenceCore(provider=self._fake_binary(a5_model["artifact_sha256"], a5_model["feature_schema"], a5_vector, a5_model["input_contract_id"])).predict(race_code, cutoff)
            results["a5_full"] = self._decorate("a5_full", a5)
        return results
