#!/usr/bin/env python3
"""Lossless UTF-16LE offset-table codecs for Shinovi Versus PC.

Supported editable payloads:
- script/arcade{,_jp}/arc_voice.cat entry 0022 (1180 strings)
- script/cmn/tutorial{,_jp}.cat entry 0001 (titles) and 0002 (body strings)

Other entries in these CAT archives remain opaque pass-through data.
"""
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
ALIGNMENT = 0x40

class CodecError(RuntimeError):
    pass

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def align(value: int, boundary: int = ALIGNMENT) -> int:
    return (value + boundary - 1) & ~(boundary - 1)

def read_utf16z(data: bytes, offset: int, limit: int, source: str) -> tuple[str, int]:
    if offset & 1:
        raise CodecError(f"{source}: unaligned UTF-16LE offset 0x{offset:X}")
    pos = offset
    while pos + 1 < limit:
        if data[pos:pos+2] == b"\x00\x00":
            try:
                return data[offset:pos].decode("utf-16le"), pos + 2
            except UnicodeDecodeError as exc:
                raise CodecError(f"{source}: invalid UTF-16LE at 0x{offset:X}: {exc}") from exc
        pos += 2
    raise CodecError(f"{source}: unterminated UTF-16LE string at 0x{offset:X}")

def parse_table(data: bytes, source: str = "<memory>") -> dict[str, Any]:
    if len(data) < 8:
        raise CodecError(f"{source}: payload too short")
    first_offset = struct.unpack_from("<I", data, 0)[0]
    if first_offset == 0 or first_offset % 4:
        raise CodecError(f"{source}: invalid first string offset 0x{first_offset:X}")
    count = first_offset // 4
    if count < 1 or first_offset > len(data):
        raise CodecError(f"{source}: offset table exceeds payload")
    offsets = [struct.unpack_from("<I", data, i * 4)[0] for i in range(count)]
    if offsets != sorted(offsets) or len(set(offsets)) != len(offsets):
        raise CodecError(f"{source}: string offsets are not strictly increasing")
    if offsets[0] != first_offset:
        raise CodecError(f"{source}: first table value does not equal table size")
    if any(o < first_offset or o >= len(data) or (o & 1) for o in offsets):
        raise CodecError(f"{source}: invalid string offset")

    records: list[dict[str, Any]] = []
    last_end = first_offset
    for index, offset in enumerate(offsets):
        limit = offsets[index + 1] if index + 1 < count else len(data)
        text, end = read_utf16z(data, offset, limit, source)
        between = data[end:limit]
        if index + 1 < count and any(between):
            raise CodecError(f"{source}: nonzero bytes between string {index} and next offset")
        records.append({"index": index, "original_offset": offset, "text": text})
        last_end = end
    trailing = data[last_end:]
    if any(trailing):
        raise CodecError(f"{source}: nonzero trailing bytes after final string")
    return {
        "type": "sv_utf16_offset_table",
        "format_version": 1,
        "tool_version": VERSION,
        "entry_count": count,
        "alignment": ALIGNMENT,
        "source_size": len(data),
        "source_sha256": sha256(data),
        "original_trailing_padding": len(trailing),
        "records": records,
    }

def load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CodecError(f"cannot read JSON {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise CodecError(f"expected JSON object: {path}")
    return data

def save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)

def extract_payload(bin_path: Path, force: bool, role: str, language: str) -> dict[str, Any]:
    json_path = bin_path.with_suffix(".json")
    template_path = bin_path.with_suffix(".template.bin")
    if json_path.exists() and not force:
        return load_json(json_path)
    data = bin_path.read_bytes()
    doc = parse_table(data, str(bin_path))
    doc.update({"role": role, "language": language, "source_file": bin_path.name, "template_file": template_path.name})
    template_path.write_bytes(data)
    save_json(json_path, doc)
    return doc

def validate_doc(doc: dict[str, Any], parsed: dict[str, Any], path: Path) -> list[str]:
    if doc.get("type") != "sv_utf16_offset_table" or doc.get("format_version") != 1:
        raise CodecError(f"{path}: unsupported JSON format")
    records = doc.get("records")
    if not isinstance(records, list) or len(records) != parsed["entry_count"]:
        raise CodecError(f"{path}: record count changed")
    texts: list[str] = []
    for index, (item, original) in enumerate(zip(records, parsed["records"])):
        if not isinstance(item, dict) or item.get("index") != index:
            raise CodecError(f"{path}: record index changed at {index}")
        text = item.get("text")
        if not isinstance(text, str) or "\x00" in text:
            raise CodecError(f"{path}: invalid text at index {index}")
        texts.append(text)
    return texts

