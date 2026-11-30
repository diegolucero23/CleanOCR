"""Offline CLI for the broadsheet propose -> inspect -> approve -> export workflow."""

import argparse
from pathlib import Path
import sys
from typing import Sequence

from app.services.broadsheet_seam_workflow import (
    approve_proposal,
    export_approved_crops,
    propose_seam_crops,
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_prop = sub.add_parser("propose", help="Validate geometry spec and write proposal + comparison board")
    p_prop.add_argument("source", type=Path)
    p_prop.add_argument("spec", type=Path)
    p_prop.add_argument("output_dir", type=Path)

    p_app = sub.add_parser("approve", help="Record explicit SHA-256-bound human approval")
    p_app.add_argument("source", type=Path)
    p_app.add_argument("proposal", type=Path)
    p_app.add_argument("approval", type=Path)
    p_app.add_argument("--by", required=True, dest="approved_by")
    p_app.add_argument("--scope", required=True, dest="approved_scope")

    p_exp = sub.add_parser("export", help="Export native-resolution verified crops after approval")
    p_exp.add_argument("source", type=Path)
    p_exp.add_argument("spec", type=Path)
    p_exp.add_argument("proposal", type=Path)
    p_exp.add_argument("approval", type=Path)
    p_exp.add_argument("output_dir", type=Path)

    args = parser.parse_args(argv)
    if args.command == "propose":
        propose_seam_crops(args.source, args.spec, args.output_dir)
        return 0
    if args.command == "approve":
        approve_proposal(
            args.source,
            args.proposal,
            args.approval,
            approved_by=args.approved_by,
            approved_scope=args.approved_scope,
        )
        return 0
    if args.command == "export":
        export_approved_crops(
            args.source,
            args.spec,
            args.proposal,
            args.approval,
            args.output_dir,
        )
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
