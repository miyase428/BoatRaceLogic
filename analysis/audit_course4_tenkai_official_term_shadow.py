#!/usr/bin/env python3
"""Read-only readiness report for official-term shadow observations."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from course4_tenkai_official_term_shadow import DEFAULT_ROOT
from course4_tenkai_official_term_shadow_audit import ShadowPerformanceAuditor


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--store-root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    report = ShadowPerformanceAuditor(args.store_root).audit()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["status"] in ("READY", "NOT_READY") else 2


if __name__ == "__main__": raise SystemExit(main())
