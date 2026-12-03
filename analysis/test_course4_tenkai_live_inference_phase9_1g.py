#!/usr/bin/env python3
"""Isolated Phase 9-1g full replay and test-only performance audit.

The production providers and inference cores remain unchanged.  All mutable
outputs and all input artifacts are copied into a private temporary tree.
"""
from __future__ import annotations

import argparse
import copy
import csv
import gc
import hashlib
import json
import math
import os
import resource
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
ANALYSIS = REPO / "analysis"
FORECAST = REPO / "forecast"
sys.path.insert(0, str(ANALYSIS))
sys.path.insert(0, str(FORECAST))

import course34_wall_live_input_provider as wall_provider_module  # noqa: E402
import course4_attack_a5_live_input_provider as a5_provider_module  # noqa: E402
from course34_wall_live_input_provider import WallRLiveInputProvider  # noqa: E402
from course4_attack_a5_live_input_provider import AttackA5LiveInputProvider  # noqa: E402
from course4_tenkai_canonical_input import StaticSnapshotStore  # noqa: E402
from course4_tenkai_binary_live import sha256  # noqa: E402
from course34_wall_live import FEATURE_ORDER as WALL_FEATURES, WallRLiveInferenceCore  # noqa: E402
from course4_attack_a5_live import FEATURE_ORDER as A5_FEATURES, AttackA5LiveInferenceCore  # noqa: E402
from course4_attack_success_live import AttackSuccessLiveInferenceCore  # noqa: E402
from test_live_artifact_fixture import snapshot_live_fixture  # noqa: E402

EXPECTED_RACES = 86_504
EXPECTED_SAVED_WALL = 22_122
MEMORY_STOP_KIB = 3 * 1024 * 1024
WALL_STOP_SECONDS = 600.0
DEPENDENCIES = (
    "course34_wall_phase3r_final_model.json",
    "course34_wall_canonical_input_v1.csv",
    "course34_wall_canonical_input_v1_manifest.json",
    "course4_attack_phase4r_final_model.json",
    "course4_attack_a5_canonical_input_v1.csv",
    "course4_attack_a5_canonical_input_v1_manifest.json",
    "course4_attack_success_phase5_final_model.json",
    "course34_wall_phase3r_exposed_confirmation_scores.csv",
)


class FakeProvider:
    def __init__(self, artifact_sha, features, response=None):
        self.artifact_sha, self.features, self.response = artifact_sha, list(features), response

    def build(self, race_code, cutoff, mode):
        if self.response is not None:
            return copy.deepcopy(self.response)
        return {
            "feature_available": True,
            "feature_order": self.features,
            "feature_vector": [float(i + 1) for i in range(len(self.features))],
            "input_sha256": "fixture-input-sha",
            "artifact_identity": {"sha256": self.artifact_sha},
            "missing_reason": [],
        }


class FakeUpstream:
    def __init__(self, artifact_sha, probability_key, probability=None, blocked=None):
        self.artifact_sha = artifact_sha
        self.probability_key = probability_key
        self.probability = probability
        self.blocked = blocked
        self.logic_version = "fixture-logic-" + probability_key

    def _value(self):
        if self.blocked:
            return {"prediction_available": False, "missing_reason": [self.blocked], "artifact_sha256": self.artifact_sha}
        return {
            "prediction_available": True,
            "artifact_sha256": self.artifact_sha,
            self.probability_key: self.probability,
            "input_sha256": "fixture-" + self.probability_key,
            "logic_version": self.logic_version,
        }

    def predict(self, *_):
        return self._value()

    def predict_research_replay(self, *_):
        return self._value()


class CountingProvider:
    """Test-only provider wrapper with a one-race, generation-bound cache."""

    def __init__(self, inner, kind, generation, memoize):
        self.inner = inner
        self.kind = kind
        self.generation = generation
        self.memoize = memoize
        self.cache = {}
        self.api_calls = 0
        self.actual_builds = 0
        self.cache_hits = 0
        self.actual_build_seconds = 0.0

    def begin_race(self):
        self.cache.clear()

    def build(self, race_code, cutoff, mode):
        self.api_calls += 1
        key = (self.kind, self.generation, str(race_code), str(cutoff), str(mode))
        if self.memoize and key in self.cache:
            self.cache_hits += 1
            return copy.deepcopy(self.cache[key])
        started = time.perf_counter()
        value = self.inner.build(race_code, cutoff, mode)
        self.actual_build_seconds += time.perf_counter() - started
        self.actual_builds += 1
        if self.memoize:
            self.cache[key] = copy.deepcopy(value)
        return copy.deepcopy(value)


