#!/usr/bin/env python3
"""Collect one settled result label without modifying its shadow observation."""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from course4_tenkai_official_term_shadow import DEFAULT_ROOT
from course4_tenkai_official_term_shadow_audit import (
    PostgresReadOnlyOutcomeSource, ShadowOutcomeCollector,
)
from run_course4_tenkai_official_term_shadow import dsn_from_file


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--race-code", required=True)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--dsn-file", type=Path,
                        default=Path(os.environ.get("BOATRACE_SHADOW_DB_DSN_FILE", "/etc/boatrace/official-term-shadow/shadow-readonly.dsn")))
    args = parser.parse_args()
    import psycopg2
    source = PostgresReadOnlyOutcomeSource(lambda: psycopg2.connect(dsn_from_file(args.dsn_file)))
    result = ShadowOutcomeCollector(args.store_root, source,
                                    clock=lambda: datetime.now(timezone(timedelta(hours=9)))).collect(args.race_code)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] in ("SAVED", "DUPLICATE", "BLOCKED") else 2


if __name__ == "__main__": raise SystemExit(main())
