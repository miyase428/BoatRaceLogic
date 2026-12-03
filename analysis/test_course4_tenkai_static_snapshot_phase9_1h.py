#!/usr/bin/env python3
"""Controlled Phase 9-1h tests: no DB, HTTP, PHP preparer, or repo output."""
from __future__ import annotations

import copy
import fcntl
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
sys.path.insert(0, str(ROOT / "forecast"))

import course34_wall_live_input_provider as wall_provider_module  # noqa: E402
import course4_attack_a5_live_input_provider as a5_provider_module  # noqa: E402
from capture_course4_tenkai_static_input_snapshot import Course4TenkaiStaticSnapshotCapture  # noqa: E402
from course4_tenkai_canonical_input import StaticSnapshotStore  # noqa: E402
from course34_wall_live_input_provider import WallRLiveInputProvider  # noqa: E402
from course4_attack_a5_live_input_provider import AttackA5LiveInputProvider  # noqa: E402
from course34_wall_live import WallRLiveInferenceCore  # noqa: E402
from course4_attack_a5_live import AttackA5LiveInferenceCore  # noqa: E402
from course4_attack_success_live import AttackSuccessLiveInferenceCore  # noqa: E402
from capture_course4_tenkai_static_input_daily import DailyStaticSnapshotBatch  # noqa: E402
from test_live_artifact_fixture import snapshot_live_fixture  # noqa: E402

DEPENDENCIES = (
    "course34_wall_phase3r_final_model.json",
    "course34_wall_canonical_input_v1.csv",
    "course34_wall_canonical_input_v1_manifest.json",
    "course4_attack_phase4r_final_model.json",
    "course4_attack_a5_canonical_input_v1.csv",
    "course4_attack_a5_canonical_input_v1_manifest.json",
    "course4_attack_success_phase5_final_model.json",
)


class Guard:
    def __init__(self, deadline="2099-01-01T23:00:00+09:00", result=False, deadline_dir=None):
        self.deadline_text, self.result = deadline, result
        self.deadline_dir = Path(deadline_dir) if deadline_dir is not None else None

    def deadline(self, _):
        return datetime.fromisoformat(self.deadline_text) if self.deadline_text else None

    def result_exists(self, _):
        return self.result


def data(player4="4384", mutate=False):
    lanes = {}
    for lane in range(1, 7):
        lanes[str(lane)] = {
            "player_id": str(4000 + lane), "motor_number": str(10 + lane), "boat_number": str(20 + lane),
            "overall_average_st": .18, "course_entry_count": None, "course_average_st": None,
            "course_average_rank": None, "national_win_rate": 5.0, "local_win_rate": 4.0,
            "national_2ren_rate": 34.0, "local_2ren_rate": 30.0, "motor_2ren_rate": 35.0,
            "boat_2ren_rate": 34.0,
        }
    lanes["3"].update({"player_id": "4370", "course_entry_count": 21.0, "course_average_st": .17, "course_average_rank": 3.1})
    lanes["4"].update({"player_id": player4, "course_entry_count": 17.0, "course_average_st": .21 if not mutate else .99, "course_average_rank": 4.5})
    return {"race_date": "2024-10-01", "term_info": "2404", "lanes": lanes}


class Loader:
    def __init__(self, ready=True):
        self.ready, self.mutate, self.calls = ready, False, 0

    def load(self, _):
        self.calls += 1
        if not self.ready:
            return None, "STATIC_SOURCE_NOT_READY"
        return data(mutate=self.mutate), None


class Exhibition:
    def build(self, *_):
        rows = []
        for course, player in ((3, "4370"), (4, "4384")):
            rows.append({
                "entry_course": course, "player_id": player, "course4_ex_st": .1 + .01 * course,
                "course4_exhibition_time": 6.8 + .01 * course, "course4_lap_time": 37.0 + course,
                "course4_around_time": 5.8 + .1 * course, "course4_straight_time": 7.0 + .1 * course,
            })
        return {"prediction_available": True, "raw_input": {"exhibition_rows": rows}, "entry_mapping": {"fixture": True}, "missing_reason": []}


