#!/usr/bin/env python3
"""Lossless CAT container extractor/repacker for SENRAN KAGURA SHINOVI VERSUS (PC).

This tool intentionally treats inner TAMS/text-table payloads as opaque binary data.
Its first goal is stable, byte-identical CAT round trips.

Supported outer CAT variants:
  * offset_table: text_unicode, JimakuData, arc_voice, tutorial
  * scenario_tams: script/scenario and script/scenario_jp archives

No third-party Python modules are required.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

TOOL_VERSION = "0.6.1"
MANIFEST_NAME = "manifest.json"


class CatError(RuntimeError):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_u32le(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise CatError(f"u32 read outside file at 0x{offset:X}")
    return struct.unpack_from("<I", data, offset)[0]


def align_up(value: int, alignment: int) -> int:
    if alignment <= 0 or alignment & (alignment - 1):
        raise CatError(f"invalid alignment: {alignment}")
    return (value + alignment - 1) & ~(alignment - 1)


def common_power_of_two(values: Iterable[int]) -> int:
    vals = [v for v in values if v > 0]
    if not vals:
        return 1
    lowbit = min(v & -v for v in vals)
    return max(1, lowbit)


def safe_ascii_name(name_block: bytes, fallback: str) -> str:
    # Name blocks usually contain: ASCII filename + 0x20 + NUL padding.
    prefix = name_block.split(b"\x00", 1)[0].rstrip(b" \t\r\n")
    try:
        text = prefix.decode("ascii")
    except UnicodeDecodeError:
        return fallback
    text = Path(text).name
    if not text or text in {".", ".."}:
        return fallback
    allowed = "".join(c if (c.isalnum() or c in "._-") else "_" for c in text)
    return allowed or fallback


@dataclass(frozen=True)
class ScenarioEntry:
    tams_offset: int
    tams_size: int
    name_offset: int


@dataclass(frozen=True)
class OffsetTableInfo:
    offsets: list[int]
    table_end: int
    first_offset: int
    alignment: int


@dataclass(frozen=True)
class ScenarioInfo:
    entries: list[ScenarioEntry]
    table_end: int
    first_tams_offset: int
    alignment: int


def parse_offset_table(data: bytes) -> OffsetTableInfo:
    if len(data) < 8:
        raise CatError("file too short for offset-table CAT")
    offsets: list[int] = []
    pos = 0
    while pos + 4 <= len(data):
        value = read_u32le(data, pos)
        pos += 4
        if value == 0xFFFFFFFF:
            break
        offsets.append(value)
        if len(offsets) > 100000:
            raise CatError("implausible offset count")
    else:
        raise CatError("missing FFFFFFFF offset-table terminator")
    if not offsets:
        raise CatError("empty offset table")
    first = offsets[0]
    if first < pos or first > len(data):
        raise CatError(f"invalid first section offset 0x{first:X}")
    if offsets != sorted(offsets) or len(set(offsets)) != len(offsets):
        raise CatError("section offsets are not strictly increasing")
    if any(o < first or o >= len(data) for o in offsets):
        raise CatError("section offset outside data area")
    alignment = common_power_of_two(offsets)
    if alignment < 0x10:
        # Known archives are at least 0x10 aligned; lower alignment usually means false detection.
        raise CatError(f"implausible section alignment 0x{alignment:X}")
    return OffsetTableInfo(offsets=offsets, table_end=pos - 4, first_offset=first, alignment=alignment)


def parse_scenario(data: bytes) -> ScenarioInfo:
    if len(data) < 0x20:
        raise CatError("file too short for scenario CAT")
    entries: list[ScenarioEntry] = []
    pos = 0
    while pos + 4 <= len(data):
        first = read_u32le(data, pos)
        if first == 0xFFFFFFFF:
            break
        if pos + 12 > len(data):
            raise CatError("truncated scenario entry table")
        size = read_u32le(data, pos + 4)
        name_offset = read_u32le(data, pos + 8)
        entries.append(ScenarioEntry(first, size, name_offset))
        pos += 12
        if len(entries) > 100000:
            raise CatError("implausible scenario entry count")
    if not entries:
        raise CatError("empty scenario entry table")
    table_end = pos
    first_tams = entries[0].tams_offset
    if first_tams < table_end + 4 or first_tams > len(data):
        raise CatError("invalid first TAMS offset")
    previous = -1
    for i, e in enumerate(entries):
        if e.tams_offset <= previous:
            raise CatError("TAMS offsets are not strictly increasing")
        previous = e.tams_offset
        if e.tams_offset + 4 > len(data) or data[e.tams_offset:e.tams_offset + 4] != b"TAMS":
            raise CatError(f"entry {i}: missing TAMS signature at 0x{e.tams_offset:X}")
        if e.tams_size <= 0 or e.tams_offset + e.tams_size > len(data):
            raise CatError(f"entry {i}: invalid TAMS size 0x{e.tams_size:X}")
        if e.name_offset < e.tams_offset + e.tams_size or e.name_offset > len(data):
            raise CatError(f"entry {i}: invalid name offset 0x{e.name_offset:X}")
        next_tams = entries[i + 1].tams_offset if i + 1 < len(entries) else len(data)
        if e.name_offset > next_tams:
            raise CatError(f"entry {i}: name block overlaps next entry")
    alignment = common_power_of_two([e.tams_offset for e in entries] + [e.name_offset for e in entries])
    if alignment < 0x10:
        raise CatError(f"implausible scenario alignment 0x{alignment:X}")
    return ScenarioInfo(entries=entries, table_end=table_end, first_tams_offset=first_tams, alignment=alignment)


def detect_format(data: bytes) -> tuple[str, OffsetTableInfo | ScenarioInfo]:
    errors: list[str] = []
    try:
        info = parse_scenario(data)
        return "scenario_tams", info
    except CatError as e:
        errors.append(f"scenario_tams: {e}")
    try:
        info = parse_offset_table(data)
        return "offset_table", info
    except CatError as e:
        errors.append(f"offset_table: {e}")
    raise CatError("unsupported CAT format; " + "; ".join(errors))


def write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_manifest(folder: Path) -> dict:
    path = folder / MANIFEST_NAME
    if not path.is_file():
        raise CatError(f"missing {path}")
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise CatError(f"cannot read {path}: {e}") from e
    if obj.get("tool") != "sv_cat_tool":
        raise CatError("manifest was not created by sv_cat_tool")
    return obj


def extract_offset_table(source: Path, out_dir: Path, data: bytes, info: OffsetTableInfo) -> dict:
    entries_dir = out_dir / "entries"
    entries_dir.mkdir(parents=True, exist_ok=True)
    header_tail = data[info.table_end:info.first_offset]
    (out_dir / "header_tail.bin").write_bytes(header_tail)
    items = []
    boundaries = info.offsets[1:] + [len(data)]
    for i, (start, end) in enumerate(zip(info.offsets, boundaries)):
        raw = data[start:end]
        filename = f"{i:04d}.bin"
        (entries_dir / filename).write_bytes(raw)
        items.append({
            "index": i,
            "file": f"entries/{filename}",
            "original_offset": start,
            "original_slot_size": len(raw),
            "sha256": sha256_bytes(raw),
        })
    return {
        "tool": "sv_cat_tool",
        "tool_version": TOOL_VERSION,
        "format": "offset_table",
        "source_name": source.name,
        "source_size": len(data),
        "source_sha256": sha256_bytes(data),
        "alignment": info.alignment,
        "first_offset": info.first_offset,
        "header_tail_file": "header_tail.bin",
        "header_tail_sha256": sha256_bytes(header_tail),
        "entries": items,
    }


def extract_scenario(source: Path, out_dir: Path, data: bytes, info: ScenarioInfo) -> dict:
    entries_dir = out_dir / "entries"
    entries_dir.mkdir(parents=True, exist_ok=True)
    header_tail = data[info.table_end:info.first_tams_offset]
    (out_dir / "header_tail.bin").write_bytes(header_tail)
    items = []
    for i, e in enumerate(info.entries):
        next_tams = info.entries[i + 1].tams_offset if i + 1 < len(info.entries) else len(data)
        tams = data[e.tams_offset:e.tams_offset + e.tams_size]
        pre_name_padding = data[e.tams_offset + e.tams_size:e.name_offset]
        name_block = data[e.name_offset:next_tams]
        fallback = f"entry_{i:04d}.bin"
        logical_name = safe_ascii_name(name_block, fallback)
        entry_dir = entries_dir / f"{i:04d}_{logical_name}"
        entry_dir.mkdir(parents=True, exist_ok=True)
        (entry_dir / "payload.tams").write_bytes(tams)
        (entry_dir / "pre_name_padding.bin").write_bytes(pre_name_padding)
        (entry_dir / "name_block.bin").write_bytes(name_block)
        items.append({
            "index": i,
            "logical_name": logical_name,
            "folder": str(entry_dir.relative_to(out_dir)).replace(os.sep, "/"),
            "payload_file": str((entry_dir / "payload.tams").relative_to(out_dir)).replace(os.sep, "/"),
            "pre_name_padding_file": str((entry_dir / "pre_name_padding.bin").relative_to(out_dir)).replace(os.sep, "/"),
            "name_block_file": str((entry_dir / "name_block.bin").relative_to(out_dir)).replace(os.sep, "/"),
            "original_tams_offset": e.tams_offset,
            "original_tams_size": e.tams_size,
            "original_name_offset": e.name_offset,
            "payload_sha256": sha256_bytes(tams),
            "pre_name_padding_sha256": sha256_bytes(pre_name_padding),
            "name_block_sha256": sha256_bytes(name_block),
        })
    return {
        "tool": "sv_cat_tool",
        "tool_version": TOOL_VERSION,
        "format": "scenario_tams",
        "source_name": source.name,
        "source_size": len(data),
        "source_sha256": sha256_bytes(data),
        "alignment": info.alignment,
        "first_tams_offset": info.first_tams_offset,
        "header_tail_file": "header_tail.bin",
        "header_tail_sha256": sha256_bytes(header_tail),
        "entries": items,
    }


def extract_cat(source: Path, out_dir: Path, *, overwrite: bool = False) -> dict:
    if not source.is_file():
        raise CatError(f"input file not found: {source}")
    if out_dir.exists():
        if not overwrite:
            raise CatError(f"output directory already exists: {out_dir} (use --overwrite)")
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    data = source.read_bytes()
    fmt, info = detect_format(data)
    if fmt == "offset_table":
        manifest = extract_offset_table(source, out_dir, data, info)  # type: ignore[arg-type]
    else:
        manifest = extract_scenario(source, out_dir, data, info)  # type: ignore[arg-type]
    write_json(out_dir / MANIFEST_NAME, manifest)
    return manifest


def validate_manifest_files(folder: Path, manifest: dict) -> None:
    header_tail_path = folder / manifest["header_tail_file"]
    if not header_tail_path.is_file():
        raise CatError(f"missing {header_tail_path}")
    if manifest["format"] == "offset_table":
        for item in manifest["entries"]:
            p = folder / item["file"]
            if not p.is_file():
                raise CatError(f"missing entry file: {p}")
    elif manifest["format"] == "scenario_tams":
        for item in manifest["entries"]:
            for key in ("payload_file", "pre_name_padding_file", "name_block_file"):
                p = folder / item[key]
                if not p.is_file():
                    raise CatError(f"missing entry file: {p}")
    else:
        raise CatError(f"unknown manifest format: {manifest.get('format')}")


def pack_offset_table(folder: Path, manifest: dict) -> bytes:
    entries = manifest["entries"]
    if not entries:
        raise CatError("manifest contains no entries")
    alignment = int(manifest["alignment"])
    first_offset = int(manifest["first_offset"])
    header_tail = (folder / manifest["header_tail_file"]).read_bytes()
    expected_header_size = len(entries) * 4 + len(header_tail)
    if expected_header_size != first_offset:
        raise CatError(
            f"offset-table header size changed: generated 0x{expected_header_size:X}, "
            f"expected first offset 0x{first_offset:X}; adding/removing entries is unsupported"
        )
    raw_entries = [(folder / item["file"]).read_bytes() for item in entries]
    offsets: list[int] = []
    pos = first_offset
    for i, raw in enumerate(raw_entries):
        offsets.append(pos)
        pos += len(raw)
        if i + 1 < len(raw_entries):
            pos = align_up(pos, alignment)
    out = bytearray()
    for offset in offsets:
        out += struct.pack("<I", offset)
    out += header_tail
    if len(out) != first_offset:
        raise CatError("internal header construction error")
    for i, raw in enumerate(raw_entries):
        out += raw
        if i + 1 < len(raw_entries):
            out += b"\x00" * (align_up(len(out), alignment) - len(out))
    return bytes(out)


def pack_scenario(folder: Path, manifest: dict) -> bytes:
    entries = manifest["entries"]
    if not entries:
        raise CatError("manifest contains no entries")
    alignment = int(manifest["alignment"])
    first_tams = int(manifest["first_tams_offset"])
    header_tail = (folder / manifest["header_tail_file"]).read_bytes()
    expected_header_size = len(entries) * 12 + len(header_tail)
    if expected_header_size != first_tams:
        raise CatError(
            f"scenario header size changed: generated 0x{expected_header_size:X}, "
            f"expected first TAMS 0x{first_tams:X}; adding/removing entries is unsupported"
        )
    blobs = []
    for item in entries:
        payload = (folder / item["payload_file"]).read_bytes()
        if not payload.startswith(b"TAMS"):
            raise CatError(f"entry {item['index']} payload no longer starts with TAMS")
        pre_padding = (folder / item["pre_name_padding_file"]).read_bytes()
        name_block = (folder / item["name_block_file"]).read_bytes()
        blobs.append((payload, pre_padding, name_block))

    table: list[ScenarioEntry] = []
    body = bytearray()
    absolute_pos = first_tams
    for i, (payload, pre_padding, name_block) in enumerate(blobs):
        tams_offset = absolute_pos
        body += payload
        absolute_pos += len(payload)

        # Preserve the exact original gap if payload size is unchanged. If an inner
        # repacker changes the payload size, use zero padding to the archive alignment.
        original_size = int(entries[i]["original_tams_size"])
        if len(payload) == original_size:
            body += pre_padding
            absolute_pos += len(pre_padding)
        else:
            pad_len = align_up(absolute_pos, alignment) - absolute_pos
            body += b"\x00" * pad_len
            absolute_pos += pad_len
        name_offset = absolute_pos
        body += name_block
        absolute_pos += len(name_block)
        table.append(ScenarioEntry(tams_offset, len(payload), name_offset))

    out = bytearray()
    for e in table:
        out += struct.pack("<III", e.tams_offset, e.tams_size, e.name_offset)
    out += header_tail
    if len(out) != first_tams:
        raise CatError("internal scenario header construction error")
    out += body
    return bytes(out)


def pack_cat(folder: Path, output: Path, *, force: bool = False) -> dict:
    manifest = load_manifest(folder)
    validate_manifest_files(folder, manifest)
    if output.exists() and not force:
        raise CatError(f"output file exists: {output} (use --force)")
    if manifest["format"] == "offset_table":
        data = pack_offset_table(folder, manifest)
    elif manifest["format"] == "scenario_tams":
        data = pack_scenario(folder, manifest)
    else:
        raise CatError(f"unsupported manifest format: {manifest['format']}")
    # Validate the rebuilt archive with the same parser before writing.
    detected, _ = detect_format(data)
    if detected != manifest["format"]:
        raise CatError(f"rebuilt format changed from {manifest['format']} to {detected}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)
    return {
        "output": str(output),
        "size": len(data),
        "sha256": sha256_bytes(data),
        "byte_identical_to_source": (
            len(data) == int(manifest["source_size"])
            and sha256_bytes(data) == manifest["source_sha256"]
        ),
    }


def default_extract_dir(source: Path) -> Path:
    return source.with_suffix(source.suffix + ".d")


def command_inspect(args: argparse.Namespace) -> int:
    source = Path(args.input)
    data = source.read_bytes()
    fmt, info = detect_format(data)
    print(f"File: {source}")
    print(f"Size: {len(data)} bytes")
    print(f"SHA-256: {sha256_bytes(data)}")
    print(f"Format: {fmt}")
    if isinstance(info, OffsetTableInfo):
        print(f"Sections: {len(info.offsets)}")
        print(f"Alignment: 0x{info.alignment:X}")
        for i, start in enumerate(info.offsets):
            end = info.offsets[i + 1] if i + 1 < len(info.offsets) else len(data)
            print(f"  {i:04d}: 0x{start:08X}..0x{end:08X} ({end-start} bytes)")
    else:
        print(f"Entries: {len(info.entries)}")
        print(f"Alignment: 0x{info.alignment:X}")
        for i, e in enumerate(info.entries):
            next_tams = info.entries[i + 1].tams_offset if i + 1 < len(info.entries) else len(data)
            name_block = data[e.name_offset:next_tams]
            print(
                f"  {i:04d}: TAMS 0x{e.tams_offset:08X} size 0x{e.tams_size:X}; "
                f"name @0x{e.name_offset:08X}: {safe_ascii_name(name_block, '<binary>')}"
            )
    return 0


def command_extract(args: argparse.Namespace) -> int:
    source = Path(args.input)
    out_dir = Path(args.output) if args.output else default_extract_dir(source)
    manifest = extract_cat(source, out_dir, overwrite=args.overwrite)
    print(f"Extracted {source} -> {out_dir}")
    print(f"Format: {manifest['format']}; entries: {len(manifest['entries'])}")
    return 0


def command_pack(args: argparse.Namespace) -> int:
    folder = Path(args.input)
    manifest = load_manifest(folder)
    output = Path(args.output) if args.output else folder.parent / manifest["source_name"]
    result = pack_cat(folder, output, force=args.force)
    print(f"Packed {folder} -> {output}")
    print(f"Size: {result['size']} bytes")
    print(f"SHA-256: {result['sha256']}")
    print(f"Byte-identical to source: {'YES' if result['byte_identical_to_source'] else 'NO'}")
    return 0


def command_roundtrip(args: argparse.Namespace) -> int:
    source = Path(args.input)
    work = Path(args.work) if args.work else source.parent / (source.name + ".roundtrip")
    if work.exists():
        shutil.rmtree(work)
    extract_dir = work / "extracted"
    rebuilt = work / source.name
    manifest = extract_cat(source, extract_dir, overwrite=True)
    result = pack_cat(extract_dir, rebuilt, force=True)
    identical = source.read_bytes() == rebuilt.read_bytes()
    print(f"Round trip: {source}")
    print(f"Format: {manifest['format']}; entries: {len(manifest['entries'])}")
    print(f"Original SHA-256: {manifest['source_sha256']}")
    print(f"Rebuilt  SHA-256: {result['sha256']}")
    print(f"Byte-identical: {'YES' if identical else 'NO'}")
    return 0 if identical else 2



DEFAULT_TEXT_GLOBS = [
    "text/*.cat",
    "script/scenario/*.cat",
    "script/scenario_jp/*.cat",
    "script/arcade/*.cat",
    "script/arcade_jp/*.cat",
    "script/cmn/tutorial*.cat",
]

DEFAULT_PASSTHROUGH_GLOBS = [
    "script/scenario/*_name.csv",
    "script/scenario_jp/*_name.csv",
    "script/2D/staffroll_text*.bin",
]


def collect_globs(root: Path, patterns: list[str]) -> list[Path]:
    found: dict[str, Path] = {}
    for pattern in patterns:
        for path in root.glob(pattern):
            if path.is_file():
                found[str(path.relative_to(root)).replace(os.sep, "/")] = path
    return [found[k] for k in sorted(found)]


def command_extract_tree(args: argparse.Namespace) -> int:
    source_root = Path(args.input).resolve()
    workspace = Path(args.output).resolve()
    if not source_root.is_dir():
        raise CatError(f"game/source root not found: {source_root}")
    if workspace.exists():
        if not args.overwrite:
            raise CatError(f"workspace exists: {workspace} (use --overwrite)")
        shutil.rmtree(workspace)
    workspace.mkdir(parents=True)

    patterns = args.include or DEFAULT_TEXT_GLOBS
    cat_files = collect_globs(source_root, patterns)
    if not cat_files:
        raise CatError("no CAT files matched the requested patterns")

    archives = []
    unsupported = []
    for source in cat_files:
        rel = source.relative_to(source_root)
        out_dir = workspace / "archives" / Path(str(rel) + ".d")
        try:
            manifest = extract_cat(source, out_dir, overwrite=True)
        except CatError as e:
            unsupported.append({"path": str(rel).replace(os.sep, "/"), "error": str(e)})
            if not args.skip_unsupported:
                raise
            continue
        archives.append({
            "path": str(rel).replace(os.sep, "/"),
            "extracted_dir": str(out_dir.relative_to(workspace)).replace(os.sep, "/"),
            "format": manifest["format"],
            "source_size": manifest["source_size"],
            "source_sha256": manifest["source_sha256"],
            "entry_count": len(manifest["entries"]),
        })
        print(f"Extracted: {rel} ({manifest['format']}, {len(manifest['entries'])} entries)")

    passthrough_files = []
    for source in collect_globs(source_root, DEFAULT_PASSTHROUGH_GLOBS):
        rel = source.relative_to(source_root)
        dest = workspace / "passthrough" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        passthrough_files.append({
            "path": str(rel).replace(os.sep, "/"),
            "file": str(dest.relative_to(workspace)).replace(os.sep, "/"),
            "size": source.stat().st_size,
            "sha256": sha256_file(source),
        })

    tree_manifest = {
        "tool": "sv_cat_tool",
        "tool_version": TOOL_VERSION,
        "type": "sv_text_tree",
        "source_root_name": source_root.name,
        "include_patterns": patterns,
        "archives": archives,
        "passthrough_files": passthrough_files,
        "unsupported": unsupported,
    }
    write_json(workspace / "tree_manifest.json", tree_manifest)
    print(f"Workspace: {workspace}")
    print(f"Archives: {len(archives)}; passthrough files: {len(passthrough_files)}; unsupported: {len(unsupported)}")
    return 0


def command_pack_tree(args: argparse.Namespace) -> int:
    workspace = Path(args.input).resolve()
    output_root = Path(args.output).resolve()
    manifest_path = workspace / "tree_manifest.json"
    if not manifest_path.is_file():
        raise CatError(f"missing tree manifest: {manifest_path}")
    tree = json.loads(manifest_path.read_text(encoding="utf-8"))
    if tree.get("tool") != "sv_cat_tool" or tree.get("type") != "sv_text_tree":
        raise CatError("invalid tree manifest")
    if output_root.exists() and any(output_root.iterdir()) and not args.force:
        raise CatError(f"output tree is not empty: {output_root} (use --force)")
    output_root.mkdir(parents=True, exist_ok=True)

    results = []
    for item in tree.get("archives", []):
        extracted = workspace / item["extracted_dir"]
        output = output_root / item["path"]
        result = pack_cat(extracted, output, force=True)
        # Public build reports must never serialize machine-specific absolute
        # paths. Keep the existing output field for schema compatibility, but
        # express it relative to the selected output tree using POSIX separators.
        result["output"] = output.relative_to(output_root).as_posix()
        results.append({"path": item["path"], **result})
        print(f"Packed: {item['path']} (byte-identical: {'YES' if result['byte_identical_to_source'] else 'NO'})")

    for item in tree.get("passthrough_files", []):
        source = workspace / item["file"]
        output = output_root / item["path"]
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, output)

    report = {
        "tool": "sv_cat_tool",
        "tool_version": TOOL_VERSION,
        "type": "sv_text_tree_build_report",
        "archives": results,
        "passthrough_count": len(tree.get("passthrough_files", [])),
        "all_archives_byte_identical": all(r["byte_identical_to_source"] for r in results),
    }
    write_json(output_root / "SV_TEXT_BUILD_REPORT.json", report)
    print(f"Output tree: {output_root}")
    print(f"All unchanged archives byte-identical: {'YES' if report['all_archives_byte_identical'] else 'NO'}")
    return 0

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version", action="version", version=f"%(prog)s {TOOL_VERSION}")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("inspect", help="identify CAT variant and list entries")
    sp.add_argument("input")
    sp.set_defaults(func=command_inspect)

    sp = sub.add_parser("extract", help="extract CAT container into raw entries + manifest")
    sp.add_argument("input")
    sp.add_argument("-o", "--output")
    sp.add_argument("--overwrite", action="store_true")
    sp.set_defaults(func=command_extract)

    sp = sub.add_parser("pack", help="rebuild CAT from an extracted manifest directory")
    sp.add_argument("input")
    sp.add_argument("-o", "--output")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=command_pack)

    sp = sub.add_parser("roundtrip", help="extract and rebuild, then require byte identity")
    sp.add_argument("input")
    sp.add_argument("--work")
    sp.set_defaults(func=command_roundtrip)

    sp = sub.add_parser("extract-tree", help="extract the known Shinovi Versus text CAT tree")
    sp.add_argument("input", help="game root or a compatible sample tree")
    sp.add_argument("output", help="workspace directory")
    sp.add_argument("--include", action="append", help="relative glob; repeatable (defaults to known text paths)")
    sp.add_argument("--overwrite", action="store_true")
    sp.add_argument("--skip-unsupported", action="store_true")
    sp.set_defaults(func=command_extract_tree)

    sp = sub.add_parser("pack-tree", help="rebuild CATs into the original relative directory tree")
    sp.add_argument("input", help="workspace created by extract-tree")
    sp.add_argument("output", help="output directory tree")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=command_pack_tree)
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except (CatError, OSError, ValueError, KeyError, TypeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
