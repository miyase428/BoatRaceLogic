#!/usr/bin/env python3
"""Isolated safety tests for the Phase 9-1d inference core and LIVE triplet."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
sys.path.insert(0, str(ROOT / "forecast"))

import course4_attack_type_live_input_provider as provider_module  # noqa: E402
from course4_attack_type_live_input_provider import AttackTypeLiveInputProvider  # noqa: E402
from course4_attack_type_live import (  # noqa: E402
    EXPECTED_IDENTITIES,
    FEATURE_ORDER,
    AttackTypeLiveInferenceCore,
    sha256,
)
from test_live_artifact_fixture import (  # noqa: E402
    clone_fixture,
    snapshot_live_fixture,
    validate_live_triplet,
)

CONTRACT_NAME = "course4_tenkai_phase9_attack_type_live_input_contract_v2.json"
ARTIFACT_NAME = "course4_attack_type_phase7_final_model.json"
SPEC_NAME = "course4_attack_type_phase7_spec_v3.json"
LEDGER_NAME = "course4_attack_history_canonical_ledger_v1.csv"
MANIFEST_NAME = "course4_attack_history_canonical_ledger_v1_manifest.json"
STATE_NAME = "course4_attack_history_canonical_ledger_v1_live_state.json"


class FakeProvider:
    def __init__(self, response):
        self.response = response

    def build(self, *_args, **_kwargs):
        return copy.deepcopy(self.response)


class PostCutoffFixtureProvider:
    """Represents a source where a later exhibition revision is ignored."""

    def __init__(self):
        self.post_cutoff_revision_present = False

    def build(self, *_args, **_kwargs):
        response = base_provider_response()
        response["raw_input_payload"] = {"post_cutoff_revision_present": self.post_cutoff_revision_present}
        return response


def base_provider_response(features=None):
    return {
        "prediction_available": True,
        "feature_order": list(FEATURE_ORDER),
        "feature_vector": features if features is not None else [12.0, 5.0, 2.0, 0.12, 6.8, 35.0, 6.0, 7.0],
        "input_sha256": "fixture-input",
        "missing_reason": [],
        "blocked_reason": [],
    }


def core_paths(files):
    return {
        "contract": files[CONTRACT_NAME],
        "artifact": files[ARTIFACT_NAME],
        "spec": files[SPEC_NAME],
        "ledger": files[LEDGER_NAME],
        "ledger_manifest": files[MANIFEST_NAME],
        "ledger_state": files[STATE_NAME],
    }


def no_generated(value):
    value = dict(value)
    value.pop("generated_at", None)
    return value


def identity_only_provider(files):
    """Exercise the production provider identity contract without reading DB inputs."""
    provider = AttackTypeLiveInputProvider.__new__(AttackTypeLiveInputProvider)
    provider.expected_hashes = dict(provider_module.EXPECTED_HASHES)
    provider.feature_order = tuple(FEATURE_ORDER)
    provider.spec_feature_key = "final_feature_order"
    provider.artifact = json.loads(files[ARTIFACT_NAME].read_text(encoding="utf-8"))
    provider.spec = json.loads(files[SPEC_NAME].read_text(encoding="utf-8"))
    provider.manifest = json.loads(files[MANIFEST_NAME].read_text(encoding="utf-8"))
    provider.ledger_state = json.loads(files[STATE_NAME].read_text(encoding="utf-8"))
    provider.hashes = {
        "artifact": sha256(files[ARTIFACT_NAME]),
        "spec": sha256(files[SPEC_NAME]),
        "ledger": sha256(files[LEDGER_NAME]),
        "ledger_manifest": sha256(files[MANIFEST_NAME]),
        "research_input": "not-read-in-identity-test",
    }
    return provider


def mutated_load_error(files, root: Path, mutation):
    copied = clone_fixture(files, root)
    mutation(copied)
    return AttackTypeLiveInferenceCore(
        paths=core_paths(copied), provider=FakeProvider(base_provider_response())
    ).load_error


def main():
    checks = {}
    with tempfile.TemporaryDirectory(prefix="course4-live-triplet-") as directory:
        work = Path(directory)
        files, identities = snapshot_live_fixture(
            work / "normal",
            (CONTRACT_NAME, ARTIFACT_NAME, SPEC_NAME),
        )
        checks["live_triplet_copy_verified"] = validate_live_triplet(files) == identities
        checks["provider_accepts_same_live_triplet"] = identity_only_provider(files)._identity_errors() == []

        paths = core_paths(files)
        normal = AttackTypeLiveInferenceCore(paths=paths, provider=FakeProvider(base_provider_response()))
        checks["live_triplet_normal"] = normal.load_error is None
        ok = normal._predict_mode("fixture", "2026-10-08T12:00:00+09:00", "LIVE")
        checks["valid_wakunari"] = ok["prediction_available"]
        checks["probability_sum"] = abs(sum(ok[k] for k in ("p_no_attack_success", "p_makuri_success", "p_makurizashi_success")) - 1.0) <= 1e-12
        again = normal._predict_mode("fixture", "2026-10-08T12:00:00+09:00", "LIVE")
        checks["deterministic_repeat"] = no_generated(ok) == no_generated(again)

        historical = PostCutoffFixtureProvider()
        before_update = AttackTypeLiveInferenceCore(paths=paths, provider=historical).predict("fixture", "2026-10-08T12:00:00+09:00")
        historical.post_cutoff_revision_present = True
        after_update = AttackTypeLiveInferenceCore(paths=paths, provider=historical).predict("fixture", "2026-10-08T12:00:00+09:00")
        checks["post_cutoff_update_does_not_change_prior_prediction"] = no_generated(before_update) == no_generated(after_update)

        for name, reason in (
            ("non_wakunari", "NON_WAKUNARI"),
            ("missing_exhibition", "EXHIBITION_NOT_COMPLETE"),
            ("post_cutoff_exhibition_ignored", "EXHIBITION_AFTER_CUTOFF"),
            ("ledger_availability_cutoff", "LEDGER_NOT_AVAILABLE_AT_CUTOFF"),
        ):
            blocked = base_provider_response()
            blocked.update({"prediction_available": False, "missing_reason": [reason], "blocked_reason": [reason]})
            result = AttackTypeLiveInferenceCore(paths=paths, provider=FakeProvider(blocked)).predict("fixture", "2026-10-08T12:00:00+09:00")
            checks[name] = not result["prediction_available"] and result["missing_reason"] == [reason]

        nonfinite = AttackTypeLiveInferenceCore(
            paths=paths,
            provider=FakeProvider(base_provider_response([12, 5, 2, None, 6.8, 35, 6, 7])),
        ).predict("fixture", "2026-10-08T12:00:00+09:00")
        checks["live_missing_never_median_filled"] = nonfinite["missing_reason"] == ["INFERENCE_NONFINITE_INPUT"]

        checks["ledger_mutation_rejected"] = mutated_load_error(
            files, work / "ledger-mutated", lambda copied: copied[LEDGER_NAME].write_bytes(copied[LEDGER_NAME].read_bytes() + b"\n")
        ) is not None

        def mutate_manifest(copied):
            payload = json.loads(copied[MANIFEST_NAME].read_text(encoding="utf-8"))
            payload["generated_at"] = "fixture-mutated"
            copied[MANIFEST_NAME].write_text(json.dumps(payload), encoding="utf-8")

        checks["manifest_mutation_rejected"] = mutated_load_error(files, work / "manifest-mutated", mutate_manifest) is not None

        def mutate_state(copied):
            payload = json.loads(copied[STATE_NAME].read_text(encoding="utf-8"))
            payload["ledger_sha256"] = "0" * 64
            copied[STATE_NAME].write_text(json.dumps(payload), encoding="utf-8")

        checks["live_state_mutation_rejected"] = mutated_load_error(files, work / "state-mutated", mutate_state) is not None
        checks["mixed_generation_rejected"] = mutated_load_error(files, work / "mixed-generation", mutate_state) is not None

        missing_state = clone_fixture(files, work / "state-missing")
        missing_state[STATE_NAME].unlink()
        checks["live_state_missing_rejected"] = AttackTypeLiveInferenceCore(
            paths=core_paths(missing_state), provider=FakeProvider(base_provider_response())
        ).load_error is not None

        bad_artifact = clone_fixture(files, work / "artifact-mutated")
        bad_artifact[ARTIFACT_NAME].write_text("{}", encoding="utf-8")
        checks["artifact_hash_mismatch"] = AttackTypeLiveInferenceCore(
            paths=core_paths(bad_artifact), provider=FakeProvider(base_provider_response())
        ).load_error == "ARTIFACT_HASH_MISMATCH"

        bad_contract = clone_fixture(files, work / "contract-mutated")
        bad_contract[CONTRACT_NAME].write_text("{}", encoding="utf-8")
        checks["contract_hash_mismatch"] = AttackTypeLiveInferenceCore(
            paths=core_paths(bad_contract), provider=FakeProvider(base_provider_response())
        ).load_error == "INPUT_CONTRACT_VERSION_MISMATCH"

        feature_mismatch = clone_fixture(files, work / "feature-mutated")
        contract = json.loads(feature_mismatch[CONTRACT_NAME].read_text(encoding="utf-8"))
        contract["feature_order"] = list(reversed(FEATURE_ORDER))
        feature_mismatch[CONTRACT_NAME].write_text(json.dumps(contract), encoding="utf-8")
        expected = dict(EXPECTED_IDENTITIES)
        expected["contract"] = sha256(feature_mismatch[CONTRACT_NAME])
        checks["feature_order_mismatch"] = AttackTypeLiveInferenceCore(
            paths=core_paths(feature_mismatch), expected_identities=expected,
            provider=FakeProvider(base_provider_response()),
        ).load_error == "INFERENCE_FEATURE_ORDER_MISMATCH"

    source = (ROOT / "analysis" / "course4_attack_type_live_input_provider.py").read_text(encoding="utf-8")
    core_source = (ROOT / "forecast" / "course4_attack_type_live.py").read_text(encoding="utf-8")
    checks["result_table_access_zero"] = all(term not in source + core_source for term in ("race_result_detail", "race_payouts"))
    if not all(checks.values()):
        raise SystemExit(json.dumps(checks, ensure_ascii=False, sort_keys=True))
    print(json.dumps({"pass": True, "checks": checks}, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
