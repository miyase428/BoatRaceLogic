#!/usr/bin/env python3
"""One-race entry point for the official-term shadow path.

The caller selects a race code; the server clock, deadline and database
transactions remain authoritative.  This command has no formal prediction
writer and accepts no caller-supplied cutoff.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

from course4_tenkai_official_term_shadow import (
    DEFAULT_ROOT, OfficialTermShadowInference, OfficialTermShadowRunner,
    PostgresReadOnlyShadowSource, ShadowObservationStore,
)


class LazyShadowInference:
    """Load the 1 GiB model bundle only after all source guards pass."""
    def __init__(self, factory=OfficialTermShadowInference):
        self.factory = factory
        self.instance = None

    def predict(self, source, variant):
        if self.instance is None:
            self.instance = self.factory()
        return self.instance.predict(source, variant)


def dsn_from_file(path: Path) -> str:
    if path.is_symlink(): raise PermissionError("SHADOW_DSN_FILE_SYMLINK_FORBIDDEN")
    details = path.stat()
    if not stat.S_ISREG(details.st_mode) or details.st_mode & 0o077:
        raise PermissionError("SHADOW_DSN_FILE_MUST_BE_0600")
    value = path.read_text(encoding="utf-8").strip()
    if not value: raise ValueError("SHADOW_DSN_FILE_EMPTY")
    return value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--race-code")
    parser.add_argument("--batch", action="store_true")
    parser.add_argument("--window-minutes", type=int, default=60)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--dsn-file", type=Path,
                        default=Path(os.environ.get("BOATRACE_SHADOW_DB_DSN_FILE", "/etc/boatrace/official-term-shadow/shadow-readonly.dsn")))
    args = parser.parse_args()
    if bool(args.race_code) == bool(args.batch): parser.error("choose exactly one of --race-code or --batch")
    if not 5 <= args.window_minutes <= 180: parser.error("--window-minutes must be 5..180")
    import psycopg2
    dsn = dsn_from_file(args.dsn_file)
    source = PostgresReadOnlyShadowSource(lambda: psycopg2.connect(dsn))
    args.store_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.store_root.stat().st_mode & 0o077: raise PermissionError("SHADOW_STORE_DIRECTORY_NOT_PRIVATE")
    lock_fd = os.open(args.store_root / ".runner.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(json.dumps({"status": "BLOCKED", "missing_reason": ["SHADOW_RUNNER_ALREADY_ACTIVE"]}))
        return 3
    # Loading all frozen models costs about 1 GiB.  Keep the scheduler probe
    # cheap when no race is inside the deadline window, while still loading a
    # single verified bundle once for a non-empty batch.
    def make_runner():
        return OfficialTermShadowRunner(source, LazyShadowInference(),
                                        store=ShadowObservationStore(args.store_root))
    if args.race_code:
        result = make_runner().run(args.race_code)
    else:
        jst = timezone(timedelta(hours=9)); now = datetime.now(jst)
        path = source.deadline_root / f"deadlines_{now:%Y%m%d}.json"
        deadlines = json.loads(path.read_text(encoding="utf-8")).get("deadlines", {})
        targets = []
        for race_code, raw in deadlines.items():
            try: deadline = datetime.fromisoformat(f"{now:%Y-%m-%d}T{raw}:00+09:00")
            except (TypeError, ValueError): continue
            lead = (deadline - now).total_seconds() / 60
            if 1 < lead <= args.window_minutes: targets.append(race_code)
        rows = []
        fatal_prefixes = ("SOURCE_LOAD_FAILED", "SOURCE_NOT_READ_ONLY", "SHADOW_STORE_FAILED",
                          "ARTIFACT_", "MODEL_CONTRACT_", "LOGIC_ID_", "INPUT_CONTRACT_", "TERM_POLICY_",
                          "FEATURE_SCHEMA_", "ACTIVATION_", "PRODUCTION_", "FORMAL_WRITE_", "COMPARISON_")
        runner = make_runner() if targets else None
        for code in sorted(targets):
            row = runner.run(code); rows.append(row)
            if row["status"] == "ERROR" or any(str(reason).startswith(fatal_prefixes) for reason in row.get("missing_reason", [])):
                break
        batch_status = "COMPLETE" if not rows or all(row["status"] != "ERROR" and not any(str(reason).startswith(fatal_prefixes) for reason in row.get("missing_reason", [])) for row in rows) else "BLOCKED_FATAL"
        result = {"status": batch_status, "observed_at": now.isoformat(), "target_count": len(rows),
                  "counts": {state: sum(row["status"] == state for row in rows)
                             for state in ("ELIGIBLE", "DUPLICATE", "BLOCKED", "ERROR")}, "results": rows}
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] in ("ELIGIBLE", "DUPLICATE", "BLOCKED", "COMPLETE") else 2


if __name__ == "__main__": raise SystemExit(main())
