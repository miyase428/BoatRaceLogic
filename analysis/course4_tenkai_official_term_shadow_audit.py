#!/usr/bin/env python3
"""Read-only readiness and future-outcome audit for official-term shadow data."""
from __future__ import annotations

import hashlib
import json
import math
import os
import stat
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from course4_tenkai_official_term_activation import OfficialTermActivationContract
from course4_tenkai_official_term_shadow import DEFAULT_ROOT, canonical_json, payload_hash


def _auc(y, p):
    pairs = sorted(zip(p, y), key=lambda item: item[0])
    pos, neg = sum(y), len(y) - sum(y)
    if not pos or not neg: return None
    rank_sum = 0.0; i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]: j += 1
        average_rank = (i + 1 + j + 1) / 2.0
        rank_sum += average_rank * sum(item[1] for item in pairs[i:j + 1]); i = j + 1
    return (rank_sum - pos * (pos + 1) / 2.0) / (pos * neg)


def _average_precision(y, p):
    pos = sum(y)
    if not pos: return None
    ordered = sorted(zip(p, y), reverse=True); hits = 0; score = 0.0
    for index, (_, label) in enumerate(ordered, 1):
        if label: hits += 1; score += hits / index
    return score / pos


def _calibration(y, p):
    x = np.array([math.log(min(max(v, 1e-9), 1 - 1e-9) / (1 - min(max(v, 1e-9), 1 - 1e-9))) for v in p])
    target = np.asarray(y, dtype=float); beta = np.array([0.0, 1.0])
    design = np.c_[np.ones(len(x)), x]
    for _ in range(30):
        z = np.clip(design @ beta, -35, 35); prob = 1 / (1 + np.exp(-z)); weight = prob * (1 - prob)
        hessian = design.T @ (weight[:, None] * design) + np.eye(2) * 1e-9
        gradient = design.T @ (target - prob)
        try: step = np.linalg.solve(hessian, gradient)
        except np.linalg.LinAlgError: return {"intercept": None, "slope": None}
        beta += step
        if np.max(np.abs(step)) < 1e-9: break
    return {"intercept": float(beta[0]), "slope": float(beta[1])}


