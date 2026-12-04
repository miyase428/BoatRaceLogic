"""Separate official applicability, publication availability and legacy replay.

This is an offline input verifier, never an inference/activation authorization.
No DB, HTTP, model loader, training or formal/shadow store is imported.
"""
from __future__ import annotations

from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import os
import re
import stat
from zoneinfo import ZoneInfo

from analysis.racer_term_policy import POLICY_VERSION, effective_range, term_for_race_date

LEGACY_POLICY = "research-fixed-janapr-mayoct-novdec/v1"
LATEST_POLICY = "latest-published-catalog-only/v1"
MANIFEST_FORMAT = "boatrace-racer-term-provenance/v1"
JST = ZoneInfo("Asia/Tokyo")
SHA = re.compile(r"[a-f0-9]{64}")


class TermError(ValueError):
    """Stable non-secret diagnostic code."""


def exact(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise TermError("INVALID_FIELDS")


def day(value):
    if not isinstance(value, str):
        raise TermError("INVALID_DATE")
    try:
        result = date.fromisoformat(value)
    except ValueError as exc:
        raise TermError("INVALID_DATE") from exc
    if result.isoformat() != value:
        raise TermError("INVALID_DATE")
    return result


def instant(value):
    if not isinstance(value, str):
        raise TermError("TIMESTAMP_REQUIRED")
    try:
        result = datetime.fromisoformat(value)
    except ValueError as exc:
        raise TermError("INVALID_TIMESTAMP") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise TermError("TIMEZONE_REQUIRED")
    return result


def target_day(value):
    if type(value) is not date or not 2001 <= value.year <= 2099:
        raise TermError("TARGET_OUTSIDE_EXPLICIT_CENTURY")
    return value


def legacy_term_for_date(target):
    """Mirror only; existing research helpers/models remain unchanged."""
    target_day(target)
    if target.month <= 4:
        return f"{(target.year - 1) % 100:02d}10"
    if target.month <= 10:
        return f"{target.year % 100:02d}04"
    return f"{target.year % 100:02d}10"


def canonical(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False).encode()
    except (ValueError, TypeError) as exc:
        raise TermError("NON_CANONICAL_DATA") from exc


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise TermError("DUPLICATE_JSON_KEY")
        result[k] = v
    return result


def read_json(path, expected_sha256=None):
    # Read bytes only; never deserialize pickle/joblib or follow symlinks.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > 16 * 1024 * 1024:
            raise TermError("UNSAFE_INPUT_FILE")
        with os.fdopen(os.dup(fd), "rb") as f:
            raw = f.read(16 * 1024 * 1024 + 1)
        if len(raw) > 16 * 1024 * 1024:
            raise TermError("INPUT_TOO_LARGE")
        if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise TermError("JSON_EVIDENCE_HASH_MISMATCH")
        return json.loads(raw, object_pairs_hook=unique,
                          parse_float=lambda _: (_ for _ in ()).throw(TermError("DECIMAL_STRING_REQUIRED")),
                          parse_constant=lambda _: (_ for _ in ()).throw(TermError("NONFINITE_JSON")))
    finally:
        os.close(fd)


def file_digest(root, item, *, archive=False):
    exact(item, ("path", "sha256", "bytes") if archive else ("path", "sha256"))
    name = item["path"]
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", name) or name in (".", ".."):
        raise TermError("ASSET_PATH_ESCAPE")
    if not isinstance(item["sha256"], str) or not SHA.fullmatch(item["sha256"]):
        raise TermError("INVALID_ASSET_HASH")
    rootfd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=rootfd)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > 64 * 1024 * 1024:
                raise TermError("UNSAFE_ASSET")
            h = hashlib.sha256()
            with os.fdopen(os.dup(fd), "rb") as f:
                for part in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(part)
            if h.hexdigest() != item["sha256"]:
                raise TermError("ASSET_HASH_MISMATCH")
            if archive and (type(item["bytes"]) is not int or item["bytes"] != st.st_size or st.st_size <= 0):
                raise TermError("ARCHIVE_SIZE_MISMATCH")
        finally:
            os.close(fd)
    finally:
        os.close(rootfd)


