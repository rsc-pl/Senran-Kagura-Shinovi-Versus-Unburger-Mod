#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from sv_speaker_context import (
    arc_voice_section_counts,
    extract_inline_dialogue_segments,
    parse_tams_speaker_assignments,
    playable_slot_context,
    record_speakers,
    speaker_context_from_event,
    tams_character_context,
)

TOOL_VERSION = "0.8.0"
FORMAT_VERSION = 2


def die(message: str) -> "NoReturn":
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def load_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        die(f"cannot read JSON {path}: {exc}")
    if not isinstance(data, dict):
        die(f"expected JSON object: {path}")
    return data


def save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_existing_dir(value: str, label: str) -> Path:
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        die(f"{label} is not a directory: {path}")
    return path


def ensure_workspace(workspace: Path) -> None:
    required = [
        workspace / "archives",
        workspace / "tree_manifest.json",
        workspace / "tams_text_manifest.json",
        workspace / "text_unicode_manifest.json",
        workspace / "offset_utf16_manifest.json",
        workspace / "jimaku_manifest.json",
    ]
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        die("workspace is not ready; run extract_all_text.sh first. Missing: " + ", ".join(missing))


def safe_prepare_output(output: Path, workspace: Path, force: bool) -> None:
    output = output.resolve()
    forbidden = {Path("/").resolve(), Path.home().resolve(), workspace.resolve()}
    if output in forbidden or workspace in output.parents:
        die(f"unsafe translation output path: {output}")
    if output.exists():
        if any(output.iterdir()):
            if not force:
                die(f"translation output already exists and is not empty: {output} (use --force)")
            shutil.rmtree(output)
        else:
            output.rmdir()
    output.mkdir(parents=True, exist_ok=False)


def scenario_payloads(base: Path) -> dict[tuple[str, str], Path]:
    result: dict[tuple[str, str], Path] = {}
    for path in sorted(base.glob("*.cat.d/entries/*/payload.json")):
        rel = path.relative_to(base)
        key = (rel.parts[0], rel.parts[2])
        if key in result:
            die(f"duplicate scenario payload key {key}: {path}")
        result[key] = path
    return result


def active_strings(data: dict[str, Any], path: Path) -> list[dict[str, Any]]:
    strings = data.get("strings")
    if strings is None:
        return []
    if not isinstance(strings, list):
        die(f"invalid strings array: {path}")
    return strings


