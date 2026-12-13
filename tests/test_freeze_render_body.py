"""Regression tests for editor_blok.render_body() preserving untouched #lanjutan splits."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import build
import editor_blok


SAMPLE_BODY = """#import "/template_jurnal.typ": *

#kolom[
#pm(1);First paragraph stays short and gets frozen.

#pm(2);Untouched split paragraph part one#linebreak()

#colbreak()
#lanjutan[part two continues in next column.]

#pm(3);Following paragraph stays after the split.
]
"""


class FreezeRenderBodyTest(unittest.TestCase):
    def _parse_dok(self, body_text):
        parsed = editor_blok.parse_body(body_text)
        blocks = editor_blok.blok_dari_parse(parsed)
        return {"blocks": blocks, "dihapus_pm": [], "dihapus_objek": []}

    def test_render_body_preserves_untouched_lanjutan_when_other_block_frozen(self):
        dok = self._parse_dok(SAMPLE_BODY)
        p1 = next(b for b in dok["blocks"] if b["src"].get("pm") == 1)
        p1["style"]["frozen"] = True
        p1["style"]["freeze_x"] = 10.0

        rendered = editor_blok.render_body(SAMPLE_BODY, dok)
        self.assertIn("#beku(10pt, 0pt)[#pm(1);", rendered)
        self.assertIn("#colbreak()\n#lanjutan[part two continues in next column.]", rendered)
        self.assertIn("#pm(2);Untouched split paragraph part one#linebreak()", rendered)
        self.assertNotIn("#beku(0pt, 0pt)[#pm(2);", rendered)

    def test_render_body_rewrites_and_drops_lanjutan_when_split_paragraph_is_edited(self):
        dok = self._parse_dok(SAMPLE_BODY)
        p2 = next(b for b in dok["blocks"] if b["src"].get("pm") == 2)
        p2["style"]["frozen"] = True
        p2["style"]["freeze_x"] = 5.0

        rendered = editor_blok.render_body(SAMPLE_BODY, dok)
        self.assertIn("#beku(5pt, 0pt)[#pm(2);", rendered)
        self.assertNotIn("#lanjutan[", rendered)
        self.assertNotIn("#colbreak()", rendered)

    def test_freeze_box_width_slot_h_leading_tracking_roundtrip(self):
        dok = self._parse_dok(SAMPLE_BODY)
        p1 = next(b for b in dok["blocks"] if b["src"].get("pm") == 1)
        p1["style"].update({
            "frozen": False,
            "unlocked_in_freeze": True,
            "freeze_w": 170.0,
            "freeze_slot_h": 55.0,
            "leading": 3.0,
            "tracking": 0.1,
        })

        rendered = editor_blok.render_body(SAMPLE_BODY, dok)
        self.assertIn(
            "#beku(0pt, 0pt, freeze-w: 170pt, slot-h: 55pt, freeze-tracking: 0.1pt, freeze-leading: 3pt)[#pm(1);",
            rendered,
        )
        self.assertNotIn("#set text(tracking:", rendered)

        dok2 = self._parse_dok(rendered)
        p1_re = next(b for b in dok2["blocks"] if b["src"].get("pm") == 1)
        self.assertAlmostEqual(p1_re["style"]["freeze_w"], 170.0, places=2)
        self.assertAlmostEqual(p1_re["style"]["freeze_slot_h"], 55.0, places=2)
        self.assertAlmostEqual(p1_re["style"]["leading"], 3.0, places=2)
        self.assertAlmostEqual(p1_re["style"]["tracking"], 0.1, places=2)

    def test_multi_seg_table_omits_slot_h_when_unmoved(self):
        body_tbl = """#import "/template_jurnal.typ": *

]
#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "tempat", nomor: 1, label: [Table 1.], isi: [Test])[
#table(
  columns: 2,
  table.header(table.cell()[A], table.cell()[B]),
  table.cell()[1], table.cell()[2],
)
]
#kolom[
#pm(1);After table.
]
"""
        dok = self._parse_dok(body_tbl)
        tbl = next(b for b in dok["blocks"] if b["jenis"] == "table")
        tbl["style"].update({
            "frozen": True,
            "freeze_x": 0.0,
            "freeze_y": 0.0,
            "freeze_slot_h": 120.0,
        })
        rendered = editor_blok.render_body(body_tbl, dok, multi_seg_ids={tbl["id"]})
        self.assertIn("boleh-pecah: true", rendered)
        self.assertNotIn("slot-h:", rendered)

    def test_freeze_edit_preserves_belah_par_tarik_kata_colbreak_and_gambar_keputusan(self):
        body_complex = """#import "/template_jurnal.typ": *

#kolom[
#colbreak()
#pm(17);Paragraph stretched in freeze mode.#pe(17)

#pm(40);Target paragraph with stolen words.#pe(40)#linebreak(justify: true)

#colbreak()
#lanjutan[#pm(41);Remaining words of paragraph forty one.#pe(41)]

#pm(71);First half before table.#pe(71)#linebreak(justify: true)
]
#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "tempat", nomor: 7, label: [Table 3.], isi: [Caption])[
#table(
  columns: 2,
  table.header(table.cell()[A], table.cell()[B]),
  table.cell()[1], table.cell()[2],
)
]
#kolom[
#lanjutan[#pf(71, 1);Second half after table.#pe(71, bagian: 1)]

#gambar("media/fig1.png", lebar-word: 300pt, penuh: true, keputusan: "tunda", skala: 0.730, nomor: 9, label: [Figure 5.], isi: [Fig])
]
"""
        dok = self._parse_dok(body_complex)
        p17 = next(b for b in dok["blocks"] if b["src"].get("pm") == 17)
        p17["style"].update({
            "unlocked_in_freeze": True,
            "freeze_slot_h": 22.0,
            "leading": 11.0,
        })
        rendered = editor_blok.render_body(body_complex, dok)
        self.assertIn("#beku(0pt, 0pt, slot-h: 22pt, freeze-leading: 11pt)[#pm(17);", rendered)
        self.assertIn("#lanjutan[#pf(71, 1);Second half after table.#pe(71, bagian: 1)]", rendered)
        self.assertIn("#lanjutan[#pm(41);Remaining words of paragraph forty one.#pe(41)]", rendered)
        self.assertIn('#gambar("media/fig1.png"', rendered)
        self.assertIn('keputusan: "tunda"', rendered)

    def test_flow_leading_wrapper_roundtrips_clean_ui_text_and_style(self):
        body_init = """#import "/template_jurnal.typ": *

