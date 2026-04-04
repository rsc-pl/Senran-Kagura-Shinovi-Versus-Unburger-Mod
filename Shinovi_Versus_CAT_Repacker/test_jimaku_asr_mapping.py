#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from sv_jimaku_asr import (
    SND_NAME_SIZE,
    build_asr_signature_cache,
    iter_jimaku_units,
    jimaku_event_override,
    parse_snd_event_records,
    parse_snd_events,
)


def encode_record(name: str, event_id: int) -> bytes:
    raw = name.encode("ascii")
    if not raw or len(raw) >= SND_NAME_SIZE:
        raise ValueError(name)
    return raw + b"\x00" * (SND_NAME_SIZE - len(raw)) + event_id.to_bytes(4, "little")


def synthetic_tests() -> None:
    records = [
        (0x100, "act_test_000"),
        (0x200406, "system_pl20_sys_08005"),
        (0x200407, "system_pl20_sys_08006"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        snd = Path(tmp) / "snd.bin"
        snd.write_bytes(b"HEADER!" + b"".join(encode_record(name, event_id) for event_id, name in records))
        assert parse_snd_event_records(snd) == records
        mapping = parse_snd_events(snd)
        assert mapping[0x200406] == "system_pl20_sys_08005"
        assert mapping[0x200407] == "system_pl20_sys_08006"

    unit = Path("0042.json")
    assert jimaku_event_override(unit, {"index": 120}) == "system_pl20_sys_08011"
    assert jimaku_event_override(unit, {"index": 128}) == "system_pl20_sys_09001"
    assert jimaku_event_override(unit, {"index": 130}) == "system_pl20_sys_09003"
    assert jimaku_event_override(unit, {"index": 131}) == "system_pl20_sys_09005"
    assert jimaku_event_override(unit, {"index": 150}) == "system_pl20_sys_09024"
    assert jimaku_event_override(unit, {"index": 151}) == "system_pl20_sys_08011"
    assert jimaku_event_override(unit, {"index": 162}) == "system_pl20_sys_08022"
    assert jimaku_event_override(Path("0041.json"), {"index": 120}) is None

    units = [
        (Path("a.json"), {"records": [{
            "index": 1,
            "jp": "同じ音声",
            "jp_source": "qwen3-asr",
            "asr_audio_signature": "bank.awb#10",
        }]}),
        (Path("b.json"), {"records": [{
            "index": 2,
            "jp": "同じ音声",
            "jp_source": "qwen3-asr",
            "asr_audio_signature": "bank.awb#10",
        }, {
            "index": 3,
            "jp": "競合A",
            "jp_source": "qwen3-asr",
            "asr_audio_signature": "bank.awb#11",
        }, {
            "index": 4,
            "jp": "競合B",
            "jp_source": "qwen3-asr",
            "asr_audio_signature": "bank.awb#11",
        }]})
    ]
    cache, conflicts = build_asr_signature_cache(units)
    assert cache["bank.awb#10"]["text"] == "同じ音声"
    assert "bank.awb#11" not in cache
    assert conflicts["bank.awb#11"] == {"競合A", "競合B"}


def real_project_tests(snd_bin: Path, translation_dir: Path) -> dict[str, int]:
    mapping = parse_snd_events(snd_bin)
    assert len(mapping) >= 15000
    assert mapping[0x00200406] == "system_pl20_sys_08005"
    assert mapping[0x00200407] == "system_pl20_sys_08006"

    units = iter_jimaku_units(translation_dir)
    total = completed = pending = unmapped = 0
    for unit_path, unit in units:
        for record in unit["records"]:
            total += 1
            override = jimaku_event_override(unit_path, record)
            expected_event = override or mapping.get(record["id"])
            assert record.get("sound_event") == expected_event, (
                unit_path.name,
                record.get("index"),
                record.get("sound_event"),
                expected_event,
            )
            status = record.get("asr_status")
            if status == "completed":
                completed += 1
                assert isinstance(record.get("jp"), str) and record["jp"].strip()
                assert record.get("audio_signature") == record.get("asr_audio_signature")
            elif status in ("pending_mapping", "pending_audio", "pending_asr"):
                pending += 1
                assert not record.get("jp")
                assert record.get("asr_audio_signature") is None
            elif status == "unmapped_sound_event":
                unmapped += 1
                assert expected_event is None
            else:
                raise AssertionError((unit_path.name, record.get("index"), status))

    section_42 = json.loads((translation_dir / "jimaku/0042.json").read_text(encoding="utf-8"))
    by_index = {record["index"]: record for record in section_42["records"]}
    assert by_index[114]["jp"] == "ときには立ち止まることも必要だ。"
    assert by_index[120]["jp"] == "任務開始。"
    assert by_index[121]["jp"] == "任務成功。"
    assert by_index[131]["sound_event"] == "system_pl20_sys_09005"
    assert by_index[132]["sound_event"] == "system_pl20_sys_09006"
    assert by_index[149]["sound_event"] == "system_pl20_sys_09023"
    assert by_index[150]["sound_event"] == "system_pl20_sys_09024"
    assert by_index[151]["jp"] == "任務開始。"
    assert by_index[153]["jp"] == "任務失敗。"

    section_43 = json.loads((translation_dir / "jimaku/0043.json").read_text(encoding="utf-8"))
    by_index = {record["index"]: record for record in section_43["records"]}
    assert by_index[3]["jp"] == "続きからだ。"
    assert by_index[4]["jp"] == "忍びの道に終わりはない。"

    return {
        "snd_events": len(mapping),
        "records": total,
        "completed": completed,
        "pending": pending,
        "unmapped": unmapped,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snd-bin", type=Path)
    parser.add_argument("--translation-dir", type=Path)
    args = parser.parse_args()
    synthetic_tests()
    print("Synthetic snd.bin/parser/cache/override tests: PASS")
    if args.snd_bin or args.translation_dir:
        if not args.snd_bin or not args.translation_dir:
            parser.error("--snd-bin and --translation-dir must be used together")
        result = real_project_tests(args.snd_bin.resolve(), args.translation_dir.resolve())
        print("Real project mapping validation: PASS")
        print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