class PreparingFixture:
    def __init__(self, payload):
        self.payload = copy.deepcopy(payload)
        self.calls = []

    def __call__(self, prefix):
        self.calls.append(prefix)
        return copy.deepcopy(self.payload)


class CaptureRecorder:
    def __init__(self):
        self.calls = []

    def capture(self, code, cutoff):
        self.calls.append((code, cutoff))
        return {"status": "SAVED", "race_code": code, "missing_reason": []}


class NoPhpBatch(DailyStaticSnapshotBatch):
    def _prepare_missing_deadline_cache(self, _date_text):
        raise AssertionError("real PHP deadline preparer must not run in fixture tests")


class CampaignFixtureBatch(NoPhpBatch):
    def _campaign(self, results):
        return {"status": "ACTIVE" if self.capture.calls else "ARMED", "summary": results}


def strip_time(value):
    value = copy.deepcopy(value)
    value.pop("generated_at", None)
    return value


def write_deadlines(directory: Path, prefix: str, codes: list[str]):
    (directory / f"deadlines_{prefix}.json").write_text(
        json.dumps({"deadlines": {code: "23:00" for code in codes}}), encoding="utf-8"
    )


def patch_artifact_paths(files):
    # Providers render identity paths relative to their repository root.  Point
    # that display-only root at the isolated fixture tree so no production
    # artifact path or repository output is required.
    fixture_root = files["course34_wall_phase3r_final_model.json"].parent.parent
    wall_provider_module.REPO = fixture_root
    a5_provider_module.REPO = fixture_root
    wall_provider_module.ARTIFACT = files["course34_wall_phase3r_final_model.json"]
    wall_provider_module.BASELINE = files["course34_wall_canonical_input_v1.csv"]
    wall_provider_module.MANIFEST = files["course34_wall_canonical_input_v1_manifest.json"]
    a5_provider_module.ARTIFACT = files["course4_attack_phase4r_final_model.json"]
    a5_provider_module.BASELINE = files["course4_attack_a5_canonical_input_v1.csv"]
    a5_provider_module.MANIFEST = files["course4_attack_a5_canonical_input_v1_manifest.json"]
    a5_provider_module.LEDGER = files["course4_attack_history_canonical_ledger_v1.csv"]