#kolom[
#pm(1);This is an ordinary paragraph in flow mode.#pe(1)
]
"""
        dok = self._parse_dok(body_init)
        p1 = next(b for b in dok["blocks"] if b["src"].get("pm") == 1)
        p1["style"]["leading"] = 2.75

        rendered = editor_blok.render_body(body_init, dok)
        self.assertIn("#[#set par(leading: 2.75pt); #pm(1);This is an ordinary paragraph in flow mode. #pe(1)", rendered)

        dok_re = self._parse_dok(rendered)
        p1_re = next(b for b in dok_re["blocks"] if b["src"].get("pm") == 1)
        self.assertEqual(p1_re["text"], "This is an ordinary paragraph in flow mode.")
        self.assertAlmostEqual(p1_re["style"]["leading"], 2.75, places=2)
        self.assertFalse(p1_re["style"]["frozen"])

    def test_typst_stretch_zero_reflow_freeze_and_clean_flow_qa(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="tmp_stretch_") as td:
            td_p = Path(td)
            rel_td = td_p.relative_to(BASE).as_posix()
            meta_json = td_p / "meta.json"
            main_typ = td_p / "main.typ"
            pdf_out = td_p / "out.pdf"
            meta_json.write_text(json.dumps({
                "judul": "Smart Paragraph Stretch QA Test",
                "judul_kalimat": "Smart paragraph stretch qa test",
                "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                "afiliasi": ["Inst"],
                "afiliasi_nomor": ["1"],
                "email": "a@example.com",
                "riwayat": {"diterima": "1", "disetujui": "2", "terbit": "3"},
                "abstrak": " ".join(["Abstract"] * 25),
                "kata_kunci": ["a", "b"],
                "sitasi_penulis": "Author, A.",
                "header_ganjil": "Author",
                "terbitan": {"volume": 5, "nomor": 4, "edisi": "December", "tahun": 2026, "halaman_awal": 849},
                "_halaman_akhir": 850,
            }), encoding="utf-8")

            p_four = " ".join(["Alpha" + str(i) for i in range(38)]) + "."
            p_two = "Short two line paragraph right below the stretched paragraph for orphan check."
            p_fill = " ".join(["Beta" + str(i) for i in range(420)]) + "."

            def _compile_and_measure(body_src):
                body_typ = td_p / "body.typ"
                body_typ.write_text('#import "/template_jurnal.typ": *\n' + body_src, encoding="utf-8")
                main_typ.write_text(
                    '#import "/template_jurnal.typ": *\n'
                    '#let cfg = json("/jurnal/bsscd/config.json")\n'
                    f'#let meta = json("/{rel_td}/meta.json")\n'
                    '#show: artikel.with(cfg, meta)\n'
                    f'#include "/{rel_td}/body.typ"\n',
                    encoding="utf-8",
                )
                subprocess.run(
                    [build.TYPST, "compile", "--root", str(BASE),
                     "--font-path", str(BASE / "fonts"), str(main_typ), str(pdf_out)],
                    check=True, capture_output=True,
                )
                pos, err = build.kueri_posisi(str(main_typ))
                self.assertIsNotNone(pos, err)
                return pos

            base_body = (
                f"#pm(1);{p_four} #pe(1)\n\n"
                f"#pm(2);{p_two} #pe(2)\n\n"
                f"#pm(3);{p_fill} #pe(3)\n"
            )
            pos_base = _compile_and_measure(base_body)

            # 1) Freeze stretch: leading extends p(1) bottom by +11pt while top edge & p(2) stay at 0.00pt shift
            freeze_body = (
                f"#beku(0pt, 0pt, slot-h: 44pt, freeze-leading: 3.667pt)[#pm(1);{p_four} #pe(1)]\n\n"
                f"#pm(2);{p_two} #pe(2)\n\n"
                f"#pm(3);{p_fill} #pe(3)\n"
            )
            pos_freeze = _compile_and_measure(freeze_body)
            self.assertAlmostEqual(pos_freeze["pm-1"][3], pos_base["pm-1"][3], delta=0.05)
            self.assertAlmostEqual(pos_freeze["frag-akhir-1-0"][3] - pos_base["frag-akhir-1-0"][3], 11.0, delta=0.08)
            self.assertAlmostEqual(pos_freeze["pm-2"][3], pos_base["pm-2"][3], delta=0.05)
            self.assertEqual(build.baris_luar_grid(str(pdf_out), pos_freeze, freeze_body), [])
            tunggal_freeze = [t for t in build.baris_tunggal(str(pdf_out), pos_freeze, freeze_body)
                              if not (t.get("pm") and t.get("pm") in build.pm_beku_teks(freeze_body))]
            self.assertEqual(tunggal_freeze, [])

            # 2) Flow stretch: leading extends p(1) bottom by +11pt, p(2) flows down +11pt, 0 grid/widow errors
            flow_body = (
                f"#[#set par(leading: 3.667pt); #pm(1);{p_four} #pe(1)]\n\n"
                f"#pm(2);{p_two} #pe(2)\n\n"
                f"#pm(3);{p_fill} #pe(3)\n"
            )
            pos_flow = _compile_and_measure(flow_body)
            self.assertAlmostEqual(pos_flow["pm-1"][3], pos_base["pm-1"][3], delta=0.05)
            self.assertAlmostEqual(pos_flow["frag-akhir-1-0"][3] - pos_base["frag-akhir-1-0"][3], 11.0, delta=0.08)
            self.assertAlmostEqual(pos_flow["pm-2"][3] - pos_base["pm-2"][3], 11.0, delta=0.08)
            self.assertEqual(build.baris_luar_grid(str(pdf_out), pos_flow, flow_body), [])
            tunggal_flow = build.baris_tunggal(str(pdf_out), pos_flow, flow_body)
            self.assertEqual(tunggal_flow, [])

    def test_pm_beku_bergeser_excludes_in_place_stretched_blocks(self):
        sample = """#import "/template_jurnal.typ": *

#kolom[
#beku(0pt, 0pt, slot-h: 176pt, freeze-leading: 0.733pt)[#pm(22);Stretched in place.#pe(22)]
#beku(0pt, 11pt)[#pm(23);Shifted vertically.#pe(23)]
#beku(-5.5pt, 0pt, slot-h: 44pt)[#pm(24);Shifted horizontally.#pe(24)]
]
"""
        self.assertEqual(build.pm_beku_teks(sample), {22, 23, 24})
        self.assertEqual(build.pm_beku_bergeser_teks(sample), {23, 24})

    def test_auto_slot_h_beku_locks_unstretched_height_and_guards_multi_seg(self):
        body_src = """#import "/template_jurnal.typ": *

#kolom[
#pm(1);Single segment paragraph stretched without slot_h.#pe(1)

#pm(2);Previously flow-stretched paragraph recovers base height.#pe(2)

