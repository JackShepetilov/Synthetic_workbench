from __future__ import annotations

import argparse
import json
from pathlib import Path

from synthetic_workbench.paired_renderer_audit import audit_paired_renderers


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prove that paired narrow/domain runs differ only in recorded image formation"
    )
    parser.add_argument("--narrow", type=Path, required=True)
    parser.add_argument("--domain", type=Path, required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = audit_paired_renderers(args.narrow, args.domain, args.limit)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
