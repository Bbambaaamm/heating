#!/usr/bin/env python3
"""Reproduce the exploratory WW comparison without any network or HA writes."""
from pathlib import Path
import argparse
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from heating.analysis.ww_early_relief import evaluate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=ROOT / "docs/ww-early-relief-cohort-2026-11-30.json")
    parser.add_argument("--threshold", type=float, default=60)
    parser.add_argument("--rate", type=float, default=5)
    parser.add_argument("--lead-budget", type=float, default=60)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    raw = args.fixture.read_bytes()
    fixture = json.loads(raw)
    results = evaluate(fixture["episodes"], threshold=args.threshold,
                       rate=args.rate, lead_budget=args.lead_budget)
    result = {"fixture_sha256": hashlib.sha256(raw).hexdigest(),
              "status": "EXPLORATORY_NOT_CAUSAL_NOT_HOLDOUT",
              "configuration": {"threshold_exclusive_c": args.threshold,
                                "rate_k_per_min": args.rate, "lead_budget_s": args.lead_budget},
              "results": results}
    if args.output:
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n")
    for name, values in results.items():
        print(name, json.dumps({k: v for k, v in values.items() if k != "rows"}))


if __name__ == "__main__":
    main()
