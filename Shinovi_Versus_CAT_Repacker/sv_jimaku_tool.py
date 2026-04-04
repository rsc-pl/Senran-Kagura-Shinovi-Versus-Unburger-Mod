#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
from pathlib import Path
from typing import Any

VERSION = "0.5.1"
ALIGNMENT = 0x10


class CodecError(Exception):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def align(value: int, boundary: int = ALIGNMENT) -> int:
    return (value + boundary - 1) & ~(boundary - 1)


def read_utf16z(data: bytes, offset: int, limit: int, source: str) -> tuple[str, int]:
    if offset & 1:
        raise CodecError(f"{source}: unaligned UTF-16LE offset 0x{offset:X}")
    for pos in range(offset, limit - 1, 2):
        if data[pos:pos + 2] == b"\x00\x00":
            try:
                return data[offset:pos].decode("utf-16le"), pos + 2
            except UnicodeDecodeError as exc:
                raise CodecError(f"{source}: invalid UTF-16LE at 0x{offset:X}: {exc}") from exc
    raise CodecError(f"{source}: missing UTF-16LE terminator at 0x{offset:X}")


def parse_section(data: bytes, source: str) -> dict[str, Any]:
    if len(data) < 12:
        raise CodecError(f"{source}: section too short")
    count = struct.unpack_from("<I", data, 0)[0]
    table_end = 4 + count * 8
    if count == 0 or table_end > len(data):
        raise CodecError(f"{source}: invalid record count {count}")

    rows: list[tuple[int, int]] = []
    for index in range(count):
        record_id, offset = struct.unpack_from("<II", data, 4 + index * 8)
        rows.append((record_id, offset))
    offsets = [offset for _, offset in rows]
    if offsets != sorted(offsets) or len(set(offsets)) != len(offsets):
        raise CodecError(f"{source}: string offsets are not strictly increasing")
    if offsets[0] != table_end:
        raise CodecError(
            f"{source}: first string offset 0x{offsets[0]:X} does not equal table end 0x{table_end:X}"
        )
    if any(offset < table_end or offset >= len(data) or offset & 1 for offset in offsets):
        raise CodecError(f"{source}: invalid string offset")

    records: list[dict[str, Any]] = []
    final_end = table_end
    for index, (record_id, offset) in enumerate(rows):
        limit = offsets[index + 1] if index + 1 < count else len(data)
        text, end = read_utf16z(data, offset, limit, source)
        if any(data[end:limit]):
            raise CodecError(f"{source}: nonzero bytes after string {index} before next offset")
        records.append({
            "index": index,
            "id": record_id,
            "id_hex": f"0x{record_id:08X}",
            "id_low": record_id & 0xFFFF,
            "id_high": record_id >> 16,
            "original_offset": offset,
            "text": text,
        })
        final_end = end
    trailing = data[final_end:]
    if any(trailing):
        raise CodecError(f"{source}: nonzero trailing bytes")

    return {
        "type": "sv_jimaku_section",
        "format_version": 1,
        "tool_version": VERSION,
        "record_count": count,
        "alignment": ALIGNMENT,
        "source_size": len(data),
        "source_sha256": sha256(data),
        "original_trailing_padding": len(trailing),
        "records": records,
    }


