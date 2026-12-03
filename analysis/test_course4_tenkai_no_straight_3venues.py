#!/usr/bin/env python3
"""Read-only regression checks for fixed no-straight variants and LIVE state."""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ANALYSIS = REPO / "analysis"
FORECAST = REPO / "forecast"
sys.path[:0] = [str(ANALYSIS), str(FORECAST)]

import course4_attack_type_no_straight_live_input_provider as attack_provider_module  # noqa: E402
from course4_attack_type_no_straight_live_input_provider import (  # noqa: E402
    AttackTypeNoStraightLiveInputProvider,
)
from course34_wall_no_straight_live import (  # noqa: E402
    FEATURE_ORDER as WALL_FEATURES,
    WallRNoStraightLiveInferenceCore,
)
from course4_attack_type_no_straight_live import (  # noqa: E402
    FEATURE_ORDER as ATTACK_FEATURES,
    AttackTypeNoStraightLiveInferenceCore,
)
from test_live_artifact_fixture import clone_fixture, sha256, snapshot_live_fixture, validate_live_triplet  # noqa: E402

CAPABILITIES = REPO / "config" / "course4_tenkai_venue_capabilities_v1.json"
REPORT_NAME = "course4_tenkai_no_straight_3venues_report.json"
WALL_ARTIFACT_NAME = "course34_wall_no_straight_v1_final_model.json"
ATTACK_ARTIFACT_NAME = "course4_attack_type_no_straight_v1_final_model.json"
FULL_WALL_NAME = "course34_wall_phase3r_final_model.json"
FULL_ATTACK_NAME = "course4_attack_type_phase7_final_model.json"
SPEC_NAME = "course4_tenkai_no_straight_v1_spec.json"
CONTRACT_NAME = "course4_tenkai_no_straight_attack_type_live_input_contract_v1.json"
LEDGER_NAME = "course4_attack_history_canonical_ledger_v1.csv"
MANIFEST_NAME = "course4_attack_history_canonical_ledger_v1_manifest.json"
STATE_NAME = "course4_attack_history_canonical_ledger_v1_live_state.json"
EXTRA = (
    REPORT_NAME, WALL_ARTIFACT_NAME, ATTACK_ARTIFACT_NAME, FULL_WALL_NAME,
    FULL_ATTACK_NAME, SPEC_NAME, CONTRACT_NAME,
)


def without_generated(payload):
    result = copy.deepcopy(payload)
    result.pop("generated_at", None)
    return result


class FakeWallProvider:
    def __init__(self, artifact_sha):
        self.artifact_sha = artifact_sha

    def build(self, *_args):
        return {
            "feature_available": True,
            "feature_order": list(WALL_FEATURES),
            "feature_vector": [0.01, 0.02, 0.03, 0.5, 0.04, 0.05, 0.06],
            "artifact_identity": {"sha256": self.artifact_sha},
            "input_sha256": "fixture-wall-input",
            "missing_reason": [],
            "blocked_reason": [],
        }


class FakeAttackProvider:
    def build(self, *_args):
        return {
            "prediction_available": True,
            "feature_order": list(ATTACK_FEATURES),
            "feature_vector": [20.0, 5.0, 2.0, 0.12, 6.8, 37.0, 6.0],
            "input_sha256": "fixture-attack-input",
            "missing_reason": [],
            "blocked_reason": [],
        }


def attack_paths(files):
    return {
        "contract": files[CONTRACT_NAME],
        "artifact": files[ATTACK_ARTIFACT_NAME],
        "spec": files[SPEC_NAME],
        "ledger": files[LEDGER_NAME],
        "ledger_manifest": files[MANIFEST_NAME],
        "ledger_state": files[STATE_NAME],
    }


def identity_only_attack_provider(files):
    provider = AttackTypeNoStraightLiveInputProvider.__new__(AttackTypeNoStraightLiveInputProvider)
    provider.expected_hashes = dict(attack_provider_module.EXPECTED_HASHES)
    provider.feature_order = tuple(ATTACK_FEATURES)
    provider.spec_feature_key = "attack_type_feature_order"
    provider.artifact = json.loads(files[ATTACK_ARTIFACT_NAME].read_text(encoding="utf-8"))
    provider.spec = json.loads(files[SPEC_NAME].read_text(encoding="utf-8"))
    provider.manifest = json.loads(files[MANIFEST_NAME].read_text(encoding="utf-8"))
    provider.ledger_state = json.loads(files[STATE_NAME].read_text(encoding="utf-8"))
    provider.hashes = {
        "artifact": sha256(files[ATTACK_ARTIFACT_NAME]),
        "spec": sha256(files[SPEC_NAME]),
        "ledger": sha256(files[LEDGER_NAME]),
        "ledger_manifest": sha256(files[MANIFEST_NAME]),
        "research_input": "not-read-in-identity-test",
    }
    return provider


