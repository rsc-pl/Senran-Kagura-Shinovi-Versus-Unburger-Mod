#!/usr/bin/env python3
"""Lossless text_unicode section <-> JSON codec for Shinovi Versus PC.

Each outer text_unicode CAT contains nine sections. Each section is a table of
8-byte little-endian records (u32 id, u32 string_offset), followed by a pool of
NUL-terminated UTF-16LE strings. Section payloads are aligned to 0x10 bytes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import sys
from pathlib import Path

VERSION = "0.5.1"

class TextUnicodeError(RuntimeError):
    pass

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def align(value: int, boundary: int = 0x10) -> int:
    return (value + boundary - 1) & ~(boundary - 1)

def read_utf16z(data: bytes, offset: int, limit: int) -> tuple[str, int]:
    if offset & 1:
        raise TextUnicodeError(f"unaligned UTF-16LE offset 0x{offset:X}")
    pos = offset
    while pos + 1 < limit:
        if data[pos:pos+2] == b"\x00\x00":
            raw = data[offset:pos]
            try:
                return raw.decode("utf-16le"), pos + 2
            except UnicodeDecodeError as exc:
                raise TextUnicodeError(f"invalid UTF-16LE at 0x{offset:X}: {exc}") from exc
        pos += 2
    raise TextUnicodeError(f"unterminated UTF-16LE string at 0x{offset:X}")

def parse_section(data: bytes, source: str = "<memory>") -> dict:
    if len(data) < 8:
        raise TextUnicodeError(f"{source}: section too short")
    first_id, first_offset = struct.unpack_from("<II", data, 0)
    if first_offset == 0 or first_offset % 8:
        raise TextUnicodeError(f"{source}: invalid first string offset 0x{first_offset:X}")
    count = first_offset // 8
    if count * 8 > len(data):
        raise TextUnicodeError(f"{source}: record table exceeds section")

    records = []
    offsets = []
    ids = []
    for index in range(count):
        string_id, offset = struct.unpack_from("<II", data, index * 8)
        ids.append(string_id)
        offsets.append(offset)
    if offsets != sorted(offsets) or len(set(offsets)) != len(offsets):
        raise TextUnicodeError(f"{source}: string offsets are not strictly increasing")
    if any(o < first_offset or o >= len(data) or (o & 1) for o in offsets):
        raise TextUnicodeError(f"{source}: invalid string offset")

    last_end = first_offset
    for index, (string_id, offset) in enumerate(zip(ids, offsets)):
        limit = offsets[index + 1] if index + 1 < count else len(data)
        text, end = read_utf16z(data, offset, limit)
        between = data[end:limit]
        if index + 1 < count and any(between):
            raise TextUnicodeError(
                f"{source}: nonzero bytes between string {index} and next offset"
            )
        records.append({
            "index": index,
            "id": string_id,
            "original_offset": offset,
            "text": text,
        })
        last_end = end

    trailing = data[last_end:]
    if any(trailing):
        raise TextUnicodeError(f"{source}: nonzero trailing bytes after final string")

    return {
        "type": "sv_text_unicode_section",
        "format_version": 1,
        "tool_version": VERSION,
        "entry_count": count,
        "alignment": 16,
        "source_size": len(data),
        "source_sha256": sha256(data),
        "original_trailing_padding": len(trailing),
        "records": records,
    }

def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TextUnicodeError(f"cannot read JSON {path}: {exc}") from exc

def extract_section(section_path: Path, json_path: Path, template_path: Path, force: bool) -> dict:
    if json_path.exists() and not force:
        raise TextUnicodeError(f"JSON already exists (use --force): {json_path}")
    data = section_path.read_bytes()
    parsed = parse_section(data, str(section_path))
    parsed["source_file"] = section_path.name
    parsed["template_file"] = template_path.name
    template_path.write_bytes(data)
    json_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return parsed

def validate_json_against_template(doc: dict, parsed: dict, json_path: Path) -> list[str]:
    if doc.get("type") != "sv_text_unicode_section":
        raise TextUnicodeError(f"{json_path}: wrong JSON type")
    records = doc.get("records")
    if not isinstance(records, list) or len(records) != parsed["entry_count"]:
        raise TextUnicodeError(f"{json_path}: record count changed")
    texts = []
    for index, (item, original) in enumerate(zip(records, parsed["records"])):
        if not isinstance(item, dict):
            raise TextUnicodeError(f"{json_path}: record {index} is not an object")
        if item.get("index") != index or item.get("id") != original["id"]:
            raise TextUnicodeError(f"{json_path}: record metadata changed at index {index}")
        text = item.get("text")
        if not isinstance(text, str):
            raise TextUnicodeError(f"{json_path}: text at index {index} is not a string")
        if "\x00" in text:
            raise TextUnicodeError(f"{json_path}: embedded NUL at index {index}")
        texts.append(text)
    return texts

def pack_section(json_path: Path, template_path: Path, output_path: Path) -> dict:
    template = template_path.read_bytes()
    parsed = parse_section(template, str(template_path))
    doc = load_json(json_path)
    texts = validate_json_against_template(doc, parsed, json_path)
    originals = [r["text"] for r in parsed["records"]]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if texts == originals:
        output_path.write_bytes(template)
        return {"changed": False, "byte_identical": True, "size": len(template)}

    count = parsed["entry_count"]
    table_size = count * 8
    pool = bytearray()
    offsets = []
    cursor = table_size
    for text in texts:
        encoded = text.encode("utf-16le") + b"\x00\x00"
        offsets.append(cursor)
        pool.extend(encoded)
        cursor += len(encoded)

    result = bytearray()
    for original, offset in zip(parsed["records"], offsets):
        result.extend(struct.pack("<II", original["id"], offset))
    result.extend(pool)
    result.extend(b"\x00" * (align(len(result), 16) - len(result)))
    output_path.write_bytes(result)

    reparsed = parse_section(bytes(result), str(output_path))
    if [r["text"] for r in reparsed["records"]] != texts:
        raise TextUnicodeError(f"{output_path}: post-build text verification failed")
    return {"changed": True, "byte_identical": bytes(result) == template, "size": len(result)}

def section_dirs(workspace: Path) -> list[Path]:
    roots = [
        workspace / "archives/text/text_unicode.cat.d/entries",
        workspace / "archives/text/text_unicode_jp.cat.d/entries",
    ]
    return [root for root in roots if root.is_dir()]

def extract_tree(workspace: Path, force: bool) -> None:
    roots = section_dirs(workspace)
    if len(roots) != 2:
        raise TextUnicodeError(f"workspace lacks EN/JP text_unicode entries: {workspace}")
    sections = 0
    strings = 0
    manifest = {"type": "sv_text_unicode_manifest", "tool_version": VERSION, "sections": []}
    for root in roots:
        language = "JP" if "text_unicode_jp.cat.d" in str(root) else "EN"
        for section in sorted(root.glob("[0-9][0-9][0-9][0-9].bin")):
            json_path = section.with_suffix(".json")
            template_path = section.with_suffix(".template.bin")
            if json_path.exists() and not force:
                doc = load_json(json_path)
            else:
                doc = extract_section(section, json_path, template_path, force=True)
            sections += 1
            strings += len(doc["records"])
            manifest["sections"].append({
                "language": language,
                "section": section.stem,
                "json": str(json_path.relative_to(workspace)),
                "template": str(template_path.relative_to(workspace)),
                "output": str(section.relative_to(workspace)),
                "records": len(doc["records"]),
            })
    manifest["section_count"] = sections
    manifest["string_count"] = strings
    (workspace / "text_unicode_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"text_unicode sections: {sections}; strings: {strings}")

def pack_tree(workspace: Path) -> None:
    manifest_path = workspace / "text_unicode_manifest.json"
    if not manifest_path.is_file():
        raise TextUnicodeError("text_unicode manifest missing; run extraction first")
    manifest = load_json(manifest_path)
    changed = 0
    identical = 0
    total = 0
    results = []
    for item in manifest.get("sections", []):
        json_path = workspace / item["json"]
        template_path = workspace / item["template"]
        output_path = workspace / item["output"]
        result = pack_section(json_path, template_path, output_path)
        total += 1
        changed += int(result["changed"])
        identical += int(result["byte_identical"])
        results.append({**item, **result})
    report = {
        "type": "sv_text_unicode_pack_report",
        "tool_version": VERSION,
        "sections": total,
        "changed_sections": changed,
        "byte_identical_sections": identical,
        "results": results,
    }
    (workspace / "TEXT_UNICODE_PACK_REPORT.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"text_unicode packed: {total}; changed: {changed}; byte-identical: {identical}")

def scan_tree(workspace: Path) -> None:
    roots = section_dirs(workspace)
    errors = []
    total = strings = 0
    for root in roots:
        for section in sorted(root.glob("[0-9][0-9][0-9][0-9].bin")):
            total += 1
            try:
                doc = parse_section(section.read_bytes(), str(section))
                strings += doc["entry_count"]
            except Exception as exc:
                errors.append(f"{section}: {exc}")
    print(f"text_unicode scan: sections={total}; strings={strings}; errors={len(errors)}")
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        raise TextUnicodeError(f"scan failed with {len(errors)} error(s)")

def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("scan-tree")
    p.add_argument("workspace", type=Path)
    p = sub.add_parser("extract-tree")
    p.add_argument("workspace", type=Path)
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("pack-tree")
    p.add_argument("workspace", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "scan-tree": scan_tree(args.workspace)
        elif args.command == "extract-tree": extract_tree(args.workspace, args.force)
        elif args.command == "pack-tree": pack_tree(args.workspace)
        return 0
    except (OSError, TextUnicodeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
