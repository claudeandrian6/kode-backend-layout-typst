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


if __name__ == "__main__":
    unittest.main(verbosity=2)
