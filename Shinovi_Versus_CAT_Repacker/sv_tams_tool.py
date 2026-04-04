#!/usr/bin/env python3
"""Lossless text codec for TAMS v2 payloads used by Shinovi Versus scenario CATs.

The command bytecode remains opaque and is copied byte-for-byte from a template
TAMS. Only the UTF-16LE string pool and its 16-bit offsets are rebuilt.

No third-party Python modules are required.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

TOOL_VERSION = "0.6.0"
JSON_TYPE = "sv_tams_v2_text"


class TamsError(RuntimeError):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def align_up(value: int, alignment: int) -> int:
    return (value + alignment - 1) & ~(alignment - 1)


@dataclass(frozen=True)
class TamsInfo:
    version: int
    command_count: int
    string_count: int
    flags: int
    command_data_offset: int
    string_data_offset: int
    string_offsets: list[int]
    command_offsets: list[int]
    table_end: int
    first_string_offset: int | None
    first_command_offset: int | None


def _nonzero_offsets(offsets: list[int]) -> list[int]:
    return [offset for offset in offsets if offset != 0]


def parse_tams(data: bytes) -> TamsInfo:
    if len(data) < 0x10:
        raise TamsError("file too short for TAMS v2")
    if data[:4] != b"TAMS":
        raise TamsError("missing TAMS signature")

    version, command_count, string_count, flags = struct.unpack_from("<HHHH", data, 4)
    if version != 2:
        raise TamsError(f"unsupported TAMS version: {version}")

    command_data_offset, string_data_offset = struct.unpack_from("<HH", data, 0x0C)
    table_end = 0x10 + string_count * 2 + command_count * 2
    if table_end > len(data):
        raise TamsError(
            f"offset tables end at 0x{table_end:X}, beyond file size 0x{len(data):X}"
        )

    pos = 0x10
    string_offsets = (
        list(struct.unpack_from(f"<{string_count}H", data, pos)) if string_count else []
    )
    pos += string_count * 2
    command_offsets = (
        list(struct.unpack_from(f"<{command_count}H", data, pos)) if command_count else []
    )

    active_strings = _nonzero_offsets(string_offsets)
    active_commands = _nonzero_offsets(command_offsets)

    # Zero is a valid null/unreferenced table slot in retail files. Validate
    # ordering only for actual references. Duplicate nonzero offsets are also
    # permitted because multiple slots may alias one stored string/command.
    if active_strings != sorted(active_strings):
        raise TamsError("nonzero string offsets are not ordered")
    # Command offsets are opaque references into command bytecode. Retail files
    # may list them out of physical order, point backwards, or alias the same
    # command block. Text extraction/repacking never rewrites this table or the
    # command bytecode, so ordering is deliberately not enforced.

    # This is a text-only codec. Retail files prove that the values in the
    # so-called command-offset table are not reliable absolute file offsets:
    # they may be unordered, duplicated, smaller than command_data_offset, or
    # otherwise outside the apparent command bytecode range. They may be
    # relative offsets, indices, or command identifiers. The table and command
    # bytecode are therefore treated as completely opaque template data and are
    # never semantically validated or rewritten.
    #
    # If there are no active strings, the whole payload is a no-text pass-through
    # even when command slots are populated.
    if not active_strings:
        return TamsInfo(
            version=version,
            command_count=command_count,
            string_count=string_count,
            flags=flags,
            command_data_offset=command_data_offset,
            string_data_offset=string_data_offset,
            string_offsets=string_offsets,
            command_offsets=command_offsets,
            table_end=table_end,
            first_string_offset=None,
            first_command_offset=None,
        )

    # Only the string section is interpreted and rebuilt.
    if string_data_offset:
        if string_data_offset < table_end:
            raise TamsError("string-data offset overlaps the offset tables")
        if string_data_offset > len(data):
            raise TamsError("string-data offset is beyond end of file")

    if active_strings:
        if not string_data_offset:
            raise TamsError("string table contains references but string-data offset is zero")
        if any(offset < string_data_offset or offset >= len(data) for offset in active_strings):
            raise TamsError("nonzero string offset outside string pool")

    return TamsInfo(
        version=version,
        command_count=command_count,
        string_count=string_count,
        flags=flags,
        command_data_offset=command_data_offset,
        string_data_offset=string_data_offset,
        string_offsets=string_offsets,
        command_offsets=command_offsets,
        table_end=table_end,
        first_string_offset=min(active_strings) if active_strings else None,
        first_command_offset=None,
    )


def _decode_unique_string_regions(data: bytes, info: TamsInfo) -> dict[int, dict]:
    """Decode referenced UTF-16LE strings while preserving opaque bytes in each slot span.

    Retail payloads may place unreferenced data, padding, or additional private
    segments after a referenced string's first UTF-16LE terminator and before
    the next referenced string offset. Only bytes through the first aligned
    terminator belong to the editable string. The remainder of the span is
    opaque suffix data and must survive repacking byte-for-byte.
    """
    unique_offsets = sorted({offset for offset in info.string_offsets if offset})
    decoded_by_offset: dict[int, dict] = {}

    for pos, start in enumerate(unique_offsets):
        span_end = unique_offsets[pos + 1] if pos + 1 < len(unique_offsets) else len(data)
        span = data[start:span_end]
        if len(span) < 2:
            raise TamsError(f"string at 0x{start:X}: slot span is too short")

        terminator = None
        for nul_pos in range(0, len(span) - 1, 2):
            if span[nul_pos:nul_pos + 2] == b"\x00\x00":
                terminator = nul_pos
                break
        if terminator is None:
            raise TamsError(f"string at 0x{start:X}: missing UTF-16LE terminator")

        encoded = span[:terminator + 2]
        opaque_suffix = span[terminator + 2:]
        try:
            text = encoded[:-2].decode("utf-16le", errors="strict")
        except UnicodeDecodeError as exc:
            raise TamsError(f"string at 0x{start:X}: invalid UTF-16LE: {exc}") from exc

        decoded_by_offset[start] = {
            "original_encoded_byte_length": len(encoded),
            "original_encoded_sha256": sha256_bytes(encoded),
            "original_span_byte_length": len(span),
            "opaque_suffix_size": len(opaque_suffix),
            "opaque_suffix_nonzero": any(opaque_suffix),
            "opaque_suffix_sha256": sha256_bytes(opaque_suffix) if opaque_suffix else None,
            "opaque_suffix": opaque_suffix,
            "text": text,
        }
    return decoded_by_offset


def _detect_implicit_trailing_slots(
    data: bytes, info: TamsInfo, explicit_regions: dict[int, dict]
) -> dict[int, dict]:
    """Recognize the retail zero-slot / trailing-string layout.

    Two full-install payloads contain one zero entry in the string-offset table,
    but also contain one additional complete UTF-16LE string immediately after
    the final explicitly referenced string. The string count, scene order, and
    matching EN/JP payloads show that the zero table slot represents this final
    physical string implicitly rather than a missing value.

    Detection is deliberately strict: exactly one zero slot, exactly one
    nonempty suffix on the final explicit string region, and that suffix must be
    exactly one valid NUL-terminated UTF-16LE string consuming the payload tail.
    """
    zero_slots = [i for i, offset in enumerate(info.string_offsets) if offset == 0]
    if len(zero_slots) != 1 or not explicit_regions:
        return {}

    last_offset = max(explicit_regions)
    region = explicit_regions[last_offset]
    suffix = region["opaque_suffix"]
    if not isinstance(suffix, bytes) or not suffix:
        return {}

    terminator = None
    for nul_pos in range(0, len(suffix) - 1, 2):
        if suffix[nul_pos:nul_pos + 2] == b"\x00\x00":
            terminator = nul_pos
            break
    if terminator is None or terminator + 2 != len(suffix):
        return {}

    encoded = suffix
    try:
        text = encoded[:-2].decode("utf-16le", errors="strict")
    except UnicodeDecodeError:
        return {}
    if not text:
        return {}

    start = last_offset + int(region["original_encoded_byte_length"])
    return {
        zero_slots[0]: {
            "original_offset": start,
            "original_encoded_byte_length": len(encoded),
            "original_encoded_sha256": sha256_bytes(encoded),
            "original_span_byte_length": len(encoded),
            "opaque_suffix_size": 0,
            "opaque_suffix_nonzero": False,
            "opaque_suffix_sha256": None,
            "opaque_suffix": b"",
            "text": text,
            "implicit_trailing": True,
            "parent_explicit_offset": last_offset,
        }
    }


def decode_strings(data: bytes, info: TamsInfo) -> list[dict]:
    """Decode every string-table slot, including null, aliased and implicit slots."""
    decoded_by_offset = _decode_unique_string_regions(data, info)
    implicit_by_slot = _detect_implicit_trailing_slots(data, info, decoded_by_offset)

    first_slot_for_offset: dict[int, int] = {}
    items: list[dict] = []
    for index, offset in enumerate(info.string_offsets):
        implicit = implicit_by_slot.get(index)
        if offset == 0 and implicit is None:
            items.append({
                "index": index,
                "present": False,
                "storage": "null",
                "original_offset": 0,
                "original_byte_length": 0,
                "original_encoded_byte_length": 0,
                "original_span_byte_length": 0,
                "original_sha256": None,
                "opaque_suffix_size": 0,
                "opaque_suffix_nonzero": False,
                "opaque_suffix_sha256": None,
                "alias_of": None,
                "text": None,
            })
            continue

        if implicit is not None:
            items.append({
                "index": index,
                "present": True,
                "storage": "implicit_trailing",
                "original_offset": implicit["original_offset"],
                "original_byte_length": implicit["original_encoded_byte_length"],
                "original_encoded_byte_length": implicit["original_encoded_byte_length"],
                "original_span_byte_length": implicit["original_span_byte_length"],
                "original_sha256": implicit["original_encoded_sha256"],
                "opaque_suffix_size": 0,
                "opaque_suffix_nonzero": False,
                "opaque_suffix_sha256": None,
                "alias_of": None,
                "text": implicit["text"],
            })
            continue

        decoded = decoded_by_offset[offset]
        alias_of = first_slot_for_offset.get(offset)
        if alias_of is None:
            first_slot_for_offset[offset] = index
        items.append({
            "index": index,
            "present": True,
            "storage": "offset",
            "original_offset": offset,
            "original_byte_length": decoded["original_encoded_byte_length"],
            "original_encoded_byte_length": decoded["original_encoded_byte_length"],
            "original_span_byte_length": decoded["original_span_byte_length"],
            "original_sha256": decoded["original_encoded_sha256"],
            "opaque_suffix_size": decoded["opaque_suffix_size"],
            "opaque_suffix_nonzero": decoded["opaque_suffix_nonzero"],
            "opaque_suffix_sha256": decoded["opaque_suffix_sha256"],
            "alias_of": alias_of,
            "text": decoded["text"],
        })
    return items

def extract_json(source: Path, output: Path, *, force: bool = False) -> dict:
    if not source.is_file():
        raise TamsError(f"input not found: {source}")
    if output.exists() and not force:
        raise TamsError(f"output exists: {output} (use --force)")
    data = source.read_bytes()
    info = parse_tams(data)
    strings = decode_strings(data, info)
    minimum = align_up(info.table_end, 8)
    first_command = info.first_command_offset
    first_string = info.first_string_offset
    has_references = first_command is not None or first_string is not None
    obj = {
        "tool": "sv_tams_tool",
        "tool_version": TOOL_VERSION,
        "type": JSON_TYPE,
        "template_file": source.name,
        "template_size": len(data),
        "template_sha256": sha256_bytes(data),
        "editable": any(item["present"] for item in strings),
        "header": {
            "version": info.version,
            "command_count": info.command_count,
            "string_count": info.string_count,
            "active_string_count": sum(1 for item in strings if item["present"]),
            "null_string_slot_count": sum(1 for item in strings if not item["present"]),
            "implicit_trailing_string_count": sum(
                1 for item in strings if item.get("storage") == "implicit_trailing"
            ),
            "flags": info.flags,
            "command_data_offset": info.command_data_offset,
            "string_data_offset": info.string_data_offset,
            "table_end": info.table_end,
            "minimum_aligned_command_data_offset": minimum,
            "opaque_header_gap_size": (
                info.command_data_offset - minimum
                if info.command_data_offset and has_references else None
            ),
            "first_command_offset": None,
            "opaque_command_prefix_size": None,
            "first_string_offset": first_string,
            "opaque_string_prefix_size": (
                first_string - info.string_data_offset
                if first_string is not None and info.string_data_offset else None
            ),
        },
        "strings": strings,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return obj

def load_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise TamsError(f"cannot read JSON {path}: {e}") from e
    if obj.get("tool") != "sv_tams_tool" or obj.get("type") != JSON_TYPE:
        raise TamsError(f"unsupported JSON type in {path}")
    return obj


def pack_json(json_path: Path, template_path: Path, output: Path, *, force: bool = False,
              ignore_template_hash: bool = False) -> dict:
    if not template_path.is_file():
        raise TamsError(f"template not found: {template_path}")
    if output.exists() and not force:
        raise TamsError(f"output exists: {output} (use --force)")

    obj = load_json(json_path)
    template = template_path.read_bytes()
    info = parse_tams(template)
    original_slots = decode_strings(template, info)
    explicit_regions = _decode_unique_string_regions(template, info)
    implicit_by_slot = _detect_implicit_trailing_slots(template, info, explicit_regions)

    # Once recognized as an implicit trailing string, its bytes are no longer an
    # opaque suffix belonging to the previous explicit string.
    for implicit in implicit_by_slot.values():
        parent = int(implicit["parent_explicit_offset"])
        explicit_regions[parent] = dict(explicit_regions[parent])
        explicit_regions[parent]["opaque_suffix"] = b""
        explicit_regions[parent]["opaque_suffix_size"] = 0
        explicit_regions[parent]["opaque_suffix_nonzero"] = False
        explicit_regions[parent]["opaque_suffix_sha256"] = None
        explicit_regions[parent]["original_span_byte_length"] = int(
            explicit_regions[parent]["original_encoded_byte_length"]
        )

    region_by_original_offset = dict(explicit_regions)
    for implicit in implicit_by_slot.values():
        region_by_original_offset[int(implicit["original_offset"])] = implicit

    expected_sha = obj.get("template_sha256")
    if not ignore_template_hash and expected_sha and sha256_bytes(template) != expected_sha:
        raise TamsError(
            "template SHA-256 differs from the JSON source; use the matching payload.template.tams "
            "or pass --ignore-template-hash deliberately"
        )

    header = obj.get("header", {})
    checks = {
        "version": info.version,
        "command_count": info.command_count,
        "string_count": info.string_count,
        "flags": info.flags,
        "command_data_offset": info.command_data_offset,
        "string_data_offset": info.string_data_offset,
    }
    for key, actual in checks.items():
        if int(header.get(key, -1)) != actual:
            raise TamsError(
                f"JSON/template mismatch for {key}: JSON={header.get(key)!r}, template={actual}"
            )

    strings = obj.get("strings")
    if not isinstance(strings, list) or len(strings) != info.string_count:
        raise TamsError(f"JSON must contain exactly {info.string_count} string slots")

    prepared: list[dict] = []
    for expected_index, (item, original) in enumerate(zip(strings, original_slots)):
        if not isinstance(item, dict) or int(item.get("index", -1)) != expected_index:
            raise TamsError(f"string index/order mismatch at position {expected_index}")
        original_present = bool(original["present"])
        present = item.get("present", original_present)
        if not isinstance(present, bool) or present != original_present:
            raise TamsError(
                f"string slot {expected_index}: activating or removing slots is unsupported"
            )
        original_storage = str(original.get("storage", "offset" if original_present else "null"))
        storage = str(item.get("storage", original_storage))
        if storage != original_storage:
            raise TamsError(
                f"string slot {expected_index}: changing storage mode from "
                f"{original_storage!r} to {storage!r} is unsupported"
            )
        if not present:
            if item.get("text") not in (None, ""):
                raise TamsError(f"string slot {expected_index}: null slot must not contain text")
            prepared.append({
                "present": False, "storage": "null", "original_offset": 0,
                "text": None, "raw": None,
            })
            continue
        text = item.get("text")
        if not isinstance(text, str):
            raise TamsError(f"string {expected_index}: text must be a JSON string")
        if "\x00" in text:
            raise TamsError(f"string {expected_index}: embedded NUL is unsupported")
        prepared.append({
            "present": True,
            "storage": storage,
            "original_offset": int(original["original_offset"]),
            "text": text,
            "raw": text.encode("utf-16le", errors="strict") + b"\x00\x00",
        })

    alias_texts: dict[int, str] = {}
    for index, item in enumerate(prepared):
        if not item["present"]:
            continue
        original_offset = int(item["original_offset"])
        text = str(item["text"])
        previous = alias_texts.get(original_offset)
        if previous is not None and previous != text:
            raise TamsError(
                f"string slot {index}: aliased slots sharing original offset "
                f"0x{original_offset:X} must keep identical text"
            )
        alias_texts[original_offset] = text

    active = [item for item in prepared if item["present"]]
    if not active:
        rebuilt = template
    else:
        assert info.first_string_offset is not None

        # Build unique physical strings in their original physical order. This
        # is essential for the implicit trailing slot: its table value remains
        # zero even though its bytes physically follow all explicit strings.
        unique_by_offset: dict[int, dict] = {}
        for item in active:
            unique_by_offset.setdefault(int(item["original_offset"]), item)
        ordered_offsets = sorted(unique_by_offset)

        pos = info.first_string_offset
        new_physical_offsets: dict[int, int] = {}
        chunks: list[bytes] = []
        for original_offset in ordered_offsets:
            item = unique_by_offset[original_offset]
            if pos > 0xFFFF:
                raise TamsError(f"string offset 0x{pos:X} exceeds 16-bit TAMS limit")
            new_physical_offsets[original_offset] = pos
            raw = item["raw"]
            assert isinstance(raw, bytes)
            region = region_by_original_offset[original_offset]
            opaque_suffix = region.get("opaque_suffix", b"")
            assert isinstance(opaque_suffix, bytes)
            if item["text"] == region["text"]:
                span_len = int(region["original_span_byte_length"])
                chunk = template[original_offset:original_offset + span_len]
            else:
                if region.get("opaque_suffix_nonzero"):
                    raise TamsError(
                        f"string at original offset 0x{original_offset:X} has "
                        f"{region['opaque_suffix_size']} bytes of unknown nonzero suffix data"
                    )
                chunk = raw + opaque_suffix
            chunks.append(chunk)
            pos += len(chunk)

        if pos > 0x10000:
            raise TamsError(
                f"rebuilt TAMS size 0x{pos:X} exceeds the 16-bit offset address space; "
                "shorten text or split the script"
            )

        new_table_offsets: list[int] = []
        for item in prepared:
            if not item["present"] or item["storage"] == "implicit_trailing":
                new_table_offsets.append(0)
            else:
                new_table_offsets.append(new_physical_offsets[int(item["original_offset"])])

        out = bytearray(template[:info.first_string_offset])
        for index, offset in enumerate(new_table_offsets):
            struct.pack_into("<H", out, 0x10 + index * 2, offset)
        for chunk in chunks:
            out += chunk
        rebuilt = bytes(out)

    rebuilt_info = parse_tams(rebuilt)
    rebuilt_slots = decode_strings(rebuilt, rebuilt_info)
    expected_values = [
        (item["present"], item["storage"], item["text"]) for item in prepared
    ]
    rebuilt_values = [
        (item["present"], item.get("storage"), item["text"]) for item in rebuilt_slots
    ]
    if rebuilt_values != expected_values:
        raise TamsError("internal validation failed: rebuilt string slots differ from JSON")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(rebuilt)
    return {
        "output": str(output),
        "size": len(rebuilt),
        "sha256": sha256_bytes(rebuilt),
        "byte_identical_to_template": rebuilt == template,
        "string_count": sum(1 for item in prepared if item["present"]),
        "string_slot_count": info.string_count,
        "implicit_trailing_string_count": sum(
            1 for item in prepared if item.get("storage") == "implicit_trailing"
        ),
        "opaque_no_text": not active,
    }

def workspace_payloads(workspace: Path) -> list[Path]:
    archives = workspace / "archives"
    if not archives.is_dir():
        raise TamsError(f"workspace has no archives directory: {workspace}")
    paths = sorted(archives.glob("script/scenario/*.cat.d/entries/*/payload.tams"))
    paths += sorted(archives.glob("script/scenario_jp/*.cat.d/entries/*/payload.tams"))
    # de-duplicate while preserving sorted relative paths
    unique = {str(p.relative_to(workspace)): p for p in paths}
    return [unique[k] for k in sorted(unique)]



def scan_workspace(workspace: Path) -> dict:
    payloads = workspace_payloads(workspace)
    if not payloads:
        raise TamsError("no scenario payload.tams files found in workspace")
    results = []
    errors = []
    for payload in payloads:
        rel = str(payload.relative_to(workspace))
        try:
            data = payload.read_bytes()
            info = parse_tams(data)
            strings = decode_strings(data, info)
            regions = _decode_unique_string_regions(data, info)
            implicit_slots = _detect_implicit_trailing_slots(data, info, regions)
            consumed_parent_offsets = {
                int(item["parent_explicit_offset"]) for item in implicit_slots.values()
            }
            special_regions = [
                {
                    "offset": offset,
                    "opaque_suffix_size": region["opaque_suffix_size"],
                    "opaque_suffix_sha256": region["opaque_suffix_sha256"],
                }
                for offset, region in sorted(regions.items())
                if region["opaque_suffix_nonzero"] and offset not in consumed_parent_offsets
            ]
            minimum = align_up(info.table_end, 8)
            active_count = sum(1 for item in strings if item["present"])
            null_count = len(strings) - active_count
            has_references = (
                info.first_command_offset is not None or info.first_string_offset is not None
            )
            header_gap = (
                info.command_data_offset - minimum
                if info.command_data_offset and has_references else None
            )
            command_prefix = None
            string_prefix = (
                info.first_string_offset - info.string_data_offset
                if info.first_string_offset is not None and info.string_data_offset else None
            )
            results.append({
                "payload": rel,
                "size": len(data),
                "sha256": sha256_bytes(data),
                "command_slots": info.command_count,
                "active_command_slots": len(_nonzero_offsets(info.command_offsets)),
                "string_slots": info.string_count,
                "active_strings": active_count,
                "null_string_slots": null_count,
                "implicit_trailing_strings": len(implicit_slots),
                "opaque_no_text": active_count == 0,
                "opaque_header_gap_size": header_gap,
                "opaque_command_prefix_size": command_prefix,
                "opaque_string_prefix_size": string_prefix,
                "special_string_region_count": len(special_regions),
                "special_string_regions": special_regions,
            })
        except (TamsError, OSError, UnicodeError, ValueError) as exc:
            errors.append({"payload": rel, "error": str(exc)})

    layout_counts: dict[str, int] = {}
    for item in results:
        label = (
            f"header={item['opaque_header_gap_size']},"
            f"command={item['opaque_command_prefix_size']},"
            f"string={item['opaque_string_prefix_size']},"
            f"null_slots={item['null_string_slots']},"
            f"implicit={item.get('implicit_trailing_strings', 0)},"
            f"no_text={item['opaque_no_text']}"
        )
        layout_counts[label] = layout_counts.get(label, 0) + 1

    report = {
        "tool": "sv_tams_tool",
        "tool_version": TOOL_VERSION,
        "type": "sv_tams_layout_scan",
        "payload_count": len(payloads),
        "parsed_count": len(results),
        "error_count": len(errors),
        "active_string_count": sum(item["active_strings"] for item in results),
        "null_string_slot_count": sum(item["null_string_slots"] for item in results),
        "implicit_trailing_string_count": sum(
            item.get("implicit_trailing_strings", 0) for item in results
        ),
        "opaque_no_text_payload_count": sum(item["opaque_no_text"] for item in results),
        "special_string_payload_count": sum(1 for item in results if item["special_string_region_count"]),
        "special_string_region_count": sum(item["special_string_region_count"] for item in results),
        "layout_counts": layout_counts,
        "payloads": results,
        "errors": errors,
    }
    (workspace / "TAMS_LAYOUT_SCAN_REPORT.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def extract_workspace(workspace: Path, *, force: bool = False) -> dict:
    payloads = workspace_payloads(workspace)
    if not payloads:
        raise TamsError("no scenario payload.tams files found in workspace")
    results = []
    for payload in payloads:
        template = payload.with_name("payload.template.tams")
        json_path = payload.with_name("payload.json")
        if template.exists():
            if not force:
                raise TamsError(f"template exists: {template} (use --force to regenerate JSON without replacing the template)")
        else:
            shutil.copy2(payload, template)
        if json_path.exists() and not force:
            raise TamsError(f"JSON exists: {json_path} (use --force)")
        # The immutable template is never overwritten by --force. Reset the working
        # payload to that baseline before producing a fresh JSON.
        shutil.copy2(template, payload)
        try:
            obj = extract_json(template, json_path, force=True)
        except TamsError as e:
            raise TamsError(f"{payload.relative_to(workspace)}: {e}") from e
        results.append({
            "payload": str(payload.relative_to(workspace)),
            "template": str(template.relative_to(workspace)),
            "json": str(json_path.relative_to(workspace)),
            "strings": sum(1 for slot in obj["strings"] if slot["present"]),
            "string_slots": len(obj["strings"]),
            "opaque_no_text": not obj["editable"],
            "implicit_trailing_strings": obj["header"].get("implicit_trailing_string_count", 0),
            "sha256": obj["template_sha256"],
        })
        active_count = sum(1 for slot in obj["strings"] if slot["present"])
        status = "opaque/no-text" if not obj["editable"] else f"{active_count} strings"
        print(f"Extracted TAMS text: {payload.relative_to(workspace)} ({status})")
    report = {
        "tool": "sv_tams_tool",
        "tool_version": TOOL_VERSION,
        "type": "sv_tams_workspace",
        "payload_count": len(results),
        "string_count": sum(x["strings"] for x in results),
        "string_slot_count": sum(x["string_slots"] for x in results),
        "opaque_no_text_payload_count": sum(x["opaque_no_text"] for x in results),
        "payloads": results,
    }
    (workspace / "tams_text_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def pack_workspace(workspace: Path) -> dict:
    manifest_path = workspace / "tams_text_manifest.json"
    if not manifest_path.is_file():
        raise TamsError(f"missing {manifest_path}; run extract-tree first")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("tool") != "sv_tams_tool" or manifest.get("type") != "sv_tams_workspace":
        raise TamsError("invalid TAMS workspace manifest")
    results = []
    for item in manifest["payloads"]:
        payload = workspace / item["payload"]
        template = workspace / item["template"]
        json_path = workspace / item["json"]
        try:
            result = pack_json(json_path, template, payload, force=True)
        except TamsError as e:
            raise TamsError(f"{payload.relative_to(workspace)}: {e}") from e
        results.append({
            "payload": item["payload"],
            "size": result["size"],
            "sha256": result["sha256"],
            "byte_identical_to_template": result["byte_identical_to_template"],
            "strings": result["string_count"],
            "string_slots": result["string_slot_count"],
            "opaque_no_text": result["opaque_no_text"],
            "implicit_trailing_strings": result.get("implicit_trailing_string_count", 0),
        })
        print(
            f"Packed TAMS text: {item['payload']} "
            f"({'identical' if result['byte_identical_to_template'] else 'modified'})"
        )
    report = {
        "tool": "sv_tams_tool",
        "tool_version": TOOL_VERSION,
        "type": "sv_tams_pack_report",
        "payload_count": len(results),
        "all_byte_identical": all(x["byte_identical_to_template"] for x in results),
        "payloads": results,
    }
    (workspace / "TAMS_PACK_REPORT.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report



def collect_special_workspace(workspace: Path, output: Path) -> dict:
    report = scan_workspace(workspace)
    special = [item for item in report["payloads"] if item["special_string_region_count"]]
    summary = {
        "tool": "sv_tams_tool",
        "tool_version": TOOL_VERSION,
        "type": "sv_tams_special_string_regions",
        "workspace": str(workspace),
        "payload_count": len(special),
        "region_count": sum(item["special_string_region_count"] for item in special),
        "payloads": special,
    }
    if not special:
        if output.exists():
            output.unlink()
        return summary

    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(
            "SPECIAL_STRING_REGIONS_REPORT.json",
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        )
        scan_report = workspace / "TAMS_LAYOUT_SCAN_REPORT.json"
        if scan_report.is_file():
            zf.write(scan_report, "TAMS_LAYOUT_SCAN_REPORT.json")
        included: set[str] = set()
        for item in special:
            payload = workspace / item["payload"]
            entry_dir = payload.parent
            archive_dir = entry_dir.parent.parent
            candidates = [
                payload,
                entry_dir / "payload.template.tams",
                entry_dir / "payload.json",
                entry_dir / "name_block.bin",
                entry_dir / "pre_name_padding.bin",
                archive_dir / "manifest.json",
                archive_dir / "header_tail.bin",
            ]
            for path in candidates:
                if not path.is_file():
                    continue
                arcname = str(path.relative_to(workspace))
                if arcname in included:
                    continue
                zf.write(path, arcname)
                included.add(arcname)
    return summary

def command_inspect(args: argparse.Namespace) -> int:
    path = Path(args.input)
    data = path.read_bytes()
    info = parse_tams(data)
    strings = decode_strings(data, info)
    active_strings = [item for item in strings if item["present"]]
    minimum = align_up(info.table_end, 8)
    header_gap = info.command_data_offset - minimum if info.command_data_offset else None
    print(f"File: {path}")
    print(f"Size: {len(data)} bytes")
    print(f"SHA-256: {sha256_bytes(data)}")
    print(f"Version: {info.version}")
    print(f"Command slots: {info.command_count}; active: {len(_nonzero_offsets(info.command_offsets))}")
    print(f"String slots: {info.string_count}; active: {len(active_strings)}")
    print(f"Command data offset: 0x{info.command_data_offset:X}")
    print(f"String data offset: 0x{info.string_data_offset:X}")
    print(
        f"Offset-table end: 0x{info.table_end:X}; aligned minimum: 0x{minimum:X}; "
        f"opaque header gap: {header_gap}"
    )
    if info.first_command_offset is None:
        print("First command: none")
    else:
        print(
            f"First command: 0x{info.first_command_offset:X} "
            f"(opaque command prefix: {info.first_command_offset - info.command_data_offset} bytes)"
        )
    if info.first_string_offset is None:
        print("First string: none (opaque/no-text payload)")
    else:
        print(
            f"First string: 0x{info.first_string_offset:X} "
            f"(opaque string prefix: {info.first_string_offset - info.string_data_offset} bytes)"
        )
    for item in strings[:args.limit]:
        if not item["present"]:
            print(f"  {item['index']:04d}: <null slot>")
            continue
        preview = item["text"].replace("\n", "\\n")
        if len(preview) > 120:
            preview = preview[:117] + "..."
        alias = f" alias_of={item['alias_of']}" if item["alias_of"] is not None else ""
        print(f"  {item['index']:04d} @0x{item['original_offset']:04X}{alias}: {preview!r}")
    return 0


def command_extract(args: argparse.Namespace) -> int:
    source = Path(args.input)
    output = Path(args.output) if args.output else source.with_suffix(source.suffix + ".json")
    obj = extract_json(source, output, force=args.force)
    print(f"Extracted {source} -> {output}")
    active = sum(1 for slot in obj["strings"] if slot["present"])
    print(f"String slots: {len(obj['strings'])}; active strings: {active}; SHA-256: {obj['template_sha256']}")
    return 0


def command_pack(args: argparse.Namespace) -> int:
    result = pack_json(
        Path(args.input), Path(args.template), Path(args.output),
        force=args.force, ignore_template_hash=args.ignore_template_hash,
    )
    print(f"Packed {args.input} -> {args.output}")
    print(f"Strings: {result['string_count']}; size: {result['size']}")
    print(f"Byte-identical to template: {'YES' if result['byte_identical_to_template'] else 'NO'}")
    return 0


def command_roundtrip(args: argparse.Namespace) -> int:
    source = Path(args.input)
    work = Path(args.work) if args.work else source.parent / (source.name + ".tams-roundtrip")
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    json_path = work / "payload.json"
    rebuilt = work / source.name
    extract_json(source, json_path, force=True)
    result = pack_json(json_path, source, rebuilt, force=True)
    print(f"Original SHA-256: {sha256_file(source)}")
    print(f"Rebuilt  SHA-256: {sha256_file(rebuilt)}")
    print(f"Byte-identical: {'YES' if result['byte_identical_to_template'] else 'NO'}")
    return 0 if result["byte_identical_to_template"] else 2




def command_collect_special(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace)
    output = Path(args.output) if args.output else workspace / "TAMS_SPECIAL_STRING_REGIONS.zip"
    summary = collect_special_workspace(workspace, output)
    print(f"Special payloads: {summary['payload_count']}; regions: {summary['region_count']}")
    if summary["payload_count"]:
        print(f"Diagnostic bundle: {output}")
    else:
        print("No special string regions found; no bundle created.")
    return 0

def command_scan_tree(args: argparse.Namespace) -> int:
    report = scan_workspace(Path(args.workspace))
    print(f"Payloads scanned: {report['payload_count']}")
    print(f"Parsed: {report['parsed_count']}; errors: {report['error_count']}")
    print(
        f"Special string regions: {report['special_string_region_count']} "
        f"in {report['special_string_payload_count']} payloads"
    )
    for layout, count in sorted(report["layout_counts"].items()):
        print(f"  {layout}: {count}")
    if report["errors"]:
        for item in report["errors"]:
            print(f"ERROR: {item['payload']}: {item['error']}", file=sys.stderr)
        return 2
    return 0

def command_extract_tree(args: argparse.Namespace) -> int:
    report = extract_workspace(Path(args.workspace), force=args.force)
    print(f"Payloads: {report['payload_count']}; strings: {report['string_count']}")
    return 0


def command_pack_tree(args: argparse.Namespace) -> int:
    report = pack_workspace(Path(args.workspace))
    print(f"Payloads: {report['payload_count']}")
    print(f"All byte-identical: {'YES' if report['all_byte_identical'] else 'NO'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Shinovi Versus TAMS v2 text extractor/repacker")
    parser.add_argument("--version", action="version", version=TOOL_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="inspect one TAMS payload")
    p.add_argument("input")
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(func=command_inspect)

    p = sub.add_parser("extract", help="extract one TAMS payload to editable JSON")
    p.add_argument("input")
    p.add_argument("output", nargs="?")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=command_extract)

    p = sub.add_parser("pack", help="rebuild one TAMS payload from JSON and its template")
    p.add_argument("input", help="payload.json")
    p.add_argument("template", help="matching original/template payload.tams")
    p.add_argument("output")
    p.add_argument("--force", action="store_true")
    p.add_argument("--ignore-template-hash", action="store_true")
    p.set_defaults(func=command_pack)

    p = sub.add_parser("roundtrip", help="test one TAMS payload JSON round trip")
    p.add_argument("input")
    p.add_argument("--work")
    p.set_defaults(func=command_roundtrip)


    p = sub.add_parser("collect-special", help="bundle payloads containing nonzero opaque string suffixes")
    p.add_argument("workspace")
    p.add_argument("output", nargs="?")
    p.set_defaults(func=command_collect_special)

    p = sub.add_parser("scan-tree", help="scan every scenario TAMS and report all layout variants/errors")
    p.add_argument("workspace")
    p.set_defaults(func=command_scan_tree)

    p = sub.add_parser("extract-tree", help="create payload.json files for all scenario TAMS in a CAT workspace")
    p.add_argument("workspace")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=command_extract_tree)

    p = sub.add_parser("pack-tree", help="rebuild every payload.tams from payload.json and templates")
    p.add_argument("workspace")
    p.set_defaults(func=command_pack_tree)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except (TamsError, OSError, ValueError, UnicodeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