def validate_manifest(manifest, rows, asset_root):
    exact(manifest, ("format", "term_info", "publication", "examination", "effective",
                     "acquisition", "schema", "schema_sha256", "rows_sha256", "row_count"))
    term = manifest["term_info"]
    if manifest["format"] != MANIFEST_FORMAT or not isinstance(term, str) or not re.fullmatch(r"[0-9]{2}(04|10)", term):
        raise TermError("INVALID_TERM_MANIFEST")
    pub, exam, effect, acquired = (manifest[k] for k in ("publication", "examination", "effective", "acquisition"))
    exact(pub, ("date", "at", "evidence")); exact(exam, ("from", "to", "evidence"))
    exact(effect, ("from", "to", "policy_version", "evidence")); exact(acquired, ("fetched_at", "archive"))
    publication_date = day(pub["date"])
    if pub["at"] is not None and instant(pub["at"]).astimezone(JST).date() != publication_date:
        raise TermError("PUBLICATION_DATE_TIME_CONFLICT")
    start, end = day(exam["from"]), day(exam["to"])
    if date(1970, 1, 1) in (start, end):
        raise TermError("LEGACY_SENTINEL_NOT_PROVENANCE")
    if not start <= end <= publication_date:
        raise TermError("INVALID_EXAMINATION_RANGE")
    expected = effective_range(term)
    if effect["policy_version"] != POLICY_VERSION or (day(effect["from"]), day(effect["to"])) != expected:
        raise TermError("EFFECTIVE_RANGE_POLICY_MISMATCH")
    fetched = instant(acquired["fetched_at"])
    if fetched.astimezone(JST).date() < publication_date or (pub["at"] is not None and fetched < instant(pub["at"])):
        raise TermError("ACQUIRED_BEFORE_PUBLICATION")
    exact(acquired["archive"], ("path", "sha256", "bytes"))
    if acquired["archive"]["path"] != f"fan{term}.lzh":
        raise TermError("ARCHIVE_TERM_MISMATCH")
    for proof in (pub["evidence"], exam["evidence"], effect["evidence"]):
        file_digest(asset_root, proof)
    file_digest(asset_root, acquired["archive"], archive=True)
    schema = manifest["schema"]
    if not isinstance(schema, list) or not schema or len(schema) > 256:
        raise TermError("SCHEMA_REQUIRED")
    names = []
    for col in schema:
        exact(col, ("name", "type", "nullable"))
        if not isinstance(col["name"], str) or not re.fullmatch(r"[a-z][a-z0-9_]*", col["name"]) or not isinstance(col["type"], str) or not col["type"] or type(col["nullable"]) is not bool:
            raise TermError("INVALID_COLUMN_SCHEMA")
        names.append(col["name"])
    if len(set(names)) != len(names) or not {"term_info", "player_id"} <= set(names) or digest(schema) != manifest["schema_sha256"]:
        raise TermError("SCHEMA_HASH_OR_KEY_MISMATCH")
    if not isinstance(rows, list) or len(rows) > 20000 or type(manifest["row_count"]) is not int or len(rows) != manifest["row_count"]:
        raise TermError("ROW_COUNT_MISMATCH")
    keys = set()
    for row in rows:
        exact(row, names)
        if any(type(v) not in (str, int, type(None)) for v in row.values()):
            raise TermError("LOSSLESS_SCALAR_REQUIRED")
        if any(row[c["name"]] is None and not c["nullable"] for c in schema):
            raise TermError("NULL_CONSTRAINT_MISMATCH")
        if row["term_info"] != term or not isinstance(row["player_id"], str) or not row["player_id"].strip():
            raise TermError("ROW_TERM_OR_KEY_MISMATCH")
        key = (term, row["player_id"])
        if key in keys:
            raise TermError("DUPLICATE_PRIMARY_KEY")
        keys.add(key)
    if rows != sorted(rows, key=lambda x: (x["term_info"], x["player_id"])) or digest(rows) != manifest["rows_sha256"]:
        raise TermError("ROW_ORDER_OR_HASH_MISMATCH")
    return manifest


def availability(manifest, as_of):
    pub = manifest["publication"]
    pubday = day(pub["date"])
    if as_of.astimezone(JST).date() < pubday:
        return "NOT_PUBLISHED"
    if pub["at"] is None:
        if as_of.astimezone(JST).date() == pubday:
            return "PUBLICATION_TIME_UNPROVEN"
    elif as_of < instant(pub["at"]):
        return "NOT_PUBLISHED"
    if as_of < instant(manifest["acquisition"]["fetched_at"]):
        return "NOT_OBSERVED_AT_ASOF"
    return "AVAILABLE"


def select_term(datasets, target, as_of, mode):
    target_day(target)
    if not isinstance(as_of, datetime) or as_of.tzinfo is None or as_of.utcoffset() is None:
        raise TermError("TIMEZONE_REQUIRED")
    if as_of.astimezone(JST).date() != target:
        raise TermError("ASOF_TARGET_DAY_MISMATCH")
    if mode == "latest-published":
        eligible = [d for d in datasets if availability(d["manifest"], as_of) == "AVAILABLE"]
        if not eligible:
            raise TermError("NO_PUBLISHED_DATASET")
        # Latest performance period among published/observed datasets, not an old
        # period re-uploaded later. Same-period revisions require explicit review.
        newest = max(day(d["manifest"]["effective"]["from"]) for d in eligible)
        chosen = [d for d in eligible if day(d["manifest"]["effective"]["from"]) == newest]
        if len(chosen) != 1:
            raise TermError("AMBIGUOUS_LATEST_PUBLICATION")
        return chosen[0], LATEST_POLICY
    if mode not in ("official-effective", "legacy-replay"):
        raise TermError("EXPLICIT_SELECTION_MODE_REQUIRED")
    term = term_for_race_date(target) if mode == "official-effective" else legacy_term_for_date(target)
    selected = [d for d in datasets if d["manifest"]["term_info"] == term]
    if not selected:
        raise TermError("OFFICIAL_TERM_MISSING" if mode == "official-effective" else "LEGACY_REPLAY_TERM_MISSING")
    if len(selected) != 1:
        raise TermError("DUPLICATE_TERM_REVISION_REQUIRES_REVIEW")
    if availability(selected[0]["manifest"], as_of) != "AVAILABLE":
        raise TermError(availability(selected[0]["manifest"], as_of))
    return selected[0], POLICY_VERSION if mode == "official-effective" else LEGACY_POLICY


