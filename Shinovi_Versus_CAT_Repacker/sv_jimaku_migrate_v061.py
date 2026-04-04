#!/usr/bin/env python3
"""Repair v0.6.1 Jimaku ASR assignments without rerunning Qwen.

The v0.6.1 parser associated each Jimaku ID with the event name on the wrong
side of the fixed-width snd.bin record. Existing ASR text is still valid for
its recorded audio signature. This utility remaps records to the correct event
and reuses complete event/audio metadata already present elsewhere in the
translation project. Records whose correct event was never transcribed are
left pending for the normal v0.7.0 ASR runner.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from sv_jimaku_asr import (
    AUDIO_MAPPING_FIELDS,
    TOOL_VERSION,
    clear_audio_mapping,
    iter_jimaku_units,
    jimaku_event_override,
    parse_snd_events,
    save_json,
)

CACHE_MAPPING_FIELDS = tuple(
    field for field in AUDIO_MAPPING_FIELDS
    if field not in ("audio_file", "asr_audio_signature")
)


def die(message: str) -> "NoReturn":
    raise SystemExit(f"ERROR: {message}")


def build_event_cache(
    units: list[tuple[Path, dict[str, Any]]],
) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]]]:
    candidates: dict[str, list[tuple[Path, dict[str, Any]]]] = defaultdict(list)
    for unit_path, unit in units:
        for record in unit["records"]:
            event = record.get("sound_event")
            signature = record.get("audio_signature")
            if isinstance(event, str) and isinstance(signature, str):
                candidates[event].append((unit_path, record))

    cache: dict[str, dict[str, Any]] = {}
    conflicts: dict[str, list[str]] = {}
    compare_fields = CACHE_MAPPING_FIELDS + (
        "jp",
        "jp_source",
        "asr_audio_signature",
        "asr_model",
        "asr_tool_version",
    )
    for event, items in candidates.items():
        fingerprints: dict[str, tuple[Path, dict[str, Any]]] = {}
        for unit_path, record in items:
            payload = {field: record.get(field) for field in compare_fields}
            fingerprint = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            fingerprints.setdefault(fingerprint, (unit_path, record))
        if len(fingerprints) != 1:
            conflicts[event] = sorted(fingerprints)
            continue
        unit_path, record = next(iter(fingerprints.values()))
        cache[event] = {
            "mapping": {
                field: record.get(field)
                for field in CACHE_MAPPING_FIELDS
                if field in record
            },
            "jp": record.get("jp"),
            "jp_source": record.get("jp_source"),
            "asr_audio_signature": record.get("asr_audio_signature"),
            "asr_model": record.get("asr_model"),
            "asr_tool_version": record.get("asr_tool_version"),
            "source_unit": unit_path.name,
            "source_index": record.get("index"),
        }
    return cache, conflicts


def repair(snd_bin: Path, translation_dir: Path, report_path: Path) -> None:
    units = iter_jimaku_units(translation_dir)
    snd_events = parse_snd_events(snd_bin)
    event_cache, event_cache_conflicts = build_event_cache(units)
    if event_cache_conflicts:
        sample = ", ".join(sorted(event_cache_conflicts)[:5])
        die(f"conflicting cached metadata for {len(event_cache_conflicts)} events: {sample}")

    counters: Counter[str] = Counter()
    pending: list[dict[str, Any]] = []

    for unit_path, unit in units:
        for record in unit["records"]:
            old_event = record.get("sound_event")
            old_signature = record.get("asr_audio_signature")
            if not isinstance(old_signature, str):
                old_signature = record.get("audio_signature")
            old_jp = record.get("jp")
            old_jp_source = record.get("jp_source")

            override = jimaku_event_override(unit_path, record)
            event = override or snd_events.get(record["id"])
            already_repaired = (
                record.get("asr_mapping_repaired_by") == TOOL_VERSION
                and old_event == event
                and record.get("asr_status") == "completed"
                and isinstance(record.get("audio_signature"), str)
                and record.get("audio_signature") == record.get("asr_audio_signature")
                and isinstance(record.get("jp"), str)
                and record["jp"].strip()
            )
            if already_repaired:
                record["sound_event_source"] = "section_override" if override else "snd.bin"
                if override:
                    counters["section_event_override"] += 1
                counters["already_repaired"] += 1
                continue

            clear_audio_mapping(record)
            record["sound_event"] = event
            record["sound_event_source"] = "section_override" if override else "snd.bin"
            record.pop("asr_reused_from", None)
            record.pop("asr_mapping_repaired_by", None)
            if override:
                counters["section_event_override"] += 1

            if not event:
                record["asr_status"] = "unmapped_sound_event"
                record["asr_error"] = None
                if (
                    old_jp_source == "qwen3-asr"
                    and isinstance(old_jp, str)
                    and old_jp.strip()
                ):
                    record["jp_previous_asr"] = old_jp
                    record["asr_previous_audio_signature"] = old_signature
                    record["jp"] = None
                    record["jp_source"] = "pending_asr"
                counters["unmapped_sound_event"] += 1
                pending.append({
                    "unit": unit_path.name,
                    "index": record.get("index"),
                    "id_hex": record.get("id_hex"),
                    "event": None,
                    "reason": "unmapped_sound_event",
                })
                continue

            cached = event_cache.get(event)
            manual_jp = (
                old_jp_source not in ("qwen3-asr", "pending_asr")
                and isinstance(old_jp, str)
                and old_jp.strip()
            )
            if cached is None:
                if (
                    old_jp_source == "qwen3-asr"
                    and isinstance(old_jp, str)
                    and old_jp.strip()
                ):
                    record["jp_previous_asr"] = old_jp
                    record["asr_previous_audio_signature"] = old_signature
                elif manual_jp:
                    record["jp"] = old_jp
                    record["jp_source"] = old_jp_source
                else:
                    record["jp"] = None
                    record["jp_source"] = "pending_asr"
                if not manual_jp:
                    record["jp"] = None
                    record["jp_source"] = "pending_asr"
                record["asr_status"] = "pending_mapping"
                record["asr_error"] = None
                counters["pending_mapping"] += 1
                pending.append({
                    "unit": unit_path.name,
                    "index": record.get("index"),
                    "id_hex": record.get("id_hex"),
                    "event": event,
                    "reason": "correct_event_not_in_v061_cache",
                })
                continue

            for field, value in cached["mapping"].items():
                record[field] = value
            signature = record.get("audio_signature")

            if manual_jp:
                record["jp"] = old_jp
                record["jp_source"] = old_jp_source
                record["asr_status"] = "completed"
                record["asr_error"] = None
                counters["manual_jp_preserved"] += 1
            elif (
                cached.get("jp_source") == "qwen3-asr"
                and isinstance(cached.get("jp"), str)
                and cached["jp"].strip()
                and isinstance(signature, str)
            ):
                record["jp"] = cached["jp"].strip()
                record["jp_source"] = "qwen3-asr"
                record["asr_audio_signature"] = signature
                record["asr_model"] = cached.get("asr_model")
                record["asr_tool_version"] = cached.get("asr_tool_version")
                record["asr_status"] = "completed"
                record["asr_error"] = None
                record["asr_mapping_repaired_by"] = TOOL_VERSION
                record["asr_reused_from"] = {
                    "unit": cached.get("source_unit"),
                    "index": cached.get("source_index"),
                    "event": event,
                    "signature": signature,
                }
                if isinstance(old_signature, str) and old_signature != signature:
                    record["asr_previous_audio_signature"] = old_signature
                record.pop("jp_previous_asr", None)
                counters["completed_from_event_cache"] += 1
            else:
                if (
                    old_jp_source == "qwen3-asr"
                    and isinstance(old_jp, str)
                    and old_jp.strip()
                ):
                    record["jp_previous_asr"] = old_jp
                    record["asr_previous_audio_signature"] = old_signature
                record["jp"] = None
                record["jp_source"] = "pending_asr"
                record["asr_status"] = "pending_asr"
                record["asr_error"] = None
                counters["pending_asr"] += 1
                pending.append({
                    "unit": unit_path.name,
                    "index": record.get("index"),
                    "id_hex": record.get("id_hex"),
                    "event": event,
                    "reason": "cached_event_has_no_qwen_text",
                })

            if old_event == event:
                counters["event_unchanged"] += 1
            else:
                counters["event_corrected"] += 1

    for path, unit in units:
        save_json(path, unit)

    final_status: Counter[str] = Counter()
    final_jp: Counter[str] = Counter()
    for _path, unit in units:
        for record in unit["records"]:
            final_status[str(record.get("asr_status") or "unset")] += 1
            if isinstance(record.get("jp"), str) and record["jp"].strip():
                final_jp["jp_present"] += 1
            else:
                final_jp["jp_missing"] += 1

    report = {
        "type": "sv_jimaku_v061_mapping_repair_report",
        "tool_version": TOOL_VERSION,
        "snd_bin": str(snd_bin),
        "translation_dir": str(translation_dir),
        "snd_events": len(snd_events),
        "cached_v061_events": len(event_cache),
        "processing_counts": dict(counters),
        "final_status_counts": dict(final_status),
        "final_jp_counts": dict(final_jp),
        "pending_count": len(pending),
        "pending": pending,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    save_json(report_path, report)
    print(json.dumps(report["processing_counts"], ensure_ascii=False, sort_keys=True))
    print(json.dumps(report["final_status_counts"], ensure_ascii=False, sort_keys=True))
    print(f"Repair report: {report_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snd_bin", type=Path)
    parser.add_argument("translation_dir", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    repair(args.snd_bin.expanduser().resolve(), args.translation_dir.expanduser().resolve(), args.report.expanduser().resolve())


if __name__ == "__main__":
    main()