def export_scenario(workspace: Path, output: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    en_base = workspace / "archives/script/scenario"
    jp_base = workspace / "archives/script/scenario_jp"
    en_map = scenario_payloads(en_base)
    jp_map = scenario_payloads(jp_base)
    if set(en_map) != set(jp_map):
        en_only = sorted(set(en_map) - set(jp_map))[:10]
        jp_only = sorted(set(jp_map) - set(en_map))[:10]
        die(f"scenario EN/JP payload mismatch; EN-only={en_only}, JP-only={jp_only}")

    units: list[dict[str, Any]] = []
    stats = {"payload_pairs": 0, "exported_units": 0, "no_text_pairs": 0, "records": 0, "tams_speaker_records": 0, "inline_dialogue_segments": 0}
    for key in sorted(en_map):
        en_path, jp_path = en_map[key], jp_map[key]
        en_data, jp_data = load_json(en_path), load_json(jp_path)
        en_strings, jp_strings = active_strings(en_data, en_path), active_strings(jp_data, jp_path)
        try:
            en_speaker_ids = parse_tams_speaker_assignments(
                en_path.with_name("payload.template.tams"), len(en_strings)
            )
            jp_speaker_ids = parse_tams_speaker_assignments(
                jp_path.with_name("payload.template.tams"), len(jp_strings)
            )
        except (OSError, ValueError) as exc:
            die(f"cannot read scenario speaker metadata for {key}: {exc}")
        if en_speaker_ids != jp_speaker_ids:
            die(f"scenario EN/JP speaker metadata mismatch for {key}")
        stats["payload_pairs"] += 1
        if not en_strings and not jp_strings:
            stats["no_text_pairs"] += 1
            continue
        if len(en_strings) != len(jp_strings):
            die(f"scenario string-count mismatch for {key}: EN={len(en_strings)}, JP={len(jp_strings)}")

        records: list[dict[str, Any]] = []
        for pos, (en_rec, jp_rec) in enumerate(zip(en_strings, jp_strings)):
            en_index = en_rec.get("index")
            jp_index = jp_rec.get("index")
            if en_index != jp_index:
                die(f"scenario index mismatch for {key} at position {pos}: EN={en_index}, JP={jp_index}")
            en_present = bool(en_rec.get("present", True))
            jp_present = bool(jp_rec.get("present", True))
            en_text = en_rec.get("text") if en_present else None
            jp_text = jp_rec.get("text") if jp_present else None
            if en_present and not isinstance(en_text, str):
                die(f"invalid EN text for {key} index {en_index}")
            if jp_present and not isinstance(jp_text, str):
                die(f"invalid JP text for {key} index {jp_index}")
            character_id = en_speaker_ids.get(en_index)
            speaker_context = (
                tams_character_context(character_id)
                if isinstance(character_id, int)
                else None
            )
            dialogue_segments = extract_inline_dialogue_segments(jp_text)
            if speaker_context is not None:
                stats["tams_speaker_records"] += 1
            stats["inline_dialogue_segments"] += len(dialogue_segments)
            records.append({
                "index": en_index,
                "en_present": en_present,
                "jp_present": jp_present,
                "en_storage": en_rec.get("storage"),
                "jp_storage": jp_rec.get("storage"),
                "speaker_context": speaker_context,
                "dialogue_segments": dialogue_segments,
                "speakers": record_speakers(dialogue_segments, speaker_context),
                "jp": jp_text,
                "en_original": en_text,
                "en": en_text,
            })

        cat_dir, entry_dir = key
        rel_out = Path("scenario") / cat_dir.removesuffix(".cat.d") / f"{entry_dir}.json"
        unit = {
            "type": "sv_translation_unit",
            "format_version": FORMAT_VERSION,
            "tool_version": TOOL_VERSION,
            "category": "scenario",
            "source": {
                "en_json": en_path.relative_to(workspace).as_posix(),
                "jp_json": jp_path.relative_to(workspace).as_posix(),
                "en_sha256": sha256_file(en_path),
                "jp_sha256": sha256_file(jp_path),
                "archive": cat_dir.removesuffix(".d"),
                "entry": entry_dir,
            },
            "records": records,
        }
        save_json(output / rel_out, unit)
        units.append({"path": rel_out.as_posix(), "category": "scenario", "records": len(records)})
        stats["exported_units"] += 1
        stats["records"] += len(records)
    return units, stats


def text_unicode_sections(base: Path) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for path in sorted((base / "entries").glob("*.json")):
        if path.name in result:
            die(f"duplicate text_unicode section: {path.name}")
        result[path.name] = path
    return result


def export_text_unicode(workspace: Path, output: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    en_base = workspace / "archives/text/text_unicode.cat.d"
    jp_base = workspace / "archives/text/text_unicode_jp.cat.d"
    en_map, jp_map = text_unicode_sections(en_base), text_unicode_sections(jp_base)
    if set(en_map) != set(jp_map):
        die("text_unicode EN/JP section mismatch")

    units: list[dict[str, Any]] = []
    stats = {"section_pairs": 0, "records": 0}
    for name in sorted(en_map):
        en_path, jp_path = en_map[name], jp_map[name]
        en_data, jp_data = load_json(en_path), load_json(jp_path)
        en_records, jp_records = en_data.get("records"), jp_data.get("records")
        if not isinstance(en_records, list) or not isinstance(jp_records, list):
            die(f"invalid text_unicode records array in section {name}")
        if len(en_records) != len(jp_records):
            die(f"text_unicode record-count mismatch in {name}: EN={len(en_records)}, JP={len(jp_records)}")
        records: list[dict[str, Any]] = []
        for pos, (en_rec, jp_rec) in enumerate(zip(en_records, jp_records)):
            if en_rec.get("index") != jp_rec.get("index") or en_rec.get("id") != jp_rec.get("id"):
                die(f"text_unicode index/ID mismatch in {name} at position {pos}")
            en_text, jp_text = en_rec.get("text"), jp_rec.get("text")
            if not isinstance(en_text, str) or not isinstance(jp_text, str):
                die(f"invalid text_unicode text in {name} at position {pos}")
            records.append({
                "index": en_rec["index"],
                "id": en_rec["id"],
                "jp": jp_text,
                "en_original": en_text,
                "en": en_text,
            })
        rel_out = Path("text_unicode") / name
        unit = {
            "type": "sv_translation_unit",
            "format_version": FORMAT_VERSION,
            "tool_version": TOOL_VERSION,
            "category": "text_unicode",
            "source": {
                "en_json": en_path.relative_to(workspace).as_posix(),
                "jp_json": jp_path.relative_to(workspace).as_posix(),
                "en_sha256": sha256_file(en_path),
                "jp_sha256": sha256_file(jp_path),
                "section": name,
            },
            "records": records,
        }
        save_json(output / rel_out, unit)
        units.append({"path": rel_out.as_posix(), "category": "text_unicode", "records": len(records)})
        stats["section_pairs"] += 1
        stats["records"] += len(records)
    return units, stats



def offset_records(path: Path) -> list[dict[str, Any]]:
    data = load_json(path)
    records = data.get("records")
    if not isinstance(records, list):
        die(f"invalid offset UTF-16 records array: {path}")
    return records


def export_arc_voice(workspace: Path, output: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    en_path = workspace / "archives/script/arcade/arc_voice.cat.d/entries/0022.json"
    jp_path = workspace / "archives/script/arcade_jp/arc_voice.cat.d/entries/0022.json"
    en_records, jp_records = offset_records(en_path), offset_records(jp_path)
    if len(en_records) != len(jp_records):
        die(f"arc_voice EN/JP record mismatch: EN={len(en_records)}, JP={len(jp_records)}")
    try:
        en_counts = arc_voice_section_counts(en_path.parent, len(en_records))
        jp_counts = arc_voice_section_counts(jp_path.parent, len(jp_records))
    except (OSError, ValueError) as exc:
        die(f"cannot read arc_voice speaker metadata: {exc}")
    if en_counts != jp_counts:
        die("arc_voice EN/JP speaker metadata section counts differ")

    slot_for_index: list[tuple[int, int]] = []
    for slot, count in enumerate(en_counts):
        slot_for_index.extend((slot, local_index) for local_index in range(count))

    records = []
    for pos, (en_rec, jp_rec) in enumerate(zip(en_records, jp_records)):
        if en_rec.get("index") != pos or jp_rec.get("index") != pos:
            die(f"arc_voice index mismatch at {pos}")
        en_text, jp_text = en_rec.get("text"), jp_rec.get("text")
        if not isinstance(en_text, str) or not isinstance(jp_text, str):
            die(f"invalid arc_voice text at {pos}")
        character_slot, character_record_index = slot_for_index[pos]
        speaker_context = playable_slot_context(character_slot, "arc_voice_metadata_section")
        records.append({
            "index": pos,
            "arc_voice_section": character_slot,
            "character_record_index": character_record_index,
            "speaker_context": speaker_context,
            "speakers": record_speakers([], speaker_context),
            "jp": jp_text,
            "en_original": en_text,
            "en": en_text,
        })
    rel_out = Path("arc_voice/arc_voice.json")
    unit = {
        "type": "sv_translation_unit", "format_version": FORMAT_VERSION, "tool_version": TOOL_VERSION,
        "category": "arc_voice",
        "source": {
            "en_json": en_path.relative_to(workspace).as_posix(),
            "jp_json": jp_path.relative_to(workspace).as_posix(),
            "speaker_metadata_sections": [f"{index:04d}.bin" for index in range(len(en_counts))],
            "en_sha256": sha256_file(en_path), "jp_sha256": sha256_file(jp_path),
        },
        "records": records,
    }
    save_json(output / rel_out, unit)
    return [{"path": rel_out.as_posix(), "category": "arc_voice", "records": len(records)}], {
        "records": len(records), "units": 1, "speaker_sections": len(en_counts)
    }


def parse_tutorial_map(path: Path) -> list[dict[str, int | None]]:
    import struct
    data = path.read_bytes()
    if len(data) < 8:
        die(f"tutorial map too short: {path}")
    first = struct.unpack_from("<I", data, 0)[0]
    if first % 8 or first > len(data):
        die(f"invalid tutorial map table: {path}")
    groups = [struct.unpack_from("<II", data, i * 8) for i in range(first // 8)]
    rows: list[dict[str, int | None]] = []
    logical = 0
    for group_index, (offset, count) in enumerate(groups):
        if offset + count * 20 > len(data):
            die(f"tutorial map group outside payload: {path}")
        group_rows = [struct.unpack_from("<10H", data, offset + i * 20) for i in range(count)]
        group_title = next((r[1] for r in group_rows if r[1] != 0xFFFF), None)
        for page_index, row in enumerate(group_rows):
            rows.append({
                "logical_index": logical, "group": group_index, "page": page_index,
                "title_index": None if row[1] == 0xFFFF else row[1],
                "context_title_index": group_title,
                "en_body_index": None if row[2] == 0xFFFF else row[2],
            })
            logical += 1
    return rows


def export_tutorial(workspace: Path, output: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    en_title_path = workspace / "archives/script/cmn/tutorial.cat.d/entries/0001.json"
    jp_title_path = workspace / "archives/script/cmn/tutorial_jp.cat.d/entries/0001.json"
    en_body_path = workspace / "archives/script/cmn/tutorial.cat.d/entries/0002.json"
    jp_body_path = workspace / "archives/script/cmn/tutorial_jp.cat.d/entries/0002.json"
    en_map_path = workspace / "archives/script/cmn/tutorial.cat.d/entries/0000.bin"
    jp_map_path = workspace / "archives/script/cmn/tutorial_jp.cat.d/entries/0000.bin"
    map_rows = parse_tutorial_map(en_map_path)
    jp_map_rows = parse_tutorial_map(jp_map_path)
    if len(map_rows) != len(jp_map_rows):
        die(f"tutorial EN/JP logical row mismatch: EN={len(map_rows)}, JP={len(jp_map_rows)}")
    en_titles, jp_titles = offset_records(en_title_path), offset_records(jp_title_path)
    en_bodies, jp_bodies = offset_records(en_body_path), offset_records(jp_body_path)
    if len(en_titles) != len(jp_titles):
        die("tutorial title count mismatch")

    title_records = []
    for index, (en_rec, jp_rec) in enumerate(zip(en_titles, jp_titles)):
        en_text, jp_text = en_rec.get("text"), jp_rec.get("text")
        if not isinstance(en_text, str) or not isinstance(jp_text, str):
            die(f"invalid tutorial title at {index}")
        title_records.append({"index": index, "jp": jp_text, "en_original": en_text, "en": en_text})
    title_rel = Path("tutorial/titles.json")
    save_json(output / title_rel, {
        "type": "sv_translation_unit", "format_version": FORMAT_VERSION, "tool_version": TOOL_VERSION,
        "category": "tutorial_titles",
        "source": {"en_json": en_title_path.relative_to(workspace).as_posix(), "jp_json": jp_title_path.relative_to(workspace).as_posix(), "en_sha256": sha256_file(en_title_path), "jp_sha256": sha256_file(jp_title_path)},
        "records": title_records,
    })

    by_en: dict[int, dict[str, int | None]] = {}
    for row in map_rows:
        idx = row["en_body_index"]
        if idx is not None:
            if idx in by_en:
                die(f"duplicate tutorial EN body mapping for index {idx}")
            by_en[int(idx)] = row
    body_records = []
    for index, en_rec in enumerate(en_bodies):
        en_text = en_rec.get("text")
        if not isinstance(en_text, str):
            die(f"invalid tutorial EN body at {index}")
        row = by_en.get(index)
        jp_index = int(row["logical_index"]) if row is not None else None
        jp_text = jp_bodies[jp_index].get("text") if jp_index is not None and jp_index < len(jp_bodies) else None
        if jp_text is not None and not isinstance(jp_text, str):
            die(f"invalid tutorial JP body at {jp_index}")
        title_index = row.get("context_title_index") if row else None
        context_en = en_titles[int(title_index)]["text"] if title_index is not None and int(title_index) < len(en_titles) else None
        context_jp = jp_titles[int(title_index)]["text"] if title_index is not None and int(title_index) < len(jp_titles) else None
        body_records.append({
            "index": index,
            "logical_index": jp_index,
            "group": row.get("group") if row else None,
            "page": row.get("page") if row else None,
            "context_title_index": title_index,
            "context_title_jp": context_jp,
            "context_title_en": context_en,
            "jp": jp_text,
            "en_original": en_text,
            "en": en_text,
            "mapping": "mapped" if row else "unreferenced_en",
        })
    body_rel = Path("tutorial/body.json")
    save_json(output / body_rel, {
        "type": "sv_translation_unit", "format_version": FORMAT_VERSION, "tool_version": TOOL_VERSION,
        "category": "tutorial_body",
        "source": {"en_json": en_body_path.relative_to(workspace).as_posix(), "jp_json": jp_body_path.relative_to(workspace).as_posix(), "map_bin": en_map_path.relative_to(workspace).as_posix(), "en_sha256": sha256_file(en_body_path), "jp_sha256": sha256_file(jp_body_path)},
        "notes": "JP uses one logical body slot per tutorial map row. EN references 123 of 124 body strings through the map; the remaining EN string is retained as unreferenced_en.",
        "records": body_records,
    })
    units = [
        {"path": title_rel.as_posix(), "category": "tutorial_titles", "records": len(title_records)},
        {"path": body_rel.as_posix(), "category": "tutorial_body", "records": len(body_records)},
    ]
    return units, {"units": 2, "title_records": len(title_records), "body_records": len(body_records), "jp_logical_body_records": len(jp_bodies)}



def jimaku_sections(base: Path) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for path in sorted((base / "entries").glob("[0-9][0-9][0-9][0-9].json")):
        if path.name in result:
            die(f"duplicate JimakuData section: {path.name}")
        result[path.name] = path
    return result


def export_jimaku(workspace: Path, output: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    base = workspace / "archives/text/JimakuData.cat.d"
    sections = jimaku_sections(base)
    if not sections:
        die(f"no JimakuData JSON sections found: {base / 'entries'}")

    units: list[dict[str, Any]] = []
    stats = {"sections": 0, "source_records": 0, "editable_records": 0, "empty_records_skipped": 0}
    for name, source_path in sorted(sections.items()):
        source = load_json(source_path)
        source_records = source.get("records")
        if not isinstance(source_records, list):
            die(f"invalid JimakuData records: {source_path}")
        records: list[dict[str, Any]] = []
        for position, record in enumerate(source_records):
            if not isinstance(record, dict) or record.get("index") != position:
                die(f"invalid JimakuData record index in {source_path}:{position}")
            text = record.get("text")
            record_id = record.get("id")
            if not isinstance(text, str) or not isinstance(record_id, int):
                die(f"invalid JimakuData record in {source_path}:{position}")
            stats["source_records"] += 1
            if not text:
                stats["empty_records_skipped"] += 1
                continue
            records.append({
                "index": position,
                "id": record_id,
                "id_hex": f"0x{record_id:08X}",
                "speaker_context": None,
                "sound_event": None,
                "audio_bank": None,
                "cue_name": None,
                "cue_id": None,
                "subsong": None,
                "jp": None,
                "jp_source": "pending_asr",
                "asr_status": "pending",
                "asr_model": None,
                "asr_error": None,
                "en_original": text,
                "en": text,
            })
        rel_out = Path("jimaku") / name
        unit = {
            "type": "sv_translation_unit",
            "format_version": FORMAT_VERSION,
            "tool_version": TOOL_VERSION,
            "category": "jimaku",
            "source": {
                "en_json": source_path.relative_to(workspace).as_posix(),
                "en_sha256": sha256_file(source_path),
                "section": name,
                "language_pair": "JP-ASR+EN",
            },
            "notes": "JimakuData is always exported. Japanese source fields are populated automatically from matching game audio by 04_run_jimaku_asr.sh; pending records remain visible with asr_status=pending. Empty technical slots are omitted here but retained in the source JSON.",
            "records": records,
        }
        save_json(output / rel_out, unit)
        units.append({"path": rel_out.as_posix(), "category": "jimaku", "records": len(records)})
        stats["sections"] += 1
        stats["editable_records"] += len(records)
    return units, stats


def import_jimaku(workspace: Path, unit_path: Path, unit: dict[str, Any], allow_stale: bool) -> tuple[int, int]:
    source, records = validate_translation_unit(unit, unit_path, "jimaku")
    en_rel = source.get("en_json")
    if not isinstance(en_rel, str):
        die(f"missing JimakuData en_json: {unit_path}")
    en_path = workspace / en_rel
    data = load_json(en_path)
    source_records = data.get("records")
    if not isinstance(source_records, list):
        die(f"invalid JimakuData source records: {en_path}")
    changed = 0
    checked = 0
    seen: set[int] = set()
    for position, translated in enumerate(records):
        if not isinstance(translated, dict):
            die(f"invalid JimakuData translation record: {unit_path}:{position}")
        source_index = translated.get("index")
        record_id = translated.get("id")
        if not isinstance(source_index, int) or source_index < 0 or source_index >= len(source_records):
            die(f"invalid JimakuData source index: {unit_path}:{position}")
        if source_index in seen:
            die(f"duplicate JimakuData source index {source_index}: {unit_path}")
        seen.add(source_index)
        source_record = source_records[source_index]
        if not isinstance(source_record, dict) or source_record.get("index") != source_index or source_record.get("id") != record_id:
            die(f"JimakuData index/ID changed: {unit_path}:{position}")
        current = source_record.get("text")
        original = translated.get("en_original")
        new_text = translated.get("en")
        if not isinstance(current, str) or not isinstance(original, str) or not isinstance(new_text, str):
            die(f"JimakuData text must be a string: {unit_path}:{position}")
        if current != original and not allow_stale:
            die(f"JimakuData workspace changed since export at {unit_path}:{position}; re-export or use --allow-stale")
        if current != new_text:
            source_record["text"] = new_text
            changed += 1
        checked += 1
    if changed:
        save_json(en_path, data)
    return changed, checked

def import_offset_category(workspace: Path, unit_path: Path, unit: dict[str, Any], category: str, allow_stale: bool) -> tuple[int, int]:
    source, records = validate_translation_unit(unit, unit_path, category)
    en_rel = source.get("en_json")
    if not isinstance(en_rel, str):
        die(f"missing {category} en_json: {unit_path}")
    en_path = workspace / en_rel
    src = load_json(en_path)
    src_records = src.get("records")
    if not isinstance(src_records, list) or len(src_records) != len(records):
        die(f"{category} record count changed: {unit_path}")
    changed = 0
    for pos, (src_rec, trans_rec) in enumerate(zip(src_records, records)):
        if not isinstance(trans_rec, dict) or trans_rec.get("index") != src_rec.get("index"):
            die(f"{category} index changed at {unit_path}:{pos}")
        current, original, new_text = src_rec.get("text"), trans_rec.get("en_original"), trans_rec.get("en")
        if not isinstance(original, str) or not isinstance(new_text, str):
            die(f"{category} EN text must be a string at {unit_path}:{pos}")
        if current != original and not allow_stale:
            die(f"{category} workspace changed since export at {unit_path}:{pos}; re-export or use --allow-stale")
        if current != new_text:
            src_rec["text"] = new_text
            changed += 1
    if changed:
        save_json(en_path, src)
    return changed, len(records)

def command_export(args: argparse.Namespace) -> None:
    workspace = resolve_existing_dir(args.workspace, "workspace")
    ensure_workspace(workspace)
    output = Path(args.output).expanduser().resolve()
    safe_prepare_output(output, workspace, args.force)

    scenario_units, scenario_stats = export_scenario(workspace, output)
    text_units, text_stats = export_text_unicode(workspace, output)
    arc_units, arc_stats = export_arc_voice(workspace, output)
    tutorial_units, tutorial_stats = export_tutorial(workspace, output)
    jimaku_units, jimaku_stats = export_jimaku(workspace, output)
    jimaku_stats["status"] = "included_pending_or_completed_asr"
    units = scenario_units + text_units + arc_units + tutorial_units + jimaku_units
    manifest = {
        "type": "sv_translation_project",
        "format_version": FORMAT_VERSION,
        "tool_version": TOOL_VERSION,
        "workspace_hint": workspace.name,
        "units": units,
        "stats": {
            "scenario": scenario_stats,
            "text_unicode": text_stats,
            "arc_voice": arc_stats,
            "tutorial": tutorial_stats,
            "jimaku": jimaku_stats,
            "unit_files": len(units),
            "records": scenario_stats["records"] + text_stats["records"] + arc_stats["records"] + tutorial_stats["title_records"] + tutorial_stats["body_records"] + jimaku_stats.get("editable_records", 0),
        },
    }
    save_json(output / "translation_manifest.json", manifest)
    print(f"Translation project exported: {output}")
    print(f"Scenario units: {scenario_stats['exported_units']} ({scenario_stats['records']} records; {scenario_stats['no_text_pairs']} no-text pairs skipped)")
    print(f"text_unicode sections: {text_stats['section_pairs']} ({text_stats['records']} records)")
    print(f"arc_voice: {arc_stats['records']} records")
    print(f"tutorial: {tutorial_stats['title_records']} titles + {tutorial_stats['body_records']} EN body records")
    print(f"JimakuData: {jimaku_stats['sections']} sections; {jimaku_stats['editable_records']} records included (JP is filled by the audio/ASR pipeline)")
    print(f"Total editable records: {manifest['stats']['records']}")


def validate_translation_unit(unit: dict[str, Any], unit_path: Path, expected_category: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if unit.get("type") != "sv_translation_unit" or unit.get("format_version") != FORMAT_VERSION:
        die(f"unsupported translation unit format: {unit_path}")
    if unit.get("category") != expected_category:
        die(f"translation category mismatch: {unit_path}")
    source = unit.get("source")
    records = unit.get("records")
    if not isinstance(source, dict) or not isinstance(records, list):
        die(f"invalid translation unit: {unit_path}")
    return source, records


def import_scenario(workspace: Path, unit_path: Path, unit: dict[str, Any], allow_stale: bool) -> tuple[int, int]:
    source, records = validate_translation_unit(unit, unit_path, "scenario")
    en_rel = source.get("en_json")
    if not isinstance(en_rel, str):
        die(f"missing scenario en_json: {unit_path}")
    en_path = workspace / en_rel
    if not en_path.is_file():
        die(f"scenario source JSON missing: {en_path}")
    en_data = load_json(en_path)
    strings = active_strings(en_data, en_path)
    if len(strings) != len(records):
        die(f"scenario record count changed: {unit_path}")
    changed = 0
    for pos, (src_rec, trans_rec) in enumerate(zip(strings, records)):
        if not isinstance(trans_rec, dict) or trans_rec.get("index") != src_rec.get("index"):
            die(f"scenario record index changed at {unit_path}:{pos}")
        present = bool(src_rec.get("present", True))
        if bool(trans_rec.get("en_present")) != present:
            die(f"scenario presence metadata changed at {unit_path}:{pos}")
        if not present:
            continue
        current = src_rec.get("text")
        original = trans_rec.get("en_original")
        new_text = trans_rec.get("en")
        if not isinstance(original, str) or not isinstance(new_text, str):
            die(f"scenario EN text must be a string at {unit_path}:{pos}")
        if current != original and not allow_stale:
            die(f"scenario workspace changed since export at {unit_path}:{pos}; re-export or use --allow-stale")
        if current != new_text:
            src_rec["text"] = new_text
            changed += 1
    if changed:
        save_json(en_path, en_data)
    return changed, len(records)


def import_text_unicode(workspace: Path, unit_path: Path, unit: dict[str, Any], allow_stale: bool) -> tuple[int, int]:
    source, records = validate_translation_unit(unit, unit_path, "text_unicode")
    en_rel = source.get("en_json")
    if not isinstance(en_rel, str):
        die(f"missing text_unicode en_json: {unit_path}")
    en_path = workspace / en_rel
    if not en_path.is_file():
        die(f"text_unicode source JSON missing: {en_path}")
    en_data = load_json(en_path)
    src_records = en_data.get("records")
    if not isinstance(src_records, list) or len(src_records) != len(records):
        die(f"text_unicode record count changed: {unit_path}")
    changed = 0
    for pos, (src_rec, trans_rec) in enumerate(zip(src_records, records)):
        if not isinstance(trans_rec, dict):
            die(f"invalid text_unicode translation record at {unit_path}:{pos}")
        if trans_rec.get("index") != src_rec.get("index") or trans_rec.get("id") != src_rec.get("id"):
            die(f"text_unicode index/ID changed at {unit_path}:{pos}")
        current = src_rec.get("text")
        original = trans_rec.get("en_original")
        new_text = trans_rec.get("en")
        if not isinstance(original, str) or not isinstance(new_text, str):
            die(f"text_unicode EN text must be a string at {unit_path}:{pos}")
        if current != original and not allow_stale:
            die(f"text_unicode workspace changed since export at {unit_path}:{pos}; re-export or use --allow-stale")
        if current != new_text:
            src_rec["text"] = new_text
            changed += 1
    if changed:
        save_json(en_path, en_data)
    return changed, len(records)


def command_import(args: argparse.Namespace) -> None:
    workspace = resolve_existing_dir(args.workspace, "workspace")
    ensure_workspace(workspace)
    project = resolve_existing_dir(args.translation_dir, "translation project")
    manifest_path = project / "translation_manifest.json"
    manifest = load_json(manifest_path)
    if manifest.get("type") != "sv_translation_project" or manifest.get("format_version") != FORMAT_VERSION:
        die(f"unsupported translation manifest: {manifest_path}")
    units = manifest.get("units")
    if not isinstance(units, list):
        die(f"invalid unit list: {manifest_path}")

    total_changed = 0
    total_records = 0
    changed_units = 0
    details: list[dict[str, Any]] = []
    for item in units:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            die(f"invalid unit entry in {manifest_path}")
        rel = Path(item["path"])
        if rel.is_absolute() or ".." in rel.parts:
            die(f"unsafe unit path in manifest: {rel}")
        unit_path = project / rel
        unit = load_json(unit_path)
        category = item.get("category")
        if category == "scenario":
            changed, records = import_scenario(workspace, unit_path, unit, args.allow_stale)
        elif category == "text_unicode":
            changed, records = import_text_unicode(workspace, unit_path, unit, args.allow_stale)
        elif category in {"arc_voice", "tutorial_titles", "tutorial_body"}:
            changed, records = import_offset_category(workspace, unit_path, unit, category, args.allow_stale)
        elif category == "jimaku":
            changed, records = import_jimaku(workspace, unit_path, unit, args.allow_stale)
        else:
            die(f"unsupported translation category {category!r}: {unit_path}")
        total_changed += changed
        total_records += records
        if changed:
            changed_units += 1
            details.append({"path": rel.as_posix(), "changed_records": changed})

    report = {
        "type": "sv_translation_import_report",
        "tool_version": TOOL_VERSION,
        "translation_project": str(project),
        "workspace": str(workspace),
        "units_checked": len(units),
        "units_changed": changed_units,
        "records_checked": total_records,
        "records_changed": total_changed,
        "allow_stale": bool(args.allow_stale),
        "changed_units": details,
    }
    save_json(workspace / "SV_TRANSLATION_IMPORT_REPORT.json", report)
    print(f"Translation import complete: {total_changed} changed records in {changed_units} units")
    print(f"Records checked: {total_records}; units checked: {len(units)}")
    print(f"Report: {workspace / 'SV_TRANSLATION_IMPORT_REPORT.json'}")




def record_identity(record: dict[str, Any]) -> tuple[Any, ...]:
    return (
        record.get("index"),
        record.get("id") if "id" in record else None,
        record.get("en_present") if "en_present" in record else None,
    )


def command_carry_over(args: argparse.Namespace) -> None:
    """Carry local edits and generated Jimaku metadata into a fresh export."""
    old_project = resolve_existing_dir(args.old_translation_dir, "old translation project")
    new_project = resolve_existing_dir(args.new_translation_dir, "new translation project")
    old_manifest = load_json(old_project / "translation_manifest.json")
    new_manifest = load_json(new_project / "translation_manifest.json")
    old_units = {
        item["path"]: item
        for item in old_manifest.get("units", [])
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    new_units = new_manifest.get("units")
    if not isinstance(new_units, list):
        die(f"invalid new translation manifest: {new_project / 'translation_manifest.json'}")

    stats = Counter()
    conflicts: list[dict[str, Any]] = []
    for item in new_units:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            die(f"invalid unit entry in new translation manifest: {item!r}")
        rel = item["path"]
        old_item = old_units.get(rel)
        if old_item is None:
            stats["new_units_without_old_match"] += 1
            continue
        old_unit = load_json(old_project / rel)
        new_unit_path = new_project / rel
        new_unit = load_json(new_unit_path)
        old_records = old_unit.get("records")
        new_records = new_unit.get("records")
        if not isinstance(old_records, list) or not isinstance(new_records, list):
            die(f"invalid records while carrying over {rel}")
        old_by_identity = {
            record_identity(record): record
            for record in old_records
            if isinstance(record, dict)
        }
        unit_changed = False
        for new_record in new_records:
            if not isinstance(new_record, dict):
                die(f"invalid new record while carrying over {rel}")
            old_record = old_by_identity.get(record_identity(new_record))
            if old_record is None:
                stats["new_records_without_old_match"] += 1
                continue

            old_original = old_record.get("en_original")
            old_en = old_record.get("en")
            new_original = new_record.get("en_original")
            if (
                isinstance(old_original, str)
                and isinstance(old_en, str)
                and old_en != old_original
            ):
                if new_original == old_original:
                    new_record["en"] = old_en
                    stats["edited_en_records_preserved"] += 1
                    unit_changed = True
                else:
                    conflicts.append({
                        "unit": rel,
                        "identity": record_identity(new_record),
                        "reason": "en_original_changed",
                    })

            if new_unit.get("category") == "jimaku":
                protected = {
                    "index", "id", "id_hex", "speaker_context",
                    "en_original", "en",
                }
                for key, value in old_record.items():
                    if key not in protected:
                        new_record[key] = value
                new_record["speaker_context"] = speaker_context_from_event(
                    new_record.get("sound_event")
                )
                stats["jimaku_records_preserved"] += 1
                unit_changed = True
        if unit_changed:
            save_json(new_unit_path, new_unit)
            stats["units_updated"] += 1

    report = {
        "type": "sv_translation_carry_over_report",
        "tool_version": TOOL_VERSION,
        "old_translation": str(old_project),
        "new_translation": str(new_project),
        "stats": dict(stats),
        "conflicts": conflicts,
    }
    if args.report:
        report_path = Path(args.report).expanduser().resolve()
        save_json(report_path, report)
        print(f"Carry-over report: {report_path}")
    if conflicts and not args.allow_conflicts:
        die(
            f"carry-over found {len(conflicts)} edited EN conflict(s); "
            "review the report or use --allow-conflicts"
        )
    print(
        "Translation carry-over complete: "
        f"{stats['edited_en_records_preserved']} edited EN records and "
        f"{stats['jimaku_records_preserved']} Jimaku metadata records preserved"
    )

def safe_prepare_patch_output(output: Path, source: Path, force: bool) -> None:
    output = output.resolve()
    if output in {Path("/").resolve(), Path.home().resolve(), source.resolve()} or source in output.parents:
        die(f"unsafe patch output path: {output}")
    if output.exists():
        if any(output.iterdir()):
            if not force:
                die(f"patch output already exists and is not empty: {output} (use --force)")
            shutil.rmtree(output)
        else:
            output.rmdir()
    output.mkdir(parents=True, exist_ok=False)


def patch_identity(record: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key in ("index", "id", "en_present"):
        if key in record:
            result[key] = record[key]
    return result


def command_export_patch(args: argparse.Namespace) -> None:
    project = resolve_existing_dir(args.translation_dir, "translation project")
    manifest_path = project / "translation_manifest.json"
    manifest = load_json(manifest_path)
    units = manifest.get("units")
    if manifest.get("type") != "sv_translation_project" or not isinstance(units, list):
        die(f"invalid translation project: {manifest_path}")
    output = Path(args.output).expanduser().resolve()
    safe_prepare_patch_output(output, project, args.force)

    patch_units: list[dict[str, Any]] = []
    changed_records = 0
    for item in units:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            die(f"invalid translation unit entry: {manifest_path}")
        rel = Path(item["path"])
        unit_path = project / rel
        unit = load_json(unit_path)
        records = unit.get("records")
        category = unit.get("category")
        if not isinstance(records, list) or not isinstance(category, str):
            die(f"invalid translation unit: {unit_path}")
        changes: list[dict[str, Any]] = []
        for record in records:
            if not isinstance(record, dict):
                die(f"invalid record in {unit_path}")
            original, current = record.get("en_original"), record.get("en")
            if not isinstance(original, str) or not isinstance(current, str):
                # absent scenario slots do not carry editable strings
                continue
            if current == original:
                continue
            change = patch_identity(record)
            change["en"] = current
            changes.append(change)
        if not changes:
            continue
        patch_rel = Path("units") / rel
        save_json(output / patch_rel, {
            "type": "sv_translation_patch_unit",
            "format_version": FORMAT_VERSION,
            "tool_version": TOOL_VERSION,
            "category": category,
            "target_unit": rel.as_posix(),
            "changes": changes,
        })
        patch_units.append({"path": patch_rel.as_posix(), "target_unit": rel.as_posix(), "category": category, "changes": len(changes)})
        changed_records += len(changes)

    save_json(output / "patch_manifest.json", {
        "type": "sv_translation_patch_set",
        "format_version": FORMAT_VERSION,
        "tool_version": TOOL_VERSION,
        "source_manifest_format": manifest.get("format_version"),
        "units": patch_units,
        "stats": {"changed_units": len(patch_units), "changed_records": changed_records},
    })
    print(f"Patch set exported: {output}")
    print(f"Changed units: {len(patch_units)}; changed records: {changed_records}")


def match_patch_record(records: list[dict[str, Any]], change: dict[str, Any], unit_path: Path) -> dict[str, Any]:
    index = change.get("index")
    if not isinstance(index, int):
        die(f"patch record lacks integer index: {unit_path}")
    matches = [record for record in records if isinstance(record, dict) and record.get("index") == index]
    if len(matches) != 1:
        die(f"patch index {index} is missing or ambiguous: {unit_path}")
    record = matches[0]
    for key in ("id", "en_present"):
        if key in change and record.get(key) != change.get(key):
            die(f"patch identity mismatch for {key} at index {index}: {unit_path}")
    return record


def command_apply_patch(args: argparse.Namespace) -> None:
    project = resolve_existing_dir(args.translation_dir, "translation project")
    patch_dir = resolve_existing_dir(args.patch_dir, "patch set")
    patch_manifest_path = patch_dir / "patch_manifest.json"
    patch_manifest = load_json(patch_manifest_path)
    units = patch_manifest.get("units")
    if patch_manifest.get("type") != "sv_translation_patch_set" or not isinstance(units, list):
        die(f"invalid patch set: {patch_manifest_path}")

    changed = 0
    changed_units = 0
    for item in units:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("target_unit"), str):
            die(f"invalid patch unit entry: {patch_manifest_path}")
        patch_rel, target_rel = Path(item["path"]), Path(item["target_unit"])
        if patch_rel.is_absolute() or target_rel.is_absolute() or ".." in patch_rel.parts or ".." in target_rel.parts:
            die(f"unsafe patch path: {item}")
        patch_unit = load_json(patch_dir / patch_rel)
        target_path = project / target_rel
        target = load_json(target_path)
        if patch_unit.get("category") != target.get("category") or patch_unit.get("target_unit") != target_rel.as_posix():
            die(f"patch target/category mismatch: {patch_rel}")
        changes = patch_unit.get("changes")
        records = target.get("records")
        if not isinstance(changes, list) or not isinstance(records, list):
            die(f"invalid patch or target records: {patch_rel}")
        unit_changed = 0
        for change in changes:
            if not isinstance(change, dict) or not isinstance(change.get("en"), str):
                die(f"invalid patch record: {patch_rel}")
            record = match_patch_record(records, change, target_path)
            if record.get("en") != change["en"]:
                record["en"] = change["en"]
                changed += 1
                unit_changed += 1
        if unit_changed:
            save_json(target_path, target)
            changed_units += 1
    print(f"Patch set applied: {changed} records in {changed_units} units")

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Pair Shinovi Versus EN/JP JSON and import edited EN text")
    sub = parser.add_subparsers(dest="command", required=True)

    export = sub.add_parser("export", help="export paired EN/JP translation JSON")
    export.add_argument("workspace")
    export.add_argument("output")
    export.add_argument("--force", action="store_true")
    export.set_defaults(func=command_export)

    imp = sub.add_parser("import", help="import edited EN fields into workspace JSON")
    imp.add_argument("workspace")
    imp.add_argument("translation_dir")
    imp.add_argument("--allow-stale", action="store_true", help="allow import when workspace EN differs from en_original")
    imp.set_defaults(func=command_import)

    carry = sub.add_parser("carry-over", help="carry edits and generated Jimaku metadata into a fresh export")
    carry.add_argument("old_translation_dir")
    carry.add_argument("new_translation_dir")
    carry.add_argument("--report")
    carry.add_argument("--allow-conflicts", action="store_true")
    carry.set_defaults(func=command_carry_over)

    export_patch = sub.add_parser("export-patch", help="export only changed EN records for a public repository")
    export_patch.add_argument("translation_dir")
    export_patch.add_argument("output")
    export_patch.add_argument("--force", action="store_true")
    export_patch.set_defaults(func=command_export_patch)

    apply_patch = sub.add_parser("apply-patch", help="apply a diff-only patch set to a local full translation project")
    apply_patch.add_argument("translation_dir")
    apply_patch.add_argument("patch_dir")
    apply_patch.set_defaults(func=command_apply_patch)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
