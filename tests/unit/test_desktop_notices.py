"""Read the standalone notice as a recipient would. No downloads or desktop."""
import hashlib
import json
import re
import unittest
from unittest.mock import patch

from tools import build_standalone as build


def read_index(document):
    index, tail = document.split("\n2. SDK and pywin32 supplemental notices\n", 1)
    _, texts = tail.split("\n3. Additional license and attribution texts\n", 1)
    rows = {}
    for record in re.split(r"(?m)^\[(?=[A-Z]+\d+\] )", index)[1:]:
        code, details = record.split("] ", 1)
        if code in rows or "\n  Terms  " not in details or "\n  Source https://" not in details:
            raise ValueError(code)
        rows[code] = details
    bodies = {}
    for section in texts.split("\n----- [")[1:]:
        header, text = section.split("\n\n", 1)
        code, digest = header.split("]  SHA256 ")
        if code in bodies or hashlib.sha256(text.encode()).hexdigest() != digest:
            raise ValueError(code)
        bodies[code] = text
    return rows, bodies


def references(entry):
    return re.findall(r"(?m)^  (T\d+)  text  ", entry)


class StandaloneNoticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = next(build.contents(None))[1]
        cls.document = cls.raw.decode()
        cls.rows, cls.texts = read_index(cls.document)

    def terms_for(self, key):
        return "\n".join(self.texts[code] for code in references(self.rows[key]))

    def test_exact_distribution_inputs_and_local_modification(self):
        lock = json.loads((build.ROOT / "tools/standalone-lock.json").read_bytes())
        records = [row for key, row in self.rows.items() if key.startswith("P")]
        self.assertEqual(len(records), len(lock))
        self.assertNotIn("proxy_tools", self.document)
        self.assertNotIn("proxy-tools", self.document)
        for filename, digest in lock.items():
            with self.subTest(filename=filename):
                matching = [row for row in records if f"/{filename}\n  SHA256 {digest}\n" in row]
                self.assertEqual(len(matching), 1)
                self.assertIn("  shipped  ", matching[0])
        self.assertIn("Modified by CoAgent", self.rows["P28"])
        self.assertIn("Requires-Dist", self.rows["P28"])
        self.assertIn("NOTICE.txt", self.rows["P28"])

    def test_no_unreferenced_text_or_missing_component(self):
        keys = set()
        for prefix, count in (("J", 72), ("R", 150), ("RS", 21), ("D", 9), ("X", 16)):
            width = 3 if prefix == "R" else 2
            keys.update(f"{prefix}{number:0{width}}" for number in range(1, count + 1))
        self.assertFalse(keys.difference(self.rows))
        used = set()
        for code, row in self.rows.items():
            with self.subTest(code=code):
                self.assertRegex(row, r"(?m)^  [NT]\d+  (shipped|supplement|text)  .")
                used.update(references(row))
        self.assertEqual(used, self.texts.keys())

    def test_versioned_credits_and_separate_conditions(self):
        for code, name, license_id, author in (
            ("J15", "d3-array 2.12.1", "BSD-3-Clause", "2010-2020 Mike Bostock"),
            ("J16", "d3-array 3.2.4", "ISC", "2010-2023 Mike Bostock"),
            ("J52", "dompurify 3.2.6", "Apache-2.0 selected", "Mario Heiderich"),
            ("R004", "asn1 0.24.1", "BSD-3-Clause", "Alex Gaynor"),
            ("R035", "icu_normalizer 1.5.0", "Unicode-3.0", "Unicode, Inc."),
            ("R089", "r-efi 5.2.0", "MIT selected", "AUTHORS-MIT"),
            ("R098", "self_cell 1.3.0", "Apache-2.0 selected", "Apache License"),
            ("X01", "libffi_x86_x64", "file-specific", "Ranjit Mathew"),
            ("X08", "NullabilityAttributes 0.0.4", "MIT", "Victor Nova"),
        ):
            with self.subTest(code=code):
                self.assertIn(name, self.rows[code].splitlines()[0])
                self.assertIn(license_id, self.rows[code])
                self.assertIn(author, self.terms_for(code))
        for key in ("J68", "J69", "J70"):
            self.assertIn("thirdpartynotices.txt", self.rows[key])
        for key in ("J62", "J63", "J71", "J72"):
            self.assertIn("possible version only", self.rows[key])
        for key in ("SRS1", "SRS2", "SRS3"):
            self.assertIn("MIT AND (Apache-2.0 WITH LLVM-exception)", self.rows[key])
            self.assertIn("LLVM", self.terms_for(key))

    def excerpt(self, code, origin):
        """Match the *cited file* before checking its text, even for shared bodies."""
        label = re.escape(origin)
        matches = re.findall(rf"(?m)^  (T\d+)  text  {label}$", self.rows[code])
        self.assertEqual(len(matches), 1, (code, origin))
        return self.texts[matches[0]]

    def test_rust_file_specific_credits_belong_to_the_relevant_crate(self):
        for key, source, credit in (
            ("R067", "src/lib.rs lines 1-5", "2016-2017 Jonathan Creekmore"),
            ("R067", "src/errors.rs lines 1-5", "2017 Jonathan Creekmore"),
            ("R075", "src/buffer.rs lines 2-18", "2017 Daniel Grunwald"),
            ("R076", "src/buffer.rs lines 4-20", "2017 Daniel Grunwald"),
            ("R058", "src/raw_field.rs lines 1-19", "2020 Gilad Naaman, Ralf Jung"),
            ("R102", "src/lexical/mod.rs lines 1-9", "copyright Alexander Huszagh"),
            ("R129", "src/rng.rs lines 212-245", "2018-2024 The rust-random Project Developers"),
        ):
            with self.subTest(key=key, source=source):
                self.assertIn(credit, self.excerpt(key, source))
        for key, path, ranges in (
            ("R048", "src/libm.rs", ("11-24", "374-387", "532-541", "993-1003")),
            ("R050", "src/num.rs", ("1243-1253", "1362-1375")),
        ):
            for span in ranges:
                with self.subTest(key=key, span=span):
                    body = self.excerpt(key, f"{path} lines {span}")
                    self.assertIn("Sun Microsystems", body)
                    self.assertIn("Permission to use, copy, modify, and distribute", body)
                    self.assertIn("is preserved.", body)
        self.assertIn("2004 by Sun", self.terms_for("R048"))
        self.assertIn("Developed at SunSoft", self.terms_for("R048"))
        self.assertIn("SunPro", self.terms_for("R048"))

    def test_script_adaptation_credits_and_permissions_follow_each_version(self):
        edits = self.excerpt("J59", "layout-base.js lines 4319-4325")
        self.assertIn("dragonfly-ai/JamaJS", edits)
        self.assertIn("2D array", edits)
        license_text = self.excerpt("J59", "layout-base.js lines 4326-4528")
        self.assertIn("Apache License", license_text)
        self.assertIn("END OF TERMS AND CONDITIONS", license_text)
        self.assertNotIn("JamaJS", self.rows["J58"])
        for code in ("J58", "J59"):
            with self.subTest(code=code):
                body = self.terms_for(code)
                self.assertIn("i-Vis Research Group, Bilkent University, 2007", body)
                self.assertIn("stackoverflow.com/a/19303725", body)
                self.assertRegex(self.rows[code], r"Antti\s+Kissaniemi")
                self.assertIn("Attribution-ShareAlike 3.0", body)
                self.assertIn("Attribution-ShareAlike 4.0", body)
        self.assertIn("2024 TypeFox GmbH", self.terms_for("J57"))
        self.assertIn("Koen Bok", self.terms_for("J14"))

    def test_installed_source_headers_are_locatable_without_extra_copies(self):
        for code, source in (("P06", "deps/cffi/_cffi_gen_src.py"), ("P07", "deps/click/parser.py"),
                             ("P29", "deps/win32/lib/win32timezone.py"), ("P37", "deps/uvicorn/_types.py")):
            with self.subTest(code=code):
                self.assertIn(source, self.rows[code])

    def test_covered_source_and_license_bound_to_same_record(self):
        for key, name, version, digest in (
            ("R003", "archery", "1.2.1", "eae2ed21cd55021f05707a807a5fc85695dafb98832921f6cfa06db67ca5b869"),
            ("R094", "rpds", "1.1.1", "a7f89f654d51fffdd6026289d07d1fd523244d46ae0a8bc22caa6dd7f9e8cb0b"),
        ):
            url = f"https://static.crates.io/crates/{name}/{name}-{version}.crate"
            self.assertIn(f"Source {url}\n  SHA256 {digest}", self.rows[key])
            self.assertIn(f"{name} {version} [{key}]\n{url}\nSHA-256 {digest}", self.document)
            self.assertIn("3.1. Distribution of Source Form", self.terms_for(key))
            self.assertIn("3.2. Distribution of Executable Form", self.terms_for(key))

    def test_missing_credit_disappearing_choice_and_changed_source_rejected(self):
        for phrase in ("2010-2020 Mike Bostock", "thirdpartynotices.txt", "d3-array 3.2.4",
                       "Apache-2.0 selected", "3.2. Distribution of Executable Form",
                       "https://static.crates.io/crates/rpds/rpds-1.1.1.crate"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.document)
                changed = self.raw.replace(phrase.encode(), b"unknown")
                with patch.object(build.legacy, "_read", return_value=changed):
                    with self.assertRaises(ValueError):
                        next(build.contents(None))

    def test_unverified_conversion_is_rejected_without_touching_neighbors(self):
        for name in ("webview/__init__.py", "pywebview-6.2.1.dist-info/METADATA"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                build._webview_file(name, b"unreviewed wheel data")
        sample = b"@module_property\ndef x(): pass\n"
        self.assertEqual(build._webview_file("webview/window.py", sample), sample)