#pm(3);Multi segment paragraph across columns.#pe(3)
]
"""
        dok = self._parse_dok(body_src)
        p1 = next(b for b in dok["blocks"] if b["src"].get("pm") == 1)
        p2 = next(b for b in dok["blocks"] if b["src"].get("pm") == 2)
        p3 = next(b for b in dok["blocks"] if b["src"].get("pm") == 3)
        p2["style"]["leading"] = 1.467
        peta_lama = {
            "blocks": [
                {"id": p1["id"], "page": 6, "column": 2, "height": 176.0},
                {"id": p2["id"], "page": 6, "column": 2, "height": 198.0},
                {"id": p3["id"], "page": 6, "column": 1, "height": 130.0},
                {"id": p3["id"], "page": 6, "column": 2, "height": 297.0},
            ]
        }
        with tempfile.TemporaryDirectory(dir=BASE, prefix="tmp_autoslot_") as td:
            res = editor_blok._aplikasi_edits_dan_splits_memori(
                td,
                dok,
                body_src,
                {},
                peta_lama,
                [],
                [
                    {
                        "block_id": p1["id"],
                        "style": {
                            "frozen": False,
                            "unlocked_in_freeze": True,
                            "freeze_x": 0.0,
                            "freeze_y": 0.0,
                            "leading": 1.467,
                        },
                    },
                    {
                        "block_id": p2["id"],
                        "style": {
                            "frozen": False,
                            "unlocked_in_freeze": True,
                            "freeze_x": 0.0,
                            "freeze_y": 0.0,
                            "leading": 0.733,
                        },
                    },
                ],
                [],
            )
            self.assertTrue(res["ok"])
            self.assertAlmostEqual(p1["style"]["freeze_slot_h"], 176.0, places=1)
            self.assertAlmostEqual(p2["style"]["freeze_slot_h"], 176.0, places=1)
            self.assertEqual(res["multi_seg_ids"], {p3["id"]})

            rendered_p1 = "\n".join(editor_blok._baris_blok_teks(p1, multi_seg_ids=res["multi_seg_ids"]))
            self.assertIn("slot-h: 176pt", rendered_p1)
            self.assertIn("freeze-leading: 1.467pt", rendered_p1)

            # Multi-seg guard: without slot-h and without x/y shift, never emit non-breakable freeze-w box
            p3["style"].update({
                "frozen": False,
                "unlocked_in_freeze": True,
                "freeze_w": 213.6,
                "leading": 0.3,
                "freeze_slot_h": 0.0,
            })
            rendered_p3 = "\n".join(editor_blok._baris_blok_teks(p3, multi_seg_ids=res["multi_seg_ids"]))
            self.assertIn("boleh-pecah: true", rendered_p3)
            self.assertNotIn("freeze-w:", rendered_p3)

    def test_freeze_stretch_in_place_has_zero_lubang_and_zero_offgrid_column_deficit(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="tmp_qafreeze_") as td:
            td_p = Path(td)
            rel_td = td_p.relative_to(BASE).as_posix()
            meta_json = td_p / "meta.json"
            main_typ = td_p / "main.typ"
            pdf_out = td_p / "out.pdf"
            meta_json.write_text(json.dumps({
                "judul": "Freeze In-Place Stretch Column QA",
                "judul_kalimat": "Freeze in-place stretch column qa",
                "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                "afiliasi": ["Inst"],
                "afiliasi_nomor": ["1"],
                "email": "a@example.com",
                "riwayat": {"diterima": "1", "disetujui": "2", "terbit": "3"},
                "abstrak": " ".join(["Abstract"] * 25),
                "kata_kunci": ["a", "b"],
                "sitasi_penulis": "Author, A.",
                "header_ganjil": "Author",
                "terbitan": {"volume": 6, "nomor": 2, "edisi": "December", "tahun": 2026, "halaman_awal": 849},
                "_halaman_akhir": 851,
            }), encoding="utf-8")

            p1 = " ".join(["Alpha" + str(i) for i in range(600)]) + "."
            p2 = " ".join(["Beta" + str(i) for i in range(110)]) + "."
            p3 = " ".join(["Gamma" + str(i) for i in range(380)]) + "."
            tbl_rows = ",\n  ".join(
                f"table.cell()[R{r}C1], table.cell()[R{r}C2]" for r in range(1, 9)
            )
            tbl_block = (
                '#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "tempat", nomor: 1, label: [Table 1.], isi: [Test table])[\n'
                '#table(\n  columns: 2,\n  table.header(table.cell()[H1], table.cell()[H2]),\n'
                f'  {tbl_rows},\n)\n]\n'
            )

            def _compile(body_src):
                (td_p / "body.typ").write_text('#import "/template_jurnal.typ": *\n' + body_src, encoding="utf-8")
                main_typ.write_text(
                    '#import "/template_jurnal.typ": *\n'
                    '#let cfg = json("/jurnal/bsscd/config.json")\n'
                    f'#let meta = json("/{rel_td}/meta.json")\n'
                    '#show: artikel.with(cfg, meta)\n'
                    f'#include "/{rel_td}/body.typ"\n',
                    encoding="utf-8",
                )
                subprocess.run(
                    [build.TYPST, "compile", "--root", str(BASE),
                     "--font-path", str(BASE / "fonts"), str(main_typ), str(pdf_out)],
                    check=True, capture_output=True,
                )
                pos, err = build.kueri_posisi(str(main_typ))
                self.assertIsNotNone(pos, err)
                return pos

            base_body = (
                f"#kolom[\n#pm(1);{p1} #pe(1)\n\n#pm(2);{p2} #pe(2)\n]\n\n"
                f"{tbl_block}\n"
                f"#colbreak()\n"
                f"#lanjutan[#pm(3);{p3} #pe(3)]\n"
            )
            pos_base = _compile(base_body)
            h_p2 = max(11.0, round((pos_base["frag-akhir-2-0"][3] + 2.2) - pos_base["pm-2"][3], 1))
            hal_p2 = pos_base["pm-2"][1]
            kols_base = {(k["hal"], k["kol"]): k for k in build.ukur_kolom(str(pdf_out), pos_base, base_body)}

            # Stretch p(2) slightly off-grid inside locked slot-h above Table 1 + downstream #colbreak()
            stretched_body = (
                f"#kolom[\n#pm(1);{p1} #pe(1)\n\n"
                f"#beku(0pt, 0pt, slot-h: {h_p2:g}pt, freeze-leading: 0.9pt)[#pm(2);{p2} #pe(2)]\n]\n\n"
                f"{tbl_block}\n"
                f"#colbreak()\n"
                f"#lanjutan[#pm(3);{p3} #pe(3)]\n"
            )
            pos_str = _compile(stretched_body)
            # Zero downstream reflow: Table 1 and pm(3) do not move!
            self.assertAlmostEqual(pos_str["objek-info-1"][3], pos_base["objek-info-1"][3], delta=0.05)
            self.assertEqual(pos_str["pm-3"][1], pos_base["pm-3"][1])
            self.assertAlmostEqual(pos_str["pm-3"][3], pos_base["pm-3"][3], delta=0.05)

            # QA must not hallucinate lubang_kolom or drop pm(2) from ukur_kolom on hal_p2!
            penuh = {1: True}
            lb = build.lubang_kolom(str(pdf_out), pos_str, penuh, stretched_body)
            self.assertEqual([x for x in lb if x["hal"] == hal_p2], [])
            kols_str = {(k["hal"], k["kol"]): k for k in build.ukur_kolom(str(pdf_out), pos_str, stretched_body)}
            self.assertFalse(kols_str[(hal_p2, 1)]["kosong"])
            self.assertGreaterEqual(
                kols_str[(hal_p2, 1)]["akhir_baseline"],
                kols_base[(hal_p2, 1)]["akhir_baseline"] + 5.0,
            )
            self.assertEqual(build.baris_luar_grid(str(pdf_out), pos_str, stretched_body), [])

    def test_render_body_preserves_and_stretches_lanjutan_pf_post_table(self):
        body = (
            '#import "/template_jurnal.typ": *\n\n'
            '#kolom[\n'
            '#pm(71);First part before table#pe(71)#linebreak(justify: true)\n'
            ']\n\n'
            '#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "tempat", nomor: 3, label: [Table 3.], isi: [Cap])[\n'
            '#table(columns: 2, table.header(table.cell()[A], table.cell()[B]), table.cell()[1], table.cell()[2])\n'
            ']\n\n'
            '#kolom[\n'
            '#lanjutan[#pf(71, 1);Second part after table continues cleanly.#pe(71, bagian: 1)]\n'
            ']\n'
        )
        dok = self._parse_dok(body)
        blks = [b for b in dok["blocks"] if b["jenis"] == "paragraph"]
        self.assertEqual(len(blks), 2)
        b_pre, b_post = blks[0], blks[1]
        self.assertEqual(b_pre["src"].get("pm"), 71)
        self.assertTrue(b_pre["style"].get("justify_last"))
        self.assertEqual(b_post["src"].get("pf_pm"), 71)
        self.assertEqual(b_post["src"].get("pf_seg"), 1)

        # Untouched render_body must preserve both parts verbatim
        untouched = editor_blok.render_body(body, dok)
        self.assertIn("#pm(71);First part before table#pe(71)#linebreak(justify: true)", untouched)
        self.assertIn("#lanjutan[#pf(71, 1);Second part after table continues cleanly.#pe(71, bagian: 1)]", untouched)

        # Applying Freeze stretch on the independent #pf(71, 1) block must wrap it in #beku(...)
        b_post["style"]["unlocked_in_freeze"] = True
        b_post["style"]["leading"] = 1.2
        b_post["style"]["freeze_slot_h"] = 33.0
        stretched = editor_blok.render_body(body, dok)
        self.assertIn("#beku(0pt, 0pt, tanpa-inden: true, slot-h: 33pt, freeze-leading: 1.2pt)[#lanjutan[#pf(71, 1);Second part after table continues cleanly.", stretched)

        # Roundtrip parse must recover leading & freeze_slot_h on the pf_pm block
        dok2 = self._parse_dok(stretched)
        b_post2 = next(b for b in dok2["blocks"] if b["src"].get("pf_pm") == 71)
        self.assertAlmostEqual(b_post2["style"]["leading"], 1.2, places=2)
        self.assertAlmostEqual(b_post2["style"]["freeze_slot_h"], 33.0, places=2)

    def test_render_body_multi_seg_beku_kol_roundtrip_and_build_detectors(self):
        for kind in ("paragraph", "reference"):
            with self.subTest(kind=kind):
                if kind == "paragraph":
                    body = '#import "/template_jurnal.typ": *\n\n#pm(12);Part one text. Part two text.#pe(12)\n'
                else:
                    body = '#import "/template_jurnal.typ": *\n\n#referensi[#pm(12);Part one text. Part two text.#pe(12)]\n'
                dok = self._parse_dok(body)
                blk = dok["blocks"][0]
                blk["src"]["seg_pieces"] = ["Part one text.", "Part two text."]
                blk["style"]["unlocked_in_freeze"] = True
                blk["style"]["seg_leadings"] = {"0": 0.0, "1": 1.1}
                blk["style"]["seg_slot_hs"] = {"0": 44.0, "1": 33.0}

                rendered = editor_blok.render_body(body, dok)
                self.assertIn("#beku-kol(0pt, 0pt,", rendered)
                self.assertIn("slot-hs: (44pt, 33pt)", rendered)
                self.assertIn("freeze-leadings: (0pt, 1.1pt)", rendered)
                self.assertIn("pisahkan-kolom: false", rendered)
                if kind == "reference":
                    self.assertIn("#lanjutan-ref[#pf(12, 1);Part two text.", rendered)

                dok2 = self._parse_dok(rendered)
                blk2 = dok2["blocks"][0]
                self.assertEqual(blk2["jenis"], kind)
                self.assertEqual(blk2["src"].get("seg_pieces"), ["Part one text.", "Part two text."])
                self.assertAlmostEqual(blk2["style"]["seg_leadings"]["0"], 0.0, places=2)
                self.assertAlmostEqual(blk2["style"]["seg_leadings"]["1"], 1.1, places=2)
                self.assertAlmostEqual(blk2["style"]["seg_slot_hs"]["0"], 44.0, places=2)
                self.assertAlmostEqual(blk2["style"]["seg_slot_hs"]["1"], 33.0, places=2)

                self.assertIn(12, build.pm_beku_teks(rendered))
                self.assertIn(12, build.pm_leading_teks(rendered))

        # #pf(71, 1) wrapped in #beku(...) must also be detected and exempted in _rentang_pm_terkecuali
        pf_body = "#beku(0pt, 0pt, slot-h: 33pt, freeze-leading: 1.2pt)[#lanjutan[#pf(71, 1);Continued.#pe(71, bagian: 1)]]"
        self.assertIn(71, build.pm_beku_teks(pf_body))
        self.assertIn(71, build.pm_leading_teks(pf_body))
        pos_mock = {"frag-awal-71-1": [0, 15, 76.5, 110.0], "frag-akhir-71-1": [0, 15, 76.5, 132.0]}
        rentang = build._rentang_pm_terkecuali(pos_mock, {71})
        self.assertTrue(any(r[0] == 15 and r[1] == 0 and r[2] <= 110.0 and r[3] >= 132.0 for r in rentang))

    def test_pecah_blok_memori_justify_last_and_reference_lanjutan(self):
        # Verify deferral keys protect new stretch fields when cutting an already-stretched block
        for k in ("leading", "freeze_slot_h", "seg_leadings", "seg_slot_hs", "freeze_w", "tracking"):
            self.assertIn(k, editor_blok._FREEZE_DEFER_KEYS)

        # 1) Splitting a paragraph sets justify_last=True, emits #linebreak(justify: true), and clears stretch keys
        body_p = '#import "/template_jurnal.typ": *\n\n#kolom[\n#pm(5);Alpha beta gamma delta epsilon. Zeta eta theta iota.#pe(5)\n]\n'
        dok_p = self._parse_dok(body_p)
        blk_p = dok_p["blocks"][0]
        blk_p["style"]["seg_leadings"] = {"0": 0.5, "1": 1.0}
        blk_p["style"]["seg_slot_hs"] = {"0": 44.0, "1": 33.0}
        blk_p["style"]["freeze_slot_h"] = 77.0
        ok, info, _ = editor_blok._pecah_blok_memori(
            dok_p, {"block_id": blk_p["id"], "split_ratio": 0.5, "colbreak": True}
        )
        self.assertTrue(ok)
        new_id = info["new_id"]
        b1 = next(b for b in dok_p["blocks"] if b["id"] == blk_p["id"])
        b2 = next(b for b in dok_p["blocks"] if b["id"] == new_id)
        self.assertTrue(b1["style"].get("justify_last"))
        self.assertFalse(b1["style"].get("seg_leadings"))
        self.assertFalse(b1["style"].get("seg_slot_hs"))
        self.assertEqual(b1["style"].get("freeze_slot_h"), 0.0)
        self.assertFalse(b2["style"].get("seg_leadings"))
        self.assertFalse(b2["style"].get("seg_slot_hs"))
        out_p = editor_blok.render_body(body_p, dok_p)
        self.assertIn("#linebreak(justify: true)", out_p)

        # 2) Splitting a reference preserves justify_last=True on first half and wraps second half in #lanjutan-ref[...]
        body_r = '#import "/template_jurnal.typ": *\n\n#kolom[\n#referensi[#pm(6);Author, A. (2024). Journal of Testing, 10(2), 100-120.#pe(6)]\n]\n'
        dok_r = self._parse_dok(body_r)
        bid_r = dok_r["blocks"][0]["id"]
        ok_r, info_r, _ = editor_blok._pecah_blok_memori(
            dok_r, {"block_id": bid_r, "split_ratio": 0.5, "colbreak": True}
        )
        self.assertTrue(ok_r)
        new_id_r = info_r["new_id"]
        br1 = next(b for b in dok_r["blocks"] if b["id"] == bid_r)
        br2 = next(b for b in dok_r["blocks"] if b["id"] == new_id_r)
        self.assertTrue(br1["style"].get("justify_last"))
        self.assertEqual(br2["src"].get("form"), "lanjutan_ref")
        out_r = editor_blok.render_body(body_r, dok_r)
        self.assertIn("#linebreak(justify: true)", out_r)
        self.assertIn("#lanjutan-ref[", out_r)

    def test_typst_multi_seg_beku_kol_zero_shift_and_cut_justify(self):
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        kerja_dir = BASE / "kerja"
        kerja_dir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=kerja_dir) as td:
            td_p = Path(td)
            rel_td = os.path.relpath(td_p, BASE).replace("\\", "/")
            (td_p / "meta.json").write_text(json.dumps({
                "judul": "Multi Seg Zero Shift QA",
                "judul_kalimat": "Multi seg zero shift qa",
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
                "_halaman_akhir": 3,
            }), encoding="utf-8")
            main_typ = td_p / "main.typ"
            pdf_out = td_p / "hasil.pdf"

            def _compile(body_src):
                (td_p / "body.typ").write_text('#import "/template_jurnal.typ": *\n' + body_src, encoding="utf-8")
                main_typ.write_text(
                    '#import "/template_jurnal.typ": *\n'
                    '#let cfg = json("/jurnal/bsscd/config.json")\n'
                    f'#let meta = json("/{rel_td}/meta.json")\n'
                    '#show: artikel.with(cfg, meta)\n'
                    f'#include "/{rel_td}/body.typ"\n',
                    encoding="utf-8",
                )
                subprocess.run(
                    [build.TYPST, "compile", "--root", str(BASE),
                     "--font-path", str(BASE / "fonts"), str(main_typ), str(pdf_out)],
                    check=True, capture_output=True,
                )
                pos, err = build.kueri_posisi(str(main_typ))
                self.assertIsNotNone(pos, err)
                return pos

            p_lead = "This introductory filler fills the upper region of column one steadily across several normal lines so that the following multi-segment paragraph lands near the column bottom and wraps naturally into column two without awkward manual breaks. " * 4
            p_multi_1 = "First segment of the multi-column paragraph sits near the bottom of column one before flowing upward."
            p_multi_2 = "Second segment continues cleanly at the top of column two with enough sentences to test stretching."
            p_after = "Downstream paragraph after the multi-segment block must keep its exact position."
            tbl = (
                '#tabel(jumlah-kolom: 2, penuh: false, kepala: 1, di-tempat: true, keputusan: "tempat", nomor: 1, label: [Table 1.], isi: [Downstream])[\n'
                '#table(columns: 2, table.header(table.cell()[A], table.cell()[B]), table.cell()[1], table.cell()[2])\n'
                ']\n'
            )
            # Compile baseline with unstretched #beku-kol and stretched seg 1
            body_beku_0 = (
                f'#kolom[\n#pm(1);{p_lead} #pe(1)\n\n'
                f'#beku-kol(0pt, 0pt, slot-hs: (33pt, 33pt), freeze-leadings: (0pt, 0pt), pisahkan-kolom: false)[#pm(2);{p_multi_1}][{p_multi_2}#pe(2)]\n\n'
                f'#pm(3);{p_after} #pe(3)\n]\n\n{tbl}'
            )
            pos_b0 = _compile(body_beku_0)
            body_beku_1 = body_beku_0.replace("freeze-leadings: (0pt, 0pt)", "freeze-leadings: (0pt, 1.0pt)")
            pos_b1 = _compile(body_beku_1)
            self.assertAlmostEqual(pos_b1["pm-3"][3], pos_b0["pm-3"][3], delta=0.05)
            self.assertAlmostEqual(pos_b1["objek-info-1"][3], pos_b0["objek-info-1"][3], delta=0.05)
            self.assertEqual(build.baris_luar_grid(str(pdf_out), pos_b1, body_beku_1), [])
            self.assertEqual(build.lubang_kolom(str(pdf_out), pos_b1, {pos_b1["pm-2"][1]: True}, body_beku_1), [])

            # Also verify #linebreak(justify: true) stretches the last line of the first half across column 1
            just_line = "First half ends with words to justify cleanly."
            ragged_body = f'#kolom[\n#pm(1);Beginning text fills first line cleanly. {just_line}#linebreak()\n\n#colbreak()\n#lanjutan[Second half in col two.]\n]\n'
            just_body = ragged_body.replace("#linebreak()", "#linebreak(justify: true)")

            def _last_x1_col1(b_src):
                _compile(b_src)
                doc_pdf = fitz.open(str(pdf_out))
                try:
                    d = doc_pdf[0].get_text("dict")
                    xs = []
                    for blk in d.get("blocks", []):
                        for ln in blk.get("lines", []):
                            bbox = ln.get("bbox", [0, 0, 0, 0])
                            txt = "".join(s.get("text", "") for s in ln.get("spans", []))
                            if "justify cleanly" in txt and bbox[0] < 200:
                                xs.append(bbox[2])
                    return max(xs)
                finally:
                    doc_pdf.close()

            x1_ragged = _last_x1_col1(ragged_body)
            x1_just = _last_x1_col1(just_body)
            self.assertLess(x1_ragged, 275.0)
            self.assertGreaterEqual(x1_just, 285.0)

    def test_simpan_peta_normalizes_baseline_top_for_lanjutan_pf_and_reference(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "meta.json").write_text(json.dumps({"terbitan": {"halaman_awal": 868}}), encoding="utf-8")
            (Path(td) / "body.typ").write_text(
                '#import "/template_jurnal.typ": *\n\n'
                '#kolom[\n'
                '#lanjutan[#pf(71, 1);Post table continuation.#pe(71, bagian: 1)]\n\n'
                '#referensi[#pm(95);Cross page ref entry.#pe(95)]\n'
                ']\n',
                encoding="utf-8",
            )
            pos = {
                "frag-awal-71-1": [0, 15, 76.535, 408.2],
                "frag-akhir-71-1": [0, 15, 250.0, 474.2],
                "pm-95": [0, 19, 305.135, 716.2],
                "frag-awal-95-0": [0, 19, 305.135, 716.2],
                "frag-akhir-95-0": [0, 20, 250.0, 111.2],
            }
            editor_blok._simpan_peta_tata_letak(td, pos, halaman=20)
            peta = json.loads((Path(td) / "layout_map.json").read_text(encoding="utf-8"))
            s_pf = [s for s in peta["blocks"] if s["id"] == "p-001"]
            s_ref = [s for s in peta["blocks"] if s["id"] == "ref-001"]
            self.assertEqual(len(s_pf), 1)
            self.assertAlmostEqual(s_pf[0]["y"], 399.4, delta=0.1)
            self.assertAlmostEqual(s_pf[0]["height"], 77.0, delta=0.1)
            self.assertEqual(len(s_ref), 2)
            self.assertAlmostEqual(s_ref[0]["y"], 707.4, delta=0.1)
            self.assertAlmostEqual(s_ref[0]["height"], 55.0, delta=0.1)

    def test_batasi_stretch_batas_halaman_clamps_single_and_multi_seg_at_footer_and_object(self):
        # 1) Single-seg near footer (11pt room above 762.4): leading=3.0 (over 24pt on 9 lines) clamps to 1.375pt
        dok = {
            "blocks": [
                {
                    "id": "p-near",
                    "jenis": "paragraph",
                    "tipe": "paragraph",
                    "style": editor_blok.normal_gaya("paragraph", {
                        "unlocked_in_freeze": True, "freeze_slot_h": 99.0, "leading": 3.0,
                    }),
                },
                {
                    "id": "p-above",
                    "jenis": "paragraph",
                    "tipe": "paragraph",
                    "style": editor_blok.normal_gaya("paragraph", {
                        "unlocked_in_freeze": True, "freeze_slot_h": 22.0, "leading": 4.0,
                    }),
                },
                {
                    "id": "p-multi",
                    "jenis": "paragraph",
                    "tipe": "paragraph",
                    "style": editor_blok.normal_gaya("paragraph", {
                        "unlocked_in_freeze": True,
                        "seg_slot_hs": {"0": 88.0, "1": 44.0},
                        "seg_leadings": {"0": 2.0, "1": 5.0},
                    }),
                },
                {
                    "id": "p-flow",
                    "jenis": "paragraph",
                    "tipe": "paragraph",
                    "style": editor_blok.normal_gaya("paragraph", {"leading": 3.0}),
                },
            ]
        }
        peta = {
            "blocks": [
                {"id": "p-near", "type": "paragraph", "page": 1, "column": 2, "x": 305.14, "y": 652.4, "height": 99.0},
                {"id": "p-above", "type": "paragraph", "page": 1, "column": 1, "x": 76.54, "y": 542.4, "height": 22.0},
                {"id": "fig-004", "type": "figure", "page": 1, "column": 0, "span": "page", "x": 76.54, "y": 566.0, "height": 80.0},
                {"id": "p-multi", "type": "paragraph", "page": 1, "column": 1, "x": 76.54, "y": 400.0, "height": 88.0, "segment": 0},
                {"id": "p-multi", "type": "paragraph", "page": 2, "column": 2, "x": 305.14, "y": 718.4, "height": 44.0, "segment": 1},
                {"id": "p-flow", "type": "paragraph", "page": 2, "column": 2, "x": 305.14, "y": 700.0, "height": 62.4},
            ]
        }
        editor_blok._batasi_stretch_batas_halaman(dok, peta, "", {"p-near", "p-above", "p-multi", "p-flow"})
        by_id = {b["id"]: b for b in dok["blocks"]}
        self.assertGreaterEqual(by_id["p-near"]["style"]["leading"], 1.375)
        self.assertLessEqual(by_id["p-near"]["style"]["leading"], 1.5)
        self.assertEqual(by_id["p-above"]["style"]["leading"], 0.0)
        self.assertAlmostEqual(by_id["p-multi"]["style"]["seg_leadings"]["0"], 2.0, places=3)
        self.assertEqual(by_id["p-multi"]["style"]["seg_leadings"]["1"], 0.0)
        # Flow mode block (not frozen / no freeze_slot_h) stays untouched so Typst reflows normally
        self.assertEqual(by_id["p-flow"]["style"]["leading"], 3.0)

        # Positive #kaki-naik(1, 22.0pt) restricts p-near further so leading clamps to 0.0
        dok["blocks"][0]["style"]["leading"] = 2.0
        editor_blok._batasi_stretch_batas_halaman(dok, peta, "#kaki-naik(1, 22.0pt)\n", {"p-near"})
        self.assertEqual(dok["blocks"][0]["style"]["leading"], 0.0)

        # Negative #kaki-naik(1, -11.0pt) expands limit by +11pt so p-near allows larger stretch (~2.875)
        dok["blocks"][0]["style"]["leading"] = 2.5
        editor_blok._batasi_stretch_batas_halaman(dok, peta, "#kaki-naik(1, -11.0pt)\n", {"p-near"})
        self.assertAlmostEqual(dok["blocks"][0]["style"]["leading"], 2.5, places=3)

        # Exactly 11pt gap (fig-004 at y=575.4 for p-above ending at 564.4) leaves 0 stretch room above 11pt object clearance
        peta_flush11 = json.loads(json.dumps(peta))
        peta_flush11["blocks"][2]["y"] = 575.4
        dok["blocks"][1]["style"]["leading"] = 11.0
        editor_blok._batasi_stretch_batas_halaman(dok, peta_flush11, "", {"p-above"})
        self.assertEqual(dok["blocks"][1]["style"]["leading"], 0.0)

        # A 22pt gap (fig-004 at y=586.4 -> 11pt stretch + 11pt object clearance) permits leading == 11.0
        peta_gap = json.loads(json.dumps(peta))
        peta_gap["blocks"][2]["y"] = 586.4
        dok["blocks"][1]["style"]["leading"] = 11.0
        editor_blok._batasi_stretch_batas_halaman(dok, peta_gap, "", {"p-above"})
        self.assertGreater(dok["blocks"][1]["style"]["leading"], 9.0)

    def test_typst_cut_and_stretch_near_footer_never_overflows_baris_luber(self):
        kerja_dir = BASE / "kerja"
        kerja_dir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=kerja_dir) as td:
            td_p = Path(td)
            rel_td = os.path.relpath(td_p, BASE).replace("\\", "/")
            (td_p / "meta.json").write_text(json.dumps({
                "judul": "Cut Stretch Footer Guard",
                "judul_kalimat": "Cut stretch footer guard",
                "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                "afiliasi": ["Inst"],
                "afiliasi_nomor": ["1"],
                "email": "a@example.com",
                "riwayat": {"diterima": "1", "disetujui": "2", "terbit": "3"},
                "abstrak": " ".join(["Abstract"] * 25),
                "kata_kunci": ["a", "b"],
                "sitasi_penulis": "Author, A.",
                "header_ganjil": "Author",
                "terbitan": {"volume": 6, "nomor": 2, "edisi": "December", "tahun": 2026, "halaman_awal": 880},
                "_halaman_akhir": 882,
            }), encoding="utf-8")

            p1 = " ".join(["Intro" + str(i) for i in range(420)]) + "."
            p2 = " ".join(["Target" + str(i) for i in range(120)]) + "."
            p3 = " ".join(["After" + str(i) for i in range(180)]) + "."
            body_src = (
                '#import "/template_jurnal.typ": *\n\n'
                '#kolom[\n'
                f'#pm(1);{p1} #pe(1)\n\n'
                f'#pm(2);{p2} #pe(2)\n\n'
                f'#pm(3);{p3} #pe(3)\n'
                ']\n'
            )
            (td_p / "body.typ").write_text(body_src, encoding="utf-8")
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
            pos0, err0 = build.kueri_posisi(str(td_p / "main.typ"))
            self.assertIsNotNone(pos0, err0)
            editor_blok._simpan_peta_tata_letak(str(td_p), pos0, halaman=build._jumlah_halaman(str(pdf_out)))
            lmap0 = json.loads((td_p / "layout_map.json").read_text(encoding="utf-8"))

            # Pick block residing at the bottom of column 1 page 1 (or page 2 col 1)
            cands = sorted(
                [s for s in lmap0["blocks"] if s["type"] == "paragraph" and s["height"] >= 33.0],
                key=lambda s: (s["y"] + s["height"]),
                reverse=True,
            )
            tgt = cands[0]
            res = editor_blok.aksi_save(str(td_p), {
                "splits": [{
                    "block_id": tgt["id"],
                    "split_ratio": 0.5,
                    "colbreak": False,
                    "frozen": True,
                    "freeze_x": 0,
                    "freeze_y": 0,
                    "cut_page": tgt["page"],
                    "cut_column": tgt["column"],
                    "cut_y": tgt["y"] + min(22.0, tgt["height"] * 0.5),
                }],
                "edits": [{
                    "block_id": tgt["id"] + "a",
                    "style": {
                        "frozen": False,
                        "unlocked_in_freeze": True,
                        "freeze_x": 0,
                        "freeze_y": 0,
                        "leading": 3.0,
                        "freeze_slot_h": max(11.0, tgt["height"] - 22.0),
                    },
                }],
            })
            self.assertTrue(res.get("ok"), res)
            self.assertEqual(build.baris_luber(str(pdf_out)), [])
            pos1, _ = build.kueri_posisi(str(td_p / "main.typ"))
            body1 = (td_p / "body.typ").read_text(encoding="utf-8")
            kol1 = build.ukur_kolom(str(pdf_out), pos1, body1)
            self.assertTrue(all((k.get("kurang") or 0.0) >= -1.0 for k in kol1), kol1)

    def test_simpan_peta_trims_short_multi_seg_and_aksi_save_kaki_naik_with_stretch(self):
        kerja_dir = BASE / "kerja"
        kerja_dir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=kerja_dir) as td:
            td_p = Path(td)
            rel_td = os.path.relpath(td_p, BASE).replace("\\", "/")
            (td_p / "meta.json").write_text(json.dumps({
                "judul": "Trim MultiSeg & Kaki Naik Stretch",
                "judul_kalimat": "Trim multiseg & kaki naik stretch",
                "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                "afiliasi": ["Inst"],
                "afiliasi_nomor": ["1"],
                "email": "a@example.com",
                "riwayat": {"diterima": "1", "disetujui": "2", "terbit": "3"},
                "abstrak": " ".join(["Abstract"] * 25),
                "kata_kunci": ["a", "b"],
                "sitasi_penulis": "Author, A.",
                "header_ganjil": "Author",
                "terbitan": {"volume": 6, "nomor": 2, "edisi": "December", "tahun": 2026, "halaman_awal": 828},
                "_halaman_akhir": 830,
            }), encoding="utf-8")

            # Use a tall paragraph + heading so column 2 page 1 ends short by >= 11pt above 762.4
            p1 = " ".join(["Alpha" + str(i) for i in range(420)]) + "."
            p2 = " ".join(["Beta" + str(i) for i in range(210)]) + "."
            p3 = " ".join(["Gamma" + str(i) for i in range(160)]) + "."
            body_src = (
                '#import "/template_jurnal.typ": *\n\n'
                '#kolom[\n'
                f'#pm(1);{p1} #pe(1)\n\n'
                '#celah()\n'
                '== #pm(2);Section Heading #pe(2)\n\n'
                f'#pm(3);{p2} #pe(3)\n\n'
                f'#pm(4);{p3} #pe(4)\n'
                ']\n'
            )
            (td_p / "body.typ").write_text(body_src, encoding="utf-8")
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
            pos0, err0 = build.kueri_posisi(str(td_p / "main.typ"))
            self.assertIsNotNone(pos0, err0)
            editor_blok._simpan_peta_tata_letak(str(td_p), pos0, halaman=build._jumlah_halaman(str(pdf_out)))
            lmap0 = json.loads((td_p / "layout_map.json").read_text(encoding="utf-8"))

            # Verify _batasi_stretch_batas_halaman trusts PDF word bottoms even if given an untrimmed peta_ref
            multi_ids = {s["id"] for s in lmap0["blocks"] if sum(1 for x in lmap0["blocks"] if x["id"] == s["id"]) >= 2}
            self.assertTrue(multi_ids, "Expected at least one multi-segment paragraph")
            by_id = {}
            for s in lmap0["blocks"]:
                by_id.setdefault(s["id"], []).append(s)
            mid_id = next(iter(multi_ids))
            first_seg = sorted(by_id[mid_id], key=lambda s: (s["page"], s["column"], s["y"]))[0]
            # Verify PDF-trimmed layout_map never inflates an intermediate segment past its actual lines when short
            pos_kol = build.ukur_kolom(str(pdf_out), pos0, body_src)
            match_kol = next(
                (k for k in pos_kol if k["hal"] == first_seg["page"] and k["kol"] == (first_seg["column"] - 1)),
                None,
            )
            if match_kol and (match_kol.get("kurang") or 0.0) >= 10.0:
                self.assertLessEqual(first_seg["y"] + first_seg["height"], 755.0)

            # Simulate stale untrimmed peta height=762.4 - y on first_seg + check _batasi_stretch_batas_halaman with pdf_path
            dok_tmp = editor_blok.muat_dokumen(str(td_p), tulis=False)
            blk_tmp = next(b for b in dok_tmp["blocks"] if b["id"] == mid_id)
            blk_tmp["style"]["seg_leadings"] = {"0": 0.45}
            stale_peta = json.loads(json.dumps(lmap0))
            stale_seg = next(s for s in stale_peta["blocks"] if s["id"] == mid_id and s["segment"] == first_seg["segment"])
            stale_seg["height"] = round(762.4 - stale_seg["y"], 3)
            if match_kol and (match_kol.get("kurang") or 0.0) >= 10.0:
                editor_blok._batasi_stretch_batas_halaman(
                    dok_tmp, stale_peta, body_src, {mid_id}, pdf_path=str(pdf_out),
                )
                self.assertGreater(blk_tmp["style"]["seg_leadings"]["0"], 0.3)

            # Combined kaki_naik[2] = -1 + positive leading stretch on 1-seg bottom-flush p-003 on page 2
            p2_cands = sorted(
                [s for s in lmap0["blocks"] if s["type"] == "paragraph" and s["page"] == 2 and s["id"] not in multi_ids and s["height"] >= 33.0],
                key=lambda s: (s["y"] + s["height"]),
                reverse=True,
            )
            self.assertTrue(p2_cands, lmap0["blocks"])
            tgt = p2_cands[0]
            res = editor_blok.aksi_save(str(td_p), {
                "kaki_naik": {"2": -1},
                "edits": [{
                    "block_id": tgt["id"],
                    "style": {
                        "frozen": False,
                        "unlocked_in_freeze": True,
                        "freeze_x": 0,
                        "freeze_y": 0,
                        "leading": 0.25,
                        "freeze_slot_h": tgt["height"],
                    },
                }],
            })
            self.assertTrue(res.get("ok"), res)
            dok_after = editor_blok.muat_dokumen(str(td_p), tulis=False)
            blk_after = next(b for b in dok_after["blocks"] if b["id"] == tgt["id"])
            self.assertAlmostEqual(blk_after["style"]["leading"], 0.25, places=3)
            # Confirm page 2 narrative lines stay within lowered footer (-11pt -> 771.2pt + ALIGN_EPS)
            max_y2 = max(
                s["origin"][1]
                for ln in build.baris_narasi_terlihat(str(pdf_out), 2)
                for s in ln.get("spans", [])
            )
            self.assertLessEqual(max_y2, 771.8)

    def test_no_indent_roundtrip_flow_freeze_and_h25pt_safety(self):
        # 1) Flow paragraph with no_indent=True -> emits #lanjutan[#pm(1);...] and roundtrips cleanly
        body = '#import "/template_jurnal.typ": *\n\n#kolom[\n#pm(1);First paragraph in flow mode.#pe(1)\n]\n'
        dok = self._parse_dok(body)
        blk = next(b for b in dok["blocks"] if b["src"].get("pm") == 1)
        editor_blok._terapkan_edit_memori(blk, {"style": {"no_indent": True}})
        rendered = editor_blok.render_body(body, dok)
        self.assertIn("#lanjutan[#pm(1);First paragraph in flow mode.", rendered)

        dok_rt = self._parse_dok(rendered)
        blk_rt = next(b for b in dok_rt["blocks"] if b["src"].get("pm") == 1)
        self.assertTrue(blk_rt["style"]["no_indent"])

        # 2) Toggle back no_indent=False -> emits #pm(1);... without #lanjutan[
        editor_blok._terapkan_edit_memori(blk_rt, {"style": {"no_indent": False}})
        rendered_back = editor_blok.render_body(rendered, dok_rt)
        self.assertIn("#pm(1);First paragraph in flow mode.", rendered_back)
        self.assertNotIn("#lanjutan[", rendered_back)

        # 3) Freeze mode roundtrip with no_indent=True -> emits tanpa-inden: true
        editor_blok._terapkan_edit_memori(
            blk_rt,
            {"style": {"no_indent": True, "frozen": True, "freeze_x": 0.0, "freeze_y": 0.0}},
        )
        rendered_freeze = editor_blok.render_body(rendered_back, dok_rt)
        self.assertIn("#beku(0pt, 0pt, tanpa-inden: true)[#lanjutan[#pm(1);", rendered_freeze)
        dok_frz = self._parse_dok(rendered_freeze)
        blk_frz = next(b for b in dok_frz["blocks"] if b["src"].get("pm") == 1)
        self.assertTrue(blk_frz["style"]["no_indent"])

        # 4) Legacy #h(-25pt) safety: parse detects no_indent=True, render_teks strips #h(-25pt),
        #    and toggling no_indent=False also cleans #h(-25pt) from content
        body_h25 = '#import "/template_jurnal.typ": *\n\n#kolom[\n#pm(2);#h(-25pt)Leading hypothesis text.#pe(2)\n]\n'
        dok_h = self._parse_dok(body_h25)
        blk_h = next(b for b in dok_h["blocks"] if b["src"].get("pm") == 2)
        self.assertTrue(blk_h["style"]["no_indent"])
        rendered_h = editor_blok.render_teks(blk_h)
        self.assertIn("#lanjutan[#pm(2);Leading hypothesis text.", rendered_h)
        self.assertNotIn("#h(-25pt)", rendered_h)

        editor_blok._terapkan_edit_memori(blk_h, {"style": {"no_indent": False}})
        self.assertFalse(blk_h["style"]["no_indent"])
        self.assertNotIn("#h(-25pt)", blk_h["content"])
        self.assertEqual(blk_h["content"], "Leading hypothesis text.")
        rendered_h_off = editor_blok.render_teks(blk_h)
        self.assertIn("#pm(2);Leading hypothesis text.", rendered_h_off)
        self.assertNotIn("#lanjutan[", rendered_h_off)
        self.assertNotIn("#h(-25pt)", rendered_h_off)

    def test_typst_no_indent_renders_flush_left_in_flow_freeze_and_cut_mode(self):
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz

        kerja_dir = BASE / "kerja"
        kerja_dir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=kerja_dir) as td:
            td_p = Path(td)
            rel_td = os.path.relpath(td_p, BASE).replace("\\", "/")
            (td_p / "meta.json").write_text(json.dumps({
                "judul": "No Indent Flush Left QA",
                "judul_kalimat": "No indent flush left qa",
                "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                "afiliasi": ["Inst"],
                "afiliasi_nomor": ["1"],
                "email": "a@example.com",
                "riwayat": {"diterima": "1", "disetujui": "2", "terbit": "3"},
                "abstrak": "Short abstract.",
                "kata_kunci": ["a", "b"],
                "sitasi_penulis": "Author, A.",
                "header_ganjil": "Author",
                "terbitan": {"volume": 6, "nomor": 2, "edisi": "December", "tahun": 2026, "halaman_awal": 1},
                "_halaman_akhir": 3,
            }), encoding="utf-8")

            main_typ = td_p / "main.typ"
            pdf_out = td_p / "hasil.pdf"
            main_typ.write_text(
                '#import "/template_jurnal.typ": *\n'
                '#let cfg = json("/jurnal/bsscd/config.json")\n'
                f'#let meta = json("/{rel_td}/meta.json")\n'
                '#show: artikel.with(cfg, meta)\n'
                '#include "body.typ"\n',
                encoding="utf-8",
            )

            def _word_pos(pdf_path, marker):
                with fitz.open(str(pdf_path)) as doc:
                    for page in doc:
                        for b in page.get_text("dict").get("blocks", []):
                            for ln in b.get("lines", []):
                                for sp in ln.get("spans", []):
                                    txt = sp.get("text", "")
                                    if txt.startswith(marker):
                                        return float(sp["bbox"][0]), float(sp["origin"][1])
                self.fail(f"Marker {marker!r} not found in {pdf_path}")

            def _word_x0(pdf_path, marker):
                return _word_pos(pdf_path, marker)[0]

            # 1, 2, 3: Direct Typst render of normal, Flow no_indent, Freeze no_indent, and Freeze+stretch no_indent
            body_direct = (
                '#import "/template_jurnal.typ": *\n\n'
                '#kolom-lanjut[\n'
                '#pm(1);NormalStart paragraph with standard first line indentation in column one.#pe(1)\n\n'
                '#lanjutan[#pm(2);FlowNoIndentStart paragraph rendered flush left in flow mode.#pe(2)]\n\n'
                '#beku(0pt, 0pt, tanpa-inden: true)[#lanjutan[#pm(3);FreezeNoIndentStart paragraph rendered flush left in freeze mode.#pe(3)]]\n\n'
                '#beku(0pt, 0pt, tanpa-inden: true, slot-h: 22pt, freeze-leading: 1.0pt)[#lanjutan[#pm(4);FreezeStretchStart paragraph rendered flush left even with slot-h and freeze-leading.#pe(4)]]\n'
                ']\n'
            )
            (td_p / "body.typ").write_text(body_direct, encoding="utf-8")
            subprocess.run(
                [build.TYPST, "compile", "--root", str(BASE),
                 "--font-path", str(BASE / "fonts"), str(main_typ), str(pdf_out)],
                check=True, capture_output=True,
            )
            self.assertGreater(_word_x0(pdf_out, "NormalStart"), 98.0)
            self.assertLess(abs(_word_x0(pdf_out, "FlowNoIndentStart") - 76.535), 1.5)
            self.assertLess(abs(_word_x0(pdf_out, "FreezeNoIndentStart") - 76.535), 1.5)
            self.assertLess(abs(_word_x0(pdf_out, "FreezeStretchStart") - 76.535), 1.5)

            # 4a: Cut Mode via aksi_save (colbreak=False, splits + edits no_indent=True on p-001a)
            body_cut = (
                '#import "/template_jurnal.typ": *\n\n'
                '#kolom-lanjut[\n'
                '#pm(1);CutHeadStart alpha beta gamma delta epsilon zeta. CutTailStart eta theta iota kappa lambda mu nu.#pe(1)\n'
                ']\n'
            )
            (td_p / "body.typ").write_text(body_cut, encoding="utf-8")
            dok_cut, _, _ = editor_blok.migrasi(str(td_p))
            editor_blok.tulis_json(str(td_p / editor_blok.NAMA_DOKUMEN), dok_cut)
            res_cut = editor_blok.aksi_save(str(td_p), {
                "splits": [{
                    "block_id": "p-001",
                    "split_ratio": 0.5,
                    "colbreak": False,
                    "frozen": True,
                    "freeze_x": 0.0,
                    "freeze_y": 0.0,
                }],
                "edits": [{
                    "block_id": "p-001a",
                    "style": {"no_indent": True},
                }],
            })
            self.assertTrue(res_cut.get("ok"), res_cut)
            dok_after_cut = editor_blok.muat_dokumen(str(td_p), tulis=False)
            p1a = next(b for b in dok_after_cut["blocks"] if b["id"] == "p-001a")
            tail_marker = (p1a["text"].strip().split()[0])
            x0_cut_noindent, base_y_cut = _word_pos(pdf_out, tail_marker)
            self.assertLess(abs(x0_cut_noindent - 76.535), 1.5)

            lmap_cut = json.loads((td_p / "layout_map.json").read_text(encoding="utf-8"))
            seg_p1 = next(s for s in lmap_cut["blocks"] if s["id"] == "p-001")
            seg_p1a = next(s for s in lmap_cut["blocks"] if s["id"] == "p-001a")
            # layout_map y for no_indent p-001a must match top of line (baseline - 8.8pt), not +8.8pt baseline
            self.assertLess(abs(seg_p1a["y"] - (base_y_cut - 8.8)), 1.5, (seg_p1a, base_y_cut))
            rel_rem = ((seg_p1a["y"] - seg_p1["y"]) % 11.0 + 5.5) % 11.0 - 5.5
            self.assertLess(abs(rel_rem), 1.5, (seg_p1, seg_p1a))

            # Toggle p-001a no_indent=False via aksi_save -> x0 returns > 98.0
            res_restore = editor_blok.aksi_save(str(td_p), {
                "edits": [{
                    "block_id": "p-001a",
                    "style": {"no_indent": False},
                }],
            })
            self.assertTrue(res_restore.get("ok"), res_restore)
            self.assertGreater(_word_x0(pdf_out, tail_marker), 98.0)

            # 4b: Cut Mode with colbreak=True (from col 2 to next page col 1) + edits no_indent=True on p-001a
            body_cb = (
                '#import "/template_jurnal.typ": *\n\n'
                '#kolom-lanjut[\n'
                '#colbreak()\n'
                '#pm(1);ColTwoHead alpha beta gamma delta epsilon. ColTwoTail zeta eta theta iota kappa lambda.#pe(1)\n'
                ']\n'
            )
            (td_p / "body.typ").write_text(body_cb, encoding="utf-8")
            dok_cb, _, _ = editor_blok.migrasi(str(td_p))
            editor_blok.tulis_json(str(td_p / editor_blok.NAMA_DOKUMEN), dok_cb)
            res_cb = editor_blok.aksi_save(str(td_p), {
                "splits": [{
                    "block_id": "p-001",
                    "split_ratio": 0.5,
                    "colbreak": True,
                    "frozen": True,
                    "freeze_x": 0.0,
                    "freeze_y": 0.0,
                }],
                "edits": [{
                    "block_id": "p-001a",
                    "style": {"no_indent": True},
                }],
            })
            self.assertTrue(res_cb.get("ok"), res_cb)
            dok_cb_after = editor_blok.muat_dokumen(str(td_p), tulis=False)
            p1a_cb = next(b for b in dok_cb_after["blocks"] if b["id"] == "p-001a")
            cb_marker = p1a_cb["text"].strip().split()[0]
            self.assertLess(abs(_word_x0(pdf_out, cb_marker) - 76.535), 1.5)

            lmap_cb = json.loads((td_p / "layout_map.json").read_text(encoding="utf-8"))
            seg_cb = next(s for s in lmap_cb["blocks"] if s["id"] == "p-001a")
            grid_rem_cb = ((seg_cb["y"] - 102.4) % 11.0 + 5.5) % 11.0 - 5.5
            self.assertLess(abs(grid_rem_cb), 1.5, seg_cb)

            res_cb_restore = editor_blok.aksi_save(str(td_p), {
                "edits": [{
                    "block_id": "p-001a",
                    "style": {"no_indent": False},
                }],
            })
            self.assertTrue(res_cb_restore.get("ok"), res_cb_restore)
            self.assertGreater(_word_x0(pdf_out, cb_marker), 98.0)

    def test_parse_and_cache_preserve_explicit_penuh_false_on_wide_column_figure(self):
        body_fig = (
            '#import "/template_jurnal.typ": *\n\n'
            '#kolom[\n'
            '#pm(1);Before figure.#pe(1)\n'
            '#gambar("/media/image1.png", lebar-word: 302.4pt, penuh: false, di-tempat: true, keputusan: "bawah", nomor: 1, label: [Figure 1.], isi: [Flowchart])\n'
            '#gambar("/media/image2.png", lebar-word: 302.4pt, di-tempat: true, keputusan: "tempat", nomor: 2, label: [Figure 2.], isi: [Wide])\n'
            '#pm(2);After figure.#pe(2)\n'
            ']\n'
        )
        parsed = editor_blok.parse_body(body_fig)
        blocks = editor_blok.blok_dari_parse(parsed)
        fig1 = next(b for b in blocks if b.get("nomor") == 1)
        fig2 = next(b for b in blocks if b.get("nomor") == 2)
        self.assertFalse(fig1["penuh"])
        self.assertEqual(fig1["style"]["span"], "column")
        self.assertTrue(fig2["penuh"])
        self.assertEqual(fig2["style"]["span"], "page")

        dok = {"blocks": blocks, "dihapus_pm": [], "dihapus_objek": []}
        p2 = next(b for b in blocks if b["src"].get("pm") == 2)
        p2["style"]["leading"] = 0.5
        rendered = editor_blok.render_body(body_fig, dok)
        self.assertIn('penuh: false, keputusan: "bawah", nomor: 1, label: [Figure 1.]', rendered)
        self.assertIn('penuh: true, keputusan: "tempat", nomor: 2, label: [Figure 2.]', rendered)

        # Verify muat_dokumen self-heals stale cached dokumen.json with fig-001 penuh=True / span=page
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            (td_p / "body.typ").write_text(body_fig, encoding="utf-8")
            (td_p / "meta.json").write_text("{}", encoding="utf-8")
            stale_blocks = json.loads(json.dumps(blocks))
            stale_fig1 = next(b for b in stale_blocks if b.get("nomor") == 1)
            stale_fig1["penuh"] = True
            stale_fig1["style"]["span"] = "page"
            editor_blok.tulis_json(str(td_p / editor_blok.NAMA_DOKUMEN), {
                "versi": 3,
                "ui_text_versi": editor_blok.UI_TEXT_VERSI,
                "body_hash": editor_blok.hash_teks(body_fig),
                "blocks": stale_blocks,
            })
            healed = editor_blok.muat_dokumen(str(td_p), tulis=True)
            healed_fig1 = next(b for b in healed["blocks"] if b.get("nomor") == 1)
            self.assertFalse(healed_fig1["penuh"])
            self.assertEqual(healed_fig1["style"]["span"], "column")

    def test_batasi_stretch_enforces_exact_11pt_object_clearance_640_geometry(self):
        dok = {
            "blocks": [
                {
                    "id": "p-017",
                    "jenis": "paragraph",
                    "tipe": "paragraph",
                    "style": editor_blok.normal_gaya("paragraph", {
                        "unlocked_in_freeze": True, "freeze_slot_h": 209.0, "leading": 1.222,
                    }),
                },
                {
                    "id": "p-019",
                    "jenis": "paragraph",
                    "tipe": "paragraph",
                    "style": editor_blok.normal_gaya("paragraph", {
                        "unlocked_in_freeze": True,
                        "seg_slot_hs": {"0": 77.4, "1": 239.0},
                        "seg_leadings": {"0": 0.0, "1": 0.524},
                    }),
                },
            ]
        }
        peta = {
            "blocks": [
                {"id": "p-017", "type": "paragraph", "page": 4, "column": 2, "x": 305.14, "y": 399.4, "height": 209.0},
                {"id": "tbl-001", "type": "table", "page": 4, "column": 0, "span": "page", "x": 76.54, "y": 630.4, "height": 132.0},
                {"id": "p-019", "type": "paragraph", "page": 5, "column": 1, "x": 76.54, "y": 366.4, "height": 77.4, "segment": 0},
                {"id": "p-019", "type": "paragraph", "page": 5, "column": 2, "x": 305.14, "y": 204.4, "height": 239.0, "segment": 1},
                {"id": "tbl-002", "type": "table", "page": 5, "column": 0, "span": "page", "x": 76.54, "y": 454.4, "height": 286.0},
            ]
        }
        editor_blok._batasi_stretch_batas_halaman(dok, peta, "", {"p-017", "p-019"})
        by_id = {b["id"]: b for b in dok["blocks"]}
        self.assertAlmostEqual(by_id["p-017"]["style"]["leading"], 0.611, places=3)
        self.assertEqual(by_id["p-019"]["style"]["seg_leadings"]["1"], 0.0)

        # Top-padded continuation segment in peta (y=204.4, height=239.0) while seg_slot_hs['1']=220.0 must still clamp to 0.0
        dok["blocks"][1]["style"]["seg_leadings"]["1"] = 0.524
        dok["blocks"][1]["style"]["seg_slot_hs"]["1"] = 220.0
        editor_blok._batasi_stretch_batas_halaman(dok, peta, "", {"p-019"})
        self.assertEqual(dok["blocks"][1]["style"]["seg_leadings"]["1"], 0.0)

    def test_baris_tunggal_skips_false_orphan_heading_above_frozen_paragraph(self):
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            # Case A: Heading (h-009) followed in SAME column (p4, col 2) by stretched #beku paragraph (#pm(26))
            pdf_same = td_p / "same.pdf"
            with fitz.open() as doc:
                pg = doc.new_page(width=595.28, height=841.89)
                pg.insert_text((305.135, 364.2), "Previous line.", fontname="tiro", fontsize=11)
                pg.insert_text((305.135, 386.2), "Heading Line 1", fontname="tibo", fontsize=11)
                pg.insert_text((305.135, 397.2), "Heading Line 2", fontname="tibo", fontsize=11)
                pg.insert_text((305.135, 408.2), "Stretched line 1", fontname="tiro", fontsize=11)
                pg.insert_text((305.135, 420.0), "Stretched line 2", fontname="tiro", fontsize=11)
                doc.save(str(pdf_same))
            teks_same = (
                "#pm(24);Previous line.#pe(24)\n"
                "== #pm(25);Heading Line 1 Heading Line 2#pe(25)\n"
                "#beku(0pt, 0pt, slot-h: 209pt, freeze-leading: 0.611pt)[#pm(26);Stretched line 1 Stretched line 2#pe(26)]\n"
            )
            pos_same = {
                "pm-24": [0, 1, 305.135, 355.4],
                "pm-25": [0, 1, 305.135, 377.4],
                "frag-akhir-25-0": [0, 1, 380.0, 397.2],
                "pm-26": [0, 1, 305.135, 399.4],
                "frag-akhir-26-0": [0, 1, 410.0, 620.0],
            }
            res_same = build.baris_tunggal(str(pdf_same), pos_same, teks_same)
            self.assertEqual([t for t in res_same if t["jenis"] == "judul"], [], res_same)

            # Case B: Genuine orphan heading at bottom of col 1, frozen paragraph starts in col 2
            pdf_split = td_p / "split.pdf"
            with fitz.open() as doc:
                pg = doc.new_page(width=595.28, height=841.89)
                pg.insert_text((76.535, 749.2), "Previous left line.", fontname="tiro", fontsize=11)
                pg.insert_text((76.535, 760.2), "Orphan Heading", fontname="tibo", fontsize=11)
                pg.insert_text((305.135, 111.2), "Stretched in col 2.", fontname="tiro", fontsize=11)
                doc.save(str(pdf_split))
            teks_split = (
                "#pm(24);Previous left line.#pe(24)\n"
                "== #pm(25);Orphan Heading#pe(25)\n"
                "#beku(0pt, 0pt, slot-h: 44pt, freeze-leading: 0.5pt)[#pm(26);Stretched in col 2.#pe(26)]\n"
            )
            pos_split = {
                "pm-24": [0, 1, 76.535, 740.4],
                "pm-25": [0, 1, 76.535, 751.4],
                "frag-akhir-25-0": [0, 1, 140.0, 760.2],
                "pm-26": [0, 1, 305.135, 102.4],
                "frag-akhir-26-0": [0, 1, 410.0, 146.4],
            }
            res_split = build.baris_tunggal(str(pdf_split), pos_split, teks_split)
            judul_split = [t for t in res_split if t["jenis"] == "judul"]
            self.assertEqual(len(judul_split), 1, res_split)
            self.assertEqual(judul_split[0]["kol"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