class CountingCore:
    def __init__(self, inner, kind):
        self.inner = inner
        self.kind = kind
        self.calls = 0
        self.seconds = 0.0
        self.logic_version = inner.logic_version

    def _call(self, method, race_code, cutoff):
        self.calls += 1
        started = time.perf_counter()
        value = method(race_code, cutoff)
        self.seconds += time.perf_counter() - started
        return value

    def predict(self, race_code, cutoff):
        return self._call(self.inner.predict, race_code, cutoff)

    def predict_research_replay(self, race_code, cutoff):
        return self._call(self.inner.predict_research_replay, race_code, cutoff)


class ReplayResultUpstream:
    """Feed a just-computed base result into the meta core for the same key."""

    def __init__(self, logic_version):
        self.logic_version = logic_version
        self.key = None
        self.value = None
        self.calls = 0

    def set(self, race_code, cutoff, mode, value):
        self.key = (str(race_code), str(cutoff), str(mode))
        self.value = copy.deepcopy(value)

    def _get(self, race_code, cutoff, mode):
        self.calls += 1
        if self.key != (str(race_code), str(cutoff), str(mode)) or self.value is None:
            raise RuntimeError("test-only upstream cache key mismatch")
        return copy.deepcopy(self.value)

    def predict(self, race_code, cutoff):
        return self._get(race_code, cutoff, "LIVE")

    def predict_research_replay(self, race_code, cutoff):
        return self._get(race_code, cutoff, "RESEARCH_REPLAY")


class PreparedBinaryExpectation:
    """The unchanged expected-value formula with immutable arrays prepared once."""

    def __init__(self, artifact):
        self.median = np.asarray(artifact["missing_fill_values"], dtype=float)
        self.mean = np.asarray(artifact["scaler_mean"], dtype=float)
        self.std = np.asarray(artifact["scaler_std"], dtype=float)
        self.coefficients = np.asarray(artifact["coefficients"], dtype=float)
        self.intercept = float(artifact["intercept"])
        self.low, self.high = (float(value) for value in artifact["logit_clipping"])

    def __call__(self, raw):
        vector = np.asarray(raw, dtype=float)
        vector = np.where(np.isnan(vector), self.median, vector)
        logit = self.intercept + float(np.dot((vector - self.mean) / self.std, self.coefficients))
        return 1.0 / (1.0 + math.exp(-max(self.low, min(self.high, logit))))


def strip_generated(value):
    value = copy.deepcopy(value)
    value.pop("generated_at", None)
    return value


def expected_binary_legacy(artifact, raw):
    vector = np.asarray(raw, dtype=float)
    median, mean, std = (np.asarray(artifact[key], dtype=float) for key in ("missing_fill_values", "scaler_mean", "scaler_std"))
    vector = np.where(np.isnan(vector), median, vector)
    logit = float(artifact["intercept"]) + float(np.dot((vector - mean) / std, np.asarray(artifact["coefficients"], dtype=float)))
    low, high = artifact["logit_clipping"]
    return 1.0 / (1.0 + math.exp(-max(float(low), min(float(high), logit))))


def score(artifact, probability):
    import bisect
    return max(0, min(100, bisect.bisect_right(artifact["score_percentile_boundaries"], float(probability)) - 1))


def diff_summary(expected, actual):
    expected, actual = np.asarray(expected, dtype=float), np.asarray(actual, dtype=float)
    delta = np.abs(expected - actual)
    return {
        "n": int(len(delta)),
        "max_abs_diff": float(delta.max()) if len(delta) else 0.0,
        "mean_abs_diff": float(delta.mean()) if len(delta) else 0.0,
        "mismatch_count": int(np.sum(delta > 1e-12)),
        "exact_match_count": int(np.sum(delta == 0.0)),
        "within_1e12_count": int(np.sum(delta <= 1e-12)),
    }


