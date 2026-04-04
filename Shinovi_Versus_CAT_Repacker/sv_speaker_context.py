#!/usr/bin/env python3
"""Speaker/context metadata helpers for Shinovi Versus translation exports.

The module never changes retail text or binary command data. It only exposes
speaker hints already present in TAMS command metadata, inline JP voice tags,
arc_voice section metadata, and Jimaku sound-event names.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Any

TOOL_VERSION = "0.8.0"

# Playable-character slot order shared by arc_voice sections and plXX audio.
PLAYABLE_CHARACTERS: tuple[dict[str, str], ...] = (
    {"key": "asuka", "speaker": "Asuka", "speaker_jp": "飛鳥"},
    {"key": "ikaruga", "speaker": "Ikaruga", "speaker_jp": "斑鳩"},
    {"key": "katsuragi", "speaker": "Katsuragi", "speaker_jp": "葛城"},
    {"key": "yagyuu", "speaker": "Yagyuu", "speaker_jp": "柳生"},
    {"key": "hibari", "speaker": "Hibari", "speaker_jp": "雲雀"},
    {"key": "homura", "speaker": "Homura", "speaker_jp": "焔"},
    {"key": "yomi", "speaker": "Yomi", "speaker_jp": "詠"},
    {"key": "hikage", "speaker": "Hikage", "speaker_jp": "日影"},
    {"key": "mirai", "speaker": "Mirai", "speaker_jp": "未来"},
    {"key": "haruka", "speaker": "Haruka", "speaker_jp": "春花"},
    {"key": "yumi", "speaker": "Yumi", "speaker_jp": "雪泉"},
    {"key": "murakumo", "speaker": "Murakumo", "speaker_jp": "叢"},
    {"key": "yozakura", "speaker": "Yozakura", "speaker_jp": "夜桜"},
    {"key": "shiki", "speaker": "Shiki", "speaker_jp": "四季"},
    {"key": "minori", "speaker": "Minori", "speaker_jp": "美野里"},
    {"key": "miyabi", "speaker": "Miyabi", "speaker_jp": "雅緋"},
    {"key": "murasaki", "speaker": "Murasaki", "speaker_jp": "紫"},
    {"key": "imu", "speaker": "Imu", "speaker_jp": "忌夢"},
    {"key": "ryoubi", "speaker": "Ryoubi", "speaker_jp": "両備"},
    {"key": "ryouna", "speaker": "Ryouna", "speaker_jp": "両奈"},
    {"key": "daidouji", "speaker": "Daidouji", "speaker_jp": "大道寺"},
    {"key": "rin", "speaker": "Rin", "speaker_jp": "凛"},
)

# TAMS opcode-3 IDs verified against the complete retail JP scenario set.
# IDs 24 and 25 are deliberately unresolved because they are reused for
# different special/off-screen scene roles. Unobserved IDs are not guessed.
TAMS_CHARACTER_CONTEXTS: dict[int, dict[str, str]] = {
    **{index: dict(value) for index, value in enumerate(PLAYABLE_CHARACTERS[:22])},
    23: {"key": "kiriya", "speaker": "Kiriya", "speaker_jp": "霧夜"},
    26: {"key": "hanzou", "speaker": "Hanzou", "speaker_jp": "半蔵"},
    28: {"key": "wang_pai", "speaker": "Wang Pai", "speaker_jp": "王牌"},
    29: {"key": "suzune", "speaker": "Suzune", "speaker_jp": "鈴音"},
    30: {"key": "narrator", "speaker": "Narrator", "speaker_jp": "地の文"},
}

# Exact labels occurring after JP inline voice tags. Unknown labels are still
# preserved verbatim as speaker_jp, but are not assigned a guessed romanization.
JP_SPEAKER_LABELS: dict[str, dict[str, str]] = {
    **{value["speaker_jp"]: dict(value) for value in PLAYABLE_CHARACTERS},
    "半蔵": {"key": "hanzou", "speaker": "Hanzou", "speaker_jp": "半蔵"},
    "霧夜": {"key": "kiriya", "speaker": "Kiriya", "speaker_jp": "霧夜"},
    "鈴音": {"key": "suzune", "speaker": "Suzune", "speaker_jp": "鈴音"},
    "黒影": {"key": "kurokage", "speaker": "Kurokage", "speaker_jp": "黒影"},
    "道元": {"key": "dougen", "speaker": "Dougen", "speaker_jp": "道元"},
    "村雨": {"key": "murasame", "speaker": "Murasame", "speaker_jp": "村雨"},
    "旋風": {"key": "tsumuji", "speaker": "Tsumuji", "speaker_jp": "旋風"},
    "南都": {"key": "nanto", "speaker": "Nanto", "speaker_jp": "南都"},
    "望": {"key": "nozomi", "speaker": "Nozomi", "speaker_jp": "望"},
    "王牌": {"key": "wang_pai", "speaker": "Wang Pai", "speaker_jp": "王牌"},
    "葛城父": {"key": "katsuragi_father", "speaker": "Katsuragi's Father", "speaker_jp": "葛城父"},
    "紫父": {"key": "murasaki_father", "speaker": "Murasaki's Father", "speaker_jp": "紫父"},
    "雅緋父": {"key": "miyabi_father", "speaker": "Miyabi's Father", "speaker_jp": "雅緋父"},
    "雅緋母": {"key": "miyabi_mother", "speaker": "Miyabi's Mother", "speaker_jp": "雅緋母"},
    "斑鳩父": {"key": "ikaruga_father", "speaker": "Ikaruga's Father", "speaker_jp": "斑鳩父"},
    "みんな": {"key": "everyone", "speaker": "Everyone", "speaker_jp": "みんな"},
    "10人": {"key": "ten_people", "speaker": "Ten People", "speaker_jp": "10人"},
    "４人": {"key": "four_people", "speaker": "Four People", "speaker_jp": "４人"},
    "4人": {"key": "four_people", "speaker": "Four People", "speaker_jp": "4人"},
    "忍学生１": {"key": "shinobi_student_1", "speaker": "Shinobi Student 1", "speaker_jp": "忍学生１"},
    "忍学生２": {"key": "shinobi_student_2", "speaker": "Shinobi Student 2", "speaker_jp": "忍学生２"},
    "忍学生３": {"key": "shinobi_student_3", "speaker": "Shinobi Student 3", "speaker_jp": "忍学生３"},
    "人": {"key": "people", "speaker": "People", "speaker_jp": "人"},
    "店長": {"key": "store_manager", "speaker": "Store Manager", "speaker_jp": "店長"},
    "店員": {"key": "clerk", "speaker": "Clerk", "speaker_jp": "店員"},
    "上忍": {"key": "jounin", "speaker": "Jounin", "speaker_jp": "上忍"},
    "少女": {"key": "girl", "speaker": "Girl", "speaker_jp": "少女"},
    "極悪忍": {"key": "evil_shinobi", "speaker": "Evil Shinobi", "speaker_jp": "極悪忍"},
    "男の子": {"key": "boy", "speaker": "Boy", "speaker_jp": "男の子"},
    "忍": {"key": "shinobi", "speaker": "Shinobi", "speaker_jp": "忍"},
    "親戚１": {"key": "relative_1", "speaker": "Relative 1", "speaker_jp": "親戚１"},
    "親戚２": {"key": "relative_2", "speaker": "Relative 2", "speaker_jp": "親戚２"},
    "？": {"key": "unknown_speaker", "speaker": "Unknown", "speaker_jp": "？"},
}

VOICE_TAG_RE = re.compile(r"\x07v(\d+)")
PL_SLOT_RE = re.compile(r"(?:^|_)pl(\d{2})(?:_|$)")


def _mapped_context(mapping: dict[str, str] | None) -> dict[str, Any]:
    if mapping is None:
        return {"speaker_key": None, "speaker": None, "speaker_jp": None}
    return {
        "speaker_key": mapping["key"],
        "speaker": mapping["speaker"],
        "speaker_jp": mapping["speaker_jp"],
    }


def playable_slot_context(slot: int, source: str) -> dict[str, Any]:
    mapping = PLAYABLE_CHARACTERS[slot] if 0 <= slot < len(PLAYABLE_CHARACTERS) else None
    result: dict[str, Any] = {
        "character_slot": slot,
        **_mapped_context(mapping),
        "source": source,
        "confidence": "exact" if mapping is not None else "metadata_only",
    }
    return result


def tams_character_context(character_id: int) -> dict[str, Any]:
    mapping = TAMS_CHARACTER_CONTEXTS.get(character_id)
    return {
        "character_id": character_id,
        **_mapped_context(mapping),
        "source": "tams_command_opcode_3",
        "confidence": "exact" if mapping is not None else "metadata_only",
    }


def speaker_context_from_event(event: str | None) -> dict[str, Any] | None:
    if not isinstance(event, str):
        return None
    match = PL_SLOT_RE.search(event)
    if match is None:
        return None
    return playable_slot_context(int(match.group(1)), "jimaku_sound_event")


def _strip_leading_controls(value: str) -> str:
    value = value.lstrip(" \t\r\n\u3000")
    while value.startswith("\x07"):
        value = value[1:]
        # Control payloads between vNNN and a name are ASCII (e.g. exs020,
        # o01.20, s3670031). Consume only ASCII so the JP label survives.
        while value and ord(value[0]) < 128 and value[0] not in "\r\n\t 「」":
            value = value[1:]
        value = value.lstrip(" \t\r\n\u3000")
    return value.strip(" \t\r\n\u3000")


def extract_inline_dialogue_segments(text: str | None) -> list[dict[str, Any]]:
    if not isinstance(text, str) or "\x07v" not in text:
        return []
    segments: list[dict[str, Any]] = []
    for match in VOICE_TAG_RE.finditer(text):
        quote = text.find("「", match.end(), min(len(text), match.end() + 120))
        if quote < 0:
            continue
        raw_label = text[match.end():quote]
        if "\x07v" in raw_label:
            # This voice tag has no speaker label; the quote belongs to a later tag.
            continue
        label = _strip_leading_controls(raw_label)
        if not label or len(label) > 32 or label.isdigit():
            continue
        mapping = JP_SPEAKER_LABELS.get(label)
        segments.append({
            "segment_index": len(segments),
            "voice_id": match.group(1),
            "speaker_key": mapping["key"] if mapping else None,
            "speaker": mapping["speaker"] if mapping else None,
            "speaker_jp": label,
            "source": "inline_jp_voice_tag",
            "confidence": "exact_label" if mapping else "exact_jp_label",
        })
    return segments


def record_speakers(
    segments: list[dict[str, Any]], speaker_context: dict[str, Any] | None
) -> list[str]:
    speakers: list[str] = []
    for segment in segments:
        speaker = segment.get("speaker")
        if isinstance(speaker, str) and speaker not in speakers:
            speakers.append(speaker)
    if not speakers and isinstance(speaker_context, dict):
        speaker = speaker_context.get("speaker")
        if isinstance(speaker, str):
            speakers.append(speaker)
    return speakers


def parse_tams_speaker_assignments(path: Path, string_count: int) -> dict[int, int]:
    """Return string_index -> character_id from absolute opcode-3 commands.

    Other command types remain opaque. The function only accepts command table
    references that safely point to a complete 12-byte [opcode, character_id,
    string_index] record and rejects ambiguous duplicate assignments.
    """
    data = path.read_bytes()
    if len(data) < 0x10 or data[:4] != b"TAMS":
        raise ValueError(f"not a TAMS v2 payload: {path}")
    version, command_count, header_string_count, _flags = struct.unpack_from("<HHHH", data, 4)
    if version != 2:
        raise ValueError(f"unsupported TAMS version {version}: {path}")
    if header_string_count != string_count:
        raise ValueError(
            f"TAMS string-count mismatch for speaker metadata: header={header_string_count}, expected={string_count}: {path}"
        )
    table_pos = 0x10 + header_string_count * 2
    table_end = table_pos + command_count * 2
    if table_end > len(data):
        raise ValueError(f"TAMS command table outside file: {path}")
    offsets = struct.unpack_from(f"<{command_count}H", data, table_pos) if command_count else ()
    result: dict[int, int] = {}
    for offset in offsets:
        if offset == 0 or offset + 12 > len(data):
            continue
        opcode, character_id, string_index = struct.unpack_from("<III", data, offset)
        if opcode != 3 or string_index >= string_count:
            continue
        previous = result.get(string_index)
        if previous is not None and previous != character_id:
            raise ValueError(
                f"ambiguous TAMS speaker assignment for string {string_index}: {previous} vs {character_id}: {path}"
            )
        result[string_index] = character_id
    return result


def arc_voice_section_counts(entries_dir: Path, expected_records: int) -> list[int]:
    counts: list[int] = []
    for section in range(len(PLAYABLE_CHARACTERS)):
        path = entries_dir / f"{section:04d}.bin"
        if not path.is_file() or path.stat().st_size < 4:
            raise ValueError(f"missing arc_voice metadata section: {path}")
        count = struct.unpack_from("<I", path.read_bytes(), 0)[0]
        if count <= 0:
            raise ValueError(f"invalid arc_voice record count {count}: {path}")
        counts.append(count)
    if sum(counts) != expected_records:
        raise ValueError(
            f"arc_voice metadata/text mismatch: section sum={sum(counts)}, text records={expected_records}"
        )
    return counts
