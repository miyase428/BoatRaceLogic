#!/usr/bin/env python3
"""Fail-closed verifier for the prepared official-term activation candidate.

This module has no production switch and performs no persistence.  It is used
to prove an activation declaration, a future static snapshot, and an offline
inference response belong to the same candidate contract.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

from racer_term_policy import POLICY_VERSION, term_for_race_date

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DEFAULT_DECLARATION = ROOT / "model_candidates" / "racer_term_official_v1" / "activation_candidate_v1.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class OfficialTermActivationContract:
    """Read-only contract verifier; PREPARED candidates can never persist."""

    def __init__(self, declaration_path: Path = DEFAULT_DECLARATION):
        self.path = Path(declaration_path)
        self.declaration = json.loads(self.path.read_text(encoding="utf-8"))

    def validate_declaration(self) -> list[str]:
        d = self.declaration
        errors: list[str] = []
        if d.get("status") != "PREPARED" or d.get("activation_state") != "PREPARED":
            errors.append("ACTIVATION_STATE_NOT_PREPARED")
        if d.get("production_approved") is not False:
            errors.append("PRODUCTION_APPROVAL_MUST_BE_FALSE")
        if d.get("strict_forward_eligible") is not False or d.get("persisted_prediction_eligible") is not False:
            errors.append("FORMAL_WRITE_MUST_BE_DISABLED")
        if d.get("term_policy", {}).get("policy_id") != POLICY_VERSION:
            errors.append("TERM_POLICY_ID_MISMATCH")
        if d.get("activation_record") is not None or d.get("armed_at") is not None:
            errors.append("ACTIVATION_RECORD_MUST_BE_ABSENT")
        for name, model in d.get("models", {}).items():
            path = REPO / model.get("artifact_path", "")
            if not path.is_file() or sha256(path) != model.get("artifact_sha256"):
                errors.append(f"ARTIFACT_HASH_MISMATCH:{name}")
            if not model.get("model_id") or not model.get("input_contract_id") or not model.get("feature_schema"):
                errors.append(f"MODEL_CONTRACT_INCOMPLETE:{name}")
        for name, candidate in d.get("comparison_candidates", {}).items():
            path = REPO / candidate.get("artifact_path", "")
            if not path.is_file() or sha256(path) != candidate.get("artifact_sha256"):
                errors.append(f"COMPARISON_ARTIFACT_HASH_MISMATCH:{name}")
            if candidate.get("production_approved") is not False:
                errors.append(f"COMPARISON_CANDIDATE_APPROVED:{name}")
        return sorted(errors)

    def validate_snapshot(self, snapshot: dict, signal: str) -> list[str]:
        d = self.declaration
        model = d.get("models", {}).get(signal)
        if model is None:
            return ["UNKNOWN_SIGNAL"]
        errors: list[str] = []
        expected = d["snapshot_contract"]
        for field in ("snapshot_version", "canonical_version", "term_policy_version"):
            if snapshot.get(field) != expected[field]:
                errors.append(f"SNAPSHOT_{field.upper()}_MISMATCH")
        if snapshot.get("model_contract_id") != model["model_contract_id"]:
            errors.append("SNAPSHOT_MODEL_CONTRACT_MISMATCH")
        if snapshot.get("logic_id") != d["logic_id"]:
            errors.append("SNAPSHOT_LOGIC_ID_MISMATCH")
        try:
            race_date = date.fromisoformat(str(snapshot["race_date"]))
            if snapshot.get("term_info") != term_for_race_date(race_date):
                errors.append("SNAPSHOT_TERM_NOT_APPLICABLE_TO_RACE_DATE")
        except (KeyError, ValueError):
            errors.append("SNAPSHOT_RACE_DATE_INVALID")
        lanes = snapshot.get("lanes")
        if not isinstance(lanes, dict) or set(lanes) != {str(i) for i in range(1, 7)}:
            errors.append("SNAPSHOT_SIX_LANES_INCOMPLETE")
        elif any(not isinstance(lanes[str(i)], dict) or not lanes[str(i)].get("player_id") for i in range(1, 7)):
            errors.append("SNAPSHOT_RACER_TERM_INCOMPLETE")
        return sorted(errors)

    def validate_inference(self, response: dict, signal: str) -> list[str]:
        model = self.declaration.get("models", {}).get(signal)
        if model is None:
            return ["UNKNOWN_SIGNAL"]
        errors: list[str] = []
        if not response.get("prediction_available"):
            errors.append("PREDICTION_NOT_AVAILABLE")
        if response.get("artifact_sha256") != model["artifact_sha256"]:
            errors.append("INFERENCE_ARTIFACT_MISMATCH")
        if tuple(response.get("feature_order", ())) != tuple(model["feature_schema"]):
            errors.append("INFERENCE_FEATURE_SCHEMA_MISMATCH")
        return sorted(errors)

    def formal_write_authorization(self) -> dict:
        errors = self.validate_declaration()
        approved = (
            not errors
            and self.declaration.get("status") == "ACTIVE"
            and self.declaration.get("activation_state") == "ACTIVE"
            and self.declaration.get("production_approved") is True
            and self.declaration.get("strict_forward_eligible") is True
            and self.declaration.get("persisted_prediction_eligible") is True
            and self.declaration.get("activation_record") is not None
        )
        return {
            "accepted": approved,
            "reason": "AUTHORIZED" if approved else "OFFICIAL_TERM_ACTIVATION_NOT_ACTIVE",
            "errors": errors,
        }
