"""Command-line entry point; diagnostics are structured and no uploads occur."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import ConversionError
from .job import convert_job
from .native import NativeValidationError
from .oss import ObjectVerificationError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Assemble one verified LayoutGen result into an existing FastSim Run template"
    )
    parser.add_argument("job", type=Path, help="experimental fastsim-configgen-job/0 JSON file")
    parser.add_argument("--output", type=Path, required=True, help="new .json file beside the input template")
    parser.add_argument(
        "--credentials",
        type=Path,
        default=Path.home() / ".s3cfg",
        help="local 0600 s3cfg file; never written to output",
    )
    args = parser.parse_args(argv)
    try:
        result = convert_job(args.job, output=args.output, credentials_path=args.credentials)
    except ConversionError as error:
        print(json.dumps({"status": "rejected", "diagnostic": error.to_dict()}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (NativeValidationError, ObjectVerificationError) as error:
        print(
            json.dumps(
                {"status": "rejected", "diagnostic": {"code": type(error).__name__, "message": str(error)}},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0
