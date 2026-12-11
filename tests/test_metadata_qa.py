"""Bounded final-page QA and metadata-only editing contract."""
import copy
import tempfile
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
def load(name, file):
    s=importlib.util.spec_from_file_location(name,BASE/file)
    m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
build=load("new_build","build.py")
editor=load("new_editor","editor_blok.py")

class FinalPageTest(unittest.TestCase):
    def row(self, gap, col=1, page=3):
        return {"hal":page,"kol":col,"kurang":gap}

    def test_final_right_200_passes(self):
        self.assertTrue(build.kolom_sah(self.row(200),3))

    def test_final_right_over_200_fails(self):
        self.assertFalse(build.kolom_sah(self.row(201),3))

    def test_final_left_is_still_strict(self):
        self.assertFalse(build.kolom_sah(self.row(11,col=0),3))

    def test_middle_reference_page_does_not_get_exception(self):
        text="#referensi[#pm(10);First#pe(10)]\n#referensi[#pm(11);Last#pe(11)]"
        pos={"frag-akhir-10-0":([10,0],2,305,749.2),
             "frag-akhir-11-0":([11,0],3,305,749.2)}
        rows=[self.row(33,page=2),self.row(33,page=3)]
        build.tandai_batas_akhir(rows,pos,text,3)
        self.assertFalse(build.kolom_sah(rows[0],3))
        self.assertTrue(build.kolom_sah(rows[1],3))

    def test_reference_end_before_appendix_must_be_full(self):
        text="#referensi[#pm(10);Last#pe(10)]\n= #pm(11);APPENDIX#pe(11)"
        pos={"frag-akhir-10-0":([10,0],2,305,650)}
        rows=[self.row(199,page=2),self.row(201,page=2)]
        build.tandai_batas_akhir(rows,pos,text,3)
        self.assertFalse(build.kolom_sah(rows[0],3))
        self.assertFalse(build.kolom_sah(rows[1],3))

class MetadataTest(unittest.TestCase):
    def meta(self):
        return {"judul":"Original TITLE","judul_kalimat":"Preserve this derived title",
                "header_ganjil":"Preserve header","sitasi_penulis":"Preserve citation",
                "penulis":[{"nama":"Jane Smith","afiliasi":"1","korespondensi":True}],
                "afiliasi":["Institute"],"afiliasi_nomor":["1"],"abstrak":"Abstract",
                "kata_kunci":["One","Two","Three"],"email":"author@example.com",
                "riwayat":{"diterima":"30 August 2026","disetujui":"15 October 2026","terbit":"6 November 2026"},
                "terbitan":{"volume":5,"nomor":4,"tahun":2026,"halaman_awal":576,"edisi":"December"},
                "_artikel_id":"549-3461-1-LE"}

    def test_received_changes_only_received(self):
        meta=self.meta(); doc={"blocks":editor._blok_meta(meta)}
        next(b for b in doc["blocks"] if b["meta_key"]=="riwayat_diterima")["text"]="31 August 2026"
        result=editor.terapkan_meta(doc,copy.deepcopy(meta),{"riwayat_diterima"})
        expected=copy.deepcopy(meta);expected["riwayat"]["diterima"]="31 August 2026"
        self.assertEqual(result,expected)

    def test_title_formatter_is_the_production_formatter(self):
        self.assertEqual(editor._sentence_case("A New Approach: A Study"),build.sentence_case("A New Approach: A Study"))
        self.assertEqual(editor._sapaan_penulis(["Jane Smith","John Doe"]),build.apa_penulis(["Jane Smith","John Doe"]))

    def test_only_metadata_edits_use_the_safe_path(self):
        doc={"blocks":[{"id":"m-judul","jenis":"meta"},{"id":"p-1","jenis":"paragraph"}]}
        self.assertTrue(editor.edit_metadata_saja([{"block_id":"m-judul"}],[],[],doc))
        self.assertFalse(editor.edit_metadata_saja([{"block_id":"p-1"}],[],[],doc))
        self.assertFalse(editor.edit_metadata_saja([{"block_id":"m-judul"}],[{"move":"x"}],[],doc))

    def test_metadata_save_never_calls_body_renderer(self):
        meta=self.meta();doc={"blocks":editor._blok_meta(meta)}
        body='#import "/template_jurnal.typ": *\n#kaki-naik(6, 22.0pt)\n#pm(1);Keep every byte.#pe(1)\n'
        def read_json(path,*a):
            return copy.deepcopy(meta) if str(path).endswith("meta.json") else {}
        with patch.object(editor,"muat_dokumen",return_value=doc), \
             patch.object(editor,"baca_teks",return_value=body), \
             patch.object(editor,"baca_json",side_effect=read_json), \
             patch.object(editor,"_simpan_snapshot"),patch.object(editor,"simpan_dokumen"), \
             patch.object(editor,"_terapkan_dan_kompilasi",return_value={"ok":True}) as compile_, \
             patch.object(editor,"render_body",side_effect=AssertionError("Body renderer called")), \
             patch.object(editor,"ruang_kerja",return_value={"ok":True,"halaman":23}), \
             patch.object(editor,"_halaman_berubah",return_value=[]):
            result=editor.aksi_save("/tmp/metadata-contract",{"edits":[
                {"block_id":"m-riwayat-diterima","text":"31 August 2026"}]})
        self.assertTrue(result["ok"])
        self.assertEqual(compile_.call_args.args[2],body)
        self.assertEqual(compile_.call_args.args[3]["riwayat"]["diterima"],"31 August 2026")