def model_alignment(model, policy, asset_root):
    if model is None:
        return "TRAINING_POLICY_UNVERIFIED"
    exact(model, ("model_id", "artifact", "feature_schema_sha256", "training_term_policy_id", "training_evidence"))
    if not isinstance(model["model_id"], str) or not model["model_id"] or not isinstance(model["feature_schema_sha256"], str) or not SHA.fullmatch(model["feature_schema_sha256"]):
        raise TermError("INVALID_MODEL_BINDING")
    file_digest(asset_root, model["artifact"]); file_digest(asset_root, model["training_evidence"])
    evidence = read_json(Path(asset_root) / model["training_evidence"]["path"], model["training_evidence"]["sha256"])
    exact(evidence, ("format", "model_id", "model_sha256", "feature_schema_sha256", "training_term_policy_id", "training_source_commit"))
    if evidence["format"] != "boatrace-model-training-term-evidence/v1" or not isinstance(evidence["training_source_commit"], str) or not re.fullmatch(r"[a-f0-9]{40}", evidence["training_source_commit"]):
        raise TermError("INVALID_TRAINING_EVIDENCE")
    if evidence["model_id"] != model["model_id"] or evidence["model_sha256"] != model["artifact"]["sha256"] or any(evidence[k] != model[k] for k in ("feature_schema_sha256", "training_term_policy_id")):
        raise TermError("TRAINING_EVIDENCE_BINDING_MISMATCH")
    if policy == LATEST_POLICY:
        return "CATALOG_ONLY_NOT_INFERENCE"
    if model["training_term_policy_id"] == "UNKNOWN":
        return "TRAINING_POLICY_UNVERIFIED"
    if model["training_term_policy_id"] not in (POLICY_VERSION, LEGACY_POLICY):
        raise TermError("UNKNOWN_TRAINING_POLICY")
    return "DECLARED_POLICY_MATCH" if model["training_term_policy_id"] == policy else "TRAINING_INFERENCE_POLICY_MISMATCH"


def compare_bundle(bundle, asset_root):
    exact(bundle, ("format", "purpose", "target_date", "as_of", "required_player_ids", "datasets", "model"))
    if bundle["format"] != "boatrace-term-comparison/v1" or bundle["purpose"] != "offline-comparison":
        raise TermError("OFFLINE_COMPARISON_ONLY")
    target, as_of = target_day(day(bundle["target_date"])), instant(bundle["as_of"])
    required = bundle["required_player_ids"]
    if not isinstance(required, list) or not 1 <= len(required) <= 4096 or any(not isinstance(x, str) or not x.strip() for x in required) or len(set(required)) != len(required):
        raise TermError("INVALID_REQUIRED_PLAYERS")
    data = bundle["datasets"]
    if not isinstance(data, list) or len(data) > 32:
        raise TermError("INVALID_CATALOG")
    for d in data:
        exact(d, ("manifest", "rows"));validate_manifest(d["manifest"], d["rows"], asset_root)
    results = {}
    for mode in ("official-effective", "latest-published", "legacy-replay"):
        try:
            chosen, policy = select_term(data, target, as_of, mode)
            rowmap = {v["player_id"]: v for v in chosen["rows"]}
            missing = [x for x in required if x not in rowmap]
            alignment = model_alignment(bundle["model"], policy, asset_root)
            results[mode] = {"status": "COMPARED", "selected_term": chosen["manifest"]["term_info"],
                "policy_id": policy, "effective_for_target": day(chosen["manifest"]["effective"]["from"]) <= target <= day(chosen["manifest"]["effective"]["to"]),
                "selected_row_count": len(required) - len(missing), "missing_player_count": len(missing),
                "data_complete": not missing, "selected_rows_sha256": digest([rowmap[x] for x in sorted(required) if x in rowmap]),
                "model_alignment": alignment, "prediction_execution_allowed": False}
        except TermError as error:
            results[mode] = {"status": "HELD", "reason": str(error), "prediction_execution_allowed": False}
    return {"status": "OFFLINE_COMPARISON_COMPLETE", "target_date": str(target), "as_of": as_of.isoformat(),
        "paths": results, "source_authenticity": "NOT_ATTESTED_BY_HASH_ALONE", "model_inference_performed": False,
        "prediction_execution_allowed": False, "formal_prediction_eligible": False, "database_writes_enabled": False}