def patch_fixture_paths(files, fixture_root):
    wall_provider_module.REPO = fixture_root
    wall_provider_module.ARTIFACT = files["course34_wall_phase3r_final_model.json"]
    wall_provider_module.BASELINE = files["course34_wall_canonical_input_v1.csv"]
    wall_provider_module.MANIFEST = files["course34_wall_canonical_input_v1_manifest.json"]
    a5_provider_module.REPO = fixture_root
    a5_provider_module.ARTIFACT = files["course4_attack_phase4r_final_model.json"]
    a5_provider_module.BASELINE = files["course4_attack_a5_canonical_input_v1.csv"]
    a5_provider_module.MANIFEST = files["course4_attack_a5_canonical_input_v1_manifest.json"]
    a5_provider_module.LEDGER = files["course4_attack_history_canonical_ledger_v1.csv"]


def generation_identity(files):
    names = (
        "course4_attack_history_canonical_ledger_v1.csv",
        "course4_attack_history_canonical_ledger_v1_manifest.json",
        "course4_attack_history_canonical_ledger_v1_live_state.json",
        "course34_wall_phase3r_final_model.json",
        "course4_attack_phase4r_final_model.json",
        "course4_attack_success_phase5_final_model.json",
    )
    payload = "\n".join(f"{name}:{sha256(files[name])}" for name in names)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def csv_scan(path):
    started_wall, started_cpu = time.perf_counter(), time.process_time()
    with path.open(encoding="utf-8") as handle:
        count = sum(1 for _ in csv.DictReader(handle))
    return {"rows": count, "wall_seconds": time.perf_counter() - started_wall, "cpu_seconds": time.process_time() - started_cpu}


def input_measurements(files):
    result = {"csv_scans": {}, "hash_seconds": {}, "hashes": {}}
    for name in (
        "course4_attack_history_canonical_ledger_v1.csv",
        "course34_wall_canonical_input_v1.csv",
        "course4_attack_a5_canonical_input_v1.csv",
        "course34_wall_phase3r_exposed_confirmation_scores.csv",
    ):
        result["csv_scans"][name] = csv_scan(files[name])
    for name, path in files.items():
        started = time.perf_counter()
        result["hashes"][name] = sha256(path)
        result["hash_seconds"][name] = time.perf_counter() - started
    result["hash_total_seconds"] = sum(result["hash_seconds"].values())
    return result


def sample_codes(path, count):
    with path.open(encoding="utf-8") as handle:
        codes = [row["race_code"] for row in csv.DictReader(handle)]
    if count >= len(codes):
        return codes
    indices = sorted({round(i * (len(codes) - 1) / (count - 1)) for i in range(count)})
    return [codes[index] for index in indices]


def system_guard(started):
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if rss > MEMORY_STOP_KIB:
        raise RuntimeError(f"memory safety stop: max_rss_kib={rss}")
    if time.perf_counter() - started > WALL_STOP_SECONDS:
        raise RuntimeError("wall-time safety stop")
    try:
        available_kib = int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemAvailable:")))
        load1 = float(Path("/proc/loadavg").read_text().split()[0])
    except (OSError, ValueError, StopIteration):
        return
    if available_kib < 768 * 1024:
        raise RuntimeError(f"system memory safety stop: available_kib={available_kib}")
    if load1 > 3.5:
        raise RuntimeError(f"system load safety stop: load1={load1}")


def make_stack(files, fixture_root, work, optimized):
    patch_fixture_paths(files, fixture_root)
    generation = generation_identity(files)
    timings = {}
    started = time.perf_counter()
    wall_inner = WallRLiveInputProvider(
        snapshot_store=StaticSnapshotStore(work / "empty-snapshots-wall"),
        artifact_path=files["course34_wall_phase3r_final_model.json"],
    )
    timings["wall_provider_initialization_seconds"] = time.perf_counter() - started
    started = time.perf_counter()
    a5_inner = AttackA5LiveInputProvider(snapshot_store=StaticSnapshotStore(work / "empty-snapshots-a5"))
    timings["a5_provider_initialization_seconds"] = time.perf_counter() - started
    wall_provider = CountingProvider(wall_inner, "wall", generation, optimized)
    a5_provider = CountingProvider(a5_inner, "a5", generation, optimized)
    wall_core = CountingCore(
        WallRLiveInferenceCore(provider=wall_provider, paths={"artifact": files["course34_wall_phase3r_final_model.json"]}),
        "wall",
    )
    a5_core = CountingCore(
        AttackA5LiveInferenceCore(provider=a5_provider, paths={"artifact": files["course4_attack_phase4r_final_model.json"]}),
        "a5",
    )
    if optimized:
        wall_upstream = ReplayResultUpstream(wall_core.logic_version)
        a5_upstream = ReplayResultUpstream(a5_core.logic_version)
        success_inner = AttackSuccessLiveInferenceCore(
            wall_core=wall_upstream,
            attack_core=a5_upstream,
            paths={"artifact": files["course4_attack_success_phase5_final_model.json"]},
        )
    else:
        wall_upstream = a5_upstream = None
        success_inner = AttackSuccessLiveInferenceCore(
            wall_core=wall_core,
            attack_core=a5_core,
            paths={"artifact": files["course4_attack_success_phase5_final_model.json"]},
        )
    success_core = CountingCore(success_inner, "success")
    return {
        "wall_inner": wall_inner,
        "a5_inner": a5_inner,
        "wall_provider": wall_provider,
        "a5_provider": a5_provider,
        "wall_core": wall_core,
        "a5_core": a5_core,
        "success_core": success_core,
        "wall_upstream": wall_upstream,
        "a5_upstream": a5_upstream,
        "initialization": timings,
    }


