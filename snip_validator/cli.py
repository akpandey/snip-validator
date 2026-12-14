"""Command line entry point: python -m snip_validator FILE [options]."""
from __future__ import annotations

import argparse
import sys
from datetime import date

from .ack999 import build_999
from .codesets import CodeSets
from .engine import ValidationContext, validate_file
from .levels.level7 import load_partner_config


def parse_levels(spec: str) -> list[int]:
    out: set[int] = set()
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            out.update(range(int(a), int(b) + 1))
        elif part:
            out.add(int(part))
    bad = [l for l in out if not 1 <= l <= 7]
    if bad:
        raise argparse.ArgumentTypeError(f"SNIP levels must be 1-7, got {bad}")
    return sorted(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="snip-validate", description="WEDI SNIP Level 1-7 validator for X12 837P")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--levels", type=parse_levels, default=list(range(1, 8)), help="e.g. 1-7 or 1,2,5 (default 1-7)")
    ap.add_argument("--format", choices=("text", "json"), default="text")
    ap.add_argument("--codesets", help="directory with external code lists (see codesets.py)")
    ap.add_argument("--partner-config", help="JSON file with Level 7 trading partner rules")
    ap.add_argument("--products", help="comma list of Level 6 packs (default all)")
    ap.add_argument("--today", help="override today's date YYYY-MM-DD (for reproducible runs)")
    ap.add_argument("--stop-on-failure", action="store_true", help="stop at the first level with errors")
    ap.add_argument("--ack999", help="write a 999 acknowledgment to this path (single input file only)")
    args = ap.parse_args(argv)

    ctx = ValidationContext(
        today=date.fromisoformat(args.today) if args.today else date.today(),
        codesets=CodeSets(args.codesets),
        partner_config=load_partner_config(args.partner_config),
        products=args.products.split(",") if args.products else None,
    )
    worst = 0
    for f in args.files:
        report, ic = validate_file(f, levels=args.levels, ctx=ctx, stop_on_failure=args.stop_on_failure)
        print(report.to_json() if args.format == "json" else report.to_text())
        if args.format == "text" and len(args.files) > 1:
            print("-" * 72)
        if args.ack999 and ic is not None:
            with open(args.ack999, "w", encoding="utf-8") as fh:
                fh.write(build_999(report, ic))
        if not report.passed:
            worst = 1
    return worst


if __name__ == "__main__":
    sys.exit(main())
