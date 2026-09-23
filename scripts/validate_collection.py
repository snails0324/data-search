from __future__ import annotations

import argparse
import json
from pathlib import Path


def validate(path: Path) -> tuple[int, list[str]]:
    errors: list[str] = []
    count = 0
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        count += 1
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"line {line_number}: invalid JSON ({exc})")
            continue
        if record.get("type") == "text":
            for key in ("source_url", "content_path", "html_path"):
                if not record.get(key):
                    errors.append(f"line {line_number}: missing {key}")
        elif record.get("type") == "image":
            for key in ("source_url", "image_path"):
                if not record.get(key):
                    errors.append(f"line {line_number}: missing {key}")
        else:
            errors.append(f"line {line_number}: unknown record type")
    return count, errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    records, errors = validate(args.manifest)
    print(f"records={records}")
    for error in errors:
        print(error)
    raise SystemExit(1 if errors else 0)

