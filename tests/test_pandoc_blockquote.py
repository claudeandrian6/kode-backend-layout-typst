"""Indentasi Word tidak boleh menyembunyikan metadata atau gambar."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

BASE = Path(__file__).resolve().parents[1]
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

spec = importlib.util.spec_from_file_location("build", BASE / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

import editor_blok


def para(text):
    return {"t": "Para", "c": [{"t": "Str", "c": text}]}


def _emph_str(text):
    return {"t": "Emph", "c": [{"t": "Str", "c": text}]}


class PandocBlockQuoteTest(unittest.TestCase):
    def test_front_matter_and_body_images(self):
        authors = {"t": "Para", "c": [{"t": "Str", "c": "Jane Smith"},
                                       {"t": "Superscript", "c": [{"t": "Str", "c": "1"}]}]}
        image = {"t": "Para", "c": [{"t": "Image", "c": [["", [], []], [], ["a.png", ""]]}]}
        quote = {"t": "BlockQuote", "c": [para("A participant said this.")]}
        blocks = [para("Article title"), {"t": "BlockQuote", "c": [authors,
                  para("1 Department of Education, University"), para("Corresponding email: jane@example.org")]},
                  para("Abstract: Study text."), para("Keywords: one; two; three"),
                  {"t": "Header", "c": [1, ["", [], []], [{"t": "Str", "c": "INTRODUCTION"}]]},
                  quote, {"t": "BlockQuote", "c": [image, para("Figure 1. Caption")]}]
        blocks = build.buka_blok_pandoc(blocks)
        meta, start = build.urai_depan(blocks)
        self.assertEqual(meta["penulis"][0]["nama"], "Jane Smith")
        self.assertEqual(meta["email"], "jane@example.org")
        self.assertEqual(meta["abstrak"], "Study text.")
        self.assertEqual(meta["kata_kunci"], ["one", "two", "three"])
        self.assertEqual(blocks[start]["t"], "Header")
        self.assertIn(quote, blocks)
        self.assertIn(image, blocks)


class InterviewTranscriptDetectionTest(unittest.TestCase):
    def _ubah_ke_typst_blocks(self, ast_blocks):
        with tempfile.TemporaryDirectory() as td:
            lap = {"masalah": [], "peringatan": []}
            out_blocks, _stat = build.ubah_isi(ast_blocks, td, lap, di_tempat=True)
            return out_blocks

    def test_quoted_italic_with_upright_attribution_and_variants(self):
        # 1. Quoted italic + upright verbal attribution
        q1 = [
            _emph_str('"We sought treatment from traditional healers (Dukun) and Islamic scholars (Kiai), as suggested by our neighbors, because we believed that our relative had been possessed by a demon or a spirit,"'),
            {"t": "Space"}, {"t": "Str", "c": "stated"}, {"t": "Space"}, {"t": "Str", "c": "informant"}, {"t": "Space"}, {"t": "Str", "c": "F5."},
        ]
        # 2. Outer quotes + italic interior + parenthetical attribution
        q2 = [
            {"t": "Str", "c": '"'},
            _emph_str("A mental disorder or mental health issue is not a matter of spirit possession; rather, it is a condition affecting the mind that requires proper treatment and care."),
            {"t": "Str", "c": '"'}, {"t": "Space"}, {"t": "Str", "c": "(Informant"}, {"t": "Space"}, {"t": "Str", "c": "P2)"},
        ]
        # 2b. Pandoc Quoted node wrapping Emph + attribution
        q2b = [
            {"t": "Quoted", "c": [{"t": "DoubleQuote"}, [_emph_str("We sought medical care after explanation from healthcare workers.")]]},
            {"t": "Space"}, {"t": "Str", "c": "(Informant"}, {"t": "Space"}, {"t": "Str", "c": "F1)"},
        ]
        # 3. Short italic quote with explicit attribution + split attribution
        q3 = [
            _emph_str('"Yes, we visited the clinic regularly,"'),
            {"t": "Space"}, {"t": "Str", "c": "stated"}, {"t": "Space"}, {"t": "Str", "c": "informant"}, {"t": "Space"}, {"t": "Str", "c": "F5."},
        ]
        q4 = [
            _emph_str('"We sought treatment from traditional healers,"'),
            {"t": "Space"}, {"t": "Str", "c": "stated"}, {"t": "Space"}, {"t": "Str", "c": "informant"}, {"t": "Space"}, {"t": "Str", "c": "F5,"}, {"t": "Space"},
            _emph_str('"because we believed it was possession."'),
        ]
        # 4. Un-indented italic transcript missing opening quote ending with (Informant F4)
        q5 = [
            _emph_str("After receiving education and information from healthcare professionals, I came to understand that the family plays a role in the treatment of individuals with mental health disorders, such as caring for the patient."),
            {"t": "Space"}, _emph_str("(Informant F4)"),
        ]
        for label, inl in [("q1", q1), ("q2", q2), ("q2b", q2b), ("q3", q3), ("q4", q4), ("q5", q5)]:
            self.assertTrue(build.is_wawancara(inl), f"Expected is_wawancara=True for {label}")

        out_blocks = self._ubah_ke_typst_blocks([
            {"t": "Header", "c": [1, ["", [], []], [{"t": "Str", "c": "RESULT AND DISCUSSION"}]]},
            {"t": "Para", "c": q1},
            {"t": "Para", "c": q2},
            {"t": "Para", "c": q5},
        ])
        wawancara_lines = [
            build.stringify(b["c"]) for b in out_blocks
            if b.get("t") == "Plain" and "#wawancara[" in build.stringify(b["c"])
        ]
        self.assertEqual(len(wawancara_lines), 3, wawancara_lines)
        for line in wawancara_lines:
            self.assertNotIn("Emph", line)

    def test_multi_para_blockquote_and_buka_blok_pandoc_preservation(self):
        bq_long = {
            "t": "BlockQuote",
            "c": [
                {"t": "Para", "c": [
                    _emph_str("Before the restraints were removed, the midwife explained the patient had mental illness, so I was told what a mental disorder is, how to prevent it, how to treat it, and how to care for the patient. The midwife said that, with the condition now under control, my family member’s emotions have become stable."),
                    {"t": "Space"}, _emph_str("(informant F4)"),
                ]},
                {"t": "Para", "c": [
                    _emph_str("I provide education about mental health using terms that are easy for families and society to understand, such as mental illness, emotional distress, or emotional instability. These terms are easier for families and society to grasp and understand than the term mental health. Therefore, mental health education needs to use clear language."),
                    {"t": "Space"}, {"t": "Str", "c": "(informant P2)"},
                ]},
            ],
        }
        stream = [
            {"t": "Header", "c": [1, ["", [], []], [{"t": "Str", "c": "RESULT AND DISCUSSION"}]]},
            bq_long,
        ]
        opened = build.buka_blok_pandoc(stream)
        self.assertEqual(opened[1]["t"], "BlockQuote", "Long interview BlockQuote with upright attribution must not unwrap")
        out_blocks = self._ubah_ke_typst_blocks(opened)
        wawancara_lines = [
            b for b in out_blocks
            if b.get("t") == "Plain" and b["c"] and "#wawancara[" in str(b["c"][0].get("c"))
        ]
        self.assertEqual(len(wawancara_lines), 2, "Multi-para interview BlockQuote must emit 2 separate #wawancara blocks")

    def test_negative_cases_not_classified_as_wawancara(self):
        # Narrative lead-in followed by italic quote
        lead_in = [
            {"t": "Str", "c": "West Sumatera's Cooperative Department has said that"}, {"t": "Space"},
            _emph_str('"Every promotional activity is designed collaboratively with partner regions across provinces."'),
            {"t": "Space"}, {"t": "Str", "c": "(P11, Interview)"},
        ]
        # Narrative starting with short quoted word
        short_quoted = [
            _emph_str('"Self"'), {"t": "Space"},
            {"t": "Str", "c": "or identity refers to one's sense of self in the context of therapeutic communication."},
        ]
        # Italic sub-sub heading
        subsub = [_emph_str("Terminology used by families to refer to mental health")]
        # Italic hypothesis
        hyp = [_emph_str("H1: Work-Life Integration has a positive effect on Psychological Well-Being.")]
        # Italic table note
        note = [_emph_str("**. Correlation is significant at the 0.01 level (2-tailed).")]
        for label, inl in [
            ("lead_in", lead_in),
            ("short_quoted", short_quoted),
            ("subsub", subsub),
            ("hyp", hyp),
            ("note", note),
        ]:
            self.assertFalse(build.is_wawancara(inl), f"Expected is_wawancara=False for {label}")

        # Inside REFERENCES section, italic quoted titles/entries must stay as reference/para, never #wawancara
        ref_quote = [
            _emph_str('"Understanding qualitative interviews in community health,"'),
            {"t": "Space"}, {"t": "Str", "c": "(Participant Guide)."},
        ]
        out_blocks = self._ubah_ke_typst_blocks([
            {"t": "Header", "c": [1, ["", [], []], [{"t": "Str", "c": "REFERENCES"}]]},
            {"t": "Para", "c": ref_quote},
        ])
        self.assertFalse(
            any("#wawancara[" in build.stringify(b.get("c", [])) for b in out_blocks),
            "REFERENCES section must never emit #wawancara",
        )

    def test_typst_compile_and_editor_blok_roundtrip(self):
        ast_in = {
            "pandoc-api-version": [1, 23, 1],
            "meta": {},
            "blocks": [
                {"t": "Header", "c": [1, ["", [], []], [{"t": "Str", "c": "RESULT AND DISCUSSION"}]]},
                {"t": "Para", "c": [{"t": "Str", "c": "Introductory paragraph explaining the qualitative interviews conducted with family members."}]},
                {"t": "Para", "c": [
                    _emph_str('"We sought treatment from traditional healers (Dukun) and Islamic scholars (Kiai), as suggested by our neighbors, because we believed that our relative had been possessed by a demon or a spirit,"'),
                    {"t": "Space"}, {"t": "Str", "c": "stated"}, {"t": "Space"}, {"t": "Str", "c": "informant"}, {"t": "Space"}, {"t": "Str", "c": "F5."},
                ]},
                {"t": "Para", "c": [
                    {"t": "Str", "c": '"'},
                    _emph_str("A mental disorder or mental health issue is not a matter of spirit possession; rather, it is a condition affecting the mind that requires proper treatment and care."),
                    {"t": "Str", "c": '"'}, {"t": "Space"}, {"t": "Str", "c": "(Informant"}, {"t": "Space"}, {"t": "Str", "c": "P2)"},
                ]},
            ],
        }
        kerja_dir = BASE / "kerja"
        kerja_dir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=kerja_dir) as td:
            td_p = Path(td)
            lap = {"masalah": [], "peringatan": []}
            blok_isi, _ = build.ubah_isi(ast_in["blocks"], str(td_p), lap, di_tempat=True)
            ast_out = {"pandoc-api-version": ast_in["pandoc-api-version"], "meta": {}, "blocks": blok_isi}
            rc, _out, err = build.jalankan(
                [build.PANDOC, "-f", "json", "-t", "typst", "--wrap=none", "-o", "body.typ"],
                input=json.dumps(ast_out).encode("utf-8"),
                cwd=str(td_p),
            )
            self.assertEqual(rc, 0, err)
            body_txt = (td_p / "body.typ").read_text(encoding="utf-8")
            body_full = '#import "/template_jurnal.typ": *\n\n' + body_txt
            (td_p / "body.typ").write_text(body_full, encoding="utf-8")
            self.assertEqual(body_full.count("#wawancara["), 2, body_full)
            self.assertNotIn("#emph[", body_full)

            rel_td = os.path.relpath(td_p, BASE).replace("\\", "/")
            (td_p / "meta.json").write_text(json.dumps({
                "judul": "Interview Transcript Formatting Test",
                "judul_kalimat": "Interview transcript formatting test",
                "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                "afiliasi": ["Inst"],
                "afiliasi_nomor": ["1"],
                "email": "a@example.com",
                "riwayat": {"diterima": "1", "disetujui": "2", "terbit": "3"},
                "abstrak": " ".join(["Abstract"] * 25),
                "kata_kunci": ["a", "b"],
                "sitasi_penulis": "Author, A.",
                "header_ganjil": "Author",
                "terbitan": {"volume": 6, "nomor": 2, "edisi": "December", "tahun": 2026, "halaman_awal": 1},
                "_halaman_akhir": 1,
            }), encoding="utf-8")
            (td_p / "main.typ").write_text(
                '#import "/template_jurnal.typ": *\n'
                '#let cfg = json("/jurnal/bsscd/config.json")\n'
                f'#let meta = json("/{rel_td}/meta.json")\n'
                '#show: artikel.with(cfg, meta)\n'
                '#include "body.typ"\n',
                encoding="utf-8",
            )
            pdf_out = td_p / "hasil.pdf"
            subprocess.run(
                [build.TYPST, "compile", "--root", str(BASE),
                 "--font-path", str(BASE / "fonts"), str(td_p / "main.typ"), str(pdf_out)],
                check=True, capture_output=True,
            )
            self.assertEqual(build.baris_luber(str(pdf_out)), [])

            dok = editor_blok.muat_dokumen(str(td_p), tulis=False)
            quote_blocks = [b for b in dok["blocks"] if b.get("jenis") == "quote"]
            self.assertEqual(len(quote_blocks), 2, quote_blocks)
            self.assertIn("informant F5", quote_blocks[0]["text"])
            self.assertIn("Informant P2", quote_blocks[1]["text"])


if __name__ == "__main__":
    unittest.main()
