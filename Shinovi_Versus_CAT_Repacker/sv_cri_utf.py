#!/usr/bin/env python3
"""Minimal read-only CRI @UTF/ACB parser used by the Jimaku audio mapper.

This code intentionally reads metadata only. Audio decoding is delegated to
vgmstream-cli, which remains outside the repository/runtime source tree.
"""
from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path
from typing import Any


def _u16(data: bytes, offset: int) -> int:
    return struct.unpack_from(">H", data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from(">I", data, offset)[0]


def _u64(data: bytes, offset: int) -> int:
    return struct.unpack_from(">Q", data, offset)[0]


def _cstr(data: bytes, offset: int) -> str:
    end = data.find(b"\0", offset)
    if end < 0:
        end = len(data)
    return data[offset:end].decode("utf-8", errors="replace")


def parse_utf(data: bytes, start: int = 0) -> dict[str, Any]:
    if data[start : start + 4] != b"@UTF":
        raise ValueError(f"missing @UTF magic at 0x{start:X}")
    if start + 0x20 > len(data):
        raise ValueError("truncated @UTF header")

    base = start + 8
    table_size = _u32(data, start + 4)
    rows_raw = _u32(data, start + 8)
    # Some retail ACBs use high bits for internal flags. The low 16 bits still
    # contain the row offset used by CRI UTF readers for these files.
    rows_offset = base + (rows_raw & 0xFFFF)
    strings_offset = base + _u32(data, start + 12)
    data_offset = base + _u32(data, start + 16)
    table_name_offset = _u32(data, start + 20)
    column_count = _u16(data, start + 24)
    row_length = _u16(data, start + 26)
    row_count = _u32(data, start + 28)

    if not (start <= rows_offset <= len(data)):
        raise ValueError("invalid @UTF row offset")
    if not (start <= strings_offset <= len(data)):
        raise ValueError("invalid @UTF string offset")
    if not (start <= data_offset <= len(data)):
        raise ValueError("invalid @UTF data offset")

    position = start + 32
    columns: list[tuple[str, int, int, Any]] = []

    def read_value(value_type: int, pos: int) -> tuple[Any, int]:
        if value_type in (0x0, 0x1):
            return data[pos], pos + 1
        if value_type in (0x2, 0x3):
            return _u16(data, pos), pos + 2
        if value_type in (0x4, 0x5):
            return _u32(data, pos), pos + 4
        if value_type in (0x6, 0x7):
            return _u64(data, pos), pos + 8
        if value_type == 0x8:
            return struct.unpack_from(">f", data, pos)[0], pos + 4
        if value_type == 0xA:
            return _cstr(data, strings_offset + _u32(data, pos)), pos + 4
        if value_type == 0xB:
            relative = _u32(data, pos)
            size = _u32(data, pos + 4)
            begin = data_offset + relative
            end = begin + size
            if begin < 0 or end > len(data):
                raise ValueError("invalid @UTF data blob")
            return {
                "offset": relative,
                "size": size,
                "data": data[begin:end],
            }, pos + 8
        raise ValueError(f"unsupported @UTF type 0x{value_type:X}")

    for _ in range(column_count):
        flag = data[position]
        position += 1
        name = _cstr(data, strings_offset + _u32(data, position))
        position += 4
        storage = flag & 0xF0
        value_type = flag & 0x0F
        constant = None
        if storage == 0x30:
            constant, position = read_value(value_type, position)
        elif storage not in (0x10, 0x50):
            raise ValueError(f"unsupported @UTF storage 0x{storage:X} for {name}")
        columns.append((name, storage, value_type, constant))

    rows: list[dict[str, Any]] = []
    for row_index in range(row_count):
        row_position = rows_offset + row_index * row_length
        if row_position + row_length > len(data):
            raise ValueError("truncated @UTF row data")
        row: dict[str, Any] = {}
        cursor = row_position
        for name, storage, value_type, constant in columns:
            if storage == 0x10:
                value = 0
            elif storage == 0x30:
                value = constant
            else:
                value, cursor = read_value(value_type, cursor)
            row[name] = value
        rows.append(row)

    return {
        "name": _cstr(data, strings_offset + table_name_offset),
        "rows": rows,
        "columns": [name for name, *_ in columns],
        "start": start,
        "table_size": table_size,
    }


def nested_rows(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, dict) or not isinstance(value.get("data"), bytes):
        raise ValueError("expected nested @UTF data blob")
    blob = value["data"]
    if not blob:
        return []
    return parse_utf(blob)["rows"]


def _u16be_list(data: bytes) -> list[int]:
    return [int.from_bytes(data[i : i + 2], "big") for i in range(0, len(data) - 1, 2)]


def _command_reference(data: bytes) -> tuple[int, int] | None:
    """Return the first observed 0x07D0 reference (type, index)."""
    position = 0
    while position + 4 <= len(data):
        opcode = int.from_bytes(data[position : position + 2], "big")
        length = int.from_bytes(data[position + 2 : position + 4], "little")
        position += 4
        if length < 0 or position + length > len(data):
            return None
        payload = data[position : position + length]
        position += length
        if opcode == 0 and length == 0:
            break
        if opcode == 0x07D0 and len(payload) >= 3:
            return payload[0], int.from_bytes(payload[1:3], "big")
    return None


def map_acb_cues(path: Path) -> dict[str, dict[str, Any]]:
    raw = path.read_bytes()
    root_rows = parse_utf(raw)["rows"]
    if not root_rows:
        raise ValueError(f"empty ACB root table: {path}")
    root = root_rows[0]
    required = [
        "CueTable",
        "CueNameTable",
        "WaveformTable",
        "SynthTable",
        "CommandTable",
        "TrackTable",
        "SequenceTable",
    ]
    missing = [key for key in required if key not in root]
    if missing:
        raise ValueError(f"ACB lacks required metadata tables {missing}: {path}")

    tables = {key: nested_rows(root[key]) for key in required}

    def waveform_indices(reference_type: int, index: int, depth: int = 0) -> list[int]:
        if depth > 12:
            return []
        if reference_type == 1:  # waveform
            return [index]
        if reference_type == 2:  # synth
            if index >= len(tables["SynthTable"]):
                return []
            blob = tables["SynthTable"][index].get("ReferenceItems")
            if not isinstance(blob, dict) or not isinstance(blob.get("data"), bytes):
                return []
            data = blob["data"]
            result: list[int] = []
            for pos in range(0, len(data) - 3, 4):
                child_type = int.from_bytes(data[pos : pos + 2], "big")
                child_index = int.from_bytes(data[pos + 2 : pos + 4], "big")
                result.extend(waveform_indices(child_type, child_index, depth + 1))
            return result
        if reference_type == 3:  # sequence
            if index >= len(tables["SequenceTable"]):
                return []
            sequence = tables["SequenceTable"][index]
            track_blob = sequence.get("TrackIndex")
            if not isinstance(track_blob, dict) or not isinstance(track_blob.get("data"), bytes):
                return []
            tracks = _u16be_list(track_blob["data"])
            count = int(sequence.get("NumTracks", len(tracks)))
            result: list[int] = []
            for track_index in tracks[:count]:
                if track_index >= len(tables["TrackTable"]):
                    continue
                event_index = int(tables["TrackTable"][track_index].get("EventIndex", -1))
                if event_index < 0 or event_index >= len(tables["CommandTable"]):
                    continue
                command = tables["CommandTable"][event_index].get("Command")
                if not isinstance(command, dict) or not isinstance(command.get("data"), bytes):
                    continue
                reference = _command_reference(command["data"])
                if reference:
                    result.extend(waveform_indices(reference[0], reference[1], depth + 1))
            return result
        return []

    cue_table = tables["CueTable"]
    waveform_table = tables["WaveformTable"]
    result: dict[str, dict[str, Any]] = {}
    for cue_position, cue_name_row in enumerate(tables["CueNameTable"]):
        name = cue_name_row.get("CueName")
        cue_index = int(cue_name_row.get("CueIndex", -1))
        if not isinstance(name, str) or cue_index < 0 or cue_index >= len(cue_table):
            continue
        cue = cue_table[cue_index]
        indices = waveform_indices(int(cue.get("ReferenceType", -1)), int(cue.get("ReferenceIndex", -1)))
        # Keep stable order while removing aliases/duplicates.
        indices = list(dict.fromkeys(indices))
        waveforms: list[dict[str, Any]] = []
        for waveform_index in indices:
            if waveform_index < 0 or waveform_index >= len(waveform_table):
                continue
            waveform = waveform_table[waveform_index]
            waveforms.append({
                "waveform_index": waveform_index,
                # These are CRI AWB entry IDs, not ACB waveform-table indices.
                # The concrete source container/subsong is selected later:
                #   Streaming != 0 -> external AWB, StreamAwbId + 1
                #   Streaming == 0 -> embedded ACB AWB, MemoryAwbId + 1
                "stream_awb_id": waveform.get("StreamAwbId"),
                "memory_awb_id": waveform.get("MemoryAwbId"),
                "streaming": waveform.get("Streaming"),
            })
        result[name] = {
            "cue_name": name,
            "cue_position": cue_position,
            "cue_index": cue_index,
            "cue_id": cue.get("CueId"),
            "waveforms": waveforms,
        }
    return result


def command_dump(args: argparse.Namespace) -> None:
    cues = map_acb_cues(Path(args.acb).expanduser().resolve())
    payload = {"type": "sv_acb_cue_map", "acb": str(Path(args.acb)), "cues": cues}
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=lambda value: value.hex() if isinstance(value, bytes) else str(value)))


def main() -> None:
    parser = argparse.ArgumentParser(description="Read CRI ACB cue metadata used by Shinovi Versus")
    parser.add_argument("acb")
    parser.set_defaults(func=command_dump)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
