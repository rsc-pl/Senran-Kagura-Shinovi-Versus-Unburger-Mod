#!/usr/bin/env python3
"""Regression test: SV_TEXT_BUILD_REPORT.json contains relative paths only."""
from __future__ import annotations

import json
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

WINDOWS_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")
UNC_ABSOLUTE = re.compile(r"^(?:\\\\|//)[^/\\]+[/\\][^/\\]+")


def iter_strings(value: Any, location: str = "$"):
    if isinstance(value, str):
        yield location, value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from iter_strings(child, f"{location}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from iter_strings(child, f"{location}[{index}]")


def make_offset_table_cat(path: Path) -> None:
    # One section at 0x10, terminated by FFFFFFFF. This is a valid minimal
    # offset-table CAT with the required 0x10 alignment.
    data = struct.pack("<II", 0x10, 0xFFFFFFFF) + (b"\x00" * 8) + b"TEST"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def run(*args: str) -> None:
    subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def main() -> int:
    tool = Path(__file__).with_name("sv_cat_tool.py").resolve()
    with tempfile.TemporaryDirectory(prefix="sv-public-report-") as temp_raw:
        temp = Path(temp_raw)
        source = temp / "private-user-root" / "game"
        workspace = temp / "private-user-root" / "workspace"
        output = temp / "private-user-root" / "build" / "rebuilt_game_tree"
        make_offset_table_cat(source / "text" / "sample.cat")

        run(sys.executable, str(tool), "extract-tree", str(source), str(workspace), "--overwrite")
        run(sys.executable, str(tool), "pack-tree", str(workspace), str(output), "--force")

        report_path = output / "SV_TEXT_BUILD_REPORT.json"
        report_text = report_path.read_text(encoding="utf-8")
        report = json.loads(report_text)

        archives = report.get("archives")
        assert isinstance(archives, list) and len(archives) == 1, archives
        item = archives[0]
        assert item["path"] == "text/sample.cat", item
        assert item["output"] == "text/sample.cat", item
        assert temp_raw not in report_text, report_text

        violations: list[str] = []
        for location, value in iter_strings(report):
            if Path(value).is_absolute() or WINDOWS_ABSOLUTE.match(value) or UNC_ABSOLUTE.match(value):
                violations.append(f"{location}: {value}")
        assert not violations, "absolute paths in report:\n" + "\n".join(violations)

    print("SV_TEXT_BUILD_REPORT relative-path regression: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