class MetadataQaCacheTest(unittest.TestCase):
    def test_metadata_change_invalidates_qa_without_changing_body(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            (folder/"body.typ").write_text("Same body")
            (folder/"meta.json").write_text('{"received":"old"}')
            cached={"versi":3,"sumber_hash":editor.hash_sumber_qa(directory),
                    "qa":{"status":"LULUS"}}
            editor.tulis_json(str(folder/editor.FOLDER_QA),cached)
            self.assertEqual(editor._qa_terbaru(directory),cached["qa"])
            (folder/"meta.json").write_text('{"received":"new"}')
            self.assertIsNone(editor._qa_terbaru(directory))
            self.assertEqual((folder/"body.typ").read_text(),"Same body")

    def test_template_change_invalidates_qa(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            (folder/"template_jurnal.typ").write_text("Original template")
            with patch.object(editor,"BASE",directory):
                cached={"versi":3,"sumber_hash":editor.hash_sumber_qa(directory),
                        "qa":{"status":"LULUS"}}
                editor.tulis_json(str(folder/editor.FOLDER_QA),cached)
                self.assertEqual(editor._qa_terbaru(directory),cached["qa"])
                (folder/"template_jurnal.typ").write_text("Changed template")
                self.assertIsNone(editor._qa_terbaru(directory))

    def test_changed_metadata_during_qa_does_not_publish_stale_result(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            (folder/"meta.json").write_text('{"received":"old"}')
            def compile_(*args,**kwargs):
                (folder/"meta.json").write_text('{"received":"new"}')
                return type("Completed",(),{"stdout":b'{"ok":true,"masalah":[]}',
                                           "stderr":b""})()
            with patch.object(editor.subprocess,"run",side_effect=compile_):
                result=editor.jalankan_qa(directory)
            self.assertTrue(result["basi"])
            self.assertFalse((folder/editor.FOLDER_QA).exists())

import json
import subprocess
import pymupdf as fitz


class MetadataAbstractAndSyncTest(unittest.TestCase):
    def _sample_meta(self):
        return {
            "judul": "Original Title for Metadata Test",
            "judul_kalimat": "Original title for metadata test",
            "header_ganjil": "Smith, Original Title",
            "sitasi_penulis": "Smith, J.",
            "penulis": [{"nama": "Jane Smith", "afiliasi": "1", "korespondensi": True}],
            "afiliasi": ["Test University"],
            "afiliasi_nomor": ["1"],
            "abstrak": "Purpose: First paragraph line.\n\nMethods: Second paragraph line.\n\nOBJECTIVES: Third paragraph line.",
            "kata_kunci": ["Alpha Key", "Beta Key", "Gamma Key"],
            "email": "author@example.com",
            "riwayat": {"diterima": "10 January 2026", "disetujui": "22 February 2026", "terbit": "01 March 2026"},
            "terbitan": {"volume": 5, "nomor": 4, "tahun": 2026, "halaman_awal": 1, "edisi": "December"},
        }

    def _setup_workspace(self, folder, meta):
        folder = Path(folder)
        body_text = (
            '#import "/template_jurnal.typ": *\n'
            '= #pm(1);INTRODUCTION#pe(1)\n'
            '#pm(2);' + ("Sample narrative text for layout test. " * 20) + '#pe(2)\n'
        )
        (folder / "body.typ").write_text(body_text, encoding="utf-8")
        (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        rel = folder.relative_to(BASE).as_posix()
        (folder / "main.typ").write_text(
            '#import "/template_jurnal.typ": *\n'
            '#let cfg = json("/jurnal/bsscd/config.json")\n'
            f'#let meta = json("/{rel}/meta.json")\n'
            '#show: artikel.with(cfg, meta)\n'
            '#include "body.typ"\n',
            encoding="utf-8",
        )
        dok, _, _ = editor.migrasi(str(folder))
        editor.tulis_json(str(folder / editor.NAMA_DOKUMEN), dok)
        return folder, body_text

    def test_saving_and_clearing_dates_preserves_multiline_abstract_and_keywords(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-meta-save-") as td:
            meta = self._sample_meta()
            folder, body_text = self._setup_workspace(td, meta)

            # Even if a client sends CR/LF identical m-abstrak or "; "-joined keywords,
            # editing/filling dates must NOT alter abstrak or kata_kunci.
            res = editor.aksi_save(str(folder), {
                "edits": [
                    {"block_id": "m-riwayat-diterima", "text": "15 April 2026"},
                    {"block_id": "m-riwayat-disetujui", "text": "20 May 2026"},
                    {"block_id": "m-riwayat-terbit", "text": "01 June 2026"},
                    {"block_id": "m-abstrak", "text": meta["abstrak"].replace("\n", "\r\n")},
                    {"block_id": "m-kata-kunci", "text": "Alpha Key; Beta Key; Gamma Key"},
                ]
            })
            self.assertTrue(res["ok"], res)
            saved_meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_meta["abstrak"], meta["abstrak"])
            self.assertEqual(saved_meta["kata_kunci"], meta["kata_kunci"])
            self.assertEqual(saved_meta["riwayat"], {
                "diterima": "15 April 2026",
                "disetujui": "20 May 2026",
                "terbit": "01 June 2026",
            })
            self.assertEqual((folder / "body.typ").read_text(encoding="utf-8"), body_text)

            # Clearing dates must ALSO leave abstrak and kata_kunci completely intact.
            res2 = editor.aksi_save(str(folder), {
                "edits": [
                    {"block_id": "m-riwayat-diterima", "text": ""},
                    {"block_id": "m-riwayat-disetujui", "text": ""},
                    {"block_id": "m-riwayat-terbit", "text": ""},
                ]
            })
            self.assertTrue(res2["ok"], res2)
            cleared_meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(cleared_meta["abstrak"], meta["abstrak"])
            self.assertEqual(cleared_meta["kata_kunci"], meta["kata_kunci"])
            self.assertEqual(cleared_meta["riwayat"], {"diterima": "", "disetujui": "", "terbit": ""})

    def test_editing_abstract_preserves_newlines_and_syncs_cached_dokumen(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-meta-sync-") as td:
            meta = self._sample_meta()
            folder, _ = self._setup_workspace(td, meta)

            new_abs = "Para 1 via CRLF.\r\n\r\nPara 2 single below.\r\nPara 3 single line."
            expected_abs = "Para 1 via CRLF.\n\nPara 2 single below.\nPara 3 single line."
            res = editor.aksi_save(str(folder), {
                "edits": [{"block_id": "m-abstrak", "text": new_abs}]
            })
            self.assertTrue(res["ok"], res)
            saved_meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_meta["abstrak"], expected_abs)

            dok_reloaded = editor.muat_dokumen(str(folder))
            blk_abs = next(b for b in dok_reloaded["blocks"] if b["id"] == "m-abstrak")
            self.assertEqual(blk_abs["text"], expected_abs)

            # Corrupt dokumen.json's cached m-abstrak with matching body_hash and ensure
            # muat_dokumen refreshes it from meta.json instead of serving stale data.
            dok_stale = json.loads((folder / editor.NAMA_DOKUMEN).read_text(encoding="utf-8"))
            for b in dok_stale["blocks"]:
                if b.get("id") == "m-abstrak":
                    b["text"] = "STALE CORRUPTED ABSTRACT"
                    b["content"] = "STALE CORRUPTED ABSTRACT"
            editor.tulis_json(str(folder / editor.NAMA_DOKUMEN), dok_stale)

            dok_fixed = editor.muat_dokumen(str(folder))
            blk_fixed = next(b for b in dok_fixed["blocks"] if b["id"] == "m-abstrak")
            self.assertEqual(blk_fixed["text"], expected_abs)

    def test_typst_renders_multiline_abstract_with_paragraph_separation(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-typ-abs-") as td:
            td_p = Path(td)
            rel = td_p.relative_to(BASE).as_posix()

            def compile_abs(abstrak_val):
                meta = self._sample_meta()
                meta["abstrak"] = abstrak_val
                meta_path = td_p / "meta.json"
                body_path = td_p / "body.typ"
                main_path = td_p / "main.typ"
                pdf_path = td_p / "out.pdf"
                meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
                body_path.write_text(
                    '#import "/template_jurnal.typ": *\n'
                    '= #pm(1);INTRODUCTION#pe(1)\n'
                    '#pm(2);' + ("Intro paragraph filler text. " * 25) + '#pe(2)\n',
                    encoding="utf-8",
                )
                main_path.write_text(
                    '#import "/template_jurnal.typ": *\n'
                    '#let cfg = json("/jurnal/bsscd/config.json")\n'
                    f'#let meta = json("/{rel}/meta.json")\n'
                    '#show: artikel.with(cfg, meta)\n'
                    '#include "body.typ"\n',
                    encoding="utf-8",
                )
                subprocess.run(
                    [build.TYPST, "compile", "--root", str(BASE), "--font-path", str(BASE / "fonts"),
                     str(main_path), str(pdf_path)],
                    check=True,
                )
                lines = []
                with fitz.open(str(pdf_path)) as doc:
                    for b in doc[0].get_text("dict")["blocks"]:
                        if b.get("type") != 0:
                            continue
                        for ln in b["lines"]:
                            if ln["bbox"][0] > 200 and 155 < ln["bbox"][1] < 450:
                                lines.append((
                                    float(ln["bbox"][1]),
                                    "".join(s["text"] for s in ln["spans"]),
                                    [s["color"] for s in ln["spans"]],
                                ))
                return lines

            # 1) Double newline (\n\n): clear ~20pt baseline jump (~10pt blank line) + purple heading highlight
            lines_2nl = compile_abs("First paragraph sentence.\n\nMethods: Second paragraph sentence.\n\nOBJECTIVES: Third sentence.")
            y_first = next(y for y, t, _ in lines_2nl if "First paragraph" in t)
            y_second, _, c_second = next((y, t, c) for y, t, c in lines_2nl if "Methods:" in t)
            y_third, _, c_third = next((y, t, c) for y, t, c in lines_2nl if "OBJECTIVES:" in t)
            self.assertGreaterEqual(y_second - y_first, 19.0)
            self.assertGreaterEqual(y_third - y_second, 19.0)
            self.assertIn(0x662785, c_second)
            self.assertIn(0x662785, c_third)

            # 2) Single newline (\n): must NOT collapse to 10pt (0pt gap); must separate cleanly (~15pt step)
            lines_1nl = compile_abs("First single line.\nMethods: Second single line.\nFindings: Third single line.")
            y1 = next(y for y, t, _ in lines_1nl if "First single" in t)
            y2, _, c2 = next((y, t, c) for y, t, c in lines_1nl if "Methods:" in t)
            y3, _, c3 = next((y, t, c) for y, t, c in lines_1nl if "Findings:" in t)
            self.assertGreaterEqual(y2 - y1, 14.0)
            self.assertGreaterEqual(y3 - y2, 14.0)
            self.assertIn(0x662785, c2)
            self.assertIn(0x662785, c3)

            # 3) Edge cases: None abstract compiles without Typst crash
            lines_none = compile_abs(None)
            self.assertTrue(any("ABSTRACT" in t for _, t, _ in lines_none))

    def test_urai_depan_preserves_linebreak_inside_abstract(self):
        blocks = [
            {"t": "Para", "c": [{"t": "Str", "c": "Article Title"}]},
            {"t": "Para", "c": [{"t": "Str", "c": "Jane Smith"}, {"t": "Superscript", "c": [{"t": "Str", "c": "1"}]}]},
            {"t": "Para", "c": [{"t": "Str", "c": "1"}, {"t": "Space"}, {"t": "Str", "c": "Test University"}]},
            {"t": "Para", "c": [
                {"t": "Str", "c": "Abstract:"}, {"t": "Space"},
                {"t": "Str", "c": "First"}, {"t": "Space"}, {"t": "Str", "c": "line."},
                {"t": "LineBreak"},
                {"t": "Str", "c": "Second"}, {"t": "Space"}, {"t": "Str", "c": "line."},
            ]},
            {"t": "Para", "c": [{"t": "Str", "c": "Keywords:"}, {"t": "Space"}, {"t": "Str", "c": "A; B; C"}]},
        ]
        meta, _ = build.urai_depan(blocks)
        self.assertEqual(meta["abstrak"], "First line.\nSecond line.")

    def test_sentence_case_kata_kunci_rules(self):
        # Sentence case: hanya awal kata pertama kapital (kecuali akronim/mixed-case)
        self.assertEqual(
            build.sentence_case_kata_kunci("role of artificial intelligence in higher education"),
            "Role of artificial intelligence in higher education",
        )
        self.assertEqual(
            build.sentence_case_kata_kunci("Primary Education"),
            "Primary education",
        )
        self.assertEqual(
            build.sentence_case_kata_kunci("pembelajaran pada sekolah dasar dan menengah"),
            "Pembelajaran pada sekolah dasar dan menengah",
        )
        self.assertEqual(
            build.sentence_case_kata_kunci("the role of STEM: an empirical study of"),
            "The role of STEM: an empirical study of",
        )
        self.assertEqual(
            build.sentence_case_kata_kunci("project-based learning"),
            "Project-based learning",
        )
        self.assertEqual(
            build.sentence_case_kata_kunci("state-of-the-art (AI)"),
            "State-of-the-art (AI)",
        )
        self.assertEqual(
            build.sentence_case_kata_kunci("teaching/learning strategies"),
            "Teaching/learning strategies",
        )
        self.assertEqual(
            build.sentence_case_kata_kunci("role of AI and IoT in SDGs"),
            "Role of AI and IoT in SDGs",
        )
        # Pelestarian akronim dan mixed-case
        for token in ("AI", "STEM", "PLS-SEM", "SDGs", "IoT", "GenAI", "pH", "(AI)"):
            self.assertEqual(build.sentence_case_kata_kunci(token), token)
        self.assertEqual(
            build.format_kata_kunci([
                "role of AI in higher education",
                "",
                "pembelajaran di sekolah dasar",
                "Project-Based Learning",
            ]),
            [
                "Role of AI in higher education",
                "Pembelajaran di sekolah dasar",
                "Project-based learning",
            ],
        )

    def test_saving_lowercase_keywords_normalizes_and_typst_renders_sentence_case(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-meta-kw-") as td:
            meta = self._sample_meta()
            folder, _ = self._setup_workspace(td, meta)

            res = editor.aksi_save(str(folder), {
                "edits": [{
                    "block_id": "m-kata-kunci",
                    "text": "deep learning in education; pembelajaran di abad 21; state-of-the-art (AI)",
                }]
            })
            self.assertTrue(res["ok"], res)
            saved_meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(
                saved_meta["kata_kunci"],
                ["Deep learning in education", "Pembelajaran di abad 21", "State-of-the-art (AI)"],
            )

            # Uji kompilasi langsung Typst pada meta.json yang belum ternormalisasi
            raw_meta = self._sample_meta()
            raw_meta["kata_kunci"] = ["role of AI in schools", "pembelajaran pada anak", "Project-Based Learning"]
            (folder / "meta.json").write_text(json.dumps(raw_meta, ensure_ascii=False), encoding="utf-8")
            pdf_path = folder / "out_kw.pdf"
            subprocess.run(
                ["/usr/local/bin/typst", "compile", "--root", str(BASE),
                 "--font-path", str(BASE / "fonts"), str(folder / "main.typ"), str(pdf_path)],
                check=True,
                capture_output=True,
            )
            with fitz.open(str(pdf_path)) as doc:
                page1_text = " ".join(doc[0].get_text("text").split())
            self.assertIn("Role of AI in schools;", page1_text)
            self.assertIn("Pembelajaran pada anak;", page1_text)
            self.assertIn("Project-based learning", page1_text)


if __name__=="__main__":
    unittest.main(verbosity=2)
