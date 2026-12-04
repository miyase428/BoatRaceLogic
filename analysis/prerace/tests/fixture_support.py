"""ARTIFICIAL data and opaque archive/model bytes; no real FAN file or model."""
from copy import deepcopy
from datetime import date
import hashlib
from pathlib import Path
from analysis.prerace.term_contract import MANIFEST_FORMAT, digest, POLICY_VERSION, LEGACY_POLICY
from analysis.racer_term_policy import effective_range


def asset(root, name, content):
    p = Path(root) / name
    p.write_bytes(content)
    return {"path": name, "sha256": hashlib.sha256(content).hexdigest()}


def dataset(root, term="2604"):
    year = 2000 + int(term[:2])
    month = int(term[2:])
    # Publication dates other than2610 are fictional test metadata, not claims
    # about official original files. Examination dates are ALL fictional.
    published = f"{year}-06-15" if month == 4 else f"{year}-11-23"
    fetched = published + "T23:59:59+09:00"
    proof = asset(root, f"proof-{term}.txt", ("ARTIFICIAL provenance for " + term).encode())
    archive = asset(root, f"fan{term}.lzh", ("ARTIFICIAL OPAQUE BYTES, NOT AN LZH ARCHIVE: " + term).encode())
    archive["bytes"] = (Path(root) / archive["path"]).stat().st_size
    schema = [{"name": "term_info", "type": "character varying(4)", "nullable": False},
              {"name": "player_id", "type": "character varying(24)", "nullable": False},
              {"name": "average_start", "type": "numeric(5,3)", "nullable": True},
              {"name": "calc_period_from", "type": "date", "nullable": True},
              {"name": "calc_period_to", "type": "date", "nullable": True}]
    rows = [{"term_info": term, "player_id": f"fixture-racer-{n}",
             "average_start": f"0.{(160 if term.endswith('04') else 260)+n:03d}",
             "calc_period_from": "1970-01-01", "calc_period_to": "1970-01-01"} for n in range(1, 7)]
    lo, hi = effective_range(term)
    manifest = {"format": MANIFEST_FORMAT, "term_info": term,
        "publication": {"date": published, "at": None, "evidence": deepcopy(proof)},
        "examination": {"from": "2020-02-01", "to": "2020-02-02", "evidence": deepcopy(proof)},
        "effective": {"from": str(lo), "to": str(hi), "policy_version": POLICY_VERSION, "evidence": deepcopy(proof)},
        "acquisition": {"fetched_at": fetched, "archive": archive},
        "schema": schema, "schema_sha256": digest(schema), "rows_sha256": digest(rows), "row_count": len(rows)}
    return {"manifest": manifest, "rows": rows}


def bundle(root, terms=("2604",), target="2026-12-04"):
    return {"format": "boatrace-term-comparison/v1", "purpose": "offline-comparison",
            "target_date": target, "as_of": target + "T09:00:00+09:00",
            "required_player_ids": [f"fixture-racer-{n}" for n in range(1, 7)],
            "datasets": [dataset(root, t) for t in terms], "model": None}


def model(root, policy=LEGACY_POLICY):
    import json
    value = {"model_id": "ARTIFICIAL-NO-INFERENCE", "artifact": asset(root, "fixture-model.txt", b"NOT A MODEL"),
             "feature_schema_sha256": digest(["ARTIFICIAL feature"]), "training_term_policy_id": policy}
    evidence = {"format": "boatrace-model-training-term-evidence/v1", "model_id": value["model_id"],
                "model_sha256": value["artifact"]["sha256"], "feature_schema_sha256": value["feature_schema_sha256"],
                "training_term_policy_id": policy, "training_source_commit": "a" * 40}
    value["training_evidence"] = asset(root, "fixture-training-evidence.json", json.dumps(evidence).encode())
    return value