def pack_payload(json_path: Path, template_path: Path, output_path: Path) -> dict[str, Any]:
    template = template_path.read_bytes()
    parsed = parse_table(template, str(template_path))
    doc = load_json(json_path)
    texts = validate_doc(doc, parsed, json_path)
    originals = [r["text"] for r in parsed["records"]]
    if texts == originals:
        output_path.write_bytes(template)
        return {"changed": False, "byte_identical": True, "size": len(template)}

    table_size = len(texts) * 4
    offsets: list[int] = []
    pool = bytearray()
    cursor = table_size
    for text in texts:
        encoded = text.encode("utf-16le") + b"\x00\x00"
        offsets.append(cursor)
        pool.extend(encoded)
        cursor += len(encoded)
    result = bytearray().join(struct.pack("<I", o) for o in offsets) + pool
    result.extend(b"\x00" * (align(len(result)) - len(result)))
    reparsed = parse_table(bytes(result), str(output_path))
    if [r["text"] for r in reparsed["records"]] != texts:
        raise CodecError(f"{output_path}: post-build verification failed")
    output_path.write_bytes(result)
    return {"changed": True, "byte_identical": bytes(result) == template, "size": len(result)}

def targets(workspace: Path) -> list[dict[str, Any]]:
    specs = [
        ("arc_voice", "EN", "archives/script/arcade/arc_voice.cat.d/entries/0022.bin"),
        ("arc_voice", "JP", "archives/script/arcade_jp/arc_voice.cat.d/entries/0022.bin"),
        ("tutorial_titles", "EN", "archives/script/cmn/tutorial.cat.d/entries/0001.bin"),
        ("tutorial_body", "EN", "archives/script/cmn/tutorial.cat.d/entries/0002.bin"),
        ("tutorial_titles", "JP", "archives/script/cmn/tutorial_jp.cat.d/entries/0001.bin"),
        ("tutorial_body", "JP", "archives/script/cmn/tutorial_jp.cat.d/entries/0002.bin"),
    ]
    result = []
    for role, language, rel in specs:
        path = workspace / rel
        if not path.is_file():
            raise CodecError(f"workspace missing required payload: {path}")
        result.append({"role": role, "language": language, "path": path, "rel": rel})
    return result

def extract_tree(workspace: Path, force: bool) -> None:
    manifest: dict[str, Any] = {"type": "sv_offset_utf16_manifest", "tool_version": VERSION, "payloads": []}
    total = 0
    for item in targets(workspace):
        doc = extract_payload(item["path"], force, item["role"], item["language"])
        manifest["payloads"].append({
            "role": item["role"], "language": item["language"],
            "json": str(item["path"].with_suffix(".json").relative_to(workspace)),
            "template": str(item["path"].with_suffix(".template.bin").relative_to(workspace)),
            "output": item["rel"], "records": len(doc["records"]),
        })
        total += len(doc["records"])
    manifest["payload_count"] = len(manifest["payloads"])
    manifest["record_count"] = total
    save_json(workspace / "offset_utf16_manifest.json", manifest)
    print(f"arc_voice/tutorial payloads: {manifest['payload_count']}; strings: {total}")

def pack_tree(workspace: Path) -> None:
    manifest_path = workspace / "offset_utf16_manifest.json"
    if not manifest_path.is_file():
        raise CodecError("offset UTF-16 manifest missing; run extraction first")
    manifest = load_json(manifest_path)
    results = []
    for item in manifest.get("payloads", []):
        result = pack_payload(workspace / item["json"], workspace / item["template"], workspace / item["output"])
        results.append({**item, **result})
    report = {
        "type": "sv_offset_utf16_pack_report", "tool_version": VERSION,
        "payloads": len(results), "changed_payloads": sum(int(r["changed"]) for r in results),
        "byte_identical_payloads": sum(int(r["byte_identical"]) for r in results), "results": results,
    }
    save_json(workspace / "OFFSET_UTF16_PACK_REPORT.json", report)
    print(f"arc_voice/tutorial packed: {len(results)}; changed: {report['changed_payloads']}; byte-identical: {report['byte_identical_payloads']}")

def scan_tree(workspace: Path) -> None:
    errors=[]; total=0
    for item in targets(workspace):
        try:
            doc=parse_table(item["path"].read_bytes(), str(item["path"])); total += len(doc["records"])
            print(f"{item['language']} {item['role']}: {len(doc['records'])}")
        except Exception as exc: errors.append(str(exc))
    print(f"scan: strings={total}; errors={len(errors)}")
    for e in errors: print(f"ERROR: {e}")
    if errors: raise CodecError(f"scan failed with {len(errors)} errors")

def main() -> int:
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest="cmd",required=True)
    q=sub.add_parser("scan-tree"); q.add_argument("workspace",type=Path)
    q=sub.add_parser("extract-tree"); q.add_argument("workspace",type=Path); q.add_argument("--force",action="store_true")
    q=sub.add_parser("pack-tree"); q.add_argument("workspace",type=Path)
    a=p.parse_args()
    try:
        if a.cmd=="scan-tree": scan_tree(a.workspace)
        elif a.cmd=="extract-tree": extract_tree(a.workspace,a.force)
        else: pack_tree(a.workspace)
        return 0
    except (OSError,ValueError,CodecError) as exc:
        print(f"ERROR: {exc}",file=sys.stderr); return 1
if __name__=="__main__": raise SystemExit(main())