def binary_metrics(labels, probabilities):
    if not labels: return None
    y = [int(item) for item in labels]; p = [min(max(float(item), 1e-12), 1 - 1e-12) for item in probabilities]
    n = len(y); order = sorted(range(n), key=lambda index: p[index]); buckets = {}
    for number, name in enumerate(("Low", "Mid", "High")):
        indexes = order[number * n // 3:(number + 1) * n // 3]
        buckets[name] = {"n": len(indexes), "mean_probability": sum(p[i] for i in indexes) / len(indexes),
                         "observed_rate": sum(y[i] for i in indexes) / len(indexes)} if indexes else {"n": 0, "mean_probability": None, "observed_rate": None}
    return {"n": n, "prevalence": sum(y) / n, "roc_auc": _auc(y, p), "pr_auc": _average_precision(y, p),
            "brier": sum((a - b) ** 2 for a, b in zip(p, y)) / n,
            "logloss": -sum(b * math.log(a) + (1 - b) * math.log(1 - a) for a, b in zip(p, y)) / n,
            "calibration": _calibration(y, p), "separation": buckets}


class ShadowOutcomeStore:
    """First-write result labels, physically separate from pre-deadline input."""
    def __init__(self, root: Path = DEFAULT_ROOT): self.root = Path(root)
    def path(self, race_code): return self.root / "outcomes" / race_code[:8] / f"{race_code}.json"
    def first_write(self, outcome):
        path = self.path(outcome["race_code"]); current = self.root
        current.mkdir(parents=True, exist_ok=True, mode=0o700)
        if current.stat().st_mode & 0o077: raise PermissionError("SHADOW_STORE_DIRECTORY_NOT_PRIVATE")
        for part in path.parent.relative_to(self.root).parts:
            current = current / part; current.mkdir(exist_ok=True, mode=0o700)
            if current.stat().st_mode & 0o077: raise PermissionError("SHADOW_STORE_DIRECTORY_NOT_PRIVATE")
        body = dict(outcome); body.pop("record_sha256", None); payload = {**body, "record_sha256": payload_hash(body)}
        try: fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError: return {"saved": False, "duplicate": True, "path": str(path)}
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(canonical_json(payload) + "\n"); handle.flush(); os.fsync(handle.fileno())
        return {"saved": True, "duplicate": False, "path": str(path)}


class PostgresReadOnlyOutcomeSource:
    """Loads only settled result labels in an explicitly read-only transaction."""
    SQL = """
      SELECT entry_course, rank, technique
      FROM boat_race.race_result_detail
      WHERE race_code=%s
      ORDER BY entry_course
    """

    def __init__(self, connect): self.connect = connect

    def load(self, race_code, now):
        connection = self.connect()
        try:
            connection.set_session(readonly=True, autocommit=False, isolation_level="REPEATABLE READ")
            with connection.cursor() as cursor:
                cursor.execute("SHOW transaction_read_only")
                if str(cursor.fetchone()[0]).lower() not in ("on", "true"):
                    raise RuntimeError("READ_ONLY_TRANSACTION_NOT_CONFIRMED")
                cursor.execute(self.SQL, (race_code,)); rows = cursor.fetchall()
            connection.rollback()
        finally:
            connection.close()
        try:
            courses = {int(row[0]) for row in rows}
        except (TypeError, ValueError):
            courses = set()
        if len(rows) != 6 or courses != set(range(1, 7)):
            return {"ready": False, "reason": "RESULT_NOT_COMPLETE"}
        winner = next((row for row in rows if str(row[1]).strip() == "1"), None)
        if winner is None: return {"ready": False, "reason": "RESULT_WINNER_NOT_FOUND"}
        technique = str(winner[2] or "").strip()
        four_win = int(winner[0]) == 4 and technique in ("まくり", "まくり差し")
        attack_class = ("MAKURI_SUCCESS" if four_win and technique == "まくり" else
                        "MAKURIZASHI_SUCCESS" if four_win and technique == "まくり差し" else
                        "NO_ATTACK_SUCCESS")
        body = {"race_code": race_code, "four_win_attack": four_win, "attack_class": attack_class,
                "winner_entry_course": int(winner[0]), "winning_technique": technique,
                "resolved_at": now.isoformat(), "source_read_only": True}
        body["result_input_sha256"] = payload_hash({"rows": [[int(a), int(b), str(c or "")] for a, b, c in rows]})
        return {"ready": True, "outcome": body}


class ShadowOutcomeCollector:
    """Joins outcomes only after the immutable pre-deadline observation exists."""
    def __init__(self, root, source, *, store=None, clock=None):
        self.root = Path(root); self.source = source
        self.store = store or ShadowOutcomeStore(self.root)
        self.clock = clock or (lambda: datetime.now().astimezone())

    def collect(self, race_code):
        observation_path = self.root / "observations" / race_code[:8] / f"{race_code}.json"
        if not observation_path.exists(): return {"status": "BLOCKED", "reason": "ELIGIBLE_OBSERVATION_NOT_FOUND"}
        observation = ShadowPerformanceAuditor._read_verified(observation_path)
        if observation.get("status") != "ELIGIBLE": return {"status": "BLOCKED", "reason": "OBSERVATION_NOT_ELIGIBLE"}
        now = self.clock()
        deadline = datetime.fromisoformat(observation["official_deadline"])
        if now <= deadline: return {"status": "BLOCKED", "reason": "RESULT_BEFORE_DEADLINE_FORBIDDEN"}
        loaded = self.source.load(race_code, now)
        if not loaded.get("ready"): return {"status": "BLOCKED", "reason": loaded.get("reason", "RESULT_NOT_READY")}
        write = self.store.first_write({**loaded["outcome"], "observation_sha256": payload_hash(observation)})
        return {"status": "SAVED" if write["saved"] else "DUPLICATE", **write}


class ShadowPerformanceAuditor:
    def __init__(self, root: Path = DEFAULT_ROOT, contract=None):
        self.root = Path(root); self.contract = contract or OfficialTermActivationContract()

    @staticmethod
    def _read_verified(path):
        payload = json.loads(path.read_text(encoding="utf-8")); stored = payload.pop("record_sha256", None)
        if stored != payload_hash(payload): raise ValueError(f"SHADOW_RECORD_HASH_MISMATCH:{path.name}")
        return payload

    def observations(self):
        rows = [{**self._read_verified(path), "_record_kind": "eligible"} for path in sorted((self.root / "observations").glob("*/*.json"))] if (self.root / "observations").exists() else []
        attempts = [{**self._read_verified(path), "_record_kind": "attempt"} for path in sorted((self.root / "attempts").glob("*/*/*.json"))] if (self.root / "attempts").exists() else []
        return rows + attempts

    def outcomes(self):
        return {item["race_code"]: item for item in (self._read_verified(path) for path in sorted((self.root / "outcomes").glob("*/*.json")))} if (self.root / "outcomes").exists() else {}

    def _approval(self):
        path = self.root / "owner_approval.json"
        if not path.exists(): return False
        try:
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077: return False
            item = json.loads(path.read_text(encoding="utf-8"))
            approved_at = datetime.fromisoformat(item["approved_at"])
            return (approved_at.tzinfo is not None and bool(str(item.get("approved_by", "")).strip()) and
                    item.get("approved") is True and
                    item.get("candidate_id") == self.contract.declaration["candidate_id"] and
                    item.get("declaration_sha256") == hashlib.sha256(self.contract.path.read_bytes()).hexdigest())
        except (OSError, ValueError, KeyError): return False

    def performance(self, observations, outcomes):
        grouped = defaultdict(lambda: ([], [])); attack_labels = {"NO_ATTACK_SUCCESS": 0, "MAKURI_SUCCESS": 1, "MAKURIZASHI_SUCCESS": 2}
        attack_rows = defaultdict(list)
        for row in observations:
            outcome = outcomes.get(row["race_code"])
            if row.get("status") != "ELIGIBLE" or not outcome: continue
            target = int(bool(outcome["four_win_attack"]))
            for signal, item in row.get("signals", {}).items():
                if signal.startswith("wall_"):
                    grouped[signal][0].append(target); grouped[signal][1].append(item["wall_probability"])
                elif signal == "a5_full":
                    grouped[signal][0].append(target); grouped[signal][1].append(item["attack_probability"])
                elif signal.startswith("attack_type_"):
                    probs = [item["p_no_attack_success"], item["p_makuri_success"], item["p_makurizashi_success"]]
                    attack_rows[signal].append((attack_labels[outcome["attack_class"]], probs))
        result = {name: binary_metrics(labels, probs) for name, (labels, probs) in grouped.items()}
        for signal, rows in attack_rows.items():
            if not rows: continue
            per_class = []
            for target in range(3): per_class.append(binary_metrics([int(label == target) for label, _ in rows], [probs[target] for _, probs in rows]))
            logloss = -sum(math.log(max(probs[label], 1e-12)) for label, probs in rows) / len(rows)
            brier = sum(sum((probs[i] - int(i == label)) ** 2 for i in range(3)) for label, probs in rows) / len(rows)
            roc = [m["roc_auc"] for m in per_class if m and m["roc_auc"] is not None]
            pr = [m["pr_auc"] for m in per_class if m and m["pr_auc"] is not None]
            result[signal] = {"n": len(rows), "macro_roc_auc": sum(roc) / len(roc) if roc else None,
                              "macro_pr_auc": sum(pr) / len(pr) if pr else None,
                              "multiclass_brier": brier, "multiclass_logloss": logloss, "one_vs_rest": per_class}
        return result

    def _performance_pass(self, performance):
        limits = self.contract.declaration["acceptance_criteria"]["historical_noninferiority_vs_official_term_frozen_primary"]
        references = self.contract.declaration["evaluation"]["metrics"]
        for signal in ("wall_full", "wall_no_straight", "a5_full"):
            observed = performance.get(signal)
            if not observed or observed.get("roc_auc") is None or observed.get("pr_auc") is None:
                return False
            baseline = references[signal]["official_term_frozen"]
            if baseline["roc_auc"] - observed["roc_auc"] > limits["roc_auc_max_drop"]: return False
            if baseline["pr_auc"] - observed["pr_auc"] > limits["pr_auc_max_drop"]: return False
            if observed["brier"] - baseline["brier"] > limits["brier_max_increase"]: return False
            if observed["logloss"] - baseline["logloss"] > limits["logloss_max_increase"]: return False
            calibration = observed.get("calibration", {})
            if calibration.get("intercept") is None or abs(calibration["intercept"]) > limits["calibration_intercept_abs_max"]: return False
            if calibration.get("slope") is None or not limits["calibration_slope_min"] <= calibration["slope"] <= limits["calibration_slope_max"]: return False
            rates = [observed["separation"][name]["observed_rate"] for name in ("Low", "Mid", "High")]
            if any(rate is None for rate in rates) or not rates[0] < rates[1] < rates[2]: return False
        return True

    @staticmethod
    def _max_consecutive(days):
        ordered = sorted(set(days)); best = run = 0; previous = None
        for current in ordered:
            run = run + 1 if previous and current == previous + timedelta(days=1) else 1
            best = max(best, run); previous = current
        return best

    def audit(self):
        observations = self.observations(); outcomes = self.outcomes(); by_race = defaultdict(list)
        canonical = [row for row in observations if row.get("_record_kind", "eligible") == "eligible"]
        for row in canonical: by_race[row["race_code"]].append(row)
        duplicate_races = sorted(code for code, rows in by_race.items() if len(rows) != 1)
        eligible = [rows[0] for rows in by_race.values() if len(rows) == 1 and rows[0].get("status") == "ELIGIBLE"]
        dates = [date.fromisoformat(row["race_date"]) for row in observations]
        identity_prefixes = ("SNAPSHOT_", "ARTIFACT_", "MODEL_CONTRACT_", "LOGIC_ID_", "TERM_POLICY_", "INPUT_CONTRACT_", "FEATURE_SCHEMA_")
        identity_mismatches = sum(any(str(reason).startswith(identity_prefixes) for reason in row.get("missing_reason", [])) for row in observations)
        temporal = sum(datetime.fromisoformat(row["observed_at"]) >= datetime.fromisoformat(row["official_deadline"]) for row in observations if row.get("official_deadline"))
        formal_writes = sum(bool(row.get(key)) for row in observations for key in ("formal_prediction_saved", "formal_snapshot_saved", "strict_forward_written", "persisted"))
        missing_rows = [row for row in observations if any(reason in ("STATIC_SOURCE_NOT_READY", "ENTRY_INCOMPLETE", "SNAPSHOT_RACER_TERM_INCOMPLETE") for reason in row.get("missing_reason", []))]
        missing_safe = all(row.get("status") == "BLOCKED" and not row.get("signals") for row in missing_rows)
        outcome_binding_mismatches = 0
        for row in eligible:
            outcome = outcomes.get(row["race_code"])
            if not outcome: continue
            source_row = {key: value for key, value in row.items() if not key.startswith("_")}
            if outcome.get("observation_sha256") != payload_hash(source_row) or outcome.get("source_read_only") is not True:
                outcome_binding_mismatches += 1
        performance = self.performance(eligible, outcomes)
        gate = self.contract.declaration["prospective_shadow_gate"]
        full = sum(row["variant"] == "FULL" for row in eligible); no_straight = sum(row["variant"] == "NO_STRAIGHT" for row in eligible)
        checks = {
            "consecutive_days": self._max_consecutive(dates) >= gate["minimum_consecutive_operating_days"],
            "eligible_races": len(eligible) >= gate["minimum_eligible_races_total"],
            "full_races": full >= gate["minimum_full_races"], "no_straight_races": no_straight >= gate["minimum_no_straight_races"],
            "no_duplicates": not duplicate_races, "identity_mismatches_zero": identity_mismatches == gate["identity_mismatches_allowed"],
            "temporal_violations_zero": temporal == gate["temporal_violations_allowed"],
            "formal_writes_zero": formal_writes == gate["formal_writes_allowed"], "missing_racers_fail_closed": missing_safe,
            "future_outcomes_complete": bool(eligible) and all(row["race_code"] in outcomes for row in eligible),
            "outcome_bindings_valid": outcome_binding_mismatches == 0,
            "performance_available": all(performance.get(name, {}).get("n", 0) > 0 for name in ("wall_full", "wall_no_straight", "a5_full")),
            "performance_thresholds_pass": self._performance_pass(performance),
            "owner_approved": self._approval(),
        }
        return {"schema_version": "course4-tenkai-official-term-shadow-audit/v1", "status": "READY" if all(checks.values()) else "NOT_READY",
                "checks": checks, "counts": {"observations": len(canonical), "attempts": len(observations) - len(canonical), "unique_races": len(by_race), "eligible": len(eligible), "full": full,
                "no_straight": no_straight, "outcomes": len(outcomes), "identity_mismatches": identity_mismatches,
                "temporal_violations": temporal, "formal_writes": formal_writes, "missing_racer_observations": len(missing_rows),
                "outcome_binding_mismatches": outcome_binding_mismatches,
                "max_consecutive_days": self._max_consecutive(dates)}, "duplicate_races": duplicate_races, "performance": performance}
