#!/usr/bin/env python3
from __future__ import annotations

import unittest

from sv_glossary_validator import validate_record


class GlossaryValidationTest(unittest.TestCase):
    def errors(self, text: str):
        return validate_record(__file__, 0, text, semantic=True)

    def test_accepts_correct_hanzou_and_split_school_name(self):
        self.assertEqual([], self.errors("\x07y000n06Hanzou\n\x07y000n16National Academy"))

    def test_rejects_stale_romanization_length(self):
        errors = self.errors("\x07y000n05Hanzou")
        self.assertTrue(any("cuts through a word" in e for e in errors))

    def test_rejects_line_break_inside_link(self):
        errors = self.errors("\x07y007n21Shinobi Battle\nRoyale")
        self.assertTrue(any("line break" in e for e in errors))

    def test_rejects_nested_control_inside_link(self):
        errors = self.errors("\x07y013n06\x07y013n06Hanzou")
        self.assertTrue(any("another inline control" in e for e in errors))

    def test_rejects_wrong_glossary_id(self):
        errors = self.errors("\x07y010n17Power of Calamity")
        self.assertTrue(any("unexpected surface" in e for e in errors))

    def test_rejects_tag_left_before_adjective(self):
        errors = self.errors("\x07y009n12prestigious good shinobi")
        self.assertTrue(any("unexpected surface" in e for e in errors))

    def test_accepts_custom_nukenin_entry(self):
        self.assertEqual([], self.errors("\x07y024n07nukenin"))

    def test_accepts_expanded_custom_entries(self):
        samples = [
            "\x07y025n06Surume", "\x07y026n09isobeyaki",
            "\x07y027n08kamaboko", "\x07y028n09wakizashi",
            "\x07y029n06senbei", "\x07y030n05Genin",
            "\x07y031n07Chuunin", "\x07y032n06Jounin",
            "\x07y033n07Onmitsu", "\x07y034n10Tokujounin",
            "\x07y035n09Saijounin", "\x07y036n09Tenjounin",
            "\x07y037n10Gokujounin", "\x07y038n05irori",
            "\x07y039n08aburaage", "\x07y040n07Otedama",
            "\x07y041n13hanaichimonme", "\x07y042n07arajiru",
            "\x07y043n08Futomaki", "\x07y044n06nigiri",
            "\x07y045n05mochi", "\x07y046n07daifuku",
            "\x07y047n08zaibatsu", "\x07y048n07Sengoku",
            "\x07y049n05kunai", "\x07y050n08shuriken",
            "\x07y051n08ninjutsu", "\x07y052n08naginata",
            "\x07y053n07sarashi", "\x07y054n08tsundere",
            "\x07y055n07gap moe", "\x07y056n05gyaru",
            "\x07y057n06senpai", "\x07y058n06kouhai",
            "\x07y059n09ojou-sama", "\x07y060n05noren",
            "\x07y061n06fusuma", "\x07y062n06Mujina",
            "\x07y063n07Moyashi",
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual([], self.errors(sample))


if __name__ == "__main__":
    unittest.main()
