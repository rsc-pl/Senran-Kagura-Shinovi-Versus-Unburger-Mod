#!/usr/bin/env python3
"""Map Shinovi Versus JimakuData to Japanese audio and transcribe with Qwen3-ASR.

The model is instantiated once per run. All pending audio is then processed in
batches, with atomic checkpoints after every batch so interrupted runs resume.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from sv_cri_utf import map_acb_cues
from sv_speaker_context import speaker_context_from_event

TOOL_VERSION = "0.8.0"
SND_NAME_SIZE = 64
SND_RECORD_SIZE = 68

AUDIO_MAPPING_FIELDS = (
    "audio_bank",
    "cue_name",
    "cue_id",
    "streaming",
    "stream_awb_id",
    "memory_awb_id",
    "subsong",
    "audio_container",
    "audio_container_type",
    "audio_signature",
    "asr_audio_signature",
    "audio_file",
)


def die(message: str) -> "NoReturn":
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def load_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        die(f"cannot read JSON {path}: {exc}")
    if not isinstance(value, dict):
        die(f"expected JSON object: {path}")
    return value


def save_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def _decode_snd_record(data: bytes, offset: int) -> tuple[int, str] | None:
    if offset < 0 or offset + SND_RECORD_SIZE > len(data):
        return None
    raw_name = data[offset : offset + SND_NAME_SIZE]
    nul = raw_name.find(b"\x00")
    if nul <= 0 or any(raw_name[nul:]):
        return None
    name_bytes = raw_name[:nul]
    if not all(0x20 <= byte <= 0x7E for byte in name_bytes):
        return None
    try:
        name = name_bytes.decode("ascii")
    except UnicodeDecodeError:
        return None
    event_id = int.from_bytes(
        data[offset + SND_NAME_SIZE : offset + SND_RECORD_SIZE], "little"
    )
    return event_id, name


def parse_snd_event_records(path: Path) -> list[tuple[int, str]]:
    """Read the fixed-width event table stored at the end of snd.bin.

    Retail snd.bin stores each entry as a 64-byte NUL-padded ASCII event name
    followed by its uint32 little-endian ID. The table reaches EOF; walking it
    backwards avoids relying on a game-version-specific header offset.
    """
    data = path.read_bytes()
    records_reversed: list[tuple[int, str]] = []
    offset = len(data) - SND_RECORD_SIZE
    while offset >= 0:
        record = _decode_snd_record(data, offset)
        if record is None:
            break
        records_reversed.append(record)
        offset -= SND_RECORD_SIZE
    records_reversed.reverse()
    if not records_reversed:
        die(f"could not locate fixed-width event table in {path}")
    return records_reversed


def parse_snd_events(path: Path) -> dict[int, str]:
    result: dict[int, str] = {}
    for event_id, name in parse_snd_event_records(path):
        previous = result.get(event_id)
        if previous is not None and previous != name:
            die(
                f"snd.bin ID conflict for 0x{event_id:08X}: "
                f"{previous!r} versus {name!r}"
            )
        result[event_id] = name
    return result


def jimaku_event_override(unit_path: Path, record: dict[str, Any]) -> str | None:
    """Resolve known bad IDs in the retail EN JimakuData section 0042.

    This section contains six reused IDs and seventeen 0xFFFFFFFF IDs. The
    English record order still follows the pl20 system voice groups, so stable
    section/index overrides are safer than pretending those IDs are unique.
    """
    if unit_path.stem != "0042":
        return None
    index = record.get("index")
    if not isinstance(index, int):
        return None
    explicit = {
        120: "system_pl20_sys_08011",  # Mission start
        121: "system_pl20_sys_08012",  # Mission complete
        122: "system_pl20_sys_08014",  # Petal battle call
        123: "system_pl20_sys_08022",  # Final battle call
        124: "system_pl20_sys_08018",  # Match set
        125: "system_pl20_sys_08019",  # Charge
        126: "system_pl20_sys_08020",  # Advantage
        127: "system_pl20_sys_08021",  # No second chance
    }
    if index in explicit:
        return explicit[index]
    if 128 <= index <= 130:
        return f"system_pl20_sys_09{index - 127:03d}"
    # The retail EN section omits pl20_sys_09004 (challenge nearby weaklings).
    # From index 131 onward, advance one additional cue so EN and JP remain aligned.
    if 131 <= index <= 150:
        return f"system_pl20_sys_09{index - 126:03d}"
    if 151 <= index <= 162:
        return f"system_pl20_sys_08{index - 140:03d}"
    return None


def portable_model_id(value: str | None) -> str | None:
    """Return a model identifier without exposing a local filesystem path."""
    if not value:
        return None
    windows_absolute = bool(re.match(r"^[A-Za-z]:[\\/]", value))
    if not os.path.isabs(value) and not windows_absolute:
        return value
    parts = [part for part in re.split(r"[\\/]", value) if part]
    qwen_parts = [part for part in parts if "qwen" in part.lower() and "asr" in part.lower()]
    if qwen_parts:
        return max(qwen_parts, key=len)
    return parts[-1] if parts else "unknown-model"


def clear_audio_mapping(record: dict[str, Any]) -> None:
    for field in AUDIO_MAPPING_FIELDS:
        record.pop(field, None)


def build_asr_signature_cache(
    units: list[tuple[Path, dict[str, Any]]],
) -> tuple[dict[str, dict[str, Any]], dict[str, set[str]]]:
    candidates: dict[str, list[dict[str, Any]]] = defaultdict(list)
    texts: dict[str, set[str]] = defaultdict(set)
    for unit_path, unit in units:
        for record in unit["records"]:
            signature = record.get("asr_audio_signature")
            if not isinstance(signature, str):
                signature = record.get("audio_signature")
            jp = record.get("jp")
            if (
                record.get("jp_source") == "qwen3-asr"
                and isinstance(signature, str)
                and isinstance(jp, str)
                and jp.strip()
            ):
                texts[signature].add(jp.strip())
                candidates[signature].append({
                    "text": jp.strip(),
                    "model": record.get("asr_model"),
                    "tool_version": record.get("asr_tool_version"),
                    "source_unit": unit_path.name,
                    "source_index": record.get("index"),
                })
    conflicts = {signature: values for signature, values in texts.items() if len(values) > 1}
    cache = {
        signature: items[0]
        for signature, items in candidates.items()
        if signature not in conflicts
    }
    return cache, conflicts


def preferred_bank_and_names(event: str) -> tuple[list[str], list[str]]:
    preferred: list[str] = []
    candidates = [event]
    rules = [
        ("system_", "vstr_system"),
        ("act_", "vstr_act"),
        ("v_okaeri_", "menu_v_okaeri"),
        ("ah_", "vstr_AH"),
    ]
    for prefix, bank in rules:
        if event.startswith(prefix):
            preferred.append(bank)
            candidates.append(event[len(prefix) :])
            break
    match = re.match(r"^(pl\d{2})_", event)
    if match:
        preferred.append(match.group(1))
    # Some ACBs retain the event namespace, while others store the cue after
    # the namespace. Keep both and preserve order.
    return list(dict.fromkeys(preferred)), list(dict.fromkeys(candidates))


def discover_acb_files(sound_dir: Path) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for path in sorted(sound_dir.glob("*.acb")):
        result[path.stem] = path
    return result


def parse_sndfile_map(path: Path) -> dict[str, str | None]:
    """Return ACB filename -> external AWB filename (or None for embedded audio)."""
    result: dict[str, str | None] = {}
    if not path.is_file():
        return result
    # Retail CSV ends with a NUL-only row. Ignore malformed/trailing bytes.
    text = path.read_text(encoding="utf-8-sig", errors="ignore").replace("\x00", "")
    for row in csv.reader(text.splitlines()):
        if not row:
            continue
        acb_name = row[0].strip()
        if not acb_name:
            continue
        awb_name = row[1].strip() if len(row) > 1 else ""
        result[acb_name] = None if not awb_name or awb_name.upper() == "NONE" else awb_name
    return result


def _valid_awb_id(value: Any) -> int | None:
    if not isinstance(value, int):
        return None
    if value < 0 or value in (0xFFFF, 0xFFFFFFFF):
        return None
    return value


def resolve_audio_source(
    sound_dir: Path,
    bank: str,
    acb_path: Path,
    waveform: dict[str, Any],
    sndfile_map: dict[str, str | None],
) -> dict[str, Any]:
    """Resolve the real vgmstream input and 1-based subsong for one waveform."""
    streaming = int(waveform.get("streaming") or 0) != 0
    if streaming:
        awb_name = sndfile_map.get(acb_path.name)
        if not awb_name:
            # Known retail naming fallback, retained for installations whose CSV
            # is absent or incomplete.
            fallback = f"{bank}_streamfiles.awb"
            awb_name = fallback if (sound_dir / fallback).is_file() else None
        if not awb_name:
            raise ValueError(f"streaming cue has no external AWB mapping for {acb_path.name}")
        source = sound_dir / awb_name
        awb_id = _valid_awb_id(waveform.get("stream_awb_id"))
        if awb_id is None:
            raise ValueError(f"streaming cue has invalid StreamAwbId: {waveform.get('stream_awb_id')!r}")
        return {
            "source": source,
            "source_type": "external_awb",
            "subsong": awb_id + 1,
            "awb_id": awb_id,
        }

    memory_id = _valid_awb_id(waveform.get("memory_awb_id"))
    if memory_id is None:
        raise ValueError(f"memory cue has invalid MemoryAwbId: {waveform.get('memory_awb_id')!r}")
    return {
        "source": acb_path,
        "source_type": "embedded_acb",
        "subsong": memory_id + 1,
        "awb_id": memory_id,
    }


class AcbIndex:
    def __init__(self, acbs: dict[str, Path]):
        self.acbs = acbs
        self.loaded: dict[str, dict[str, dict[str, Any]]] = {}
        self.failed: dict[str, str] = {}
        self.global_names: dict[str, list[tuple[str, dict[str, Any]]]] | None = None

    def load(self, bank: str) -> dict[str, dict[str, Any]]:
        if bank in self.loaded:
            return self.loaded[bank]
        path = self.acbs.get(bank)
        if path is None:
            return {}
        try:
            cues = map_acb_cues(path)
        except Exception as exc:  # format diagnostics are included in report
            self.failed[bank] = str(exc)
            cues = {}
        self.loaded[bank] = cues
        return cues

    def build_global(self) -> dict[str, list[tuple[str, dict[str, Any]]]]:
        if self.global_names is not None:
            return self.global_names
        result: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
        for bank in self.acbs:
            for name, cue in self.load(bank).items():
                result[name].append((bank, cue))
        self.global_names = result
        return result

    def resolve(self, event: str) -> tuple[str, dict[str, Any]] | None:
        preferred, candidates = preferred_bank_and_names(event)
        for bank in preferred:
            cues = self.load(bank)
            for candidate in candidates:
                if candidate in cues:
                    return bank, cues[candidate]
        global_names = self.build_global()
        hits: list[tuple[str, dict[str, Any]]] = []
        for candidate in candidates:
            hits.extend(global_names.get(candidate, []))
        # Unique global match is safe. Ambiguous aliases stay unresolved.
        unique = {(bank, int(cue.get("cue_index", -1))): (bank, cue) for bank, cue in hits}
        if len(unique) == 1:
            return next(iter(unique.values()))
        return None


def iter_jimaku_units(translation_dir: Path) -> list[tuple[Path, dict[str, Any]]]:
    base = translation_dir / "jimaku"
    if not base.is_dir():
        die(f"Jimaku translation directory not found: {base}; refresh the translation project with v0.6.0+")
    units: list[tuple[Path, dict[str, Any]]] = []
    for path in sorted(base.glob("*.json")):
        unit = load_json(path)
        if unit.get("category") != "jimaku" or not isinstance(unit.get("records"), list):
            die(f"invalid Jimaku translation unit: {path}")
        units.append((path, unit))
    if not units:
        die(f"no Jimaku translation units found: {base}")
    return units


def extract_audio(vgmstream: Path, source: Path, subsong: int, output: Path) -> tuple[bool, str | None]:
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.is_file() and output.stat().st_size > 44:
        return True, None
    tmp = output.with_suffix(".tmp.wav")
    tmp.unlink(missing_ok=True)
    command = [str(vgmstream), "-i", "-s", str(subsong), "-o", str(tmp), str(source)]
    completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if completed.returncode != 0 or not tmp.is_file() or tmp.stat().st_size <= 44:
        tmp.unlink(missing_ok=True)
        return False, completed.stdout[-2000:]
    os.replace(tmp, output)
    return True, None


def text_from_result(result: Any) -> str:
    text = getattr(result, "text", None)
    if text is None and isinstance(result, dict):
        text = result.get("text")
    if not isinstance(text, str):
        raise ValueError(f"Qwen result has no text field: {result!r}")
    return text.strip()


def command_run(args: argparse.Namespace) -> None:
    game_root = Path(args.game_root).expanduser().resolve()
    sound_dir = game_root / "sound"
    if not sound_dir.is_dir():
        die(f"game sound directory not found: {sound_dir}")
    snd_bin = sound_dir / "snd.bin"
    if not snd_bin.is_file():
        die(f"snd.bin not found: {snd_bin}")
    translation_dir = Path(args.translation_dir).expanduser().resolve()
    runtime_work = Path(args.work_dir).expanduser().resolve()
    audio_dir = runtime_work / "audio_v070"
    report_path = Path(args.report).expanduser().resolve() if args.report else runtime_work / "JIMAKU_ASR_REPORT.json"

    units = iter_jimaku_units(translation_dir)
    asr_cache, asr_cache_conflicts = build_asr_signature_cache(units)
    snd_events = parse_snd_events(snd_bin)
    acb_files = discover_acb_files(sound_dir)
    sndfile_map = parse_sndfile_map(sound_dir / "sndfile.csv")
    acb_index = AcbIndex(acb_files)

    counters: Counter[str] = Counter()
    audio_jobs: dict[tuple[str, int], dict[str, Any]] = {}
    record_refs: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)

    for unit_path, unit in units:
        for record in unit["records"]:
            if not isinstance(record, dict) or not isinstance(record.get("id"), int):
                die(f"invalid Jimaku record in {unit_path}")

            old_event = record.get("sound_event")
            old_signature = record.get("asr_audio_signature")
            if not isinstance(old_signature, str):
                old_signature = record.get("audio_signature")
            old_jp = record.get("jp")
            old_jp_source = record.get("jp_source")

            clear_audio_mapping(record)
            record_id = record["id"]
            override = jimaku_event_override(unit_path, record)
            event = override or snd_events.get(record_id)
            record["sound_event"] = event
            record["speaker_context"] = speaker_context_from_event(event)
            record["sound_event_source"] = "section_override" if override else "snd.bin"
            if override:
                counters["section_event_override"] += 1

            def invalidate_unresolved(status: str, counter: str, error: str | None = None) -> None:
                record["asr_status"] = status
                record["asr_error"] = error
                counters[counter] += 1
                if (
                    old_jp_source == "qwen3-asr"
                    and isinstance(old_jp, str)
                    and old_jp.strip()
                ):
                    record["jp_previous_asr"] = old_jp
                    record["asr_previous_audio_signature"] = old_signature
                    record["jp"] = None
                    record["jp_source"] = "pending_asr"
                    counters["stale_asr_invalidated"] += 1

            if not event:
                invalidate_unresolved("unmapped_sound_event", "unmapped_sound_event")
                continue
            resolved = acb_index.resolve(event)
            if not resolved:
                invalidate_unresolved("unmapped_cue", "unmapped_cue")
                continue
            bank, cue = resolved
            waveforms = cue.get("waveforms")
            record["audio_bank"] = bank
            record["cue_name"] = cue.get("cue_name")
            record["cue_id"] = cue.get("cue_id")
            if not isinstance(waveforms, list) or len(waveforms) != 1:
                invalidate_unresolved(
                    "ambiguous_waveform",
                    "ambiguous_waveform",
                    f"expected one waveform, got {len(waveforms) if isinstance(waveforms, list) else 'invalid'}",
                )
                continue
            waveform = waveforms[0]
            record["streaming"] = bool(int(waveform.get("streaming") or 0))
            record["stream_awb_id"] = waveform.get("stream_awb_id")
            record["memory_awb_id"] = waveform.get("memory_awb_id")
            try:
                source_info = resolve_audio_source(
                    sound_dir, bank, acb_files[bank], waveform, sndfile_map
                )
            except ValueError as exc:
                invalidate_unresolved(
                    "audio_source_unresolved", "audio_source_unresolved", str(exc)
                )
                continue
            source = Path(source_info["source"])
            subsong = int(source_info["subsong"])
            signature = f"{source.name}#{subsong}"
            record["subsong"] = subsong
            record["audio_container"] = source.name
            record["audio_container_type"] = source_info["source_type"]
            record["audio_signature"] = signature

            manual_jp = (
                old_jp_source not in ("qwen3-asr", "pending_asr")
                and isinstance(old_jp, str)
                and old_jp.strip()
            )
            exact_existing_qwen = (
                old_jp_source == "qwen3-asr"
                and isinstance(old_jp, str)
                and old_jp.strip()
                and old_signature == signature
            )
            cached = asr_cache.get(signature)

            if manual_jp and not args.force:
                record["jp"] = old_jp
                record["jp_source"] = old_jp_source
                record["asr_status"] = "completed"
                record["asr_error"] = None
                counters["manual_jp_preserved"] += 1
            elif exact_existing_qwen and not args.force:
                record["jp"] = old_jp
                record["jp_source"] = "qwen3-asr"
                record["asr_audio_signature"] = signature
                record["asr_status"] = "completed"
                record["asr_error"] = None
                counters["already_completed"] += 1
            elif cached is not None and not args.force:
                record["jp"] = cached["text"]
                record["jp_source"] = "qwen3-asr"
                record["asr_model"] = cached.get("model")
                record["asr_tool_version"] = cached.get("tool_version")
                record["asr_audio_signature"] = signature
                record["asr_status"] = "completed"
                record["asr_error"] = None
                record["asr_mapping_repaired_by"] = TOOL_VERSION
                record["asr_reused_from"] = {
                    "unit": cached.get("source_unit"),
                    "index": cached.get("source_index"),
                    "signature": signature,
                }
                if isinstance(old_signature, str) and old_signature != signature:
                    record["asr_previous_audio_signature"] = old_signature
                record.pop("jp_previous_asr", None)
                counters["asr_reused_by_signature"] += 1
            else:
                if (
                    old_jp_source == "qwen3-asr"
                    and isinstance(old_jp, str)
                    and old_jp.strip()
                    and old_signature != signature
                ):
                    record["jp_previous_asr"] = old_jp
                    record["asr_previous_audio_signature"] = old_signature
                    counters["stale_asr_invalidated"] += 1
                record["jp"] = None
                record["jp_source"] = "pending_asr"
                record["asr_status"] = "pending_audio"
                record["asr_error"] = None

            key = (str(source), subsong)
            wav = audio_dir / source.stem / f"{subsong:05d}_{cue['cue_name']}.wav"
            audio_jobs.setdefault(key, {
                "bank": bank,
                "subsong": subsong,
                "source": source,
                "source_type": source_info["source_type"],
                "wav": wav,
            })
            record_refs[key].append(record)
            if record.get("asr_status") == "completed" and not args.force:
                continue
            counters["mapped_pending"] += 1

    # Persist mapping immediately. This is useful even in --map-only mode.
    for path, unit in units:
        save_json(path, unit)

    if args.map_only:
        report = {
            "type": "sv_jimaku_asr_report",
            "tool_version": TOOL_VERSION,
            "mode": "map-only",
            "game_root": str(game_root),
            "translation_dir": str(translation_dir),
            "snd_events": len(snd_events),
            "asr_signature_cache": len(asr_cache),
            "asr_signature_conflicts": len(asr_cache_conflicts),
            "acb_files": len(acb_files),
            "audio_jobs": len(audio_jobs),
            "counts": dict(counters),
            "acb_parse_errors": acb_index.failed,
        }
        save_json(report_path, report)
        print(f"Jimaku mapping complete: {report_path}")
        print(json.dumps(report["counts"], ensure_ascii=False, sort_keys=True))
        return

    vgmstream = Path(args.vgmstream).expanduser().resolve()
    if not vgmstream.is_file() or not os.access(vgmstream, os.X_OK):
        die(f"vgmstream-cli is not executable: {vgmstream}")

    pending_keys: list[tuple[str, int]] = []
    extraction_failures: list[dict[str, Any]] = []
    extracted_jobs = 0
    for key, job in audio_jobs.items():
        refs = record_refs[key]
        pending_refs = [
            record
            for record in refs
            if args.force or record.get("asr_status") != "completed"
        ]
        if not pending_refs:
            continue
        ok, error = extract_audio(vgmstream, job["source"], job["subsong"], job["wav"])
        if not ok:
            for record in pending_refs:
                record["asr_status"] = "audio_extract_failed"
                record["asr_error"] = error
            counters["audio_extract_failed"] += len(pending_refs)
            extraction_failures.append({
                "bank": job["bank"],
                "source": str(job["source"]),
                "source_type": job["source_type"],
                "subsong": job["subsong"],
                "record_ids": [record.get("id") for record in pending_refs],
                "error": error,
            })
            continue
        extracted_jobs += 1
        for record in pending_refs:
            record["asr_status"] = "pending_asr"
            record["audio_file"] = str(job["wav"].relative_to(runtime_work))
        pending_keys.append(key)

    for path, unit in units:
        save_json(path, unit)

    if not pending_keys:
        print("No Jimaku records require ASR.")
    else:
        if args.mock_prefix is None:
            try:
                import torch
                from qwen_asr import Qwen3ASRModel
            except Exception as exc:
                die(f"cannot import Qwen3-ASR runtime: {exc}")
            dtype = torch.bfloat16 if args.dtype == "bfloat16" else torch.float16
            print(f"Loading Qwen3-ASR once: {args.model}")
            model = Qwen3ASRModel.from_pretrained(
                args.model,
                dtype=dtype,
                device_map=args.device,
                max_inference_batch_size=args.batch_size,
                max_new_tokens=args.max_new_tokens,
            )
        else:
            model = None

        for batch_start in range(0, len(pending_keys), args.batch_size):
            keys = pending_keys[batch_start : batch_start + args.batch_size]
            paths = [str(audio_jobs[key]["wav"]) for key in keys]
            try:
                if args.mock_prefix is not None:
                    texts = [f"{args.mock_prefix}{batch_start + i:05d}" for i in range(len(keys))]
                else:
                    results = model.transcribe(audio=paths, language=["Japanese"] * len(paths))
                    if len(results) != len(keys):
                        raise RuntimeError(f"Qwen returned {len(results)} results for {len(keys)} files")
                    texts = [text_from_result(result) for result in results]
                for key, text in zip(keys, texts):
                    for record in record_refs[key]:
                        if not args.force and isinstance(record.get("jp"), str) and record["jp"].strip():
                            continue
                        record["jp"] = text
                        record["jp_source"] = "qwen3-asr"
                        record["asr_status"] = "completed"
                        record["asr_model"] = portable_model_id(args.model_id or args.model)
                        record["asr_tool_version"] = TOOL_VERSION
                        record["asr_audio_signature"] = record.get("audio_signature")
                        record["asr_error"] = None
                        counters["completed"] += 1
            except Exception as exc:
                for key in keys:
                    for record in record_refs[key]:
                        if (
                            not args.force
                            and isinstance(record.get("jp"), str)
                            and record["jp"].strip()
                        ):
                            continue
                        record["asr_status"] = "asr_failed"
                        record["asr_error"] = str(exc)
                        counters["asr_failed"] += 1
            # Atomic checkpoint after every model batch.
            for path, unit in units:
                save_json(path, unit)
            print(f"ASR batch {batch_start // args.batch_size + 1}: {min(batch_start + len(keys), len(pending_keys))}/{len(pending_keys)} audio files")

    final_status_counts: Counter[str] = Counter()
    final_jp_counts: Counter[str] = Counter()
    for _path, unit in units:
        for record in unit["records"]:
            final_status_counts[str(record.get("asr_status") or "unset")] += 1
            if isinstance(record.get("jp"), str) and record["jp"].strip():
                final_jp_counts["jp_present"] += 1
            else:
                final_jp_counts["jp_missing"] += 1

    if extraction_failures:
        failure_path = report_path.with_name("JIMAKU_AUDIO_EXTRACT_FAILURES.json")
        save_json(failure_path, {
            "type": "sv_jimaku_audio_extract_failures",
            "tool_version": TOOL_VERSION,
            "failures": extraction_failures,
        })
    else:
        failure_path = None

    report = {
        "type": "sv_jimaku_asr_report",
        "tool_version": TOOL_VERSION,
        "mode": "asr",
        "game_root": str(game_root),
        "translation_dir": str(translation_dir),
        "model": args.model,
        "batch_size": args.batch_size,
        "snd_events": len(snd_events),
        "asr_signature_cache": len(asr_cache),
        "asr_signature_conflicts": len(asr_cache_conflicts),
        "acb_files": len(acb_files),
        "audio_jobs": len(audio_jobs),
        "audio_jobs_extracted": extracted_jobs,
        "audio_jobs_failed": len(extraction_failures),
        "processing_counts": dict(counters),
        "final_status_counts": dict(final_status_counts),
        "final_jp_counts": dict(final_jp_counts),
        "audio_extract_failure_report": str(failure_path) if failure_path else None,
        "acb_parse_errors": acb_index.failed,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    save_json(report_path, report)
    print(f"Jimaku ASR report: {report_path}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Map JimakuData to Japanese audio and batch-transcribe with one Qwen3-ASR model instance")
    parser.add_argument("game_root")
    parser.add_argument("translation_dir")
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--vgmstream")
    parser.add_argument("--model", default="Qwen/Qwen3-ASR-1.7B")
    parser.add_argument("--model-id", help="portable model identifier stored in translation JSON; never a local path")
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--max-new-tokens", type=int, default=256)
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--dtype", choices=["bfloat16", "float16"], default="bfloat16")
    parser.add_argument("--force", action="store_true", help="overwrite existing JP transcriptions")
    parser.add_argument("--map-only", action="store_true")
    parser.add_argument("--report")
    parser.add_argument("--mock-prefix", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.map_only and not args.vgmstream:
        parser.error("--vgmstream is required unless --map-only is used")
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    return args


def main() -> None:
    args = build_parser()
    command_run(args)


if __name__ == "__main__":
    main()