def split_metrics(dates, expected, actual, expected_score, actual_score):
    out = {}
    splits = (
        ("Development", lambda value: value <= "2025-09-30"),
        ("Validation", lambda value: "2025-10-01" <= value <= "2026-03-31"),
        ("EXPOSED_CONFIRMATION", lambda value: value >= "2026-04-01"),
    )
    for label, predicate in splits:
        indices = [index for index, value in enumerate(dates) if predicate(value)]
        out[label] = {
            "probability": diff_summary([expected[index] for index in indices], [actual[index] for index in indices]),
            "score_mismatch_count": int(sum(expected_score[index] != actual_score[index] for index in indices)),
            "n": len(indices),
        }
    out["overall"] = {
        "probability": diff_summary(expected, actual),
        "score_mismatch_count": int(sum(left != right for left, right in zip(expected_score, actual_score))),
        "n": len(expected),
    }
    return out


def stable_digest_update(digest, race_code, wall, a5, success):
    payload = {
        "race_code": race_code,
        "wall": strip_generated(wall),
        "a5": strip_generated(a5),
        "success": strip_generated(success),
    }
    digest.update(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8"))
    digest.update(b"\n")


def run_replay(files, fixture_root, work, *, optimized, selected_codes=None, progress_every=0, report_path=None):
    wall_started, cpu_started = time.perf_counter(), time.process_time()
    stack = make_stack(files, fixture_root, work, optimized)
    wall_inner, a5_inner = stack["wall_inner"], stack["a5_inner"]
    wall_codes = list(wall_inner.baseline)
    a5_codes = set(a5_inner.baseline)
    if len(wall_codes) != EXPECTED_RACES or len(a5_codes) != EXPECTED_RACES or set(wall_codes) != a5_codes:
        raise RuntimeError(f"baseline race set mismatch: wall={len(wall_codes)} a5={len(a5_codes)}")
    if selected_codes is None:
        codes = wall_codes
    else:
        selected = set(selected_codes)
        codes = [code for code in wall_codes if code in selected]
        if len(codes) != len(selected):
            raise RuntimeError("representative sample contains an unknown or duplicate race")
    artifacts = [
        json.loads(files[name].read_text(encoding="utf-8"))
        for name in (
            "course34_wall_phase3r_final_model.json",
            "course4_attack_phase4r_final_model.json",
            "course4_attack_success_phase5_final_model.json",
        )
    ]
    calculators = [PreparedBinaryExpectation(artifact) for artifact in artifacts] if optimized else None
    with files["course34_wall_phase3r_exposed_confirmation_scores.csv"].open(encoding="utf-8") as handle:
        saved = {row["race_code"]: row for row in csv.DictReader(handle)}
    if len(saved) != EXPECTED_SAVED_WALL:
        raise RuntimeError(f"saved WALL comparison size mismatch: {len(saved)}")

    arrays = {name: [] for name in (
        "dates", "wall_expected", "wall_actual", "a5_expected", "a5_actual", "success_expected", "success_actual",
        "wall_score_expected", "wall_score_actual", "a5_score_expected", "a5_score_actual", "success_score_expected", "success_score_actual",
        "saved_expected", "saved_actual", "saved_score_expected", "saved_score_actual",
    )}
    saved_seen = set()
    seen = set()
    prediction_digest = hashlib.sha256()
    expected_seconds = 0.0
    started_loop = time.perf_counter()
    for index, race_code in enumerate(codes, 1):
        if race_code in seen:
            raise RuntimeError(f"duplicate race_code: {race_code}")
        seen.add(race_code)
        wall_provider, a5_provider = stack["wall_provider"], stack["a5_provider"]
        wall_provider.begin_race()
        a5_provider.begin_race()
        baseline = wall_inner.baseline[race_code]
        cutoff = baseline["race_date"] + "T12:00:00+09:00"
        wall_source = wall_provider.build(race_code, cutoff, "RESEARCH_REPLAY")
        a5_source = a5_provider.build(race_code, cutoff, "RESEARCH_REPLAY")
        wall_result = stack["wall_core"].predict_research_replay(race_code, cutoff)
        a5_result = stack["a5_core"].predict_research_replay(race_code, cutoff)
        if optimized:
            stack["wall_upstream"].set(race_code, cutoff, "RESEARCH_REPLAY", wall_result)
            stack["a5_upstream"].set(race_code, cutoff, "RESEARCH_REPLAY", a5_result)
        success_result = stack["success_core"].predict_research_replay(race_code, cutoff)
        if not (wall_result["prediction_available"] and a5_result["prediction_available"] and success_result["prediction_available"]):
            raise RuntimeError("unexpected research replay failure: " + race_code)
        expected_started = time.perf_counter()
        if optimized:
            expected_wall = calculators[0](wall_source["feature_vector"])
            expected_a5 = calculators[1](a5_source["feature_vector"])
            expected_success = calculators[2]([expected_wall, expected_a5])
        else:
            expected_wall = expected_binary_legacy(artifacts[0], wall_source["feature_vector"])
            expected_a5 = expected_binary_legacy(artifacts[1], a5_source["feature_vector"])
            expected_success = expected_binary_legacy(artifacts[2], [expected_wall, expected_a5])
        expected_seconds += time.perf_counter() - expected_started
        arrays["dates"].append(baseline["race_date"])
        for name, value in (
            ("wall_expected", expected_wall), ("wall_actual", wall_result["wall_probability"]),
            ("a5_expected", expected_a5), ("a5_actual", a5_result["attack_probability"]),
            ("success_expected", expected_success), ("success_actual", success_result["attack_success_probability"]),
            ("wall_score_expected", score(artifacts[0], expected_wall)), ("wall_score_actual", wall_result["wall_score"]),
            ("a5_score_expected", score(artifacts[1], expected_a5)), ("a5_score_actual", a5_result["attack_score"]),
            ("success_score_expected", score(artifacts[2], expected_success)), ("success_score_actual", success_result["attack_success_score"]),
        ):
            arrays[name].append(value)
        if baseline["race_date"] >= "2026-04-01":
            if race_code not in saved:
                raise RuntimeError("saved WALL comparison missing race: " + race_code)
            saved_seen.add(race_code)
            row = saved[race_code]
            arrays["saved_expected"].append(float(row["wall_r_probability"]))
            arrays["saved_actual"].append(wall_result["wall_probability"])
            arrays["saved_score_expected"].append(int(row["wall_r_score_0_100"]))
            arrays["saved_score_actual"].append(wall_result["wall_score"])
        stable_digest_update(prediction_digest, race_code, wall_result, a5_result, success_result)
        if progress_every and (index % progress_every == 0 or index == len(codes)):
            system_guard(wall_started)
            print(json.dumps({
                "progress": index,
                "total": len(codes),
                "elapsed_seconds": round(time.perf_counter() - wall_started, 3),
                "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            }, sort_keys=True), file=sys.stderr, flush=True)
    loop_seconds = time.perf_counter() - started_loop
    if len(seen) != len(codes):
        raise RuntimeError("race accounting mismatch")
    if selected_codes is None and (len(seen) != EXPECTED_RACES or saved_seen != set(saved)):
        raise RuntimeError(f"full replay coverage mismatch: races={len(seen)} saved={len(saved_seen)}")

    result = {
        "mode": "optimized" if optimized else "legacy",
        "rows": len(codes),
        "unique_rows": len(seen),
        "duplicates": len(codes) - len(seen),
        "skipped": 0,
        "prediction_digest": prediction_digest.hexdigest(),
        "artifacts": {
            "wall": sha256(files["course34_wall_phase3r_final_model.json"]),
            "a5": sha256(files["course4_attack_phase4r_final_model.json"]),
            "success": sha256(files["course4_attack_success_phase5_final_model.json"]),
        },
        "wall_r": split_metrics(arrays["dates"], arrays["wall_expected"], arrays["wall_actual"], arrays["wall_score_expected"], arrays["wall_score_actual"]),
        "attack_a5": split_metrics(arrays["dates"], arrays["a5_expected"], arrays["a5_actual"], arrays["a5_score_expected"], arrays["a5_score_actual"]),
        "attack_success": split_metrics(arrays["dates"], arrays["success_expected"], arrays["success_actual"], arrays["success_score_expected"], arrays["success_score_actual"]),
        "wall_saved_confirmation": {
            "probability": diff_summary(arrays["saved_expected"], arrays["saved_actual"]),
            "score_mismatch_count": int(sum(left != right for left, right in zip(arrays["saved_score_expected"], arrays["saved_score_actual"]))),
            "n": len(arrays["saved_expected"]),
        },
        "calls": {
            "wall_provider_api": stack["wall_provider"].api_calls,
            "wall_provider_actual": stack["wall_provider"].actual_builds,
            "wall_provider_cache_hits": stack["wall_provider"].cache_hits,
            "a5_provider_api": stack["a5_provider"].api_calls,
            "a5_provider_actual": stack["a5_provider"].actual_builds,
            "a5_provider_cache_hits": stack["a5_provider"].cache_hits,
            "wall_core": stack["wall_core"].calls,
            "a5_core": stack["a5_core"].calls,
            "success_core": stack["success_core"].calls,
            "success_wall_upstream_reuse": stack["wall_upstream"].calls if optimized else 0,
            "success_a5_upstream_reuse": stack["a5_upstream"].calls if optimized else 0,
        },
        "timings": {
            **stack["initialization"],
            "loop_seconds": loop_seconds,
            "wall_provider_actual_build_seconds": stack["wall_provider"].actual_build_seconds,
            "a5_provider_actual_build_seconds": stack["a5_provider"].actual_build_seconds,
            "wall_core_seconds": stack["wall_core"].seconds,
            "a5_core_seconds": stack["a5_core"].seconds,
            "success_core_seconds": stack["success_core"].seconds,
            "expected_calculation_seconds": expected_seconds,
            "wall_seconds": time.perf_counter() - wall_started,
            "cpu_seconds": time.process_time() - cpu_started,
        },
        "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }
    if report_path is not None:
        report_started = time.perf_counter()
        report_path.parent.mkdir(mode=0o700, parents=True, exist_ok=False)
        report_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        report_path.chmod(0o600)
        result["timings"]["report_generation_seconds"] = time.perf_counter() - report_started
        result["report_sha256"] = sha256(report_path)
    return result


def checks(files, fixture_root, work):
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    patch_fixture_paths(files, fixture_root)
    output = {}
    wall_artifact = files["course34_wall_phase3r_final_model.json"]
    a5_artifact = files["course4_attack_phase4r_final_model.json"]
    success_artifact = files["course4_attack_success_phase5_final_model.json"]
    wall_hash, a5_hash = sha256(wall_artifact), sha256(a5_artifact)
    wall = WallRLiveInferenceCore(provider=FakeProvider(wall_hash, WALL_FEATURES), paths={"artifact": wall_artifact})
    a5 = AttackA5LiveInferenceCore(provider=FakeProvider(a5_hash, A5_FEATURES), paths={"artifact": a5_artifact})
    output["valid_wall"] = wall.predict("fixture", "2026-10-08T12:00:00+09:00")["prediction_available"]
    output["valid_a5"] = a5.predict("fixture", "2026-10-08T12:00:00+09:00")["prediction_available"]
    one = wall.predict("fixture", "2026-10-08T12:00:00+09:00")
    two = wall.predict("fixture", "2026-10-08T12:00:00+09:00")
    output["deterministic_independent_recalculation"] = strip_generated(one) == strip_generated(two)
    nonfinite = FakeProvider(wall_hash, WALL_FEATURES, {
        "feature_available": True, "feature_order": list(WALL_FEATURES), "feature_vector": [None] * len(WALL_FEATURES),
        "input_sha256": "x", "artifact_identity": {"sha256": wall_hash},
    })
    output["live_missing_never_median_filled"] = WallRLiveInferenceCore(provider=nonfinite, paths={"artifact": wall_artifact}).predict(
        "fixture", "2026-10-08T12:00:00+09:00"
    )["missing_reason"] == ["NONFINITE_INPUT"]
    for name, reason in (
        ("prospective_snapshot_missing", "PROSPECTIVE_SNAPSHOT_NOT_FOUND"),
        ("non_wakunari", "NON_WAKUNARI"),
        ("exhibition_incomplete", "EXHIBITION_NOT_COMPLETE"),
    ):
        provider = FakeProvider(wall_hash, WALL_FEATURES, {"feature_available": False, "missing_reason": [reason], "blocked_reason": [reason]})
        output[name] = WallRLiveInferenceCore(provider=provider, paths={"artifact": wall_artifact}).predict(
            "fixture", "2026-10-08T12:00:00+09:00"
        )["missing_reason"] == [reason]
    bad_artifact = work / "bad-artifact.json"
    shutil.copy2(wall_artifact, bad_artifact)
    bad_artifact.write_text("{}", encoding="utf-8")
    output["artifact_hash_mismatch"] = WallRLiveInferenceCore(
        paths={"artifact": bad_artifact}, provider=FakeProvider("x", WALL_FEATURES)
    ).load_error == "ARTIFACT_HASH_MISMATCH"
    feature_artifact = work / "feature-artifact.json"
    artifact = json.loads(wall_artifact.read_text())
    artifact["feature_names"] = list(reversed(WALL_FEATURES))
    feature_artifact.write_text(json.dumps(artifact), encoding="utf-8")
    output["feature_order_mismatch"] = WallRLiveInferenceCore(
        paths={"artifact": feature_artifact}, expected_artifact=sha256(feature_artifact),
        provider=FakeProvider(sha256(feature_artifact), WALL_FEATURES),
    ).load_error == "FEATURE_ORDER_MISMATCH"
    success = AttackSuccessLiveInferenceCore(
        wall_core=FakeUpstream(wall_hash, "wall_probability", .1),
        attack_core=FakeUpstream(a5_hash, "attack_probability", .2),
        paths={"artifact": success_artifact},
    )
    output["valid_attack_success"] = success.predict("fixture", "2026-10-08T12:00:00+09:00")["prediction_available"]
    output["wall_upstream_unavailable"] = AttackSuccessLiveInferenceCore(
        wall_core=FakeUpstream(wall_hash, "wall_probability", blocked="X"),
        attack_core=FakeUpstream(a5_hash, "attack_probability", .2), paths={"artifact": success_artifact},
    ).predict("fixture", "2026-10-08T12:00:00+09:00")["missing_reason"] == ["WALL_INPUT_UNAVAILABLE"]
    output["a5_upstream_unavailable"] = AttackSuccessLiveInferenceCore(
        wall_core=FakeUpstream(wall_hash, "wall_probability", .1),
        attack_core=FakeUpstream(a5_hash, "attack_probability", blocked="X"), paths={"artifact": success_artifact},
    ).predict("fixture", "2026-10-08T12:00:00+09:00")["missing_reason"] == ["ATTACK_INPUT_UNAVAILABLE"]
    sources = [FORECAST / name for name in (
        "course34_wall_live.py", "course4_attack_a5_live.py", "course4_attack_success_live.py", "course4_tenkai_binary_live.py",
    )] + [ANALYSIS / name for name in ("course34_wall_live_input_provider.py", "course4_attack_a5_live_input_provider.py")]
    output["result_table_access_zero"] = all(
        "race_result_detail" not in path.read_text(encoding="utf-8") and "race_payouts" not in path.read_text(encoding="utf-8")
        for path in sources
    )
    empty_store = StaticSnapshotStore(work / "empty-live-snapshots")
    real_wall_provider = WallRLiveInputProvider(snapshot_store=empty_store, artifact_path=wall_artifact)
    real_a5_provider = AttackA5LiveInputProvider(snapshot_store=empty_store)
    real_wall = WallRLiveInferenceCore(provider=real_wall_provider, paths={"artifact": wall_artifact})
    real_a5 = AttackA5LiveInferenceCore(provider=real_a5_provider, paths={"artifact": a5_artifact})
    real_success = AttackSuccessLiveInferenceCore(wall_core=real_wall, attack_core=real_a5, paths={"artifact": success_artifact})
    real = {
        "wall": real_wall.predict("20261008WKM12", "2026-10-08T12:00:00+09:00"),
        "a5": real_a5.predict("20261008WKM12", "2026-10-08T12:00:00+09:00"),
        "success": real_success.predict("20261008WKM12", "2026-10-08T12:00:00+09:00"),
    }
    output["live_dry_run_missing_snapshot_fail_closed"] = all(not item["prediction_available"] for item in real.values())
    return output


def equivalent(legacy, optimized):
    keys = ("rows", "unique_rows", "duplicates", "skipped", "prediction_digest", "artifacts", "wall_r", "attack_a5", "attack_success", "wall_saved_confirmation")
    return all(legacy[key] == optimized[key] for key in keys)


def ready(result):
    return (
        result["rows"] == EXPECTED_RACES
        and result["unique_rows"] == EXPECTED_RACES
        and result["duplicates"] == 0
        and result["skipped"] == 0
        and all(
            item["overall"]["probability"]["mismatch_count"] == 0 and item["overall"]["score_mismatch_count"] == 0
            for item in (result["wall_r"], result["attack_a5"], result["attack_success"])
        )
        and result["wall_saved_confirmation"]["probability"]["mismatch_count"] == 0
        and result["wall_saved_confirmation"]["score_mismatch_count"] == 0
        and result["wall_saved_confirmation"]["n"] == EXPECTED_SAVED_WALL
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--benchmark-sample", type=int, default=2000)
    parser.add_argument("--progress-every", type=int, default=5000)
    parser.add_argument("--benchmark-only", action="store_true")
    args = parser.parse_args()
    if args.benchmark_sample < 3:
        raise SystemExit("--benchmark-sample must be at least 3")
    if (REPO / ".env").exists():
        raise SystemExit("integration clone .env must be absent")
    overall_wall, overall_cpu = time.perf_counter(), time.process_time()
    with tempfile.TemporaryDirectory(prefix="course4-live-inference-fixture-") as directory:
        work = Path(directory)
        fixture_started = time.perf_counter()
        files, triplet_identity = snapshot_live_fixture(work / "analysis" / "output", DEPENDENCIES)
        fixture_seconds = time.perf_counter() - fixture_started
        fixture_root = work
        patch_fixture_paths(files, fixture_root)
        measurements = input_measurements(files)
        codes = sample_codes(files["course34_wall_canonical_input_v1.csv"], args.benchmark_sample)
        legacy = run_replay(files, fixture_root, work / "legacy", optimized=False, selected_codes=codes)
        gc.collect()
        optimized = run_replay(files, fixture_root, work / "optimized-sample", optimized=True, selected_codes=codes)
        sample_equivalent = equivalent(legacy, optimized)
        safety_checks = checks(files, fixture_root, work / "checks")
        if not sample_equivalent or not all(safety_checks.values()):
            raise SystemExit(json.dumps({"pass": False, "sample_equivalent": sample_equivalent, "safety_checks": safety_checks}, sort_keys=True))
        benchmark_result = {
            "pass": True,
            "benchmark_only": args.benchmark_only,
            "fixture_copy_seconds": fixture_seconds,
            "fixture_triplet": triplet_identity,
            "input_measurements": measurements,
            "benchmark": {
                "sample_rows": len(codes),
                "equivalent": sample_equivalent,
                "legacy": legacy,
                "optimized": optimized,
                "estimated_full_legacy_wall_seconds": legacy["timings"]["loop_seconds"] * EXPECTED_RACES / len(codes),
                "estimated_full_optimized_wall_seconds": optimized["timings"]["loop_seconds"] * EXPECTED_RACES / len(codes),
            },
            "safety_checks": safety_checks,
        }
        if args.benchmark_only:
            benchmark_result.update({
                "overall_wall_seconds": time.perf_counter() - overall_wall,
                "overall_cpu_seconds": time.process_time() - overall_cpu,
                "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "formal_output_written": False,
                "db_or_http_used": False,
            })
            print(json.dumps(benchmark_result, ensure_ascii=False, sort_keys=True))
            return
        gc.collect()
        full = run_replay(
            files, fixture_root, work / "full", optimized=True, progress_every=args.progress_every,
            report_path=work / "reports" / "course4_tenkai_phase9_1g_roundtrip_report.json",
        )
        if not ready(full):
            raise SystemExit(json.dumps({"pass": False, "full": full}, sort_keys=True))
        result = {
            **benchmark_result,
            "benchmark_only": False,
            "full": full,
            "overall_wall_seconds": time.perf_counter() - overall_wall,
            "overall_cpu_seconds": time.process_time() - overall_cpu,
            "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "formal_output_written": False,
            "db_or_http_used": False,
        }
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