def main():
    checks = {}
    capability = json.loads(CAPABILITIES.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="course4-no-straight-") as directory:
        work = Path(directory)
        files, identities = snapshot_live_fixture(work / "fixture", EXTRA)
        checks["live_triplet_copy_verified"] = validate_live_triplet(files) == identities
        report_hash_before = sha256(files[REPORT_NAME])
        report = json.loads(files[REPORT_NAME].read_text(encoding="utf-8"))
        wall_artifact = json.loads(files[WALL_ARTIFACT_NAME].read_text(encoding="utf-8"))
        attack_artifact = json.loads(files[ATTACK_ARTIFACT_NAME].read_text(encoding="utf-8"))

        checks.update({
            "routing_exact_three_venues": {code for code, item in capability["venues"].items() if item.get("model_variant") == "NO_STRAIGHT"} == {"SME", "AMG", "TKY"},
            "default_full": capability["default"]["model_variant"] == "FULL",
            "edogawa_unsupported": capability["venues"].get("EDG", {}).get("model_variant") == "UNSUPPORTED" and capability["venues"]["EDG"].get("supported") is False,
            "wall_artifact_hash": sha256(files[WALL_ARTIFACT_NAME]) == "50896b1c5debba80cf39abc6e0608a5e05ba059b8e9c544ee173da9ddfb6e76c",
            "attack_artifact_hash": sha256(files[ATTACK_ARTIFACT_NAME]) == "5d9cb206d2b439b13e9ee9c06b326dccdbcada3c2ecddea6a1c8752288946cb2",
            "wall_feature_order": tuple(wall_artifact["feature_names"]) == WALL_FEATURES and "straight_time_delta_34" not in WALL_FEATURES,
            "attack_feature_order": tuple(attack_artifact["feature_order"]) == ATTACK_FEATURES and "course4_straight_time" not in ATTACK_FEATURES,
            "wall_round_trip": report["wall"]["round_trip"]["max_abs_diff"] == 0.0,
            "attack_round_trip": report["attack_type"]["round_trip"]["max_abs_diff"] == 0.0,
            "full_wall_artifact_unchanged": sha256(files[FULL_WALL_NAME]) == "f5348195d1d05c982f273ce7924c2b0eda5174e243e3e01bb818b87d6f3e768c",
            "full_attack_artifact_unchanged": sha256(files[FULL_ATTACK_NAME]) == "e0f3674e3e863a4a251aafb2e87530ebba85d4c393982d019fdccd124f3707b4",
        })

        wall_core = WallRNoStraightLiveInferenceCore(
            provider=FakeWallProvider(sha256(files[WALL_ARTIFACT_NAME])),
            paths={"artifact": files[WALL_ARTIFACT_NAME]},
        )
        attack_provider = identity_only_attack_provider(files)
        attack_core = AttackTypeNoStraightLiveInferenceCore(
            provider=FakeAttackProvider(), paths=attack_paths(files),
        )
        checks["wall_core_identity"] = wall_core.load_error is None
        checks["attack_provider_same_live_triplet"] = attack_provider._identity_errors() == []
        checks["attack_core_identity"] = attack_core.load_error is None

        cutoff = "2026-10-21T12:00:00+09:00"
        wall_one = wall_core.predict("fixture", cutoff)
        attack_one = attack_core.predict("fixture", cutoff)
        wall_two = wall_core.predict("fixture", cutoff)
        attack_two = attack_core.predict("fixture", cutoff)
        checks["fixture_wall_live"] = bool(wall_one.get("prediction_available")) and 0 <= wall_one.get("wall_probability", -1) <= 1
        probabilities = [attack_one.get(key) for key in ("p_no_attack_success", "p_makuri_success", "p_makurizashi_success")]
        checks["fixture_attack_live"] = bool(attack_one.get("prediction_available")) and all(isinstance(item, (int, float)) and 0 <= item <= 1 for item in probabilities)
        checks["attack_probability_sum"] = checks["fixture_attack_live"] and abs(sum(probabilities) - 1.0) <= 1e-12
        checks["wall_deterministic_repeat"] = without_generated(wall_one) == without_generated(wall_two)
        checks["attack_deterministic_repeat"] = without_generated(attack_one) == without_generated(attack_two)

        state_missing = clone_fixture(files, work / "state-missing")
        state_missing[STATE_NAME].unlink()
        checks["live_state_missing_rejected"] = AttackTypeNoStraightLiveInferenceCore(
            provider=FakeAttackProvider(), paths=attack_paths(state_missing)
        ).load_error is not None

        mixed = clone_fixture(files, work / "mixed-generation")
        state = json.loads(mixed[STATE_NAME].read_text(encoding="utf-8"))
        state["ledger_sha256"] = "0" * 64
        mixed[STATE_NAME].write_text(json.dumps(state), encoding="utf-8")
        checks["mixed_generation_rejected"] = AttackTypeNoStraightLiveInferenceCore(
            provider=FakeAttackProvider(), paths=attack_paths(mixed)
        ).load_error is not None

        sources = [
            ANALYSIS / "course4_attack_type_no_straight_live_input_provider.py",
            ANALYSIS / "course34_wall_no_straight_live_input_provider.py",
            FORECAST / "course4_attack_type_no_straight_live.py",
            FORECAST / "course34_wall_no_straight_live.py",
        ]
        checks["result_table_access_zero"] = all(
            "race_result_detail" not in path.read_text(encoding="utf-8")
            and "race_payouts" not in path.read_text(encoding="utf-8")
            for path in sources
        )
        checks["report_read_only"] = sha256(files[REPORT_NAME]) == report_hash_before

    if not all(checks.values()):
        raise SystemExit(json.dumps(checks, ensure_ascii=False, sort_keys=True))
    print(json.dumps({"pass": True, "checks": checks, "db_availability": "NOT_TESTED_FIXTURE_ONLY"}, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