def load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CodecError(f"cannot read JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise CodecError(f"expected JSON object: {path}")
    return value


def save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def section_paths(workspace: Path) -> list[Path]:
    base = workspace / "archives/text/JimakuData.cat.d/entries"
    if not base.is_dir():
        raise CodecError(f"JimakuData entries directory missing: {base}")
    result = sorted(base.glob("[0-9][0-9][0-9][0-9].bin"))
    if not result:
        raise CodecError(f"no JimakuData sections found: {base}")
    return result


def extract_tree(workspace: Path, force: bool) -> None:
    manifest: dict[str, Any] = {
        "type": "sv_jimaku_manifest",
        "format_version": 1,
        "tool_version": VERSION,
        "sections": [],
    }
    total = 0
    nonempty = 0
    for section_index, bin_path in enumerate(section_paths(workspace)):
        json_path = bin_path.with_suffix(".json")
        template_path = bin_path.with_suffix(".template.bin")
        if json_path.exists() and not force:
            raise CodecError(f"JSON exists: {json_path} (use --force to regenerate)")
        data = bin_path.read_bytes()
        doc = parse_section(data, str(bin_path))
        doc.update({
            "section_index": section_index,
            "source_file": bin_path.name,
            "template_file": template_path.name,
            "language": "EN",
        })
        template_path.write_bytes(data)
        save_json(json_path, doc)
        section_nonempty = sum(bool(record["text"]) for record in doc["records"])
        manifest["sections"].append({
            "section_index": section_index,
            "json": str(json_path.relative_to(workspace)),
            "template": str(template_path.relative_to(workspace)),
            "output": str(bin_path.relative_to(workspace)),
            "records": len(doc["records"]),
            "nonempty_records": section_nonempty,
        })
        total += len(doc["records"])
        nonempty += section_nonempty
    manifest.update({
        "section_count": len(manifest["sections"]),
        "record_count": total,
        "nonempty_record_count": nonempty,
    })
    save_json(workspace / "jimaku_manifest.json", manifest)
    print(f"JimakuData sections: {manifest['section_count']}; records: {total}; nonempty: {nonempty}")


def validate_doc(doc: dict[str, Any], parsed: dict[str, Any], path: Path) -> list[str]:
    if doc.get("type") != "sv_jimaku_section" or doc.get("format_version") != 1:
        raise CodecError(f"{path}: unsupported JSON format")
    records = doc.get("records")
    original_records = parsed["records"]
    if not isinstance(records, list) or len(records) != len(original_records):
        raise CodecError(f"{path}: record count changed")
    texts: list[str] = []
    for index, (item, original) in enumerate(zip(records, original_records)):
        if not isinstance(item, dict) or item.get("index") != index:
            raise CodecError(f"{path}: record index changed at {index}")
        if item.get("id") != original["id"]:
            raise CodecError(f"{path}: record ID changed at {index}")
        text = item.get("text")
        if not isinstance(text, str) or "\x00" in text:
            raise CodecError(f"{path}: invalid text at index {index}")
        texts.append(text)
    return texts


def pack_section(json_path: Path, template_path: Path, output_path: Path) -> dict[str, Any]:
    template = template_path.read_bytes()
    parsed = parse_section(template, str(template_path))
    doc = load_json(json_path)
    texts = validate_doc(doc, parsed, json_path)
    originals = [record["text"] for record in parsed["records"]]
    if texts == originals:
        output_path.write_bytes(template)
        return {"changed": False, "byte_identical": True, "size": len(template)}

    count = len(texts)
    table_size = 4 + count * 8
    offsets: list[int] = []
    pool = bytearray()
    cursor = table_size
    for text in texts:
        encoded = text.encode("utf-16le") + b"\x00\x00"
        offsets.append(cursor)
        pool.extend(encoded)
        cursor += len(encoded)

    result = bytearray(struct.pack("<I", count))
    for original, offset in zip(parsed["records"], offsets):
        result.extend(struct.pack("<II", original["id"], offset))
    result.extend(pool)
    result.extend(b"\x00" * (align(len(result)) - len(result)))

    reparsed = parse_section(bytes(result), str(output_path))
    if [record["text"] for record in reparsed["records"]] != texts:
        raise CodecError(f"{output_path}: post-build text verification failed")
    if [record["id"] for record in reparsed["records"]] != [record["id"] for record in parsed["records"]]:
        raise CodecError(f"{output_path}: post-build ID verification failed")
    output_path.write_bytes(result)
    return {"changed": True, "byte_identical": bytes(result) == template, "size": len(result)}


def pack_tree(workspace: Path) -> None:
    manifest_path = workspace / "jimaku_manifest.json"
    if not manifest_path.is_file():
        raise CodecError("JimakuData manifest missing; run extraction first")
    manifest = load_json(manifest_path)
    sections = manifest.get("sections")
    if not isinstance(sections, list):
        raise CodecError(f"invalid JimakuData manifest: {manifest_path}")
    results: list[dict[str, Any]] = []
    for item in sections:
        if not isinstance(item, dict):
            raise CodecError(f"invalid JimakuData manifest item: {item!r}")
        result = pack_section(
            workspace / str(item["json"]),
            workspace / str(item["template"]),
            workspace / str(item["output"]),
        )
        results.append({**item, **result})
    report = {
        "type": "sv_jimaku_pack_report",
        "tool_version": VERSION,
        "sections": len(results),
        "changed_sections": sum(int(item["changed"]) for item in results),
        "byte_identical_sections": sum(int(item["byte_identical"]) for item in results),
        "results": results,
    }
    save_json(workspace / "JIMAKU_PACK_REPORT.json", report)
    print(
        f"JimakuData packed: {len(results)}; changed: {report['changed_sections']}; "
        f"byte-identical: {report['byte_identical_sections']}"
    )


def scan_tree(workspace: Path) -> None:
    errors: list[str] = []
    total = 0
    nonempty = 0
    paths = section_paths(workspace)
    for path in paths:
        try:
            doc = parse_section(path.read_bytes(), str(path))
            total += len(doc["records"])
            nonempty += sum(bool(record["text"]) for record in doc["records"])
        except (OSError, CodecError) as exc:
            errors.append(str(exc))
    print(f"JimakuData scan: sections={len(paths)}; records={total}; nonempty={nonempty}; errors={len(errors)}")
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        raise CodecError(f"JimakuData scan failed with {len(errors)} errors")


def main() -> int:
    parser = argparse.ArgumentParser(description="Shinovi Versus JimakuData UTF-16LE codec")
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("scan-tree")
    scan.add_argument("workspace", type=Path)
    extract = sub.add_parser("extract-tree")
    extract.add_argument("workspace", type=Path)
    extract.add_argument("--force", action="store_true")
    pack = sub.add_parser("pack-tree")
    pack.add_argument("workspace", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "scan-tree":
            scan_tree(args.workspace)
        elif args.command == "extract-tree":
            extract_tree(args.workspace, args.force)
        else:
            pack_tree(args.workspace)
        return 0
    except (OSError, ValueError, CodecError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
