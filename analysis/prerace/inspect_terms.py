"""Read an offline comparison bundle; no database/network/model activation."""
import argparse
import json
import sys
from analysis.prerace.term_contract import TermError, compare_bundle, read_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--asset-root", required=True)
    args = parser.parse_args()
    try:
        result = compare_bundle(read_json(args.bundle), args.asset_root)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except (TermError, OSError, ValueError, KeyError, TypeError):
        # Do not echo row contents, paths supplied in JSON, or arbitrary exception values.
        print(json.dumps({"status": "HELD", "reason": "INVALID_OR_UNVERIFIED_COMPARISON_INPUT",
                          "prediction_execution_allowed": False}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