def main():
    checks = {"repo_env_absent": not (ROOT / ".env").exists()}
    race = "20990101TST01"
    cutoff = "2099-01-01T10:00:00+09:00"
    with tempfile.TemporaryDirectory(prefix="course4-static-fixture-") as directory:
        work = Path(directory)
        files, _ = snapshot_live_fixture(work / "artifacts", DEPENDENCIES)
        patch_artifact_paths(files)

        root = work / "snapshots"
        store = StaticSnapshotStore(root)
        loader = Loader()
        capture = Course4TenkaiStaticSnapshotCapture(store=store, guard=Guard(), loader=loader, clock=lambda: "2099-01-01T09:59:00+09:00")
        first = capture.capture(race, cutoff)
        checks["valid_fixture_first_write"] = first["status"] == "SAVED"
        saved = store.read(race)
        checks["snapshot_hash_readback"] = saved["snapshot_sha256"] == first["snapshot_sha256"] and bool(saved["input_sha256"])
        checks["deadline_before_save"] = saved["captured_at"] < saved["official_deadline"]
        loader.mutate = True
        again = capture.capture(race, cutoff)
        checks["second_no_op"] = again["status"] == "ALREADY_EXISTS" and store.read(race) == saved
        checks["duplicate_snapshot_prevented"] = len(list((root / "static_v1").glob(f"{race}.json"))) == 1
        checks["source_mutation_isolation"] = store.read(race)["lanes"]["4"]["course_average_st"] == .21
        checks["deadline_after_blocks"] = Course4TenkaiStaticSnapshotCapture(
            store=StaticSnapshotStore(work / "late"), guard=Guard(), loader=Loader()
        ).capture("20990101TST02", "2099-01-02T10:00:00+09:00")["missing_reason"] == ["DEADLINE_PASSED"]
        checks["result_guard_blocks"] = Course4TenkaiStaticSnapshotCapture(
            store=StaticSnapshotStore(work / "result"), guard=Guard(result=True), loader=Loader()
        ).capture("20990101TST03", cutoff)["missing_reason"] == ["RESULT_ALREADY_EXISTS"]
        retry_loader = Loader(ready=False)
        retry = Course4TenkaiStaticSnapshotCapture(store=StaticSnapshotStore(work / "retry"), guard=Guard(), loader=retry_loader)
        checks["static_incomplete_retryable"] = retry.capture("20990101TST04", cutoff)["status"] == "UNAVAILABLE"
        retry_loader.ready = True
        checks["retry_to_saved"] = retry.capture("20990101TST04", cutoff)["status"] == "SAVED"

        wall_provider = WallRLiveInputProvider(
            snapshot_store=store, exhibition_provider=Exhibition(),
            artifact_path=files["course34_wall_phase3r_final_model.json"],
        )
        a5_provider = AttackA5LiveInputProvider(
            snapshot_store=store, exhibition_provider=Exhibition(),
        )
        before = WallRLiveInputProvider(
            snapshot_store=StaticSnapshotStore(work / "empty"), exhibition_provider=Exhibition(),
            artifact_path=files["course34_wall_phase3r_final_model.json"],
        ).build(race, cutoff, "LIVE")
        wall, a5 = wall_provider.build(race, cutoff, "LIVE"), a5_provider.build(race, cutoff, "LIVE")
        checks["wall_provider_missing_to_ready"] = not before["feature_available"] and before["missing_reason"] == ["PROSPECTIVE_SNAPSHOT_NOT_FOUND"] and wall["feature_available"]
        checks["a5_provider_ready"] = a5["feature_available"]
        wall_core = WallRLiveInferenceCore(provider=wall_provider, paths={"artifact": files["course34_wall_phase3r_final_model.json"]})
        a5_core = AttackA5LiveInferenceCore(provider=a5_provider, paths={"artifact": files["course4_attack_phase4r_final_model.json"]})
        success_core = AttackSuccessLiveInferenceCore(
            wall_core=wall_core, attack_core=a5_core,
            paths={"artifact": files["course4_attack_success_phase5_final_model.json"]},
        )
        wall_result, a5_result, success = wall_core.predict(race, cutoff), a5_core.predict(race, cutoff), success_core.predict(race, cutoff)
        checks["live_core_smoke"] = wall_result["prediction_available"] and a5_result["prediction_available"] and success["prediction_available"]
        checks["deterministic_live"] = strip_time(success_core.predict(race, cutoff)) == strip_time(success) and wall_result["input_sha256"] == wall_provider.build(race, cutoff, "LIVE")["input_sha256"]

        deadline_dir = work / "deadlines"
        deadline_dir.mkdir()
        code = "20990101TST05"
        write_deadlines(deadline_dir, "20990101", [code])
        batch_store = StaticSnapshotStore(work / "batchsnap")
        batch_capture = Course4TenkaiStaticSnapshotCapture(store=batch_store, guard=Guard(), loader=Loader(), clock=lambda: "2099-01-01T09:59:00+09:00")
        ready_fixture = PreparingFixture({"ok": True, "status": "READY", "ready_race_codes": [code]})
        batch = NoPhpBatch(
            capture=batch_capture, guard=Guard(deadline_dir=deadline_dir), campaign_path=work / "campaign.json",
            snapshot_root=work / "batchsnap", deadline_preparer=ready_fixture,
        )
        one, two = batch.run("2099-01-01", cutoff), batch.run("2099-01-01", cutoff)
        checks["batch_double_run_safe"] = one["summary"]["created"] == 1 and two["summary"]["existing"] == 1 and two["campaign"]["status"] == "ACTIVE"
        checks["fixture_preparer_called_each_run"] = ready_fixture.calls == ["20990101", "20990101"]

        def batch_case(name, payload, cache_codes):
            case = work / name
            case.mkdir()
            write_deadlines(case, "20990101", cache_codes)
            recorder = CaptureRecorder()
            fixture = PreparingFixture(payload)
            result = CampaignFixtureBatch(
                capture=recorder, guard=Guard(deadline_dir=case), campaign_path=case / "campaign.json",
                snapshot_root=case / "snapshots", deadline_preparer=fixture,
            ).run("2099-01-01", cutoff)
            return result, recorder, fixture

        partial_code = "20990101AMG01"
        partial, partial_capture, _ = batch_case(
            "partial", {"ok": True, "status": "PARTIAL_READY", "ready_race_codes": [partial_code]}, [partial_code]
        )
        checks["partial_only_uses_ready_codes"] = partial["status"] == "OFFICIAL_DEADLINE_PARTIAL" and [x[0] for x in partial_capture.calls] == [partial_code]
        failed, failed_capture, _ = batch_case(
            "failed", {"ok": False, "status": "OFFICIAL_DEADLINE_UNAVAILABLE", "ready_race_codes": []}, []
        )
        checks["failed_preparation_stops"] = failed["status"] == "OFFICIAL_DEADLINE_UNAVAILABLE" and failed_capture.calls == []
        empty, empty_capture, _ = batch_case("empty", {"ok": True, "status": "READY", "ready_race_codes": []}, [])
        checks["empty_ready_codes_stops"] = empty_capture.calls == [] and empty["summary"]["created"] == 0
        mismatch, mismatch_capture, _ = batch_case(
            "mismatch", {"ok": True, "status": "READY", "ready_race_codes": ["20990101AMG02"]}, ["20990101AMG01"]
        )
        checks["cache_mismatch_stops"] = mismatch_capture.calls == [] and mismatch["summary"]["created"] == 0
        checks["formal_capture_not_post_deadline_reference"] = checks["deadline_before_save"] and checks["deadline_after_blocks"] and checks["result_guard_blocks"]

        lock = work / "capture.lock"
        with lock.open("w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            other = lock.open("w")
            try:
                try:
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    checks["lock_overlap_safe"] = False
                except BlockingIOError:
                    checks["lock_overlap_safe"] = True
            finally:
                other.close()

        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        attack_regression = subprocess.run(
            [sys.executable, str(ROOT / "analysis" / "test_course4_attack_type_live_inference_phase9_1d.py")],
            cwd=ROOT, capture_output=True, text=True, timeout=120, env=env, check=False,
        )
        checks["attack_type_regression"] = attack_regression.returncode == 0
        checks["attack_type_regression_no_stderr"] = attack_regression.stderr == ""

    source = (ROOT / "analysis" / "capture_course4_tenkai_static_input_snapshot.py").read_text(encoding="utf-8")
    loader_source = source[source.index("class StaticSourceLoader"):source.index("def source_ready")]
    checks["result_table_feature_access_zero"] = "race_result_detail" not in loader_source and "race_payouts" not in loader_source
    checks["future_static_loader_uses_race_code_date"] = "race_master" not in loader_source and "date.fromisoformat" in loader_source
    attack_provider_source = (ROOT / "analysis" / "course4_attack_type_live_input_provider.py").read_text(encoding="utf-8")
    attack_live_source = attack_provider_source[attack_provider_source.index("    def _live"):]
    checks["attack_type_future_loader_uses_race_code_date"] = "JOIN boat_race.race_master" not in attack_live_source and "race_date_from_code" in attack_live_source
    runner = (ROOT / "forecast" / "run_course4_tenkai_static_snapshot_jobs.sh").read_text(encoding="utf-8")
    installer = (ROOT / "forecast" / "install_course4_tenkai_static_snapshot_cron.sh").read_text(encoding="utf-8")
    checks["scheduler_configuration"] = "flock -n" in runner and "*/15 7-23" in installer and "BOATRACE_COURSE4_TENKAI_STATIC_SNAPSHOT" in installer
    checks["php_preparer_not_invoked"] = ready_fixture.calls == ["20990101", "20990101"]

    if not all(checks.values()):
        raise SystemExit(json.dumps(checks, ensure_ascii=False, sort_keys=True))
    print(json.dumps({"pass": True, "checks": checks}, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
