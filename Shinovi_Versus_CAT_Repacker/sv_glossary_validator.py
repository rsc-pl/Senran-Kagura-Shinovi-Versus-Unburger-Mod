#!/usr/bin/env python3
"""Validate glossary-link controls in translator-facing scenario JSON files.

Glossary links use an inline control of the form ``\x07yIIInNN``:

- ``III`` is the glossary entry ID;
- ``NN`` is the exact number of following visible characters covered by the link.

A stale length can leave the last letter unlinked, cover punctuation or the next
control, or make the engine render a linked phrase twice when a newline falls
inside the span. This validator rejects those states before a local build.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TAG_RE = re.compile(r"\x07y(?P<gid>\d{3})n(?P<length>\d{2})")
ANY_GLOSSARY_PREFIX_RE = re.compile(r"\x07y")

# Accepted visible surfaces for each production glossary entry. Case is ignored.
# Split entries are intentional: retail scenario strings sometimes place one
# glossary term over two independently linked line segments.
ALIASES: dict[str, set[str]] = {
    "000": {"Academy", "Hanzou", "Hanzou Academy", "Hanzou National", "Hanzou National Academy", "National Academy"},
    "001": {"Academy", "Clandestine Girls' Academy", "Hebijo", "Hebijo Academy", "Hebijo Clandestine Girls'", "Hebijo Clandestine Girls' Academy"},
    "002": {"Academy", "Gessen", "Gessen Academy", "Gessen Girls'", "Gessen Girls' Academy", "Girls' Academy"},
    "003": {"Crimson Squad", "Homura", "Homura Crimson", "Homura Crimson Squad", "Squad"},
    "004": {"Shinobi Course"},
    "005": {"shinobi student", "shinobi students", "students"},
    "006": {"shinobi school", "shinobi schools"},
    "007": {"Battle Royale", "Royale", "Shinobi", "Shinobi Battle", "Shinobi Battle Royale"},
    "008": {"barriers", "shinobi", "Shinobi Barrier", "shinobi barrier", "shinobi barriers"},
    "009": {"good", "good shinobi", "good shinobi students", "shinobi"},
    "010": {"evil", "evil shinobi", "shinobi"},
    "011": {"Youma"},
    "012": {"Kagura"},
    "013": {"Hanzou"},
    "014": {"Grandpa Kurokage", "Kurokage", "Kurokage's", "Kurokage-sama"},
    "015": {"Pai", "Wang", "Wang Pai"},
    "016": {"Art", "Secret Ninja Art", "Ultimate", "Ultimate Secret Ninja", "Ultimate Secret Ninja Art"},
    "017": {"Mystic Eye"},
    "018": {"Kagan"},
    "019": {"Forbidden Ninja Art"},
    "020": {"Blood Riot"},
    "021": {"Blood", "Blood Reverse", "Reverse"},
    "022": {"Power of Calamity"},
    "023": {"Inyou Uragasane"},
    "024": {"nukenin"},
    "025": {"Surume"},
    "026": {"isobeyaki"},
    "027": {"kamaboko"},
    "028": {"wakizashi"},
    "029": {"senbei"},
    "030": {"Genin"},
    "031": {"Chuunin"},
    "032": {"Jounin"},
    "033": {"Onmitsu"},
    "034": {"Tokujounin"},
    "035": {"Saijounin"},
    "036": {"Tenjounin"},
    "037": {"Gokujounin"},
    "038": {"irori"},
    "039": {"aburaage"},
    "040": {"Otedama"},
    "041": {"hanaichimonme"},
    "042": {"arajiru"},
    "043": {"Futomaki"},
    "044": {"Nigiri"},
    "045": {"Mochi"},
    "046": {"Daifuku"},
    "047": {"Zaibatsu"},
    "048": {"Sengoku"},
    "049": {"Kunai"},
    "050": {"Shuriken"},
    "051": {"Ninjutsu"},
    "052": {"Naginata"},
    "053": {"Sarashi"},
    "054": {"Tsundere"},
    "055": {"Gap Moe"},
    "056": {"Gyaru"},
    "057": {"Senpai"},
    "058": {"Kouhai"},
    "059": {"Ojou-sama"},
    "060": {"Noren"},
    "061": {"Fusuma"},
    "062": {"Mujina"},
    "063": {"Moyashi"},
}
ALIASES_CASEFOLD = {gid: {value.casefold() for value in values} for gid, values in ALIASES.items()}


def iter_json_files(translation_root: Path):
    scenario = translation_root / "scenario"
    if not scenario.is_dir():
        raise RuntimeError(f"scenario translation directory not found: {scenario}")
    yield from sorted(scenario.rglob("*.json"))


def validate_record(path: Path, record_index: int, text: str, *, semantic: bool) -> list[str]:
    errors: list[str] = []
    matches = list(TAG_RE.finditer(text))

    # Every prefix must be a complete, parseable tag.
    parsed_starts = {m.start() for m in matches}
    for prefix in ANY_GLOSSARY_PREFIX_RE.finditer(text):
        if prefix.start() not in parsed_starts:
            errors.append(f"malformed glossary control at character {prefix.start()}")

    for ordinal, match in enumerate(matches):
        gid = match.group("gid")
        length = int(match.group("length"))
        start = match.end()
        end = start + length
        span = text[start:end]
        next_char = text[end:end + 1]
        label = f"tag {ordinal} y{gid}n{length:02d}"

        if len(span) != length:
            errors.append(f"{label}: span ends outside the string")
            continue
        if not span:
            errors.append(f"{label}: empty span")
            continue
        if "\r" in span or "\n" in span:
            errors.append(f"{label}: linked span contains a line break: {span!r}")
        if "\x07" in span:
            errors.append(f"{label}: linked span contains another inline control: {span!r}")
        if span[0].isspace() or span[-1].isspace():
            errors.append(f"{label}: linked span begins or ends with whitespace: {span!r}")
        # ASCII-only boundary check avoids treating Japanese particles as part of
        # a word while still catching Hanzou/Youma/Power-of-Calamity truncation.
        if (
            next_char
            and span[-1].isascii()
            and span[-1].isalnum()
            and next_char.isascii()
            and next_char.isalnum()
        ):
            errors.append(f"{label}: linked span cuts through a word: {span!r} + {next_char!r}")

        if semantic:
            allowed = ALIASES_CASEFOLD.get(gid)
            if allowed is None:
                errors.append(f"{label}: unknown glossary ID")
            elif span.casefold() not in allowed:
                errors.append(f"{label}: unexpected surface for this glossary ID: {span!r}")

    return errors


def validate_tree(translation_root: Path) -> tuple[int, int, list[dict]]:
    files = 0
    tags = 0
    used_ids: set[str] = set()
    findings: list[dict] = []
    for path in iter_json_files(translation_root):
        files += 1
        data = json.loads(path.read_text(encoding="utf-8"))
        records = data.get("records")
        if not isinstance(records, list):
            findings.append({"path": path.relative_to(translation_root).as_posix(), "record": None, "errors": ["records is not a list"]})
            continue
        is_sample = "script_sample" in path.parts
        for record_index, record in enumerate(records):
            text = record.get("en") if isinstance(record, dict) else None
            if not isinstance(text, str) or "\x07y" not in text:
                continue
            matches = list(TAG_RE.finditer(text))
            tags += len(matches)
            if not is_sample:
                used_ids.update(match.group("gid") for match in matches)
            errors = validate_record(path, record_index, text, semantic=not is_sample)
            if errors:
                findings.append({
                    "path": path.relative_to(translation_root).as_posix(),
                    "record": record_index,
                    "errors": errors,
                })

    catalogue_path = translation_root / "text_unicode" / "0001.json"
    if not catalogue_path.is_file():
        findings.append({
            "path": "text_unicode/0001.json",
            "record": None,
            "errors": ["glossary catalogue is missing"],
        })
    else:
        catalogue = json.loads(catalogue_path.read_text(encoding="utf-8"))
        records = catalogue.get("records")
        if not isinstance(records, list):
            findings.append({
                "path": "text_unicode/0001.json",
                "record": None,
                "errors": ["glossary catalogue records is not a list"],
            })
        else:
            for gid in sorted(used_ids):
                record_index = 102 + int(gid)
                errors = []
                if record_index >= len(records):
                    errors.append(f"glossary ID {gid} points outside the catalogue")
                else:
                    value = records[record_index].get("en")
                    if not isinstance(value, str) or not value.strip() or value.strip() == "仮データ":
                        errors.append(f"glossary ID {gid} points to an empty placeholder")
                    else:
                        title_match = re.match(r"^\[([^]]+)\]", value, flags=re.DOTALL)
                        if title_match is None:
                            first_line = value.splitlines()[0].strip() if value.splitlines() else ""
                            errors.append(f"glossary ID {gid} has no bracketed title: {first_line!r}")
                        else:
                            title_surface = " ".join(title_match.group(1).split()).casefold()
                            if title_surface not in ALIASES_CASEFOLD.get(gid, set()):
                                errors.append(
                                    f"glossary ID {gid} title does not match its accepted term: "
                                    f"{title_match.group(0)!r}"
                                )
                if errors:
                    findings.append({
                        "path": "text_unicode/0001.json",
                        "record": record_index,
                        "errors": errors,
                    })

    return files, tags, findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("translation_root", type=Path)
    parser.add_argument("--json-report", type=Path)
    args = parser.parse_args()

    root = args.translation_root.resolve()
    files, tags, findings = validate_tree(root)
    report = {
        "type": "sv_glossary_link_validation/v1",
        "translation_root": ".",
        "scenario_json_files": files,
        "glossary_tags": tags,
        "finding_count": len(findings),
        "findings": findings,
    }
    if args.json_report:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if findings:
        print(f"ERROR: glossary validation failed with {len(findings)} affected records", file=sys.stderr)
        for finding in findings:
            print(f"  {finding['path']} record {finding['record']}", file=sys.stderr)
            for error in finding["errors"]:
                print(f"    - {error}", file=sys.stderr)
        return 1

    print(f"Glossary validation PASS: {files} scenario JSON files, {tags} glossary tags")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
