#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import struct
import tempfile
from collections import Counter
from pathlib import Path

from sv_speaker_context import (
    PLAYABLE_CHARACTERS,
    arc_voice_section_counts,
    extract_inline_dialogue_segments,
    parse_tams_speaker_assignments,
    playable_slot_context,
    speaker_context_from_event,
    tams_character_context,
)


def synthetic_tams(character_id: int, string_index: int, string_count: int = 3) -> bytes:
    # Minimal TAMS v2 layout accepted by parse_tams_speaker_assignments.
    header = b"TAMS" + struct.pack("<HHHH", 2, 1, string_count, 0) + b"\x00" * 4
    string_offsets = b"\x00" * (string_count * 2)
    command_offset = len(header) + len(string_offsets) + 2
    command_table = struct.pack("<H", command_offset)
    command = struct.pack("<III", 3, character_id, string_index)
    return header + string_offsets + command_table + command


def synthetic_tests() -> None:
    assert len(PLAYABLE_CHARACTERS) == 22
    assert playable_slot_context(0, "test")["speaker"] == "Asuka"
    assert playable_slot_context(20, "test")["speaker"] == "Daidouji"
    assert playable_slot_context(21, "test")["speaker"] == "Rin"
    assert tams_character_context(23)["speaker"] == "Kiriya"
    assert tams_character_context(24)["speaker"] is None
    assert tams_character_context(25)["speaker"] is None
    assert tams_character_context(30)["speaker"] == "Narrator"

    assert speaker_context_from_event("system_pl20_sys_09005")["speaker"] == "Daidouji"
    assert speaker_context_from_event("act_pl04_act_c_00001")["speaker"] == "Hibari"
    assert speaker_context_from_event("event_without_slot") is None

    text = "\x07v2031668飛鳥「一つ」▽\n\x07v2031815半蔵「二つ」"
    segments = extract_inline_dialogue_segments(text)
    assert [(x["voice_id"], x["speaker"]) for x in segments] == [
        ("2031668", "Asuka"),
        ("2031815", "Hanzou"),
    ]

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "payload.template.tams"
        path.write_bytes(synthetic_tams(2, 1))
        assert parse_tams_speaker_assignments(path, 3) == {1: 2}


def real_project_tests(workspace: Path, translation: Path) -> dict[str, int]:
    manifest = json.loads((translation / "translation_manifest.json").read_text(encoding="utf-8"))
    assert manifest.get("format_version") == 2
    assert manifest.get("tool_version") == "0.8.0"

    stats: Counter[str] = Counter()
    unresolved_inline_labels: Counter[str] = Counter()
    for item in manifest["units"]:
        unit = json.loads((translation / item["path"]).read_text(encoding="utf-8"))
        category = unit["category"]
        records = unit["records"]
        stats[f"{category}_records"] += len(records)
        if category == "scenario":
            for record in records:
                context = record.get("speaker_context")
                assert isinstance(context, dict)
                stats["scenario_contexts"] += 1
                for segment in record.get("dialogue_segments", []):
                    stats["inline_segments"] += 1
                    if segment.get("speaker") is None:
                        unresolved_inline_labels[str(segment.get("speaker_jp"))] += 1
        elif category == "arc_voice":
            for record in records:
                context = record.get("speaker_context")
                assert isinstance(context, dict) and context.get("confidence") == "exact"
                assert record.get("arc_voice_section") == context.get("character_slot")
                stats["arc_contexts"] += 1
        elif category == "jimaku":
            for record in records:
                if record.get("sound_event"):
                    expected = speaker_context_from_event(record.get("sound_event"))
                    assert record.get("speaker_context") == expected
                    if expected is not None:
                        stats["jimaku_contexts"] += 1

    assert stats["scenario_records"] == 7054
    assert stats["scenario_contexts"] == 7054
    assert stats["inline_segments"] == 1276
    assert not unresolved_inline_labels, unresolved_inline_labels
    assert stats["arc_voice_records"] == 1180
    assert stats["arc_contexts"] == 1180
    assert stats["jimaku_records"] == 4922

    entries = workspace / "archives/script/arcade_jp/arc_voice.cat.d/entries"
    counts = arc_voice_section_counts(entries, 1180)
    assert counts == [49, 47, 50, 51, 52, 59, 52, 54, 47, 59, 59, 49, 44, 55, 51, 53, 47, 59, 46, 48, 77, 72]
    stats["arc_sections"] = len(counts)
    return dict(stats)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--translation-dir", type=Path)
    args = parser.parse_args()

    synthetic_tests()
    print("Synthetic speaker-context tests: PASS")
    if args.workspace or args.translation_dir:
        if not args.workspace or not args.translation_dir:
            parser.error("--workspace and --translation-dir must be used together")
        result = real_project_tests(args.workspace.resolve(), args.translation_dir.resolve())
        print("Real project speaker-context validation: PASS")
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
