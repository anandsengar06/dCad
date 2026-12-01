"""validate-rules: validate the company rule files. Exit 0 = OK, 1 = errors, 2 = usage/IO problem.

  validate-rules                         # validate ./config
  validate-rules --config-dir config --format json
  validate-rules --require-released      # CI gate for production: fail while any file is PLACEHOLDER
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .lint import lint_schema_units
from .loader import read_texts, schema_set, validate_texts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="validate-rules", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config-dir", default="config", type=Path, help="folder holding rules/ and schemas/")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--require-released", action="store_true",
                    help="treat PLACEHOLDER files as errors (use for release builds)")
    args = ap.parse_args(argv)

    rules_dir, schema_dir = args.config_dir / "rules", args.config_dir / "schemas"
    if not rules_dir.is_dir() or not schema_dir.is_dir():
        print(f"error: expected {rules_dir} and {schema_dir}", file=sys.stderr)
        return 2

    schemas = schema_set(schema_dir)
    problems = [f"schema is invalid: {e}" for e in schemas.check_all_schemas()]
    problems += [f"schema field without unit in name: {x}" for x in lint_schema_units(schemas)]

    rs, issues = validate_texts(read_texts(rules_dir), schema_dir)
    errors = [i for i in issues if i.severity == "ERROR"]
    warnings = [i for i in issues if i.severity == "WARNING"]
    placeholder_fail = bool(args.require_released and rs is not None and rs.placeholder_files)

    if args.format == "json":
        print(json.dumps({"ok": not (errors or problems or placeholder_fail),
                          "ruleset_id": rs.ruleset_id if rs else None,
                          "file_versions": rs.file_versions if rs else None,
                          "schema_problems": problems,
                          "errors": [i.to_dict() for i in errors],
                          "warnings": [i.to_dict() for i in warnings]}, indent=2))
    else:
        for p in problems:
            print(f"ERROR {p}")
        for i in errors:
            print(i.format())
        for i in warnings:
            print(i.format())
        if rs:
            print(f"\nrule set {rs.ruleset_id}: {len(rs.rule_index)} rules in {len(rs.file_versions)} files"
                  + (f"; {len(rs.placeholder_files)} PLACEHOLDER file(s)" if rs.placeholder_files else ""))
        print("FAILED" if (errors or problems or placeholder_fail) else "OK")
    return 1 if (errors or problems or placeholder_fail) else 0


if __name__ == "__main__":
    sys.exit(main())
