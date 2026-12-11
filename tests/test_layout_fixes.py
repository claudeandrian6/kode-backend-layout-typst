"""Regression tests for Bug 1-4 layout fixes in build.py."""
import importlib.util
import json
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import pymupdf as fitz

BASE = Path(__file__).resolve().parents[1]
if not (BASE / "build.py").exists():
    BASE = Path("/opt/typst_editor")
spec = importlib.util.spec_from_file_location("layout_fixes_engine", BASE / "build.py")
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)
engine.TYPST = "/usr/local/bin/typst"


def _make_pdf_lines(path, page_specs):
    """Create a multi-page A4 PDF with lines and optional images/drawings."""
    with fitz.open() as doc:
        for lines, rects in page_specs:
            page = doc.new_page(width=595.27, height=841.89)
            for x, y, text in lines:
                page.insert_text((x, y), text, fontsize=11)
            for x0, y0, x1, y1 in rects:
                page.draw_rect(fitz.Rect(x0, y0, x1, y1), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
        doc.save(path)


class LayoutFixesTest(unittest.TestCase):
    def test_unwrap_nested_wrapper_table_sets_full_width_and_preserves_next_table_widths(self):
        inner_html = (
            "<table><thead><tr>"
            "<th>Column One Title</th><th>Column Two Title</th>"
            "<th>Column Three Title</th><th>Column Four Title</th>"
            "</tr></thead><tbody>"
            "<tr><td>Alpha data value</td><td>Beta data value</td>"
            "<td>Gamma data value</td><td>Delta data value</td></tr>"
            "</tbody></table>"
        )
        inner_ast = json.loads(subprocess.check_output(
            ["pandoc", "-f", "html", "-t", "json"], input=inner_html.encode()))
        inner_tb = inner_ast["blocks"][0]
        outer_tb = {
            "t": "Table",
            "c": [
                ["", [], []],
                [None, [{"t": "Plain", "c": [{"t": "Str", "c": "Table"}, {"t": "Space"}, {"t": "Str", "c": "5."}, {"t": "Space"}, {"t": "Str", "c": "Outer caption"}]}]],
                [[{"t": "AlignDefault"}, {"t": "ColWidthDefault"}]],
                [["", [], []], []],
                [[["", [], []], 0, [], [
                    [["", [], []], [[["", [], []], {"t": "AlignDefault"}, 1, 1, [inner_tb]]]]
                ]]],
                [["", [], []], []],
            ],
        }
        next_html = "<table><thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td>1</td><td>2</td></tr></tbody></table>"
        next_tb = json.loads(subprocess.check_output(
            ["pandoc", "-f", "html", "-t", "json"], input=next_html.encode()))["blocks"][0]

        unwrapped = engine._buka_tabel_pembungkus(outer_tb)
        self.assertIsNotNone(unwrapped)
        self.assertEqual(len(unwrapped), 1)
        self.assertEqual(unwrapped[0]["t"], "Table")
        self.assertTrue(unwrapped[0]["c"][1][1])

        laporan = {"masalah": [], "peringatan": []}
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-wrap-") as td:
            blocks, stat = engine.ubah_isi([outer_tb, next_tb], td, laporan, di_tempat=True)
            typ = "".join(
                b["c"][1] if b.get("t") == "RawBlock" else engine.stringify(b)
                for b in blocks
            )
            self.assertIn("jumlah-kolom: 4, penuh: true", typ)
            self.assertEqual(len(stat["lebar_tabel"]), 2)
            self.assertEqual(len(stat["lebar_tabel"][0]), 4)
            self.assertEqual(len(stat["lebar_tabel"][1]), 2)

    def test_single_col_bottom_object_measures_zero_deficit_when_filled_above_and_flags_gap(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-1col-") as td:
            pdf_ok = Path(td) / "ok.pdf"
            lines_ok = (
                [(76.535, 111.2 + 11.0 * i, "Left line %d" % i) for i in range(40)]
                + [(305.135, 111.2 + 11.0 * i, "Right line %d" % i) for i in range(60)]
            )
            _make_pdf_lines(str(pdf_ok), [(lines_ok, [])])
            pos_ok = {
                "pm-1": (1, 1, 76.535, 102.4),
                "objek-info-1": ((1, 200.0), 1, 76.535, 562.4),
                "objek-akhir-1": ("akhir", 1, 76.535, 762.4),
            }
            teks = '#gambar("a.png", penuh: false, nomor: 1)'
            rows_ok = engine.ukur_kolom(str(pdf_ok), pos_ok, teks)
            self.assertAlmostEqual(rows_ok[0]["kurang"], 0.0, places=2)

            pdf_gap = Path(td) / "gap.pdf"
            lines_gap = (
                [(76.535, 111.2 + 11.0 * i, "Left line %d" % i) for i in range(37)]
                + [(305.135, 111.2 + 11.0 * i, "Right line %d" % i) for i in range(60)]
            )
            _make_pdf_lines(str(pdf_gap), [(lines_gap, [])])
            rows_gap = engine.ukur_kolom(str(pdf_gap), pos_ok, teks)
            self.assertGreater(rows_gap[0]["kurang"], 22.0)

    def test_segment_empty_right_detected_and_side_by_side_text_with_1col_object_passes(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-seg-") as td:
            pdf_hole = Path(td) / "hole.pdf"
            lines_hole = (
                [(76.535, 111.2 + 11.0 * i, "Left text %d" % i) for i in range(20)]
                + [(76.535, 550.0, "Table cell L"), (305.135, 550.0, "Table cell R")]
            )
            _make_pdf_lines(str(pdf_hole), [(lines_hole, []), ([], [])])
            pos_hole = {
                "pm-1": (1, 1, 76.535, 102.4),
                "objek-info-1": ((1, 300.0), 1, 76.535, 462.4),
                "objek-akhir-1": ("akhir", 1, 76.535, 762.4),
            }
            teks_hole = '#tabel(jumlah-kolom: 4, penuh: true, nomor: 1)'
            rows_hole = [x for x in engine.ukur_kolom(str(pdf_hole), pos_hole, teks_hole) if x["hal"] == 1]
            self.assertGreater(rows_hole[1]["kurang"], 100.0)
            self.assertTrue(rows_hole[1]["segmen_objek"])
            holes = engine.lubang_kolom(str(pdf_hole), pos_hole, {1: True}, teks_hole)
            self.assertTrue(any(lb["hal"] == 1 and lb["kol"] == 1 and lb["selisih"] > 100.0 for lb in holes), holes)

            pdf_side = Path(td) / "side.pdf"
            lines_side = [(305.135, 111.2 + 11.0 * i, "Right side text %d" % i) for i in range(25)]
            _make_pdf_lines(str(pdf_side), [(lines_side, [])])
            pos_side = {
                "pm-1": (1, 1, 76.535, 102.4),
                "objek-info-1": ((1, 280.0), 1, 76.535, 102.4),
                "objek-akhir-1": ("akhir", 1, 76.535, 382.4),
                "objek-info-2": ((1, 350.0), 1, 76.535, 412.4),
                "objek-akhir-2": ("akhir", 1, 76.535, 762.4),
            }
            teks_side = '#gambar("fig.png", penuh: false, nomor: 1)\n#tabel(jumlah-kolom: 4, penuh: true, nomor: 2)'
            rows_side = engine.ukur_kolom(str(pdf_side), pos_side, teks_side)
            self.assertFalse(any(x.get("segmen_objek") for x in rows_side), rows_side)
            self.assertTrue(all(abs(x["kurang"]) <= engine.ALIGN_EPS for x in rows_side), rows_side)

    def test_nilai_kandidat_layout_treats_new_violations_as_keras(self):
        def base_u(masalah):
            row = lambda k: dict(hal=1, kol=k, kurang=0.0, target=760.2,
                                 akhir_baseline=760.2, baris_terlihat=60, kosong=False)
            return dict(halaman=2, masalah=masalah, grid=[], tunggal=[], kolom=[row(0), row(1)])

        clean = engine.nilai_kandidat_layout(base_u([]), {}, 0)
        for msg in (
            "Lubang kolom kanan hlm 16 (200 pt lebih pendek dari kolom lain)",
            "Teks terjepit 5 baris di hlm 12",
            "Kolom kanan lebih panjang dari kolom kiri hlm fisik 3",
            "Halaman 4 hanya berisi 2 baris teks",
            "Kolom kanan kosong",
        ):
            score = engine.nilai_kandidat_layout(base_u([msg]), {}, 0)
            self.assertGreater(score[0], clean[0], msg)

    def test_susun_teks_and_qa_support_pindah_pita_with_target(self):
        body_dasar = (
            "#kolom[\n"
            "#pm(1);First paragraph before table.\n\n"
            "#pm(2);Short ribbon paragraph.\n\n"
            "]\n"
            "#tabel(keputusan: \"@K1@\", penuh: true)[\n"
            "  #table(columns: 2, [A], [B])\n"
            "]\n"
            "#kolom[\n"
            "#pm(3);Paragraph after table.\n"
            "]\n"
        )
        kp = {
            1: {
                "jenis": "pindah_pita",
                "target": 3,
                "mode": "putus_par",
                "n_pm": 2,
                "teks_baris": "",
            }
        }
        rendered = engine.susun_teks(body_dasar, kp)
        idx_pm1 = rendered.find("#pm(1);")
        idx_pm2 = rendered.find("#pm(2);")
        idx_pm3 = rendered.find("#pm(3);")
        idx_tbl = rendered.find("#tabel(")
        self.assertGreater(idx_tbl, idx_pm1)
        self.assertGreater(idx_pm2, idx_tbl)
        self.assertGreater(idx_pm3, idx_pm2)
        self.assertIn('keputusan: "tempat", nomor: 1', rendered)

        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-pita-") as td:
            _make_pdf_lines(str(Path(td) / "_skala.pdf"), [([], []), ([], [])])
            stat = {
                "body_dasar": body_dasar,
                "keputusan": kp,
                "label": ["Table 1."],
                "peta_objek": [(1, 1, 2)],
                "kolom_kurang": [],
                "jumlah_halaman": 2,
            }
            pos = {
                "pm-1": (1, 1, 76.535, 110.0),
                "pm-2": (2, 1, 76.535, 360.0),
                "pm-3": (1, 1, 76.535, 220.0),
                "objek-info-1": ((1, 180.0), 2, 76.535, 102.4),
                "objek-akhir-1": ("akhir", 2, 76.535, 282.4),
            }
            # Simulate shifted table appearing on page 2 while pm-2 (n_sesudah) stayed before it on page 1
            pos_shifted = dict(pos)
            pos_shifted["pm-2"] = (1, 1, 76.535, 360.0)
            masalah, peringatan, _ = engine.qa_tata_letak(
                stat, pos_shifted, td, 1, "Times New Roman", cek_font=False
            )
            self.assertFalse(any("muncul SESUDAH" in m for m in masalah), masalah)
            self.assertTrue(any("dimulai di hlm 2" in p for p in peringatan), peringatan)

    def test_mundur_sebelum_judul_and_susun_teks_keep_heading_with_paragraph(self):
        body_dasar = (
            "#kolom[\n"
            "#pm(1);First paragraph.\n\n"
            "]\n"
            "#tabel(keputusan: \"@K1@\", penuh: true)[\n"
            "  #table(columns: 2, [A], [B])\n"
            "]\n"
            "#kolom[\n"
            "#celah()\n"
            "== #pm(2);Section Heading#pe(2)\n"
            "#pm(3);Paragraph under heading.\n"
            "]\n"
        )
        for jns in ("geser", "tunda"):
            kp = {1: {"jenis": jns, "target": 3}}
            rendered = engine.susun_teks(body_dasar, kp)
            idx_tbl = rendered.find("#tabel(")
            idx_hdg = rendered.find("== #pm(2);")
            idx_par = rendered.find("#pm(3);")
            self.assertGreater(idx_hdg, idx_tbl, (jns, rendered))
            self.assertGreater(idx_par, idx_hdg, (jns, rendered))
        self.assertTrue(engine._sebelumnya_judul(body_dasar, 3))
        self.assertFalse(engine._sebelumnya_judul(body_dasar, 2))

    def test_baris_tunggal_flags_orphan_headings_above_object_and_under_two_lines(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-hdg-") as td:
            pdf1 = Path(td) / "orphan_obj.pdf"
            with fitz.open() as doc:
                pg = doc.new_page(width=595.27, height=841.89)
                for i in range(5):
                    pg.insert_text((76.535, 111.2 + 11.0 * i), f"Left line {i}", fontname="tiro", fontsize=11)
                pg.insert_text((305.135, 111.2), "Right prev line", fontname="tiro", fontsize=11)
                pg.insert_text((305.135, 133.2), "Orphan Heading Above Table", fontname="tibo", fontsize=11)
                pg.insert_text((76.535, 344.2), "Body under table", fontname="tiro", fontsize=11)
                pg.insert_text((76.535, 355.2), "Body line 2", fontname="tiro", fontsize=11)
                doc.save(str(pdf1))
            teks1 = "#pm(1);Left\n\n== #pm(2);Orphan Heading Above Table#pe(2)\n#pm(3);Body under table"
            pos1 = {
                "pm-1": (1, 1, 76.535, 102.4),
                "pm-2": (2, 1, 305.135, 124.4),
                "frag-akhir-2-0": (2, 1, 305.135, 124.4),
                "pm-3": (3, 1, 76.535, 335.4),
                "objek-info-1": ((1, 163.0), 1, 76.535, 157.4),
                "objek-akhir-1": ("akhir", 1, 76.535, 320.4),
            }
            res1 = engine.baris_tunggal(str(pdf1), pos1, teks1)
            self.assertTrue(any(d["jenis"] == "judul" and d["hal"] == 1 and d["kol"] == 1 and d["y"] < 200 for d in res1), res1)

            pdf2 = Path(td) / "short_body.pdf"
            with fitz.open() as doc:
                pg = doc.new_page(width=595.27, height=841.89)
                pg.insert_text((76.535, 111.2), "Short Heading", fontname="tibo", fontsize=11)
                pg.insert_text((76.535, 122.2), "Only one body line", fontname="tiro", fontsize=11)
                pg.insert_text((305.135, 111.2), "Split continuation line", fontname="tiro", fontsize=11)
                doc.save(str(pdf2))
            teks2 = "== #pm(1);Short Heading#pe(1)\n#pm(2);Only one body line"
            pos2 = {
                "pm-1": (1, 1, 76.535, 102.4),
                "frag-akhir-1-0": (1, 1, 76.535, 102.4),
                "pm-2": (2, 1, 76.535, 113.4),
                "frag-akhir-2-0": (2, 1, 305.135, 102.4),
            }
            res2 = engine.baris_tunggal(str(pdf2), pos2, teks2)
            self.assertTrue(any(d["jenis"] == "judul" and d["hal"] == 1 and d["kol"] == 0 and d.get("pm") == 1 for d in res2), res2)

    def test_top_floating_table_stays_on_11pt_grid(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-flt-grid-") as td:
            for jns in ("apung", "atas"):
                body = (
                    '#import "/template_jurnal.typ": *\n'
                    "#kolom[\n"
                    "#pm(1);" + ("Sample word " * 70) + "#pe(1)\n\n"
                    f'#tabel(jumlah-kolom: 2, penuh: true, di-tempat: true, keputusan: "{jns}", nomor: 1, label: [Table 1.], isi: [Grid check])[\n'
                    "#table(\n  columns: (200pt, 200pt),\n  [Header A], [Header B],\n  [Cell 1], [Cell 2],\n  [Cell 3], [Cell 4],\n)\n]\n\n"
                    "== #pm(2);Heading Below Float#pe(2)\n"
                    "#pm(3);" + ("Following text " * 90) + "#pe(3)\n"
                    "]\n"
                )
                main_typ = Path(td) / f"main_{jns}.typ"
                body_typ = Path(td) / f"body_{jns}.typ"
                meta_json = Path(td) / f"meta_{jns}.json"
                pdf_out = Path(td) / f"out_{jns}.pdf"
                body_typ.write_text(body, encoding="utf-8")
                meta_json.write_text(
                    json.dumps({
                        "judul": "Test",
                        "penulis": [{"nama": "A", "afiliasi": "1", "korespondensi": True}],
                        "afiliasi": ["Inst"],
                        "email": "a@example.com",
                        "riwayat": {},
                        "abstrak": "Abstrak.",
                        "kata_kunci": ["a", "b"],
                        "sitasi_penulis": "Author, A.",
                        "judul_kalimat": "Test",
                        "header_ganjil": "Author",
                        "terbitan": {"volume": "5", "nomor": "4", "edisi": "December", "tahun": "2026", "halaman_awal": 1},
                    }),
                    encoding="utf-8",
                )
                main_typ.write_text(
                    '#import "/template_jurnal.typ": *\n'
                    '#let cfg = json("/jurnal/bsscd/config.json")\n'
                    f'#let meta = json("{meta_json.name}")\n'
                    '#show: artikel.with(cfg, meta)\n'
                    f'#include "{body_typ.name}"\n',
                    encoding="utf-8",
                )
                subprocess.run([engine.TYPST, "compile", "--root", str(BASE), str(main_typ), str(pdf_out)], check=True)
                pos, _ = engine.kueri_posisi(str(main_typ))
                grid = engine.baris_luar_grid(str(pdf_out), pos, body)
                self.assertEqual(grid, [], f"keputusan={jns} off-grid: {grid}")

    def test_cari_potong_refines_existing_split_paragraph(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-cutref-") as td:
            pdf = Path(td) / "split.pdf"
            lines_p1 = (
                [(76.535, 111.2 + 11.0 * i, f"Left line number {i} extra words") for i in range(6)]
                + [(305.135, 111.2, "Right line 0"), (305.135, 122.2, "Right line 1")]
            )
            lines_p2 = [(76.535, 111.2 + 11.0 * i, f"Page two line {i}") for i in range(4)]
            _make_pdf_lines(str(pdf), [(lines_p1, []), (lines_p2, [])])
            teks_dasar = (
                "#kolom[\n"
                "#pm(1);" + " ".join(f"Left line number {i} extra words" for i in range(6)) + "#pe(1)\n\n"
                "#pm(2);Page two line 0 Page two line 1 Page two line 2 Page two line 3#pe(2)\n"
                "]\n"
            )
            teks_split = engine.potong_paragraf(teks_dasar, 1, "Left line number 4 extra words")
            self.assertIsNotNone(teks_split)
            pos = {
                "pm-1": (1, 1, 76.535, 102.4),
                "pm-2": (2, 1, 305.135, 102.4),
            }
            self.assertIsNone(engine.cari_potong(str(pdf), pos, 1, 0, 2, teks_split))
            refined = engine.cari_potong(str(pdf), pos, 1, 0, 2, teks_split, teks_dasar=teks_dasar)
            self.assertEqual(refined, ("belah", 1, "Left line number 4 extra words"))

    def test_compact_table_deferred_as_tunda_not_geser(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-tbl-tunda-") as td:
            td_p = Path(td)
            body_dasar = (
                '#import "/template_jurnal.typ": *\n'
                "#kolom[\n"
                "#pm(1);" + ("Introductory sentence before table on the first page. " * 100) + "#pe(1)\n\n"
                "#pm(2);" + ("Second paragraph filling the page right up to the compact table. " * 50) + "#pe(2)\n\n"
                "]\n"
                '#tabel(jumlah-kolom: 2, penuh: true, kepala: 2, di-tempat: true, keputusan: "@K1@", label: [Table 1.], isi: [Compact table])[\n'
                "#table(\n"
                "  columns: (200pt, 200pt),\n"
                "  [Col A], [Col B],\n"
                + "".join(f"  [Val {i}A], [Val {i}B],\n" for i in range(1, 11))
                + ")\n"
                "]\n"
                "#kolom[\n"
                "#pm(3);" + ("Following paragraph after table. " * 35) + "#pe(3)\n\n"
                "#pm(4);" + ("Second following paragraph on page two. " * 30) + "#pe(4)\n"
                "]\n"
            )
            body_path = td_p / "body.typ"
            meta_json = td_p / "meta.json"
            main_typ = td_p / "main.typ"
            pdf_out = td_p / "out.pdf"
            body_path.write_text(body_dasar, encoding="utf-8")
            meta_json.write_text(
                json.dumps({
                    "judul": "Compact Table Deferral Test",
                    "penulis": [{"nama": "Author", "afiliasi": "1", "korespondensi": True}],
                    "afiliasi": ["Inst"],
                    "email": "a@example.com",
                    "riwayat": {},
                    "abstrak": "Abstract paragraph.",
                    "kata_kunci": ["a", "b"],
                    "sitasi_penulis": "Author, A.",
                    "judul_kalimat": "Compact table deferral test",
                    "header_ganjil": "Author, Compact",
                    "terbitan": {"volume": "5", "nomor": "4", "edisi": "December", "tahun": "2026", "halaman_awal": 1},
                }),
                encoding="utf-8",
            )
            rel_td = td_p.relative_to(BASE).as_posix()
            main_typ.write_text(
                '#import "/template_jurnal.typ": *\n'
                '#let cfg = json("/jurnal/bsscd/config.json")\n'
                f'#let meta = json("/{rel_td}/meta.json")\n'
                '#show: artikel.with(cfg, meta)\n'
                '#include "body.typ"\n',
                encoding="utf-8",
            )
            kp, log_p = engine.putuskan_objek(
                body_dasar, str(body_path), str(td_p), str(pdf_out), {1: {"jenis": "tempat"}}, [(1, 2, 3)]
            )
            self.assertEqual(kp[1]["jenis"], "tunda", (kp, log_p))
            self.assertFalse(kp[1].get("maju"), (kp, log_p))
            self.assertTrue(any("Tabel 1 -> tunda" in m for m in log_p), log_p)

    def test_citation_to_intro_gap_is_22pt_across_all_header_grids(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-cite-gap-") as td:
            td_p = Path(td)
            body_typ = td_p / "body.typ"
            meta_json = td_p / "meta.json"
            body_typ.write_text(
                '#import "/template_jurnal.typ": *\n'
                "#kolom[\n"
                "= #pm(1);INTRODUCTION#pe(1)\n"
                "#pm(2);" + ("Introductory paragraph text for citation spacing check. " * 25) + "#pe(2)\n"
                "]\n",
                encoding="utf-8",
            )
            meta_json.write_text(
                json.dumps({
                    "judul": "Citation Spacing Verification Test Across Grid Offsets",
                    "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                    "afiliasi": ["Test University"],
                    "email": "a@example.com",
                    "riwayat": {},
                    "abstrak": "Short abstract paragraph for testing citation-to-intro spacing.",
                    "kata_kunci": ["layout", "grid", "spacing"],
                    "sitasi_penulis": "One, A.",
                    "judul_kalimat": "Citation spacing verification test",
                    "header_ganjil": "One, Citation",
                    "terbitan": {"volume": "5", "nomor": "4", "edisi": "December", "tahun": "2026", "halaman_awal": 1},
                }),
                encoding="utf-8",
            )
            rel_td = td_p.relative_to(BASE).as_posix()
            intro_ys = {}
            for hg in (-22, -11, 0, 11, 22):
                main_typ = td_p / f"main_{hg}.typ"
                pdf_out = td_p / f"out_{hg}.pdf"
                main_typ.write_text(
                    '#import "/template_jurnal.typ": *\n'
                    '#let cfg = json("/jurnal/bsscd/config.json")\n'
                    f'#let meta = json("/{rel_td}/meta.json")\n'
                    f'#show: artikel.with(cfg, meta, header-grid: {hg}pt)\n'
                    '#include "body.typ"\n',
                    encoding="utf-8",
                )
                subprocess.run([engine.TYPST, "compile", "--root", str(BASE), str(main_typ), str(pdf_out)], check=True)
                with fitz.open(str(pdf_out)) as doc:
                    pg = doc[0]
                    draws = [d["rect"] for d in pg.get_drawings() if d["rect"].width > 400 and d["rect"].y0 > 200]
                    cite_rule_y1 = max(float(r.y1) for r in draws)
                    intro = [
                        l for b in pg.get_text("dict")["blocks"] for l in b.get("lines", [])
                        if "INTRODUCTION" in "".join(s["text"] for s in l["spans"])
                    ]
                    self.assertTrue(intro)
                    intro_y0 = float(intro[0]["bbox"][1])
                    gap = intro_y0 - cite_rule_y1
                    self.assertLessEqual(abs(gap - 22.0), 1.5, f"hg={hg}: gap={gap}")
                    intro_ys[hg] = intro_y0
            self.assertAlmostEqual(intro_ys[0] - intro_ys[-11], 11.0, places=1)
            self.assertAlmostEqual(intro_ys[-11] - intro_ys[-22], 11.0, places=1)
            self.assertAlmostEqual(intro_ys[11] - intro_ys[0], 11.0, places=1)
            self.assertAlmostEqual(intro_ys[22] - intro_ys[11], 11.0, places=1)

    def test_trapped_middle_ribbon_pushes_midpage_table_to_bottom(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-sandw-bawah-") as td:
            pdf_mid = Path(td) / "mid.pdf"
            lines_mid = (
                [(76.535, 309.2 + 11.0 * i, f"Mid line L {i}") for i in range(8)]
                + [(305.135, 309.2 + 11.0 * i, f"Mid line R {i}") for i in range(8)]
                + [(76.535, 518.2 + 11.0 * i, f"Bot line L {i}") for i in range(10)]
                + [(305.135, 518.2 + 11.0 * i, f"Bot line R {i}") for i in range(10)]
            )
            _make_pdf_lines(str(pdf_mid), [(lines_mid, [])])
            pos_mid = {
                "objek-info-1": ((1, 180.0), 1, 76.535, 102.4),
                "objek-akhir-1": ("akhir", 1, 76.535, 282.4),
                "objek-info-2": ((2, 95.0), 1, 76.535, 398.4),
                "objek-akhir-2": ("akhir", 1, 76.535, 493.4),
            }
            pita_mid = engine.pita_kecil(str(pdf_mid), pos_mid, {1: True, 2: True})
            self.assertEqual(len(pita_mid), 1, pita_mid)
            self.assertEqual(pita_mid[0]["letak"], "tengah")
            self.assertEqual(pita_mid[0]["baris"], 8)
            self.assertTrue(pita_mid[0]["ada_bawah"])
            self.assertEqual(pita_mid[0]["batas_min"], engine.PITA_TERJEPIT_TENGAH_MIN)

            pdf_bot = Path(td) / "bot.pdf"
            lines_bot = (
                [(76.535, 309.2 + 11.0 * i, f"Mid line L {i}") for i in range(8)]
                + [(305.135, 309.2 + 11.0 * i, f"Mid line R {i}") for i in range(8)]
            )
            _make_pdf_lines(str(pdf_bot), [(lines_bot, [])])
            pos_bot = {
                "objek-info-1": ((1, 180.0), 1, 76.535, 102.4),
                "objek-akhir-1": ("akhir", 1, 76.535, 282.4),
                "objek-info-2": ((2, 120.0), 1, 76.535, 622.4),
                "objek-akhir-2": ("akhir", 1, 76.535, 742.4),
            }
            self.assertEqual(engine.pita_kecil(str(pdf_bot), pos_bot, {1: True, 2: True}), [])

    def test_baris_tunggal_does_not_flag_complete_one_line_paragraph_under_heading(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-hdg-1ln-") as td:
            pdf = Path(td) / "complete_one_liner.pdf"
            with fitz.open() as doc:
                pg = doc.new_page(width=595.27, height=841.89)
                pg.insert_text((305.135, 639.2), "Previous paragraph tail.", fontname="tiro", fontsize=11)
                pg.insert_text((330.135, 661.2), "CONFLICT OF INTEREST", fontname="tibo", fontsize=11)
                pg.insert_text((305.135, 672.2), "The authors declare no conflict of interest.", fontname="tiro", fontsize=11)
                pg.insert_text((330.135, 694.2), "ETHICS STATEMENT", fontname="tibo", fontsize=11)
                pg.insert_text((305.135, 705.2), "Institutional approval was obtained.", fontname="tiro", fontsize=11)
                doc.save(str(pdf))
            teks = (
                "#pm(69);Previous paragraph tail.#pe(69)\n\n"
                "#celah()\n"
                "= #pm(70);CONFLICT OF INTEREST#pe(70)\n"
                "#pm(71);The authors declare no conflict of interest.#pe(71)\n\n"
                "#celah()\n"
                "= #pm(72);ETHICS STATEMENT#pe(72)\n"
                "#pm(73);Institutional approval was obtained.#pe(73)\n"
            )
            # Typst baseline positions for #pm/#pe
            pos = {
                "pm-69": (69, 1, 305.135, 630.4), "frag-akhir-69-0": ([69, 0], 1, 420.0, 639.2),
                "pm-70": (70, 1, 330.135, 652.4), "frag-akhir-70-0": ([70, 0], 1, 464.0, 661.2),
                "pm-71": (71, 1, 305.135, 663.4), "frag-akhir-71-0": ([71, 0], 1, 516.7, 672.2),
                "pm-72": (72, 1, 330.135, 685.4), "frag-akhir-72-0": ([72, 0], 1, 441.8, 694.2),
                "pm-73": (73, 1, 305.135, 696.4), "frag-akhir-73-0": ([73, 0], 1, 490.0, 705.2),
            }
            res = engine.baris_tunggal(str(pdf), pos, teks)
            self.assertFalse(any(d.get("pm") == 70 for d in res), res)

    def test_calon_objek_ketat_generates_wider_deltas_and_multi_image_pairs(self):
        body = (
            '#kolom[\n#pm(1);First paragraph.#pe(1)\n]\n'
            '#gambar("media/fig1.png", lebar-word: 350.0pt, di-tempat: true, keputusan: "@K1@", nomor: 1, label: [Figure 1.], isi: [Cap 1])\n'
            '#kolom[\n#pm(2);Middle paragraph.#pe(2)\n]\n'
            '#gambar("media/fig2.png", lebar-word: 350.0pt, di-tempat: true, keputusan: "@K2@", nomor: 2, label: [Figure 2.], isi: [Cap 2])\n'
            '#kolom[\n#pm(3);Last paragraph.#pe(3)\n]\n'
        )
        kp = {1: {"jenis": "tunda", "target": 2, "skala": 0.90}, 2: {"jenis": "tunda", "target": 3, "skala": 0.90}}
        pos = {
            "objek-info-1": ((1, 300.0), 3, 76.535, 102.4),
            "objek-info-2": ((2, 300.0), 4, 76.535, 102.4),
        }
        u = {
            "halaman": 5,
            "kolom": [{"hal": 4, "kol": 0, "kurang": 22.0, "kosong": False, "baris_terlihat": 20}],
            "tunggal": [],
            "grid": [],
            "masalah": [],
        }
        with mock.patch.object(engine, "ukuran_gambar", return_value=(442.2, 300.0, 2400, 1600)):
            cands = list(engine.calon_objek_ketat(body, kp, pos, u))
        joint = [c for c in cands if c[1].get("skala") != 0.90 and c[2].get("skala") != 0.90]
        self.assertTrue(joint, "Expected joint 2-image scaling candidates")
        self.assertTrue(any(c[1]["skala"] < 0.90 and c[2]["skala"] > 0.90 for c in joint), joint)
        single_k1_scales = [c[1]["skala"] for c in cands if c[1].get("skala") != 0.90 and c[2].get("skala") == 0.90]
        self.assertGreaterEqual(len(single_k1_scales), 6, single_k1_scales)

    def test_tarik_kata_word_stealing_preserves_words_markup_and_qa(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-tarik-") as td:
            td_p = Path(td)
            p1 = (
                "Recent empirical studies demonstrate that structured collaborative reading tasks consistently support "
                "narrative comprehension gains across secondary learners in urban classrooms. " * 7
            ).strip()
            p2 = (
                "Furthermore, teachers observed that sequential discussion prompts enabled students to integrate literal "
                "details with inferential reasoning throughout every instructional unit across the entire twelve-week intervention. " * 5
            ).strip()
            body_raw = f'#import "/template_jurnal.typ": *\n#kolom-lanjut[\n#pm(1);{p1}#pe(1)\n\n#pm(2);{p2}#pe(2)\n]\n'
            self.assertIsNone(engine.tarik_kata_paragraf('#pm(1);Short.#pe(1)\n\n#pm(2);Too short tail here.#pe(2)', 1, 2, 2))
            steal = engine.tarik_kata_paragraf(body_raw, 1, 2, 5)
            self.assertIsNotNone(steal)
            self.assertIn("#linebreak(justify: true)", steal)
            self.assertIn("#colbreak()\n#lanjutan[#pm(2);", steal)
            self.assertEqual(engine.terapkan_potong(body_raw, ("tarik", 1, 2, 5)), steal)

            # Real Typst compile + grid + fragment QA verification
            body_typ = td_p / "body.typ"
            meta_json = td_p / "meta.json"
            main_typ = td_p / "main.typ"
            pdf_out = td_p / "out.pdf"
            body_typ.write_text(steal, encoding="utf-8")
            meta_json.write_text(
                json.dumps({
                    "judul": "Word Stealing Test",
                    "penulis": [{"nama": "A", "afiliasi": "1", "korespondensi": True}],
                    "afiliasi": ["Inst"],
                    "email": "a@example.com",
                    "riwayat": {},
                    "abstrak": "Abstract.",
                    "kata_kunci": ["a", "b"],
                    "sitasi_penulis": "A",
                    "judul_kalimat": "Word stealing test",
                    "header_ganjil": "A",
                    "terbitan": {"volume": "5", "nomor": "4", "edisi": "December", "tahun": "2026", "halaman_awal": 1},
                }),
                encoding="utf-8",
            )
            rel_td = td_p.relative_to(BASE).as_posix()
            main_typ.write_text(
                '#import "/template_jurnal.typ": *\n#let cfg = json("/jurnal/bsscd/config.json")\n'
                f'#let meta = json("/{rel_td}/meta.json")\n#show: artikel.with(cfg, meta)\n#include "body.typ"\n',
                encoding="utf-8",
            )
            subprocess.run([engine.TYPST, "compile", "--root", str(BASE), str(main_typ), str(pdf_out)], check=True)
            pos, _ = engine.kueri_posisi(str(main_typ))
            self.assertEqual(engine.baris_luar_grid(str(pdf_out), pos, steal), [])
            tunggal, galat = engine.fragmen_paragraf_ketat(str(pdf_out), pos, steal)
            self.assertEqual((tunggal, galat), ([], []))
            with fitz.open(str(pdf_out)) as doc:
                pdf_words = " ".join(pg.get_text() for pg in doc).lower()
            for w in ("furthermore", "teachers", "observed", "comprehension"):
                self.assertIn(w, pdf_words)

    def test_susun_teks_tunda_after_table_preserves_table_closing_bracket(self):
        body_dasar = (
            "#kolom[\n"
            "#pm(1);First paragraph before table.#pe(1)\n"
            "]\n"
            '#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "@K1@", label: [Table 1.], isi: [Tbl])[\n'
            "#table(\n"
            "  columns: (100pt, 100pt),\n"
            "  table.header(table.cell(x: 0, y: 0)[A], table.cell(x: 1, y: 0)[B]),\n"
            "  table.cell(x: 0, y: 1)[1], table.cell(x: 1, y: 1)[2],\n"
            ")\n"
            "]\n"
            '#gambar("/media/fig.png", lebar-word: 400.0pt, di-tempat: true, keputusan: "@K2@", label: [Figure 1.], isi: [Cap])\n'
            "#kolom[\n"
            "== #pm(2);Section Heading#pe(2)\n"
            "#pm(3);Text immediately after table.#pe(3)\n"
            "#pm(4);More text later.#pe(4)\n"
            "]\n"
        )
        res = engine.susun_teks(
            body_dasar,
            {1: {"jenis": "tempat"}, 2: {"jenis": "tunda", "target": 4}},
            akhir_seimbang=True,
        )
        tbl_idx = res.index("#tabel(")
        tbl_open = res.index(")[\n", tbl_idx) + 1
        tbl_close = engine.akhir_kurung_typst(res, tbl_open)
        self.assertIsNotNone(tbl_close)
        after_tbl = res[tbl_close:tbl_close + 12]
        self.assertTrue(after_tbl.startswith("]\n#kolom["), after_tbl)
        kol_open = tbl_close + len("]\n#kolom")
        kol_close = engine.akhir_kurung_typst(res, kol_open)
        self.assertIsNotNone(kol_close)
        kol_body = res[kol_open:kol_close]
        self.assertIn("#pm(2);", kol_body)
        self.assertIn("#pm(3);", kol_body)
        self.assertIn('nomor: 2', kol_body)
        self.assertLess(kol_body.index('nomor: 2'), kol_body.index("#pm(4);"))

    def test_calon_objek_ketat_prioritizes_hard_errors_over_valid_11pt_right(self):
        body = (
            '#kolom[\n#pm(1);First.#pe(1)\n]\n'
            '#gambar("media/f1.png", lebar-word: 350.0pt, di-tempat: true, keputusan: "@K1@", nomor: 1, label: [Figure 1.], isi: [C1])\n'
            '#kolom[\n#pm(2);Middle.#pe(2)\n]\n'
            '#gambar("media/f2.png", lebar-word: 350.0pt, di-tempat: true, keputusan: "@K2@", nomor: 2, label: [Figure 2.], isi: [C2])\n'
            '#kolom[\n#pm(3);Last.#pe(3)\n]\n'
        )
        kp = {1: {"jenis": "atas", "skala": 0.90}, 2: {"jenis": "tunda", "target": 3, "skala": 0.90}}
        pos = {
            "objek-info-1": ((1, 250.0), 2, 76.535, 102.4),
            "objek-info-2": ((2, 300.0), 7, 76.535, 102.4),
        }
        u = {
            "halaman": 10,
            "kolom": [
                {"hal": 1, "kol": 1, "kurang": 11.0, "kosong": False, "baris_terlihat": 20},
                {"hal": 7, "kol": 0, "kurang": 44.0, "kosong": False, "baris_terlihat": 10},
            ],
            "tunggal": [],
            "grid": [],
            "masalah": ["Kolom kiri hlm fisik 7: sisa 44.00 pt (target 0 pt)"],
        }
        orig_awal = engine.HALAMAN_AWAL_CETAK[0]
        try:
            engine.HALAMAN_AWAL_CETAK[0] = None
            with mock.patch.object(engine, "ukuran_gambar", return_value=(442.2, 300.0, 2400, 1600)):
                cands = list(engine.calon_objek_ketat(body, kp, pos, u))
        finally:
            engine.HALAMAN_AWAL_CETAK[0] = orig_awal
        first_changed_k = next(k for k in kp if cands[0][k] != kp[k])
        self.assertEqual(first_changed_k, 2, cands[:3])

    def test_lubang_kolom_detects_hole_between_floating_top_and_bottom_objects(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-lubang-float-") as td:
            pdf = Path(td) / "lubang_float.pdf"
            lines_p1 = (
                [(76.535, 243.2 + 11.0 * i, f"Left line {i}") for i in range(32)]
                + [(305.135, 243.2 + 11.0 * i, f"Right line {i}") for i in range(5)]
            )
            lines_p2 = (
                [(76.535, 111.2 + 11.0 * i, f"P2 L {i}") for i in range(10)]
                + [(305.135, 111.2 + 11.0 * i, f"P2 R {i}") for i in range(10)]
            )
            _make_pdf_lines(str(pdf), [(lines_p1, []), (lines_p2, [])])
            pos = {
                "objek-info-1": ((1, 121.0), 1, 76.535, 102.4),
                "objek-info-2": ((2, 136.0), 1, 76.535, 611.4),
            }
            lubang = engine.lubang_kolom(str(pdf), pos, {1: True, 2: True})
            self.assertEqual(len(lubang), 1, lubang)
            self.assertEqual(lubang[0]["hal"], 1)
            self.assertEqual(lubang[0]["kol"], 1)
            self.assertGreater(lubang[0]["selisih"], 250.0)

    def test_tabel_lintas_sejati_allows_floating_compact_split_table(self):
        rows_4 = "\n".join(f"  table.cell(x: 0, y: {r})[R{r}], table.cell(x: 1, y: {r})[V{r}]," for r in range(5))
        rows_16 = "\n".join(f"  table.cell(x: 0, y: {r})[R{r}], table.cell(x: 1, y: {r})[V{r}]," for r in range(16))
        body = (
            '#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "@K1@", label: [Table 1.], isi: [Compact])[\n'
            f"#table(\n  columns: (100pt, 100pt),\n{rows_4}\n)\n]\n"
            '#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "@K2@", label: [Table 2.], isi: [Long])[\n'
            f"#table(\n  columns: (100pt, 100pt),\n{rows_16}\n)\n]\n"
        )
        self.assertFalse(engine._tabel_lintas_sejati(body, 1, ([1, 0.0], 8, 76.535, 663.4), ("akhir", 9, 76.535, 151.4)))
        self.assertTrue(engine._tabel_lintas_sejati(body, 2, ([2, 0.0], 8, 76.535, 120.0), ("akhir", 9, 76.535, 300.0)))
        self.assertTrue(engine._tabel_lintas_sejati(body, 1, ([1, 0.0], 8, 76.535, 120.0), ("akhir", 9, 76.535, 300.0)))

    def test_spesifikasi_potong_layout_prioritizes_hard_error_page_over_valid_early_page(self):
        u = {
            "halaman": 15,
            "kolom": [
                {"hal": 2, "kol": 1, "kurang": 11.0, "kosong": False, "baris_terlihat": 58},
                {"hal": 14, "kol": 0, "kurang": 11.0, "kosong": False, "baris_terlihat": 59},
            ],
            "tunggal": [],
            "masalah": ["Kolom kiri hlm fisik 14: sisa 11.00 pt (target 0 pt)"],
        }
        seen_calls = []

        def fake_cari_potong(pdf, pos, h, kol, m, teks, teks_dasar=None):
            seen_calls.append((h, kol, m))
            return ("putus", h * 100 + kol * 10 + m) if m == 1 else None

        orig_awal = engine.HALAMAN_AWAL_CETAK[0]
        try:
            engine.HALAMAN_AWAL_CETAK[0] = None
            with mock.patch.object(engine, "cari_potong", side_effect=fake_cari_potong):
                specs = list(engine.spesifikasi_potong_layout("teks", "fake.pdf", {}, u))
        finally:
            engine.HALAMAN_AWAL_CETAK[0] = orig_awal
        self.assertTrue(specs)
        queried_pages = {c[0] for c in seen_calls}
        self.assertEqual(queried_pages, {13, 14})
        self.assertEqual(seen_calls[:4], [(13, 0, 1), (13, 1, 1), (14, 0, 1), (14, 1, 1)])

    def test_susun_teks_tunda_letak_bawah_emits_bawah_keyword(self):
        body_dasar = (
            "#kolom[\n"
            "#pm(1);First paragraph.#pe(1)\n"
            "]\n"
            '#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "@K1@", label: [Table 1.], isi: [T1])[\n'
            "#table(columns: (100pt, 100pt), [A], [B], [1], [2])\n"
            "]\n"
            '#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "@K2@", label: [Table 2.], isi: [T2])[\n'
            "#table(columns: (100pt, 100pt), [C], [D], [3], [4])\n"
            "]\n"
            "#kolom[\n"
            "#pm(2);Target paragraph after objects.#pe(2)\n"
            "]\n"
        )
        res = engine.susun_teks(
            body_dasar,
            {
                1: {"jenis": "tunda", "target": 2},
                2: {"jenis": "tunda", "target": 2, "letak": "bawah"},
            },
            akhir_seimbang=True,
        )
        self.assertIn('keputusan: "apung", nomor: 1', res)
        self.assertIn('keputusan: "bawah", nomor: 2', res)
        self.assertLess(res.index('nomor: 1'), res.index("#pm(2);"))
        self.assertLess(res.index('nomor: 2'), res.index("#pm(2);"))

    def test_table_body_and_captions_render_exact_10pt_on_11pt_grid(self):
        import editor_blok
        from PIL import Image

        self.assertEqual(engine.UKURAN_TABEL_PT, 10.0)
        self.assertEqual(editor_blok.gaya_tabel_bawaan()["font_size"], 10.0)

        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-font10-") as td:
            td_p = Path(td)
            rel_td = td_p.relative_to(BASE).as_posix()
            img_path = td_p / "sample_fig.png"
            Image.new("RGB", (200, 100), color=(210, 220, 230)).save(img_path)

            body = (
                '#import "/template_jurnal.typ": *\n'
                "#kolom[\n"
                "#pm(1);First narrative body line " + ("word " * 30) + "#pe(1)\n\n"
                '#tabel(jumlah-kolom: 2, penuh: true, di-tempat: true, keputusan: "tempat", nomor: 1, label: [Table 1.], isi: [Table caption sample])[\n'
                "#table(\n  columns: (200pt, 200pt),\n  [HeaderAlpha], [HeaderBeta],\n  [CellAlpha], [CellBeta],\n)\n]\n\n"
                f'#gambar("/{rel_td}/{img_path.name}", lebar-word: 250pt, penuh: false, di-tempat: true, keputusan: "tempat", nomor: 2, label: [Figure 1.], isi: [Figure caption sample])\n\n'
                "#pm(2);Narrative below objects " + ("text " * 50) + "#pe(2)\n"
                "]\n"
            )
            main_typ = td_p / "main.typ"
            body_typ = td_p / "body.typ"
            meta_json = td_p / "meta.json"
            pdf_out = td_p / "out.pdf"
            body_typ.write_text(body, encoding="utf-8")
            meta_json.write_text(
                json.dumps({
                    "judul": "Font 10pt Test",
                    "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                    "afiliasi": ["Inst"],
                    "email": "a@example.com",
                    "riwayat": {},
                    "abstrak": "Abstrak pengujian ukuran font.",
                    "kata_kunci": ["font", "grid"],
                    "sitasi_penulis": "Author, A.",
                    "judul_kalimat": "Font 10pt Test",
                    "header_ganjil": "Author",
                    "terbitan": {"volume": "5", "nomor": "4", "edisi": "December", "tahun": "2026", "halaman_awal": 1},
                }),
                encoding="utf-8",
            )
            main_typ.write_text(
                '#import "/template_jurnal.typ": *\n'
                '#let cfg = json("/jurnal/bsscd/config.json")\n'
                f'#let meta = json("/{rel_td}/{meta_json.name}")\n'
                '#show: artikel.with(cfg, meta)\n'
                f'#include "/{rel_td}/{body_typ.name}"\n',
                encoding="utf-8",
            )
            subprocess.run(
                [engine.TYPST, "compile", "--root", str(BASE), "--font-path", str(BASE / "fonts"), str(main_typ), str(pdf_out)],
                check=True,
                capture_output=True,
            )
            pos, _ = engine.kueri_posisi(str(main_typ))
            grid = engine.baris_luar_grid(str(pdf_out), pos, body)
            self.assertEqual(grid, [], f"Narrative below 10pt table went off 11pt grid: {grid}")

            span_sizes = {}
            with fitz.open(str(pdf_out)) as doc:
                for pg in doc:
                    for blk in pg.get_text("dict").get("blocks", []):
                        for ln in blk.get("lines", []):
                            for sp in ln.get("spans", []):
                                t = sp.get("text", "").strip()
                                if t:
                                    span_sizes.setdefault(t, []).append(round(float(sp["size"]), 2))

            for token, expected in (
                ("Table 1.", 10.0),
                ("Table caption sample", 10.0),
                ("HeaderAlpha", 10.0),
                ("CellAlpha", 10.0),
                ("Figure 1.", 10.0),
                ("Figure caption sample", 10.0),
            ):
                matched = [sz for txt, szs in span_sizes.items() if token in txt for sz in szs]
                self.assertTrue(matched, f"Token {token!r} not found in compiled PDF")
                for sz in matched:
                    self.assertAlmostEqual(sz, expected, delta=0.1, msg=f"{token}: got {sz}")

            body_matched = [sz for txt, szs in span_sizes.items() if "Narrative below objects" in txt for sz in szs]
            self.assertTrue(body_matched)
            for sz in body_matched:
                self.assertAlmostEqual(sz, 11.0, delta=0.1)

    def test_hypothesis_detection_and_false_positive_guards(self):
        def para_str(txt):
            return {"t": "Para", "c": [{"t": "Str", "c": txt}]}

        blocks = [
            {"t": "Header", "c": [1, ["", [], []], [{"t": "Str", "c": "INTRODUCTION"}]]},
            para_str("Introductory narrative paragraph with normal indentation."),
            para_str("H1: Transformational leadership positively affects organizational trust."),
            para_str("H1 was supported in previous meta-analytic studies across sectors."),
            para_str("H2. Digital competence positively affects teacher performance."),
            {"t": "Para", "c": [{"t": "Strong", "c": [{"t": "Str", "c": "H3: Self-efficacy improves learning motivation"}]}]},
            para_str("H4 \u2013 Perceived usefulness predicts technology adoption among teachers."),
            para_str("H1 \u2013 H5 were tested using structural equation modeling in Amos."),
            para_str("H2O is a chemical compound rather than a hypothesis."),
            para_str("H6: Organizational culture mediates leadership and innovation."),
            para_str("H7: Peer collaboration moderates training transfer."),
            para_str("Hypothesis 8: Work engagement predicts employee retention."),
            para_str("QA1: How do principals support curriculum innovation?"),
            para_str("QA2: What barriers emerge during implementation?"),
            {"t": "Header", "c": [1, ["", [], []], [{"t": "Str", "c": "REFERENCES"}]]},
            para_str("H1: Reference entry inside references section (2024). Journal, 1(1), 1-10."),
        ]
        laporan = {"masalah": [], "peringatan": [], "normalisasi": []}
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-hyp-ast-") as td:
            out_blocks, _ = engine.ubah_isi(blocks, td, laporan, di_tempat=True)
            ast_doc = {"pandoc-api-version": [1, 23, 1], "meta": {}, "blocks": out_blocks}
            proc = subprocess.run(
                [engine.PANDOC, "-f", "json", "-t", "typst", "--wrap=none"],
                input=json.dumps(ast_doc).encode("utf-8"),
                capture_output=True,
                check=True,
            )
            typ_txt = proc.stdout.decode("utf-8")

        self.assertEqual(laporan["masalah"], [], laporan)
        lines = [ln.strip() for ln in typ_txt.splitlines() if ln.strip()]

        def line_idx(substr):
            for idx, ln in enumerate(lines):
                if substr in ln:
                    return idx
            self.fail(f"{substr!r} not found in Typst output:\n{typ_txt}")

        # Standalone dan berurutan H1..H4, H6, H7 menjadi #label-gantung + #celah() di atasnya
        for lbl, snippet in (
            ("[H1:]", "Transformational leadership"),
            ("[H2.]", "Digital competence"),
            ("[H3:]", "Self-efficacy"),
            ("[H4 \u2013]", "Perceived usefulness"),
            ("[H6:]", "Organizational culture"),
            ("[H7:]", "Peer collaboration"),
        ):
            idx = line_idx(snippet)
            self.assertIn(f"#label-gantung({lbl})", lines[idx])
            self.assertGreater(idx, 0)
            self.assertEqual(lines[idx - 1], "#celah()", f"Missing #celah() above {lbl}: {lines[idx - 1:idx + 1]}")

        # Hypothesis 8: berbentuk paragraf tanpa indent (#h(-25pt)) + #celah() di atasnya
        idx_h8 = line_idx("Work engagement predicts employee retention.")
        self.assertIn("#h(-25pt)", lines[idx_h8])
        self.assertEqual(lines[idx_h8 - 1], "#celah()")

        # Guard false-positive: narasi biasa, rentang H1 - H5, rumus H2O, dan daftar QA tidak rusak
        for prose in (
            "H1 was supported in previous",
            "H1 \u2013 H5 were tested",
            "H2O is a chemical compound",
        ):
            idx_p = line_idx(prose)
            self.assertNotIn("#label-gantung", lines[idx_p])
            self.assertNotIn("#h(-25pt)", lines[idx_p])
            self.assertNotEqual(lines[idx_p - 1], "#celah()")

        idx_qa1 = line_idx("How do principals support")
        self.assertIn("#label-gantung([QA1:])", lines[idx_qa1])
        self.assertNotEqual(lines[idx_qa1 - 1], "#celah()")

        idx_ref = line_idx("Reference entry inside references")
        self.assertIn("#referensi[", lines[idx_ref])
        self.assertNotIn("#label-gantung", lines[idx_ref])

    def test_hypothesis_rendered_pdf_no_indent_11pt_gap_and_on_grid(self):
        import editor_blok

        def para_str(txt):
            return {"t": "Para", "c": [{"t": "Str", "c": txt}]}

        blocks = [
            {"t": "Header", "c": [1, ["", [], []], [{"t": "Str", "c": "INTRODUCTION"}]]},
            para_str(
                "This introductory narrative paragraph discusses prior findings before formulating the hypotheses. "
                * 2
            ),
            para_str("H1: Transformational leadership has a positive effect on teacher trust in schools."),
            para_str(
                "Following the first hypothesis, another body paragraph elaborates the structural model and variables. "
                * 2
            ),
            para_str("H6: Organizational culture mediates leadership and innovation in public institutions."),
            para_str("H7: Digital literacy moderates training and employee performance across departments."),
            para_str("Hypothesis 8: Psychological safety encourages open knowledge sharing inside teams."),
            para_str("Another closing narrative paragraph continues normal first-line indentation in the column. " * 2),
        ]
        laporan = {"masalah": [], "peringatan": [], "normalisasi": []}
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-hyp-pdf-") as td:
            td_p = Path(td)
            rel_td = td_p.relative_to(BASE).as_posix()
            out_blocks, _ = engine.ubah_isi(blocks, td, laporan, di_tempat=True)
            ast_doc = {"pandoc-api-version": [1, 23, 1], "meta": {}, "blocks": out_blocks}
            proc = subprocess.run(
                [engine.PANDOC, "-f", "json", "-t", "typst", "--wrap=none"],
                input=json.dumps(ast_doc).encode("utf-8"),
                capture_output=True,
                check=True,
            )
            body_typ_text = '#import "/template_jurnal.typ": *\n\n' + proc.stdout.decode("utf-8")
            body_typ = td_p / "body.typ"
            main_typ = td_p / "main.typ"
            meta_json = td_p / "meta.json"
            pdf_out = td_p / "out.pdf"
            body_typ.write_text(body_typ_text, encoding="utf-8")
            meta_json.write_text(
                json.dumps({
                    "judul": "Hypothesis Layout Verification",
                    "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                    "afiliasi": ["Inst"],
                    "email": "a@example.com",
                    "riwayat": {},
                    "abstrak": "Abstrak pengujian tata letak hipotesis.",
                    "kata_kunci": ["hypothesis", "layout", "grid"],
                    "sitasi_penulis": "Author, A.",
                    "judul_kalimat": "Hypothesis layout verification",
                    "header_ganjil": "Author",
                    "terbitan": {"volume": "6", "nomor": "1", "edisi": "March", "tahun": "2026", "halaman_awal": 1},
                }),
                encoding="utf-8",
            )
            main_typ.write_text(
                '#import "/template_jurnal.typ": *\n'
                '#let cfg = json("/jurnal/bsscd/config.json")\n'
                f'#let meta = json("/{rel_td}/{meta_json.name}")\n'
                '#show: artikel.with(cfg, meta)\n'
                f'#include "/{rel_td}/{body_typ.name}"\n',
                encoding="utf-8",
            )
            subprocess.run(
                [engine.TYPST, "compile", "--root", str(BASE), "--font-path", str(BASE / "fonts"), str(main_typ), str(pdf_out)],
                check=True,
                capture_output=True,
            )
            pos, _ = engine.kueri_posisi(str(main_typ))
            self.assertEqual(engine.baris_luar_grid(str(pdf_out), pos, body_typ_text), [])

            # Pastikan editor_blok mengekstrak blok hipotesis tanpa error
            parsed_blocks = editor_blok.parse_body(body_typ_text)
            labeled = [b for b in parsed_blocks if b.get("jenis") == "labeled_paragraph"]
            self.assertGreaterEqual(len(labeled), 3)

            all_lines = []
            with fitz.open(str(pdf_out)) as doc:
                for pg in doc:
                    for blk in pg.get_text("dict").get("blocks", []):
                        for ln in blk.get("lines", []):
                            txt = "".join(s.get("text", "") for s in ln.get("spans", [])).strip()
                            if txt and round(float(ln["spans"][0]["size"]), 1) == 11.0 and ln["spans"][0]["origin"][1] > 380.0:
                                col = 0 if ln["bbox"][0] < 295.0 else 1
                                all_lines.append((
                                    col,
                                    float(ln["bbox"][0]),
                                    float(ln["spans"][0]["origin"][1]),
                                    txt,
                                ))
            all_lines.sort(key=lambda item: (item[0], item[2]))

            def find_line(prefix):
                for idx, item in enumerate(all_lines):
                    if item[3].startswith(prefix):
                        return idx, item
                self.fail(f"Rendered line starting with {prefix!r} not found")

            for prefix in ("H1:", "H6:", "H7:", "Hypothesis 8:"):
                idx, cur = find_line(prefix)
                col_x = 76.535 if cur[0] == 0 else 305.135
                self.assertAlmostEqual(cur[1], col_x, delta=1.5, msg=f"{prefix} unexpected indent x0={cur[1]}")
                if idx > 0 and all_lines[idx - 1][0] == cur[0]:
                    dy = cur[2] - all_lines[idx - 1][2]
                    self.assertAlmostEqual(dy, 22.0, delta=0.4, msg=f"{prefix} expected 11pt blank gap (dy=22pt), got {dy:.2f}")

            _, norm_p = find_line("Another")
            col_x_norm = 76.535 if norm_p[0] == 0 else 305.135
            self.assertAlmostEqual(norm_p[1], col_x_norm + 25.0, delta=1.5)

    def test_susun_teks_merges_consecutive_floating_objects_without_splitting_columns(self):
        # Memastikan dua objek apung berurutan (atas + bawah) menggabungkan batas #kolom[...]
        # tanpa membelah paragraf #pm(62) ke dua segmen kolom terpisah dan melompat ke kolom kanan.
        p60 = (
            "Common method bias was assessed using the full collinearity approach proposed earlier. "
            "All variance inflation factor values remained well below the conservative threshold across constructs. "
        ) * 3
        p62 = (
            "Direct effects were tested through bootstrapping, with results and bias-corrected "
            "confidence intervals reported in Table 6. All five direct relationships are positive and "
            "statistically significant, with t-statistics above 1.96 and confidence intervals excluding zero. "
            "H1 through H5 are supported."
        )
        p63 = (
            "Both indirect effects are positive and significant. Business innovation mediates the effect of "
            "technological absorptive capacity on business performance and entrepreneurial marketing on "
            "business performance. "
        ) * 5

        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-consec-float-") as td:
            td_p = Path(td)
            img_path = td_p / "fig.png"
            from PIL import Image
            Image.new("RGB", (800, 300), (220, 225, 235)).save(img_path)
            rel_img = "/" + img_path.relative_to(BASE).as_posix()

            body_dasar = (
                "#kolom[\n"
                f"#pm(60);{p60.strip()}#pe(60)\n\n"
                "#celah()\n"
                "== #pm(61);Hypothesis Testing#pe(61)\n"
                f"#pm(62);{p62}#pe(62)\n\n"
                "]\n"
                '#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "@K7@", label: [Table 6.], isi: [Direct effects])[\n'
                "#table(\n"
                "  columns: (120pt, 120pt),\n"
                "  table.header(table.cell(x: 0, y: 0)[Path], table.cell(x: 1, y: 0)[Result]),\n"
                "  table.cell(x: 0, y: 1)[H1], table.cell(x: 1, y: 1)[Supported],\n"
                ")\n"
                "]\n"
                "#kolom[\n"
                "]\n"
                f'#gambar("{rel_img}", lebar-word: 425.2pt, di-tempat: true, keputusan: "@K8@", label: [Figure 1.], isi: [Structural model])\n'
                "#kolom[\n"
                f"#pm(63);{p63.strip()}#pe(63)\n"
                "]\n"
            )

            merged = engine.susun_teks(body_dasar, {7: {"jenis": "atas"}, 8: {"jenis": "bawah"}}, akhir_seimbang=True)
            self.assertEqual(merged.count("#kolom["), 1, merged)
            self.assertIn('keputusan: "atas", nomor: 7', merged)
            self.assertIn('keputusan: "bawah", nomor: 8', merged)
            self.assertNotIn("]\n#tabel(", merged)

            mixed1 = engine.susun_teks(body_dasar, {7: {"jenis": "atas"}, 8: {"jenis": "tempat"}}, akhir_seimbang=True)
            self.assertEqual(mixed1.count("#kolom["), 2, mixed1)
            mixed2 = engine.susun_teks(body_dasar, {7: {"jenis": "tempat"}, 8: {"jenis": "bawah"}}, akhir_seimbang=True)
            self.assertEqual(mixed2.count("#kolom["), 2, mixed2)

            body_typ = td_p / "body.typ"
            meta_json = td_p / "meta.json"
            main_typ = td_p / "main.typ"
            pdf_out = td_p / "out.pdf"
            body_typ.write_text('#import "/template_jurnal.typ": *\n' + merged, encoding="utf-8")
            meta_json.write_text(
                json.dumps({
                    "judul": "Consecutive Float Merge Test",
                    "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                    "afiliasi": ["Inst"],
                    "email": "a@example.com",
                    "riwayat": {},
                    "abstrak": "Abstract text.",
                    "kata_kunci": ["a", "b"],
                    "sitasi_penulis": "Author, A.",
                    "judul_kalimat": "Consecutive float merge test",
                    "header_ganjil": "Author",
                    "terbitan": {"volume": "5", "nomor": "4", "edisi": "December", "tahun": "2026", "halaman_awal": 726},
                }),
                encoding="utf-8",
            )
            rel_td = td_p.relative_to(BASE).as_posix()
            main_typ.write_text(
                '#import "/template_jurnal.typ": *\n'
                '#let cfg = json("/jurnal/bsscd/config.json")\n'
                f'#let meta = json("/{rel_td}/{meta_json.name}")\n'
                '#show: artikel.with(cfg, meta)\n'
                f'#include "/{rel_td}/{body_typ.name}"\n',
                encoding="utf-8",
            )
            subprocess.run(
                [engine.TYPST, "compile", "--root", str(BASE), "--font-path", str(BASE / "fonts"), str(main_typ), str(pdf_out)],
                check=True,
                capture_output=True,
            )

            narasi_urut = []
            with fitz.open(str(pdf_out)) as doc:
                for pg_idx, pg in enumerate(doc):
                    col_lines = {0: [], 1: []}
                    for blk in pg.get_text("dict").get("blocks", []):
                        for ln in blk.get("lines", []):
                            txt = "".join(s.get("text", "") for s in ln.get("spans", [])).strip()
                            if not txt or not ln.get("spans"):
                                continue
                            if abs(float(ln["spans"][0]["size"]) - 11.0) > 0.2:
                                continue
                            y = float(ln["spans"][0]["origin"][1])
                            if y <= 102.4 or (pg_idx == 0 and y < 380.0):
                                continue
                            col = 0 if ln["bbox"][0] < 295.0 else 1
                            col_lines[col].append((y, txt))
                    for col in (0, 1):
                        col_lines[col].sort(key=lambda item: item[0])
                        narasi_urut.extend(t for _, t in col_lines[col])

            joined = " ".join(narasi_urut)
            idx_direct = joined.find("Direct effects were tested")
            idx_conf = joined.find("confidence intervals reported in Table 6")
            idx_h1h5 = joined.find("H1 through H5 are supported")
            idx_indirect = joined.find("Both indirect effects are positive and significant")
            self.assertNotIn(-1, (idx_direct, idx_conf, idx_h1h5, idx_indirect), joined)
            self.assertLess(idx_direct, idx_conf)
            self.assertLess(idx_conf, idx_h1h5)
            self.assertLess(idx_h1h5, idx_indirect)

    def test_pindah_pita_atas_tabel_belah_par_preserves_reading_order_and_guards_bounds(self):
        body_A = (
            "#kolom[\n"
            "#pm(1);Direct effects were tested through bootstrapping, with results and bias-corrected "
            "confidence intervals reported in Table 6. All five direct relationships are positive and "
            "H1 through H5 are supported.#pe(1)\n\n"
            "#pm(2);Both indirect effects are positive and significant.#pe(2)\n\n"
            "]\n"
            '#tabel(keputusan: "@K1@", penuh: true)[\n'
            "  #table(columns: 2, [A], [B])\n"
            "]\n"
            "#kolom[\n"
            "#pm(3);Paragraph after table.#pe(3)\n"
            "]\n"
        )
        res_A = engine.pindah_pita_atas_tabel(
            body_A, 1, "belah_par", 1, "confidence intervals reported in Table 6"
        )
        i_bag1 = res_A.find("Direct effects were tested")
        i_tbl = res_A.find("#tabel(")
        i_bag2 = res_A.find("#lanjutan[#pf(1, 1);confidence intervals reported in Table 6")
        i_pm2 = res_A.find("#pm(2);Both indirect effects")
        i_pm3 = res_A.find("#pm(3);Paragraph after table.")
        self.assertNotIn(-1, (i_bag1, i_tbl, i_bag2, i_pm2, i_pm3), res_A)
        self.assertLess(i_bag1, i_tbl)
        self.assertLess(i_tbl, i_bag2)
        self.assertLess(i_bag2, i_pm2)
        self.assertLess(i_pm2, i_pm3)

        # Kasus B: paragraf #pm(3) berada SESUDAH Tabel 1 -> tidak boleh dipindah ke sebelum #pm(3)
        res_B = engine.pindah_pita_atas_tabel(
            body_A.replace("#pm(3);Paragraph after table.#pe(3)", "#pm(3);Paragraph after table continues nicely across words.#pe(3)"),
            1,
            "belah_par",
            3,
            "after table continues nicely",
        )
        self.assertEqual(
            res_B,
            body_A.replace("#pm(3);Paragraph after table.#pe(3)", "#pm(3);Paragraph after table continues nicely across words.#pe(3)"),
        )

    def test_belah_paragraf_rejects_paragraph_already_modified_by_tarik_kata(self):
        p1 = ("First paragraph sentence with sufficient words for test coverage here. " * 4).strip()
        p2 = ("Second paragraph follows with plenty of narrative words so subtracting a few words never creates a widow anywhere. " * 3).strip()
        body_raw = f"#kolom[\n#pm(1);{p1}#pe(1)\n\n#pm(2);{p2}#pe(2)\n]\n"
        stolen = engine.tarik_kata_paragraf(body_raw, 1, 2, 4)
        self.assertIsNotNone(stolen)
        self.assertIsNone(engine.potong_paragraf(stolen, 1, "words for test coverage"))

    def test_editor_blok_ui_text_strips_typst_escapes_for_captions_paragraphs_and_cells(self):
        import editor_blok

        body = (
            '#import "/template_jurnal.typ": *\n'
            '#kolom[\n'
            r'#pm(1);Indirect effect \(β \= 0.161; t \= 2.508; p \< 0.001; 95% CI \[0.059, 0.305\]) see https:/\/doi.org/10.1234/test with inline math $x_1 + y_2 = z$.#pe(1)'
            '\n\n'
            r'#gambar("/media/fig.png", lebar-word: 300pt, di-tempat: true, keputusan: "tempat", nomor: 1, label: [Figure 1.], isi: [Overview of scores \(LK 4.1; m \= 90.00\) and \[0.10, 0.20\]])'
            '\n'
            r'#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "tempat", nomor: 6, label: [Table 6.], isi: [Comparison of scores \(LK 4.1; m \= 90.00, SD \= 5.48) across groups \(n \= 55)])['
            '\n'
            '#table(\n'
            '  columns: (120pt, 120pt),\n'
            '  table.header(table.cell()[#strong[Variable];], table.cell()[#strong[A];;]),\n'
            r'  table.cell()[Supported\*], table.cell()[m \= 90.00],'
            '\n)\n]\n]\n'
        )
        parsed = editor_blok.parse_body(body)
        blocks = editor_blok.blok_dari_parse(parsed)

        p1 = next(b for b in blocks if b["jenis"] == "paragraph")
        self.assertEqual(
            p1["text"],
            "Indirect effect (β = 0.161; t = 2.508; p < 0.001; 95% CI [0.059, 0.305]) "
            "see https://doi.org/10.1234/test with inline math $x_1 + y_2 = z$.",
        )
        self.assertNotIn("\\", p1["text"])

        fig = next(b for b in blocks if b["jenis"] == "figure")
        self.assertEqual(fig["text"], "Figure 1. Overview of scores (LK 4.1; m = 90.00) and [0.10, 0.20]")
        self.assertEqual(fig["style"]["caption"], fig["text"])

        tbl = next(b for b in blocks if b["jenis"] == "table")
        expected_cap = "Table 6. Comparison of scores (LK 4.1; m = 90.00, SD = 5.48) across groups (n = 55)"
        self.assertEqual(tbl["text"], expected_cap)
        self.assertEqual(tbl["style"]["caption"], expected_cap)
        self.assertNotIn("\\", tbl["text"])
        self.assertEqual([c["text"] for c in tbl["cells"]], ["*Variable*", "*A*;", "Supported*", "m = 90.00"])

    def test_editor_blok_roundtrip_edit_compiles_and_matches_pdf_exactly(self):
        import editor_blok

        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-ui-esc-") as td:
            td_p = Path(td)
            body_init = (
                '#import "/template_jurnal.typ": *\n'
                '#kolom[\n'
                r'#pm(1);Direct effects were tested \(β \= 0.161; 95% CI \[0.059, 0.305\]).#pe(1)'
                '\n\n'
                r'#pm(2);Second paragraph.#pe(2)'
                '\n\n'
                ']\n'
                r'#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "tempat", nomor: 6, label: [Table 6.], isi: [Comparison of scores \(LK 4.1; m \= 90.00, SD \= 5.48) across groups \(n \= 55)])['
                '\n'
                '#table(\n'
                '  columns: (120pt, 120pt),\n'
                '  table.header(table.cell()[#strong[Group];], table.cell()[#strong[Mean];]),\n'
                r'  table.cell()[LK 4.1], table.cell()[m \= 90.00],'
                '\n)\n]\n'
            )
            parsed = editor_blok.parse_body(body_init)
            dok = {"blocks": editor_blok.blok_dari_parse(parsed), "dihapus_pm": [], "dihapus_objek": []}

            # Untouched caption preserves original Typst source verbatim when only style changes
            tbl = next(b for b in dok["blocks"] if b["jenis"] == "table")
            editor_blok._terapkan_edit_memori(tbl, {"style": {"frozen": False}})
            rendered_untouched = editor_blok.render_body(body_init, dok)
            self.assertIn(r'isi: [Comparison of scores \(LK 4.1; m \= 90.00, SD \= 5.48) across groups \(n \= 55)]', rendered_untouched)

            # Edit paragraph, table caption, and table cell with characters that require Typst escaping
            p1 = next(b for b in dok["blocks"] if b["src"].get("pm") == 1)
            p2 = next(b for b in dok["blocks"] if b["src"].get("pm") == 2)
            editor_blok._terapkan_edit_memori(p1, {"text": "Direct effects (β = 0.162; 95% CI [0.06, 0.31]) at https://example.org/a."})
            editor_blok._terapkan_edit_memori(p2, {"text": "- Item with leading hyphen and {braces}"})
            editor_blok._terapkan_edit_memori(tbl, {"caption": "Table 6. Comparison of scores (LK 4.1; m = 95.00, a // b) across groups (n = 60)"})
            editor_blok._terapkan_edit_memori(tbl, {"cells": [{"index": 3, "text": "m = 95.00 (updated)"}]})

            rendered = editor_blok.render_body(body_init, dok)
            body_typ = td_p / "body.typ"
            meta_json = td_p / "meta.json"
            main_typ = td_p / "main.typ"
            pdf_out = td_p / "out.pdf"
            body_typ.write_text(rendered, encoding="utf-8")
            meta_json.write_text(
                json.dumps({
                    "judul": "UI Escape Roundtrip Test",
                    "penulis": [{"nama": "Author One", "afiliasi": "1", "korespondensi": True}],
                    "afiliasi": ["Inst"],
                    "email": "a@example.com",
                    "riwayat": {},
                    "abstrak": "Abstract text.",
                    "kata_kunci": ["a", "b"],
                    "sitasi_penulis": "Author, A.",
                    "judul_kalimat": "Ui escape roundtrip test",
                    "header_ganjil": "Author",
                    "terbitan": {"volume": "5", "nomor": "4", "edisi": "December", "tahun": "2026", "halaman_awal": 1},
                }),
                encoding="utf-8",
            )
            rel_td = td_p.relative_to(BASE).as_posix()
            main_typ.write_text(
                '#import "/template_jurnal.typ": *\n'
                '#let cfg = json("/jurnal/bsscd/config.json")\n'
                f'#let meta = json("/{rel_td}/meta.json")\n'
                '#show: artikel.with(cfg, meta)\n'
                f'#include "/{rel_td}/body.typ"\n',
                encoding="utf-8",
            )
            subprocess.run(
                [engine.TYPST, "compile", "--root", str(BASE), "--font-path", str(BASE / "fonts"), str(main_typ), str(pdf_out)],
                check=True,
                capture_output=True,
            )

            with fitz.open(str(pdf_out)) as doc:
                pdf_text = " ".join(" ".join(pg.get_text().split()) for pg in doc)

            blocks_after = editor_blok.blok_dari_parse(editor_blok.parse_body(rendered))
            ui_p1 = next(b for b in blocks_after if b["src"].get("pm") == 1)["text"]
            ui_p2 = next(b for b in blocks_after if b["src"].get("pm") == 2)["text"]
            ui_tbl = next(b for b in blocks_after if b["jenis"] == "table")
            self.assertEqual(ui_p1, "Direct effects (β = 0.162; 95% CI [0.06, 0.31]) at https://example.org/a.")
            self.assertEqual(ui_p2, "- Item with leading hyphen and {braces}")
            self.assertEqual(ui_tbl["text"], "Table 6. Comparison of scores (LK 4.1; m = 95.00, a // b) across groups (n = 60)")
            self.assertEqual(ui_tbl["cells"][3]["text"], "m = 95.00 (updated)")
            self.assertIn(ui_p1, pdf_text)
            self.assertIn(ui_p2, pdf_text)
            self.assertIn(ui_tbl["text"], pdf_text)
            self.assertIn("m = 95.00 (updated)", pdf_text)

    def test_muat_dokumen_refreshes_stale_cached_escaped_ui_text(self):
        import editor_blok

        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-ui-cache-") as td:
            td_p = Path(td)
            body = (
                '#import "/template_jurnal.typ": *\n'
                '#kolom[\n'
                r'#pm(1);Statistik \(n \= 55) di sini.#pe(1)'
                '\n\n'
                r'#tabel(jumlah-kolom: 2, penuh: true, kepala: 1, di-tempat: true, keputusan: "tempat", nomor: 6, label: [Table 6.], isi: [Comparison \(LK 4.1; m \= 90.00)])['
                '\n'
                '#table(\n'
                '  columns: (120pt, 120pt),\n'
                '  table.header(table.cell()[#strong[Var];], table.cell()[#strong[Val];]),\n'
                r'  table.cell()[A], table.cell()[n \= 55],'
                '\n)\n]\n]\n'
            )
            (td_p / "body.typ").write_text(body, encoding="utf-8")
            (td_p / "meta.json").write_text(json.dumps({"judul": "Cache Refresh Test"}), encoding="utf-8")
            # Pre-populate dokumen.json with legacy escaped UI text (no ui_text_versi) and custom style
            parsed = editor_blok.parse_body(body)
            dok_stale = {
                "versi": 3,
                "artikel": td_p.name,
                "dibuat": "2026-01-01 00:00:00",
                "body_hash": editor_blok.hash_teks(body),
                "blocks": editor_blok._blok_meta({"judul": "Cache Refresh Test"}) + [
                    {
                        "id": "p-001", "jenis": "paragraph", "tipe": "paragraph", "judul": "Paragraf",
                        "text": r"Statistik \(n \= 55) di sini.",
                        "content": parsed[0]["content"],
                        "style": editor_blok.normal_gaya("paragraph", {"frozen": True, "freeze_x": 12.0}),
                        "src": {"kind": "text", "pm": 1, "form": "paragraph", "prefix": ""},
                    },
                    {
                        "id": "tbl-001", "jenis": "table", "tipe": "table", "judul": "Tabel", "nomor": 6,
                        "text": r"Table 6. Comparison \(LK 4.1; m \= 90.00)",
                        "caption_raw": parsed[1]["caption_raw"],
                        "label_raw": parsed[1]["label_raw"],
                        "table_body": parsed[1]["table_body"],
                        "style": editor_blok.normal_gaya("table", {
                            "caption": r"Table 6. Comparison \(LK 4.1; m \= 90.00)",
                            "font_size": 9.5,
                        }),
                        "cells": [
                            {"r": 0, "c": 0, "text": "*Var*;", "header": True, "span_r": 1, "span_c": 1},
                            {"r": 0, "c": 1, "text": "*Val*;", "header": True, "span_r": 1, "span_c": 1},
                            {"r": 1, "c": 0, "text": "A", "header": False, "span_r": 1, "span_c": 1},
                            {"r": 1, "c": 1, "text": r"n \= 55", "header": False, "span_r": 1, "span_c": 1},
                        ],
                        "src": {"kind": "object", "object": "tabel", "nomor": 6, "fungsi": "tabel",
                                "args": parsed[1]["panggil"]["args"]},
                    },
                ],
            }
            editor_blok.tulis_json(str(td_p / "dokumen.json"), dok_stale)

            loaded = editor_blok.muat_dokumen(str(td_p))
            self.assertEqual(loaded["ui_text_versi"], editor_blok.UI_TEXT_VERSI)
            p1 = next(b for b in loaded["blocks"] if b["id"] == "p-001")
            tbl = next(b for b in loaded["blocks"] if b["id"] == "tbl-001")
            self.assertEqual(p1["text"], "Statistik (n = 55) di sini.")
            self.assertTrue(p1["style"]["frozen"])
            self.assertAlmostEqual(p1["style"]["freeze_x"], 12.0)
            self.assertEqual(tbl["text"], "Table 6. Comparison (LK 4.1; m = 90.00)")
            self.assertEqual(tbl["style"]["caption"], "Table 6. Comparison (LK 4.1; m = 90.00)")
            self.assertAlmostEqual(tbl["style"]["font_size"], 9.5)
            self.assertEqual([c["text"] for c in tbl["cells"]], ["*Var*", "*Val*", "A", "n = 55"])

    def test_render_chart_docx_isolates_chart_from_caption_and_anchored_narrative(self):
        import zipfile

        chart_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"'
            ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"/>'
        )
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            ' xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<w:body>'
            '<w:p><w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
            '<wp:extent cx="5400675" cy="3150235"/><wp:docPr id="1" name="Chart 1"/>'
            '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
            '<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="rId1"/>'
            '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'
            '<w:r><w:t>Figure 3. Average Decryption Time</w:t></w:r></w:p>'
            '<w:p><w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0">'
            '<wp:positionH relativeFrom="margin"><wp:align>left</wp:align></wp:positionH>'
            '<wp:positionV relativeFrom="paragraph"><wp:posOffset>2092960</wp:posOffset></wp:positionV>'
            '<wp:extent cx="5389245" cy="2778125"/><wp:wrapTopAndBottom/>'
            '<wp:docPr id="2" name="Chart 2"/>'
            '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
            '<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="rId1"/>'
            '</a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>'
            '<w:r><w:t>Figure 6 shows the interaction between key length and file size.</w:t></w:r></w:p>'
            '<w:sectPr/>'
            '</w:body></w:document>'
        )
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart" Target="charts/chart1.xml"/>'
            '</Relationships>'
        )
        ctypes_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '</Types>'
        )
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-chart-iso-") as td:
            src_docx = Path(td) / "in.docx"
            with zipfile.ZipFile(src_docx, "w") as z:
                z.writestr("word/document.xml", doc_xml)
                z.writestr("word/_rels/document.xml.rels", rels_xml)
                z.writestr("word/charts/chart1.xml", chart_xml)
                z.writestr("[Content_Types].xml", ctypes_xml)

            def fake_soffice(mini_path, outdir):
                pdf_out = Path(mini_path).with_suffix(".pdf")
                with fitz.open() as d:
                    pg = d.new_page(width=595, height=842)
                    pg.draw_rect(fitz.Rect(85, 85, 485, 325), color=(0, 0, 0), fill=(0.95, 0.95, 0.95))
                    pg.insert_text((100, 120), "Axis Label", fontsize=11)
                    d.save(str(pdf_out))
                return 0, "", ""

            lap = {"masalah": [], "peringatan": []}
            with mock.patch.object(engine, "jalankan_soffice", side_effect=fake_soffice):
                out_docx, n = engine.render_chart_docx(str(src_docx), td, lap, font_chart="Times New Roman")
            self.assertEqual(n, 2)
            with zipfile.ZipFile(Path(td) / "_chart" / "chart1.docx") as z1:
                c1_doc = z1.read("word/document.xml").decode("utf-8")
                self.assertNotIn("Figure 3. Average Decryption Time", c1_doc)
                self.assertIn("<wp:inline", c1_doc)
            with zipfile.ZipFile(Path(td) / "_chart" / "chart2.docx") as z2:
                c2_doc = z2.read("word/document.xml").decode("utf-8")
                self.assertNotIn("Figure 6 shows the interaction", c2_doc)
                self.assertNotIn("<wp:anchor", c2_doc)
            with zipfile.ZipFile(out_docx) as zout:
                out_doc = zout.read("word/document.xml").decode("utf-8")
                idx_narr = out_doc.find("Figure 6 shows the interaction")
                idx_img2 = out_doc.find("chart_render_2.png")
                self.assertGreater(idx_img2, idx_narr)
                self.assertIn("<wp:inline", out_doc[idx_narr:])

    def test_bullet_list_ai_statement_recognized_as_bagian_heading(self):
        blocks = [
            {
                "t": "BulletList",
                "c": [[{
                    "t": "Para",
                    "c": [{"t": "Strong", "c": [{"t": "Str", "c": "STATEMENT ON THE USE OF GENERATIVE AI IN THE WRITING PROCESS"}]}],
                }]],
            },
            {
                "t": "BulletList",
                "c": [[{
                    "t": "Para",
                    "c": [{"t": "Str", "c": "Regular"}, {"t": "Space"}, {"t": "Str", "c": "bullet"}, {"t": "Space"}, {"t": "Str", "c": "item."}],
                }]],
            },
        ]
        lap = {"masalah": [], "peringatan": []}
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-ai-hdg-") as td:
            out_blks, stat = engine.ubah_isi(blocks, td, lap, di_tempat=True)
        self.assertIn("STATEMENT ON THE USE OF GENERATIVE AI IN THE WRITING PROCESS", stat["bagian"])
        headers = [b for b in out_blks if b.get("t") == "Header"]
        self.assertEqual(len(headers), 1)
        self.assertIn("STATEMENT ON THE USE OF GENERATIVE AI", engine.stringify(headers[0]["c"][2]))
        plains = [engine.stringify(b["c"]) for b in out_blks if b.get("t") == "Plain"]
        self.assertTrue(any("#butir" in p and "Regular bullet item." in p for p in plains), plains)

    def test_equation_layout_table_converted_to_rumus_and_preserves_garis_tabel(self):
        def make_table(rows_cells):
            return {
                "t": "Table",
                "c": [
                    ["", [], []],
                    [None, []],
                    [[{"t": "AlignDefault"}, {"t": "ColWidthDefault"}] for _ in rows_cells[0]],
                    [["", [], []], [
                        [["", [], []], [
                            [["", [], []], {"t": "AlignDefault"}, 1, 1, [{"t": "Plain", "c": cell_inl}]]
                            for cell_inl in row
                        ]]
                        for row in rows_cells
                    ]],
                    [[["", [], []], 0, [], []]],
                    [["", [], []], []],
                ],
            }

        tbl_real0 = make_table([[[{"t": "Str", "c": "ColA"}], [{"t": "Str", "c": "ColB"}]]])
        tbl_eq1 = make_table([[
            [{"t": "Math", "c": [{"t": "DisplayMath"}, r"\left\lbrack T = T_{end} - T_{start} \right\rbrack"]}],
            [{"t": "Str", "c": "(1)"}],
        ]])
        tbl_eq2 = make_table([[
            [],
            [{"t": "Math", "c": [{"t": "DisplayMath"}, r"Throughput = \frac{S}{T}"]}],
            [{"t": "Str", "c": "(2)"}],
        ]])
        tbl_real1 = make_table([[[{"t": "Str", "c": "Metric"}], [{"t": "Str", "c": "Value"}]]])

        lap = {"masalah": [], "peringatan": []}
        old_garis = list(engine.GARIS_TABEL)
        engine.GARIS_TABEL[:] = [True, False, False, False]
        try:
            with tempfile.TemporaryDirectory(dir=BASE, prefix="test-eq-tbl-") as td:
                out_blks, stat = engine.ubah_isi([tbl_real0, tbl_eq1, tbl_eq2, tbl_real1], td, lap, di_tempat=True)
        finally:
            engine.GARIS_TABEL[:] = old_garis

        self.assertEqual(stat["tabel"], 2)
        self.assertEqual(stat["tabel_pandoc"], 2)
        rendered = "".join(engine.stringify(b) for b in out_blks)
        self.assertIn('#rumus-nomor("(1)")', rendered)
        self.assertIn('#rumus-nomor("(2)")', rendered)
        # Second real table corresponds to GARIS_TABEL[3] == False -> garis-baris: false
        tabel_calls = [engine.stringify(b) for b in out_blks if b.get("t") == "Plain" and "#tabel(" in engine.stringify(b)]
        self.assertEqual(len(tabel_calls), 2)
        self.assertNotIn("garis-baris: false", tabel_calls[0])
        self.assertIn("garis-baris: false", tabel_calls[1])

    def test_equation_continuation_where_has_no_indent_and_baca_indent_word_handles_omml(self):
        import zipfile

        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            ' xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
            '<w:body>'
            '<w:p><w:r><w:t>where (</w:t></w:r><m:oMath><m:r><m:t>T</m:t></m:r></m:oMath>'
            '<w:r><w:t>) represents the processing time.</w:t></w:r></w:p>'
            '</w:body></w:document>'
        )
        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:style w:type="paragraph" w:styleId="Normal"/>'
            '</w:styles>'
        )
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-omml-ind-") as td:
            docx_p = Path(td) / "ind.docx"
            with zipfile.ZipFile(docx_p, "w") as z:
                z.writestr("word/document.xml", doc_xml)
                z.writestr("word/styles.xml", styles_xml)
            ind_set = engine.baca_indent_word(str(docx_p))
            self.assertIn(engine.kunci_paragraf("where (T) represents the processing time."), ind_set)
            self.assertIn(engine.kunci_paragraf("where () represents the processing time."), ind_set)

            blocks = [
                {"t": "Para", "c": [
                    {"t": "Math", "c": [{"t": "DisplayMath"}, "T = a - b"]},
                    {"t": "Space"},
                    {"t": "Str", "c": "(1)"},
                ]},
                {"t": "Para", "c": [
                    {"t": "Str", "c": "where"}, {"t": "Space"}, {"t": "Str", "c": "("},
                    {"t": "Math", "c": [{"t": "InlineMath"}, "T"]},
                    {"t": "Str", "c": ")"}, {"t": "Space"}, {"t": "Str", "c": "is"}, {"t": "Space"}, {"t": "Str", "c": "time."},
                ]},
                {"t": "Para", "c": [
                    {"t": "Str", "c": "New"}, {"t": "Space"}, {"t": "Str", "c": "indented"}, {"t": "Space"}, {"t": "Str", "c": "paragraph."},
                ]},
            ]
            old_ind = set(engine.TANPA_INDENT)
            engine.TANPA_INDENT.clear()
            try:
                out_blks, _ = engine.ubah_isi(blocks, td, {"masalah": [], "peringatan": []}, di_tempat=True)
            finally:
                engine.TANPA_INDENT.clear()
                engine.TANPA_INDENT.update(old_ind)
            paras = [engine.stringify(b["c"]) for b in out_blks if b.get("t") == "Para"]
            self.assertTrue(any("#h(-25pt)where" in p for p in paras), paras)
            self.assertFalse(any("#h(-25pt)New" in p for p in paras), paras)

    def test_sisipkan_kaki_naik_skips_midpage_full_object_and_rejects_footer_overflow(self):
        teks = (
            '#import "/template_jurnal.typ": *\n'
            '#gambar("a.png", penuh: true, di-tempat: true, keputusan: "tempat", nomor: 1)\n'
        )
        u = {
            "halaman": 4,
            "kolom": [
                {"hal": 1, "kol": 0, "kurang": 22.0, "akhir_baseline": 738.2, "kosong": False, "penuh_objek": False},
                {"hal": 1, "kol": 1, "kurang": 22.0, "akhir_baseline": 738.2, "kosong": False, "penuh_objek": False},
                {"hal": 2, "kol": 0, "kurang": 22.0, "akhir_baseline": 738.2, "kosong": False, "penuh_objek": False},
                {"hal": 2, "kol": 1, "kurang": 22.0, "akhir_baseline": 738.2, "kosong": False, "penuh_objek": False},
                {"hal": 3, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False, "penuh_objek": False},
                {"hal": 3, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False, "penuh_objek": False},
            ],
        }
        pos = {"objek-info-1": ((1, 200.0), 1, 76.535, 194.0)}
        _, daftar = engine.sisipkan_kaki_naik(teks, u, pos=pos)
        self.assertEqual(daftar, [2])

    def test_teks_tumpuk_objek_detects_text_overlapping_image_and_object(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-overlap-") as td:
            pdf_bad = Path(td) / "overlap.pdf"
            with fitz.open() as doc:
                pg = doc.new_page(width=595.27, height=841.89)
                pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 150), False)
                pix.set_rect(pix.irect, (200, 200, 200))
                pg.insert_image(fitz.Rect(76.535, 200.0, 518.735, 400.0), pixmap=pix)
                pg.insert_text((76.535, 230.0), "Text crashing through image boundary", fontsize=11)
                doc.save(str(pdf_bad))
            pos_bad = {
                "pm-1": (1, 1, 76.535, 230.0),
                "objek-info-1": ((1, 200.0), 1, 76.535, 200.0),
                "objek-akhir-1": ("akhir", 1, 76.535, 400.0),
            }
            teks_bad = '#gambar("fig.png", penuh: true, nomor: 1)'
            res_bad = engine.teks_tumpuk_objek(str(pdf_bad), pos_bad, teks_bad)
            self.assertTrue(any("menabrak gambar" in m for m in res_bad), res_bad)
            self.assertTrue(any("menabrak objek 1" in m for m in res_bad), res_bad)

            pdf_ok = Path(td) / "clean.pdf"
            with fitz.open() as doc:
                pg = doc.new_page(width=595.27, height=841.89)
                pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 150), False)
                pix.set_rect(pix.irect, (200, 200, 200))
                pg.insert_image(fitz.Rect(76.535, 200.0, 518.735, 400.0), pixmap=pix)
                pg.insert_text((76.535, 160.0), "Clean text well above image", fontsize=11)
                pg.insert_text((76.535, 430.0), "Clean caption below image", fontsize=11)
                doc.save(str(pdf_ok))
            pos_ok = {
                "pm-1": (1, 1, 76.535, 150.0),
                "objek-info-1": ((1, 200.0), 1, 76.535, 200.0),
                "objek-akhir-1": ("akhir", 1, 76.535, 400.0),
            }
            self.assertEqual(engine.teks_tumpuk_objek(str(pdf_ok), pos_ok, teks_bad), [])

    def test_halaman_akhir_tipis_detects_sparse_last_page_and_marks_last_page_buruk(self):
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-akhir-tipis-") as td:
            pdf1 = Path(td) / "one_page.pdf"
            _make_pdf_lines(str(pdf1), [([(76.535, 111.2 + 11.0 * i, f"Line {i}") for i in range(4)], [])])
            self.assertIsNone(engine.halaman_akhir_tipis(str(pdf1)))

            pdf_sparse = Path(td) / "sparse_last.pdf"
            p1_lines = [(76.535, 122.2 + 11.0 * i, f"Page 1 line {i}") for i in range(30)]
            p2_lines = [(76.535, 122.2 + 11.0 * i, f"Page 2 line {i}") for i in range(5)]
            _make_pdf_lines(str(pdf_sparse), [(p1_lines, []), (p2_lines, [])])
            self.assertEqual(engine.halaman_akhir_tipis(str(pdf_sparse)), 5)

            pdf_full = Path(td) / "full_last.pdf"
            p2_lines_full = [(76.535, 122.2 + 11.0 * i, f"Page 2 line {i}") for i in range(14)]
            _make_pdf_lines(str(pdf_full), [(p1_lines, []), (p2_lines_full, [])])
            self.assertIsNone(engine.halaman_akhir_tipis(str(pdf_full)))

            img_p = Path(td) / "img.png"
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 100), False)
            pix.save(str(img_p))
            body = (
                f'#gambar("{img_p.name}", penuh: true, di-tempat: true, keputusan: "@K1@", nomor: 1, label: [Figure 1.], isi: [Cap])\n'
            )
            kp = {1: {"jenis": "tunda", "target": 10}}
            pos = {"objek-info-1": ((1, 100.0), 1, 76.535, 102.4)}
            u = {
                "halaman": 3,
                "kolom": [
                    {"hal": 1, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 1, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 2, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 2, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 3, "kol": 0, "kurang": 700.0, "akhir_baseline": 133.2, "kosong": False, "akhir_seimbang": True},
                    {"hal": 3, "kol": 1, "kurang": 711.0, "akhir_baseline": 122.2, "kosong": False, "akhir_seimbang": True},
                ],
                "tunggal": [],
                "grid": [],
                "masalah": ["Halaman terakhir hanya berisi 5 baris"],
            }
            old_base = engine.BASE
            engine.BASE = td
            try:
                cands = list(engine.calon_objek_ketat(body, kp, pos, u))
            finally:
                engine.BASE = old_base
            self.assertTrue(any(c[1].get("skala") != 1.0 for c in cands), cands)

    def test_pilih_kandidat_pita_moves_promotes_top_and_bottom_ribbon_figures(self):
        body_dasar = (
            '#import "/template_jurnal.typ": *\n'
            "#kolom[\n#pm(1);Text before figure one.#pe(1)\n]\n"
            '#gambar("fig1.png", lebar-word: 425.2pt, penuh: true, di-tempat: true, keputusan: "@K1@", label: [Figure 1.], isi: [Cap 1])\n'
            "#kolom[\n#pm(2);Middle text.#pe(2)\n]\n"
            '#gambar("fig2.png", lebar-word: 425.2pt, penuh: true, di-tempat: true, keputusan: "@K2@", label: [Figure 2.], isi: [Cap 2])\n'
            "#kolom[\n#pm(3);Ending text.#pe(3)\n]\n"
        )
        kp_init = {1: {"jenis": "tempat"}, 2: {"jenis": "tempat"}}
        pos_mock = {
            "pm-1": (1, 1, 76.535, 102.4),
            "pm-2": (2, 1, 76.535, 102.4),
            "pm-3": (3, 1, 76.535, 102.4),
            "objek-info-1": ((1, 200.0), 1, 76.535, 140.0),
            "objek-info-2": ((1, 200.0), 2, 76.535, 480.0),
        }

        def fake_nilai(teks, body_path, workdir, penuh_obj, skala):
            Path(body_path).write_text(teks, encoding="utf-8")
            Path(workdir, "_skala.pdf").write_bytes(b"")
            k1_atas = 'keputusan: "atas", nomor: 1' in teks
            k2_bawah = 'keputusan: "bawah", nomor: 2' in teks
            masalah = []
            if not k1_atas:
                masalah.append("Pita teks 2 baris hlm fisik 1")
            if not k2_bawah:
                masalah.append("Pita teks 2 baris hlm fisik 2")
            u = {
                "halaman": 2,
                "kolom": [
                    {"hal": 1, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 1, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 2, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 2, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                ],
                "tunggal": [],
                "grid": [],
                "masalah": masalah,
                "lulus": not masalah,
            }
            return 0, {"ketat": u, "teks": teks}, pos_mock

        def fake_pita(pdf, pos, penuh, teks=""):
            t_cur = teks or Path(pdf).with_name("body.typ").read_text(encoding="utf-8")
            out = []
            if 'keputusan: "tempat", nomor: 1' in t_cur:
                out.append({"hal": 1, "letak": "atas", "baris": 2, "atas": None, "bawah": 1, "batas_min": 5})
            if 'keputusan: "tempat", nomor: 2' in t_cur:
                out.append({"hal": 2, "letak": "bawah", "baris": 2, "atas": 2, "bawah": None, "batas_min": 5})
            return out

        stat = {"label": ["Figure 1.", "Figure 2."], "peta_objek": [(1, 1, 2), (2, 2, 3)], "bagian": []}
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-pita-moves-") as td:
            (Path(td) / "main.typ").write_text('#show: artikel.with(cfg, meta, header-grid: 0pt)\n', encoding="utf-8")
            with mock.patch.object(engine, "nilai_tata_letak", side_effect=fake_nilai), \
                 mock.patch.object(engine, "pita_kecil", side_effect=fake_pita), \
                 mock.patch.object(engine, "qa_tata_letak", side_effect=lambda *a, **k: ([], [], [])), \
                 mock.patch.object(engine, "spesifikasi_potong_layout", return_value=[]), \
                 mock.patch.object(engine, "cari_tarik_kata", return_value=[]), \
                 mock.patch.object(engine, "calon_objek_ketat", return_value=[]), \
                 mock.patch.dict(engine.os.environ, {"ALIGN_MAX_EVAL": "12"}):
                kp_res = engine.pilih_kandidat(
                    body_dasar, str(Path(td) / "body.typ"), td, kp_init, [], {}, [], stat
                )
        self.assertEqual(kp_res[1]["jenis"], "atas")
        self.assertEqual(kp_res[2]["jenis"], "bawah")
        self.assertTrue(stat["alignment_pencarian"]["lulus"], stat["alignment_pencarian"])

    def test_pilih_kandidat_beam_diversity_expands_fewer_problem_fewer_page_candidate(self):
        body_dasar = (
            '#import "/template_jurnal.typ": *\n'
            "#kolom[\n#pm(1);Body text.#pe(1)\n]\n"
            '#gambar("fig.png", lebar-word: 425.2pt, penuh: true, di-tempat: true, keputusan: "@K1@", nomor: 1, label: [Figure 1.], isi: [Cap])\n'
        )
        # Seed 4 initial candidates: 3 with header/size noises (4 problems each, kiri_buruk=0),
        # plus 1 candidate with fewer pages & only 2 problems (including 1 kiri_buruk -> high keras score).
        kp_good = {1: {"jenis": "atas"}}
        kp_solved = {1: {"jenis": "bawah"}}
        kandidat = [
            (0, {1: {"jenis": "tunda", "target": 1}}),
            (0, {1: {"jenis": "tunda", "target": 2}}),
            (0, kp_good),
        ]
        pos_mock = {"pm-1": (1, 1, 76.535, 102.4), "objek-info-1": ((1, 200.0), 1, 76.535, 102.4)}

        def fake_nilai(teks, body_path, workdir, penuh_obj, skala):
            Path(body_path).write_text(teks, encoding="utf-8")
            Path(workdir, "_skala.pdf").write_bytes(b"")
            if 'keputusan: "bawah"' in teks:
                u = {
                    "halaman": 15,
                    "kolom": [{"hal": 1, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                              {"hal": 1, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False}],
                    "tunggal": [], "grid": [], "masalah": [], "lulus": True,
                }
            elif 'keputusan: "atas"' in teks:
                u = {
                    "halaman": 15,
                    "kolom": [{"hal": 1, "kol": 0, "kurang": 44.0, "akhir_baseline": 716.2, "kosong": False},
                              {"hal": 1, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False}],
                    "tunggal": [], "grid": [],
                    "masalah": [
                        "Kolom kiri hlm fisik 1: sisa 44.00 pt (target 0 pt)",
                        "Kolom kanan lebih panjang dari kolom kiri hlm fisik 1",
                        "Kolom kiri hlm 487: sisa 44.00 pt (target 0 pt)",
                    ],
                    "lulus": False,
                }
            else:
                u = {
                    "halaman": 16,
                    "kolom": [{"hal": 1, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                              {"hal": 1, "kol": 1, "kurang": 33.0, "akhir_baseline": 727.2, "kosong": False}],
                    "tunggal": [], "grid": [],
                    "masalah": ["Pita teks 1 baris", "Baris tunggal kiri", "Baris tunggal kanan", "Baris tunggal ekstra"],
                    "lulus": False,
                }
            return 0, {"ketat": u, "teks": teks}, pos_mock

        def fake_calon(body, kp, pos, u):
            if kp[1].get("jenis") == "atas":
                return [kp_solved]
            return []

        stat = {"label": ["Figure 1."], "peta_objek": [(1, 1, None)], "bagian": []}
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-beam-div-") as td:
            (Path(td) / "main.typ").write_text('#show: artikel.with(cfg, meta, header-grid: 0pt)\n', encoding="utf-8")
            with mock.patch.object(engine, "nilai_tata_letak", side_effect=fake_nilai), \
                 mock.patch.object(engine, "pita_kecil", return_value=[]), \
                 mock.patch.object(engine, "qa_tata_letak", side_effect=lambda *a, **k: ([], [], [])), \
                 mock.patch.object(engine, "spesifikasi_potong_layout", return_value=[]), \
                 mock.patch.object(engine, "cari_tarik_kata", return_value=[]), \
                 mock.patch.object(engine, "calon_objek_ketat", side_effect=fake_calon), \
                 mock.patch.dict(engine.os.environ, {"ALIGN_MAX_EVAL": "12", "ALIGN_BEAM": "3"}):
                kp_res = engine.pilih_kandidat(
                    body_dasar, str(Path(td) / "body.typ"), td, {1: {"jenis": "tempat"}}, kandidat, {}, [], stat
                )
        self.assertEqual(kp_res[1]["jenis"], "bawah")
        self.assertTrue(stat["alignment_pencarian"]["lulus"], stat["alignment_pencarian"])

    def test_calon_objek_ketat_prioritizes_exact_page_deficit_delta(self):
        body = (
            '#kolom[\n#pm(1);Body.#pe(1)\n]\n'
            '#gambar("media/fig4.png", lebar-word: 425.2pt, penuh: true, di-tempat: true, keputusan: "@K1@", nomor: 1, label: [Figure 4.], isi: [Cap])\n'
        )
        kp = {1: {"jenis": "tunda", "target": 62}}
        pos = {"objek-info-1": ((1, 330.2), 9, 76.535, 102.4)}
        u = {
            "halaman": 15,
            "kolom": [
                {"hal": 9, "kol": 0, "kurang": 44.0, "kosong": False, "baris_terlihat": 23},
                {"hal": 9, "kol": 1, "kurang": 0.0, "kosong": False, "baris_terlihat": 26},
            ],
            "tunggal": [],
            "grid": [],
            "masalah": ["Kolom kiri hlm fisik 9: sisa 44.00 pt (target 0 pt)"],
        }
        with mock.patch.object(engine, "ukuran_gambar", return_value=(442.2, 330.176, 330.176, 2400)):
            cands = list(engine.calon_objek_ketat(body, kp, pos, u))
        scale_cands = [c[1]["skala"] for c in cands if c[1].get("skala") is not None]
        self.assertTrue(scale_cands, cands)
        self.assertLess(scale_cands[0], 0.91, scale_cands)

    def _docx_blocks_from_xml(self, body_xml):
        import io
        import zipfile

        ns = (
            'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(
                "[Content_Types].xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                "</Types>",
            )
            z.writestr(
                "_rels/.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                'Target="word/document.xml"/></Relationships>',
            )
            z.writestr(
                "word/document.xml",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f"<w:document {ns}><w:body>{body_xml}</w:body></w:document>",
            )
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-docx-eq-") as td:
            p = Path(td) / "eq.docx"
            p.write_bytes(buf.getvalue())
            out = subprocess.check_output(["pandoc", str(p), "-t", "json"], text=True)
        return json.loads(out)["blocks"]

    def test_equation_scenario1_unnumbered_detection_and_guards(self):
        xml = (
            '<w:p><m:oMathPara><m:oMath><m:r><m:t>E=mc^2</m:t></m:r></m:oMath></m:oMathPara></w:p>'
            '<w:p><m:oMath><m:r><m:t>F=ma</m:t></m:r></m:oMath></w:p>'
            '<w:p><m:oMath><m:r><m:t>y≈kx</m:t></m:r></m:oMath></w:p>'
            '<w:p><m:oMath><m:r><m:t>f(x)</m:t></m:r></m:oMath></w:p>'
            '<w:p><w:r><w:t xml:space="preserve">where </w:t></w:r>'
            '<m:oMath><m:r><m:t>x=1</m:t></m:r></m:oMath>'
            '<w:r><w:t xml:space="preserve"> is a constant.</w:t></w:r></w:p>'
        )
        blks = self._docx_blocks_from_xml(xml)
        self.assertEqual(engine.rumus_bernomor(blks[0]["c"]), (r"E = mc\hat{}2", None))
        self.assertEqual(engine.rumus_bernomor(blks[1]["c"]), ("F = ma", None))
        r_approx = engine.rumus_bernomor(blks[2]["c"])
        self.assertIsNotNone(r_approx)
        self.assertIsNone(r_approx[1])
        self.assertIsNone(engine.rumus_bernomor(blks[3]["c"]))
        self.assertIsNone(engine.rumus_bernomor(blks[4]["c"]))

        # Guard: inline variable followed immediately by parenthetical with no separator or operator
        self.assertIsNone(
            engine.rumus_bernomor([{"t": "Math", "c": [{"t": "InlineMath"}, "x"]}, {"t": "Str", "c": "(1)"}])
        )
        # Guard: inside-TeX operand "x = 2 + (1)" with single space after '+' must NOT split "(1)" as eq number
        self.assertEqual(
            engine.rumus_bernomor([{"t": "Math", "c": [{"t": "DisplayMath"}, "x = 2 + (1)"]}]),
            ("x = 2 + (1)", None),
        )
        # Standalone unnumbered equation inside Strong with trailing punctuation
        self.assertEqual(
            engine.rumus_bernomor([
                {"t": "Strong", "c": [{"t": "Math", "c": [{"t": "InlineMath"}, r"a = \frac{1}{2}"]}]},
                {"t": "Str", "c": ","},
            ]),
            (r"a = \frac{1}{2}", None),
        )

    def test_equation_scenario2_three_column_table_variants(self):
        def tbl_xml(rows_specs):
            rows_xml = []
            for cells, widths in rows_specs:
                grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
                tcs = "".join(
                    f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/></w:tcPr>{c}</w:tc>'
                    for c, w in zip(cells, widths)
                )
                rows_xml.append(f"<w:tr>{tcs}</w:tr>")
            return (
                '<w:tbl><w:tblPr><w:tblW w:w="9000" w:type="dxa"/></w:tblPr>'
                f'<w:tblGrid>{grid}</w:tblGrid>{"".join(rows_xml)}</w:tbl>'
            )

        def om(t):
            return f"<m:oMath><m:r><m:t>{t}</m:t></m:r></m:oMath>"

        def omp(t):
            return f"<m:oMathPara>{om(t)}</m:oMathPara>"

        w3 = (1500, 6000, 1500)
        w2 = (7500, 1500)
        doc_xml = "".join([
            tbl_xml([(["<w:p/>", f"<w:p>{omp('E=mc^2')}</w:p>", "<w:p><w:r><w:t>(1)</w:t></w:r></w:p>"], w3)]),
            tbl_xml([(["<w:p/>", f"<w:p>{om('F=ma')}</w:p>", "<w:p/>"], w3)]),
            tbl_xml([(["<w:p/>", f"<w:p>{om('a+b=c')}<w:r><w:t>,</w:t></w:r></w:p>", "<w:p><w:r><w:t>(2)</w:t></w:r></w:p>"], w3)]),
            tbl_xml([(["<w:p/>", f"<w:p>{om('x=y+1')}</w:p>", "<w:p><w:r><w:t>[3]</w:t></w:r></w:p>"], w3)]),
            tbl_xml([(["<w:p/>", f"<w:p>{om('x=y+2')}</w:p>", "<w:p><w:r><w:t>4</w:t></w:r></w:p>"], w3)]),
            tbl_xml([(["<w:p/>", f"<w:p>{om('x=y+3')}</w:p>", "<w:p><w:r><w:t>Eq. (5)</w:t></w:r></w:p>"], w3)]),
            tbl_xml([(["<w:p/>", f"<w:p>{om('x=y+4')}</w:p>", "<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>(6)</w:t></w:r></w:p>"], w3)]),
            tbl_xml([([f"<w:p>{om('y=ax+b')}</w:p>", "<w:p><w:r><w:t>(7)</w:t></w:r></w:p>"], w2)]),
            # Real data table with header row must NOT be treated as equation table
            tbl_xml([
                (["<w:p><w:r><w:t>Formula</w:t></w:r></w:p>", "<w:p><w:r><w:t>Value</w:t></w:r></w:p>"], w2),
                ([f"<w:p>{om('x+y')}</w:p>", "<w:p><w:r><w:t>4</w:t></w:r></w:p>"], w2),
            ]),
        ])
        tbls = self._docx_blocks_from_xml(doc_xml)
        expected = ["1", None, "2", "3", "4", "5", "6", "7"]
        for i, exp_num in enumerate(expected):
            res = engine._tabel_rumus(tbls[i])
            self.assertIsNotNone(res, f"table {i} failed")
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]["nomor"], exp_num, f"table {i} mismatch")
        self.assertIsNone(engine._tabel_rumus(tbls[8]))

    def test_equation_scenario3_tab_and_manual_spaces_variants(self):
        def om(t):
            return f"<m:oMath><m:r><m:t>{t}</m:t></m:r></m:oMath>"

        def omp(t):
            return f"<m:oMathPara>{om(t)}</m:oMathPara>"

        xml = "".join([
            f"<w:p>{om('E=mc^2')}<w:r><w:tab/></w:r><w:r><w:t>(1)</w:t></w:r></w:p>",
            f"<w:p><w:r><w:tab/></w:r>{om('F=ma')}<w:r><w:tab/></w:r><w:r><w:t>(2)</w:t></w:r></w:p>",
            f'<w:p>{om("a^2+b^2=c^2")}<w:r><w:t xml:space="preserve">   \u00a0  (3)</w:t></w:r></w:p>',
            f"<w:p>{om('E=hf')}<w:r><w:t>,</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t>(4)</w:t></w:r></w:p>",
            f"<w:p>{om('p=mv')}<w:r><w:tab/></w:r><w:r><w:t>[5]</w:t></w:r></w:p>",
            f"<w:p>{om('x+y=z')}<w:r><w:tab/></w:r><w:r><w:t>Eq. (6)</w:t></w:r></w:p>",
            f'<w:p>{om("v=ir")}<w:r><w:t xml:space="preserve"> ... (7)</w:t></w:r></w:p>',
            f'<w:p>{om("q=mc")}<w:r><w:ptab w:relativeTo="margin" w:alignment="right" w:leader="none"/></w:r><w:r><w:t>(8)</w:t></w:r></w:p>',
            '<w:p><m:oMath><m:r><m:t>E=mc^2</m:t></m:r><m:r><m:rPr><m:nor/></m:rPr><m:t xml:space="preserve">    (9)</m:t></m:r></m:oMath></w:p>',
            '<w:p><m:oMath><m:r><m:t>a+b=c</m:t></m:r><m:r><m:rPr><m:nor/></m:rPr><m:t xml:space="preserve">\t(10)</m:t></m:r></m:oMath></w:p>',
            f"<w:p>{omp('E=mc^2#(11)')}</w:p>",
            f"<w:p>{om('a=b')}<w:r><w:t>, </w:t></w:r>{om('c=d')}<w:r><w:tab/></w:r><w:r><w:t>(12)</w:t></w:r></w:p>",
            f"<w:p>{om('y=kx')}<w:r><w:tab/></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>(13)</w:t></w:r></w:p>",
        ])
        blks = self._docx_blocks_from_xml(xml)
        for idx in range(13):
            rb = engine.rumus_bernomor(blks[idx]["c"])
            self.assertIsNotNone(rb, f"case {idx + 1} failed: {blks[idx]}")
            self.assertEqual(rb[1], str(idx + 1), f"case {idx + 1} number mismatch: {rb}")
            self.assertNotIn(f"({idx + 1})", rb[0])
            self.assertNotIn(r"\#", rb[0])

    def test_equation_typst_auto_and_manual_numbering_and_grid_alignment(self):
        import shutil

        cfg_files = sorted((BASE / "jurnal").glob("*/config.json"))
        self.assertTrue(cfg_files, "No journal config found")
        cfg = json.loads(cfg_files[0].read_text(encoding="utf-8"))
        cfg["penempatan_lebar"] = "di-tempat"

        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-eq-typst-") as td:
            td_path = Path(td)
            shutil.copy(BASE / "template_jurnal.typ", td_path / "template_jurnal.typ")
            for k in ("logo_jurnal", "logo_penerbit", "logo_lisensi", "logo_orcid"):
                v = cfg.get(k)
                if isinstance(v, str) and v:
                    src = BASE / v.lstrip("/")
                    if src.exists():
                        dst = td_path / v.lstrip("/")
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy(src, dst)
                        cfg[k] = "/" + v.lstrip("/")
            (td_path / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")

            main_typ = r'''
#import "template_jurnal.typ": *
#let cfg = json("cfg.json")
#let meta = (
  judul: "Test Three Equation Scenarios",
  judul_kalimat: "Test three equation scenarios",
  sitasi_penulis: "Author, A.",
  penulis: ((nama: "A. Author", afiliasi: "1", koresponden: true, email: "a@test.org"),),
  afiliasi: ("Test Univ",),
  abstrak: "Abstract text for testing three equation scenarios cleanly.",
  kata_kunci: ("equations", "typst"),
  terbitan: (volume: 1, nomor: 1, halaman_awal: 1, edisi: "Jan", tahun: 2026),
  riwayat: (diterima: "1 Jan 2026", direvisi: "2 Jan 2026", disetujui: "3 Jan 2026"),
  doi: "10.0000/test",
)
#artikel(cfg, meta)[
#columns(2)[
= #pm(1);INTRODUCTION#pe(1)

#pm(2);First narrative line introducing scenario one auto equation below with enough words to wrap.#pe(2)

#pm(3);$ E = m c^2 $#pe(3)

#pm(4);#h(-25pt)where narrative resumes on the exact grid after equation one and introduces two.#pe(4)

#pm(5);$ F = m a $#pe(5)

#pm(6);Now a manual equation numbered three follows cleanly.#pe(6)

#pm(7);#rumus-nomor("(3)")[$ "Throughput" = S / T $]#pe(7)

#pm(8);Subsequent auto equation must become four without duplicate.#pe(8)

#pm(9);$ a^2 + b^2 = c^2 $#pe(9)

#pm(10);Long equation breaking across lines must auto number five.#pe(10)

#pm(11);$ Y_(i t) = beta_0 + beta_1 X_(1 i t) + beta_2 X_(2 i t) + beta_3 X_(3 i t) + beta_4 X_(4 i t) + beta_5 X_(5 i t) + epsilon_(i t) $#pe(11)

#pm(12);Manual sub-equation 7a then next auto equation must become 8.#pe(12)

#pm(13);#rumus-nomor("(7a)")[$ P = P' $]#pe(13)

#pm(14);$ "Hash"(P) = "Hash"(P') $#pe(14)

#pm(15);Final narrative line with inline math $x + y = z$ that is never numbered.#pe(15)

#tabel(jumlah-kolom: 2, penuh: false, kepala: 1, di-tempat: true, label: [Table 1.], isi: [Formula in table])[
#table(columns: 2, [Name], [Formula], [Linear], [$ y = m x + b $])
]
]
]
'''
            mp = td_path / "main.typ"
            pp = td_path / "main.pdf"
            mp.write_text(main_typ, encoding="utf-8")
            r = subprocess.run(
                [engine.TYPST, "compile", "--root", str(td_path), "--font-path", str(BASE / "font"), str(mp), str(pp)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertNotIn("did not converge", r.stderr.lower())

            found_nums = {}
            narrative_ys = []
            with fitz.open(pp) as doc:
                for blk in doc[0].get_text("dict")["blocks"]:
                    for ln in blk.get("lines", []):
                        txt = "".join(s["text"] for s in ln["spans"]).strip()
                        fonts = [s["font"] for s in ln["spans"]]
                        y = ln["spans"][0]["origin"][1]
                        if txt in ("(1)", "(2)", "(3)", "(4)", "(5)", "(7a)", "(8)", "(9)"):
                            found_nums[txt] = (ln["bbox"], fonts)
                        if any(
                            txt.startswith(pfx)
                            for pfx in ("First narrative", "where narrative", "Now a manual", "Subsequent auto", "Long equation", "Manual sub-equation", "Final narrative")
                        ):
                            narrative_ys.append(y)

            for lbl in ("(1)", "(2)", "(3)", "(4)", "(5)", "(7a)", "(8)"):
                self.assertIn(lbl, found_nums, f"Missing equation number {lbl}; found={list(found_nums)}")
                bbox, fonts = found_nums[lbl]
                self.assertGreater(bbox[2], 280.0, f"{lbl} not right-aligned: {bbox}")
                self.assertTrue(all("math" not in fn.lower() for fn in fonts), f"{lbl} used math font: {fonts}")
            self.assertNotIn("(9)", found_nums, "Table display math or inline math was falsely numbered!")

            ref_y = narrative_ys[0]
            for ny in narrative_ys[1:]:
                mod = (ny - ref_y) % 11.0
                off = min(mod, 11.0 - mod)
                self.assertLess(off, 0.25, f"Narrative line {ny:.2f} off 11pt grid from {ref_y:.2f}")

    def test_math_tex_sanitizer_repairs_empty_sqrt_and_accents(self):
        tex_612 = r"\mathbf{d(xᵢ,\ xⱼ)\  = \ \sqrt{}\lbrack\Sigma(m = 1\ldots p)(xᵢₘ\  - \ xⱼₘ)²\rbrack}"
        repaired = engine._bersihkan_tex_math(tex_612)
        self.assertEqual(
            repaired,
            r"\mathbf{d(xᵢ,\ xⱼ)\  = \ \sqrt{\Sigma(m = 1\ldots p)(xᵢₘ\  - \ xⱼₘ)²}}",
        )
        # Verify Pandoc -> Typst + typst compile succeeds on repaired 612 expression
        ast_doc = {
            "pandoc-api-version": [1, 23, 1],
            "meta": {},
            "blocks": [{"t": "Para", "c": [{"t": "Math", "c": [{"t": "DisplayMath"}, repaired]}]}],
        }
        typ_out = subprocess.check_output(
            ["pandoc", "-f", "json", "-t", "typst", "--wrap=none"],
            input=json.dumps(ast_doc),
            text=True,
        )
        self.assertIn("sqrt(", typ_out)
        self.assertNotIn("sqrt()", typ_out)
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-612-sqrt-") as td:
            mp = Path(td) / "eq.typ"
            pp = Path(td) / "eq.pdf"
            mp.write_text(typ_out, encoding="utf-8")
            res = subprocess.run([engine.TYPST, "compile", str(mp), str(pp)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)

        # Edge cases & nested repairs
        self.assertEqual(engine._bersihkan_tex_math(r"\sqrt{}(a + b)"), r"\sqrt{a + b}")
        self.assertEqual(engine._bersihkan_tex_math(r"\sqrt{} x"), r"\text{√} x")
        self.assertEqual(engine._bersihkan_tex_math(r"\sqrt[3]{}[x + 1]"), r"\sqrt[3]{x + 1}")
        self.assertEqual(engine._bersihkan_tex_math(r"\sqrt[3]{}"), r"\sqrt[3]{\;}")
        self.assertEqual(
            engine._bersihkan_tex_math(r"\sqrt{}\lbrack a + \sqrt{}\lbrack b \rbrack \rbrack"),
            r"\sqrt{a + \sqrt{b}}",
        )
        self.assertEqual(engine._bersihkan_tex_math(r"\hat{} + \tilde{}"), r"\text{^} + \text{~}")
        self.assertEqual(engine._bersihkan_tex_math(r"\vec{} + \dot{} + \overline{}"), " +  + ")
        self.assertEqual(engine._bersihkan_tex_math(r"\frac{}{}"), r"\text{/}")
        # Valid TeX remains untouched
        for valid in (r"\sqrt{x^2 + y^2}", r"\frac{S}{T}", r"\hat{y}", r"\vec{v}"):
            self.assertEqual(engine._bersihkan_tex_math(valid), valid)

        # ubah_isi sanitizes Math nodes automatically in its output AST
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-sanit-ast-") as td:
            out_blks, _ = engine.ubah_isi(
                [
                    {"t": "Para", "c": [{"t": "Math", "c": [{"t": "DisplayMath"}, tex_612]}]},
                    {"t": "Para", "c": [
                        {"t": "Str", "c": "With"}, {"t": "Space"},
                        {"t": "Math", "c": [{"t": "InlineMath"}, r"\sqrt{}\lbrack x \rbrack"]},
                    ]},
                ],
                td,
                {"masalah": [], "peringatan": []},
                di_tempat=True,
            )
        rendered = json.dumps(out_blks, ensure_ascii=False)
        self.assertNotIn(r"\sqrt{}", rendered)
        self.assertIn(r"\sqrt{x}", rendered)

    def test_validasi_math_typst_italic_fallback_compiles_cleanly(self):
        import shutil

        cfg_files = sorted((BASE / "jurnal").glob("*/config.json"))
        self.assertTrue(cfg_files, "No journal config found")
        cfg = json.loads(cfg_files[0].read_text(encoding="utf-8"))
        cfg["penempatan_lebar"] = "di-tempat"

        body = "\n".join([
            "#pm(1);First narrative line before equations with enough words to wrap nicely.#pe(1)",
            "",
            "#pm(2);$ E = m c^2 $#pe(2)",
            "",
            r"#pm(26);$ bold(d (x ᵢ , med x ⱼ) med = med sqrt() \[ Sigma (m = 1 dots.h p) \]) $#pe(26)",
            "",
            r'#pm(27);#rumus-nomor("(4)")[$ sqrt() + frac(, ) $]#pe(27)',
            "",
            r"#pm(28);where $ sqrt() $ costs \$100 in total.#pe(28)",
        ])
        lap = {"masalah": [], "peringatan": []}
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-math-fb-") as td:
            td_path = Path(td)
            fixed_body = engine._validasi_math_typst(body, td, lap)
            self.assertIn("#pm(2);$ E = m c^2 $#pe(2)", fixed_body)
            self.assertIn('#rumus-teks[#pm(26);#text(style: "italic")[', fixed_body)
            self.assertIn('#h(1fr);#text(style: "normal")[(4)]#pe(27)]', fixed_body)
            self.assertIn(r"\$100", fixed_body)
            self.assertEqual(len(lap["peringatan"]), 3, lap["peringatan"])

            shutil.copy(BASE / "template_jurnal.typ", td_path / "template_jurnal.typ")
            for k in ("logo_jurnal", "logo_penerbit", "logo_lisensi", "logo_orcid"):
                v = cfg.get(k)
                if isinstance(v, str) and v:
                    src = BASE / v.lstrip("/")
                    if src.exists():
                        dst = td_path / v.lstrip("/")
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy(src, dst)
                        cfg[k] = "/" + v.lstrip("/")
            (td_path / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
            (td_path / "body.typ").write_text(
                '#import "template_jurnal.typ": *\n#columns(2)[\n= #pm(0);METHOD#pe(0)\n\n'
                + fixed_body
                + "\n]\n",
                encoding="utf-8",
            )
            (td_path / "main.typ").write_text(
                '#import "template_jurnal.typ": *\n'
                '#let cfg = json("cfg.json")\n'
                '#let meta = (\n'
                '  judul: "Test Fallback Compilation",\n'
                '  judul_kalimat: "Test fallback compilation",\n'
                '  sitasi_penulis: "Author, A.",\n'
                '  penulis: ((nama: "A. Author", afiliasi: "1", koresponden: true, email: "a@test.org"),),\n'
                '  afiliasi: ("Test Univ",),\n'
                '  abstrak: "Abstract.",\n'
                '  kata_kunci: ("fallback",),\n'
                '  terbitan: (volume: 5, nomor: 4, halaman_awal: 502, edisi: "Dec", tahun: 2026),\n'
                '  riwayat: (diterima: "1 Jan 2026", direvisi: "2 Jan 2026", disetujui: "3 Jan 2026"),\n'
                '  doi: "10.0000/test",\n'
                ')\n'
                '#show: artikel.with(cfg, meta)\n'
                '#include "body.typ"\n',
                encoding="utf-8",
            )
            font_dir = BASE / ("fonts" if (BASE / "fonts").exists() else "font")
            res = subprocess.run(
                [engine.TYPST, "compile", "--root", str(td_path), "--font-path", str(font_dir),
                 str(td_path / "main.typ"), str(td_path / "out.pdf")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            with fitz.open(td_path / "out.pdf") as doc:
                all_lines = [
                    (
                        ln["spans"][0]["origin"][1],
                        "".join(s["text"] for s in ln["spans"]).strip(),
                        [s["flags"] for s in ln["spans"]],
                    )
                    for blk in doc[0].get_text("dict")["blocks"]
                    for ln in blk.get("lines", [])
                ]
            txt_joined = "\n".join(t for _, t, _ in all_lines)
            self.assertIn("(4)", txt_joined)
            self.assertIn("$100", txt_joined)
            fb_line = next(((y, t, fl) for y, t, fl in all_lines if "Σ" in t), None)
            self.assertIsNotNone(fb_line, all_lines)
            # Flag bit 1 (value & 2) indicates italic face in MuPDF
            self.assertTrue(any(f & 2 for f in fb_line[2]), fb_line)
            narr_line = next(((y, t) for y, t, _ in all_lines if t.startswith("First narrative")), None)
            self.assertIsNotNone(narr_line)
            mod = (fb_line[0] - narr_line[0]) % 11.0
            self.assertLess(min(mod, 11.0 - mod), 0.25)

    def test_heading_before_cited_and_uncited_objects_reordered_to_prevent_orphan_heading(self):
        def mk_para(text, bold=False):
            inls = [{"t": "Str", "c": text}]
            return {"t": "Para", "c": [{"t": "Strong", "c": inls}] if bold else inls}

        def mk_table(cols=5):
            row = [[["", [], []], {"t": "AlignDefault"}, 1, 1, [{"t": "Plain", "c": [{"t": "Str", "c": "V"}]}]] for _ in range(cols)]
            hdr = [[["", [], []], {"t": "AlignDefault"}, 1, 1, [{"t": "Plain", "c": [{"t": "Str", "c": "ColColCol"}]}]] for _ in range(cols)]
            return {
                "t": "Table",
                "c": [
                    ["", [], []],
                    [None, []],
                    [[{"t": "AlignDefault"}, {"t": "ColWidthDefault"}] for _ in range(cols)],
                    [["", [], []], [[["", [], []], hdr]]],
                    [[["", [], []], 0, [], [[["", [], []], row]]]],
                    [["", [], []], []],
                ],
            }

        # Case A (Article 517 pattern): cited tables right after sub-heading move BEFORE sub-heading
        blks_a = [
            mk_para("INTRODUCTION", bold=True),
            mk_para("Descriptive Statistics", bold=True),
            mk_para("Table 1 reports descriptive statistics of the variables."),
            mk_para("Correlation Analysis", bold=True),
            mk_para("Table 2 presents the correlation matrix among variables."),
            mk_para("Result Estimation", bold=True),
            mk_para("Table 1. Descriptive statistics", bold=True),
            mk_table(5),
            mk_para("Table 2. Correlation matrix", bold=True),
            mk_table(5),
            mk_para("Table 3 reports the results of moderation analysis."),
        ]
        # Case B (Uncited table after heading): uncited table moves AFTER first body paragraph
        blks_b = [
            mk_para("RESULTS", bold=True),
            mk_para("Table 1. Uncited summary", bold=True),
            mk_table(5),
            mk_para("As shown in the results above, the coefficient is positive."),
        ]
        # Case C (Section with ONLY a table and no body paragraph before next heading): keep inside section
        blks_c = [
            mk_para("DATA", bold=True),
            mk_para("Table 1. Standalone dataset", bold=True),
            mk_table(5),
            mk_para("CONCLUSION", bold=True),
            mk_para("Concluding paragraph text."),
        ]

        old_garis = list(engine.GARIS_TABEL)
        engine.GARIS_TABEL[:] = [True] * 10
        try:
            with tempfile.TemporaryDirectory(dir=BASE, prefix="test-hdg-obj-") as td:
                out_a, _ = engine.ubah_isi(blks_a, td, {"masalah": [], "peringatan": []}, di_tempat=True)
                out_b, _ = engine.ubah_isi(blks_b, td, {"masalah": [], "peringatan": []}, di_tempat=True)
                out_c, _ = engine.ubah_isi(blks_c, td, {"masalah": [], "peringatan": []}, di_tempat=True)
        finally:
            engine.GARIS_TABEL[:] = old_garis

        ser_a = "\n".join(engine.stringify(b) for b in out_a)
        self.assertLess(ser_a.index("Table 1."), ser_a.index("Result Estimation"))
        self.assertLess(ser_a.index("Table 2."), ser_a.index("Result Estimation"))
        self.assertLess(ser_a.index("Result Estimation"), ser_a.index("Table 3 reports"))
        # Result Estimation must NOT have an intervening `#tabel` before `Table 3 reports`
        seg_after_re = ser_a[ser_a.index("Result Estimation"):ser_a.index("Table 3 reports")]
        self.assertNotIn("#tabel(", seg_after_re)

        ser_b = "\n".join(engine.stringify(b) for b in out_b)
        self.assertLess(ser_b.index("RESULTS"), ser_b.index("As shown in the results"))
        self.assertLess(ser_b.index("As shown in the results"), ser_b.index("Table 1."))

        ser_c = "\n".join(engine.stringify(b) for b in out_c)
        self.assertLess(ser_c.index("DATA"), ser_c.index("Table 1."))
        self.assertLess(ser_c.index("Table 1."), ser_c.index("CONCLUSION"))

    def test_rumus_teks_detection_and_italic_no_indent_grid_rendering(self):
        import shutil

        # Positive cases
        self.assertTrue(engine.rumus_teks("FVit = α + β1SPit + β2PROPit + β3SIZEit + β4AGEit + ε"))
        self.assertTrue(engine.rumus_teks("FVit = α + β5SPit + β6PROPit + β7SP.PROPit + β8SIZEit + β9AGEit + ε"))
        self.assertTrue(engine.rumus_teks("Yit = α + β1Xit + ε"))
        self.assertTrue(engine.rumus_teks("FV = (MVE + Debt) / TA"))
        # Guard false positives
        for bad in (
            "n = 55",
            "p = 0.001",
            "H1: X = a + b + c",
            "where x = a + b is defined",
            "Table 1 = Summary + Data + Notes",
        ):
            self.assertFalse(engine.rumus_teks(bad), f"False positive for: {bad}")

        # End-to-end compile with Pandoc Typst output for Article 517 plain-text + Subscript AST
        eq_ast = {
            "pandoc-api-version": [1, 23, 1],
            "meta": {},
            "blocks": [
                {"t": "Para", "c": [
                    {"t": "Str", "c": "FV"}, {"t": "Subscript", "c": [{"t": "Str", "c": "it"}]},
                    {"t": "Space"}, {"t": "Str", "c": "="}, {"t": "Space"}, {"t": "Str", "c": "α"},
                    {"t": "Space"}, {"t": "Str", "c": "+"}, {"t": "Space"}, {"t": "Str", "c": "β"},
                    {"t": "Subscript", "c": [{"t": "Str", "c": "1"}]}, {"t": "Str", "c": "SP"},
                    {"t": "Subscript", "c": [{"t": "Str", "c": "it"}]}, {"t": "Space"},
                    {"t": "Str", "c": "+"}, {"t": "Space"}, {"t": "Str", "c": "ε"},
                ]},
            ],
        }
        eq_typ = subprocess.check_output(
            ["pandoc", "-f", "json", "-t", "typst", "--wrap=none"],
            input=json.dumps(eq_ast),
            text=True,
        ).strip()

        cfg_files = sorted((BASE / "jurnal").glob("*/config.json"))
        self.assertTrue(cfg_files)
        cfg = json.loads(cfg_files[0].read_text(encoding="utf-8"))
        cfg["penempatan_lebar"] = "di-tempat"

        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-rt-italic-") as td:
            td_path = Path(td)
            shutil.copy(BASE / "template_jurnal.typ", td_path / "template_jurnal.typ")
            for k in ("logo_jurnal", "logo_penerbit", "logo_lisensi", "logo_orcid"):
                v = cfg.get(k)
                if isinstance(v, str) and v:
                    src = BASE / v.lstrip("/")
                    if src.exists():
                        dst = td_path / v.lstrip("/")
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy(src, dst)
                        cfg[k] = "/" + v.lstrip("/")
            (td_path / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
            (td_path / "body.typ").write_text(
                '#import "template_jurnal.typ": *\n#columns(2)[\n'
                '= #pm(1);METHOD#pe(1)\n\n'
                '#pm(2);First narrative line before text equation.#pe(2)\n\n'
                f'#rumus-teks[#pm(3);{eq_typ}#pe(3)]\n\n'
                '#pm(4);Second narrative line after text equation.#pe(4)\n]\n',
                encoding="utf-8",
            )
            (td_path / "main.typ").write_text(
                '#import "template_jurnal.typ": *\n#let cfg = json("cfg.json")\n'
                '#let meta = (judul: "T", judul_kalimat: "T", sitasi_penulis: "A.", '
                'penulis: ((nama: "A", afiliasi: "1", koresponden: true, email: "a@b.c"),), '
                'afiliasi: ("U",), abstrak: "A.", kata_kunci: ("a",), '
                'terbitan: (volume: 5, nomor: 4, halaman_awal: 794, edisi: "Dec", tahun: 2026), '
                'riwayat: (diterima: "1 Jan 2026", direvisi: "2 Jan 2026", disetujui: "3 Jan 2026"), doi: "10.0/t")\n'
                '#show: artikel.with(cfg, meta)\n#include "body.typ"\n',
                encoding="utf-8",
            )
            font_dir = BASE / ("fonts" if (BASE / "fonts").exists() else "font")
            res = subprocess.run(
                [engine.TYPST, "compile", "--root", str(td_path), "--font-path", str(font_dir),
                 str(td_path / "main.typ"), str(td_path / "out.pdf")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            with fitz.open(td_path / "out.pdf") as doc:
                lines = [
                    (
                        ln["spans"][0]["origin"][1],
                        ln["bbox"][0],
                        "".join(s["text"] for s in ln["spans"]).strip(),
                        [s["flags"] for s in ln["spans"] if s["text"].strip()],
                    )
                    for blk in doc[0].get_text("dict")["blocks"]
                    for ln in blk.get("lines", [])
                ]
            eq_line = next((l for l in lines if "FV" in l[2] and "=" in l[2]), None)
            n1 = next((l for l in lines if l[2].startswith("First narrative")), None)
            n2 = next((l for l in lines if l[2].startswith("Second narrative")), None)
            self.assertIsNotNone(eq_line, lines)
            self.assertIsNotNone(n1)
            self.assertIsNotNone(n2)
            # Must be italic (flags & 2) and flush with column left edge (~76.5pt, indent < 2pt)
            self.assertTrue(all(f & 2 for f in eq_line[3]), eq_line)
            self.assertLess(abs(eq_line[1] - 76.535), 2.0, eq_line)
            # Narrative lines remain on 11pt grid
            mod = (n2[0] - n1[0]) % 11.0
            self.assertLess(min(mod, 11.0 - mod), 0.25)

    def test_calon_objek_ketat_generates_deep_shrink_for_pita_total_page(self):
        body = (
            '#kolom[\n#pm(1);Body.#pe(1)\n]\n'
            '#gambar("media/fig1.png", lebar-word: 412.0pt, di-tempat: true, keputusan: "@K1@", nomor: 1, label: [Figure 1.], isi: [Cap])\n'
        )
        kp = {1: {"jenis": "tempat"}}
        pos = {"objek-info-1": ((1, 466.0), 6, 76.535, 259.9)}
        u = {
            "halaman": 17,
            "kolom": [
                {"hal": 6, "kol": 0, "kurang": 0.0, "kosong": False, "baris_terlihat": 2},
                {"hal": 6, "kol": 1, "kurang": 0.0, "kosong": False, "baris_terlihat": 2},
            ],
            "tunggal": [],
            "grid": [],
            "masalah": [
                "Halaman 6 hanya berisi 2 baris teks per kolom di sekitar objek (min. 10)",
                "Pita teks 2 baris hlm fisik 6",
            ],
        }
        orig_awal = engine.HALAMAN_AWAL_CETAK[0]
        try:
            engine.HALAMAN_AWAL_CETAK[0] = None
            with mock.patch.object(engine, "ukuran_gambar", return_value=(442.2, 458.9, 458.9, 1717)):
                cands = list(engine.calon_objek_ketat(body, kp, pos, u))
        finally:
            engine.HALAMAN_AWAL_CETAK[0] = orig_awal
        scale_cands = [c[1]["skala"] for c in cands if c[1].get("skala") is not None]
        self.assertTrue(scale_cands, cands)
        self.assertLessEqual(scale_cands[0], 0.83, scale_cands)
        self.assertGreaterEqual(scale_cands[0], 0.70, scale_cands)
        self.assertTrue(any(s <= 0.80 for s in scale_cands), scale_cands)

    def test_pilih_kandidat_pita_total_shrink_or_defer_and_progressive_expansion(self):
        body_dasar = (
            '#import "/template_jurnal.typ": *\n'
            "#kolom[\n#pm(1);Text before.#pe(1)\n]\n"
            '#gambar("fig1.png", lebar-word: 412.0pt, penuh: true, di-tempat: true, keputusan: "@K1@", label: [Figure 1.], isi: [Cap 1])\n'
            "#kolom[\n#pm(2);Text after.#pe(2)\n]\n"
        )
        pos_mock = {
            "pm-1": (1, 1, 76.535, 102.4),
            "pm-2": (2, 2, 76.535, 102.4),
            "objek-info-1": ((1, 466.0), 1, 76.535, 259.9),
        }

        def fake_nilai_pita(teks, body_path, workdir, penuh_obj, skala):
            Path(body_path).write_text(teks, encoding="utf-8")
            Path(workdir, "_skala.pdf").write_bytes(b"")
            solved = ('keputusan: "apung", nomor: 1' in teks) or ("skala: 0.7" in teks) or ("skala: 0.8" in teks)
            masalah = [] if solved else ["Halaman 1 hanya berisi 2 baris teks per kolom di sekitar objek (min. 10)"]
            u = {
                "halaman": 2,
                "kolom": [
                    {"hal": 1, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 1, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 2, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 2, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                ],
                "tunggal": [], "grid": [], "masalah": masalah, "lulus": not masalah,
            }
            return 0, {"ketat": u, "teks": teks}, pos_mock

        def fake_pita_total(pdf, pos, penuh, teks=""):
            t_cur = teks or Path(pdf).with_name("body.typ").read_text(encoding="utf-8")
            if 'keputusan: "tempat", nomor: 1' in t_cur and "skala:" not in t_cur:
                return [{"hal": 1, "letak": "total", "baris": 2, "atas": None, "bawah": None, "objek": [1]}]
            return []

        stat = {"label": ["Figure 1."], "peta_objek": [(1, 1, 2)], "bagian": []}
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-pita-total-") as td:
            (Path(td) / "main.typ").write_text('#show: artikel.with(cfg, meta, header-grid: 0pt)\n', encoding="utf-8")
            with mock.patch.object(engine, "nilai_tata_letak", side_effect=fake_nilai_pita), \
                 mock.patch.object(engine, "pita_kecil", side_effect=fake_pita_total), \
                 mock.patch.object(engine, "qa_tata_letak", side_effect=lambda *a, **k: ([], [], [])), \
                 mock.patch.object(engine, "spesifikasi_potong_layout", return_value=[]), \
                 mock.patch.object(engine, "cari_tarik_kata", return_value=[]), \
                 mock.patch.object(engine, "calon_objek_ketat", return_value=[]), \
                 mock.patch.object(engine, "halaman_kosong_bawah", return_value=[]), \
                 mock.patch.object(engine, "halaman_akhir_tipis", return_value=None), \
                 mock.patch.object(engine, "ukuran_gambar", return_value=(442.2, 458.9, 458.9, 1717)), \
                 mock.patch.dict(engine.os.environ, {"ALIGN_MAX_EVAL": "10"}):
                engine.pilih_kandidat(
                    body_dasar, str(Path(td) / "body.typ"), td, {1: {"jenis": "tempat"}}, [], {}, [], stat
                )
        self.assertTrue(stat["alignment_pencarian"]["lulus"], stat["alignment_pencarian"])

        # Progressive expansion test: 13th candidate solves the layout under kuota=4
        def fake_nilai_prog(teks, body_path, workdir, penuh_obj, skala):
            Path(body_path).write_text(teks, encoding="utf-8")
            Path(workdir, "_skala.pdf").write_bytes(b"")
            solved = "skala: 0.920" in teks
            masalah = [] if solved else ["Kolom kanan hlm fisik 1: sisa 22.00 pt (maks. 11 pt)"]
            u = {
                "halaman": 2,
                "kolom": [
                    {"hal": 1, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 1, "kol": 1, "kurang": 0.0 if solved else 22.0, "akhir_baseline": 760.2 if solved else 738.2, "kosong": False},
                    {"hal": 2, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                    {"hal": 2, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                ],
                "tunggal": [], "grid": [], "masalah": masalah, "lulus": not masalah,
            }
            return 0, {"ketat": u, "teks": teks}, pos_mock

        def fake_calon_many(body, kp, pos, u):
            if kp[1].get("skala", 1.0) == 1.0:
                return [{1: {"jenis": "tempat", "skala": round(1.0 - 0.01 * i, 3)}} for i in range(1, 15)]
            return []

        stat2 = {"label": ["Figure 1."], "peta_objek": [(1, 1, 2)], "bagian": []}
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-prog-exp-") as td:
            (Path(td) / "main.typ").write_text('#show: artikel.with(cfg, meta, header-grid: 0pt)\n', encoding="utf-8")
            with mock.patch.object(engine, "nilai_tata_letak", side_effect=fake_nilai_prog), \
                 mock.patch.object(engine, "pita_kecil", return_value=[]), \
                 mock.patch.object(engine, "qa_tata_letak", side_effect=lambda *a, **k: ([], [], [])), \
                 mock.patch.object(engine, "spesifikasi_potong_layout", return_value=[]), \
                 mock.patch.object(engine, "cari_tarik_kata", return_value=[]), \
                 mock.patch.object(engine, "calon_objek_ketat", side_effect=fake_calon_many), \
                 mock.patch.object(engine, "halaman_kosong_bawah", return_value=[]), \
                 mock.patch.object(engine, "halaman_akhir_tipis", return_value=None), \
                 mock.patch.dict(engine.os.environ, {"ALIGN_MAX_EVAL": "30", "ALIGN_BEAM": "1", "ALIGN_PER_PARENT": "4"}):
                kp_res = engine.pilih_kandidat(
                    body_dasar, str(Path(td) / "body.typ"), td, {1: {"jenis": "tempat"}}, [], {}, [], stat2
                )
        self.assertTrue(stat2["alignment_pencarian"]["lulus"], stat2["alignment_pencarian"])
        self.assertAlmostEqual(kp_res[1]["skala"], 0.920, places=3)

    def test_spesifikasi_potong_layout_prioritizes_left_deficit_over_earlier_pita_page(self):
        u = {
            "halaman": 17,
            "kolom": [
                {"hal": 6, "kol": 0, "kurang": 0.0, "kosong": False, "baris_terlihat": 2},
                {"hal": 10, "kol": 1, "kurang": 44.0, "kosong": False, "baris_terlihat": 56},
                {"hal": 14, "kol": 0, "kurang": 11.0, "kosong": False, "baris_terlihat": 55},
            ],
            "tunggal": [],
            "masalah": [
                "Pita teks 2 baris hlm fisik 6",
                "Kolom kanan hlm fisik 10: sisa 44.00 pt (maks. 11 pt)",
                "Kolom kiri hlm fisik 14: sisa 11.00 pt (target 0 pt)",
            ],
        }
        seen_calls = []

        def fake_cari_potong(pdf, pos, h, kol, m, teks, teks_dasar=None):
            seen_calls.append((h, kol, m))
            return ("putus", h * 100 + kol * 10 + m) if m == 1 else None

        orig_awal = engine.HALAMAN_AWAL_CETAK[0]
        try:
            engine.HALAMAN_AWAL_CETAK[0] = None
            with mock.patch.object(engine, "cari_potong", side_effect=fake_cari_potong):
                specs = list(engine.spesifikasi_potong_layout("teks", "fake.pdf", {}, u))
        finally:
            engine.HALAMAN_AWAL_CETAK[0] = orig_awal
        self.assertTrue(specs)
        queried_pages = {c[0] for c in seen_calls}
        self.assertIn(13, queried_pages)
        self.assertIn(14, queried_pages)
        self.assertEqual(seen_calls[0][0], 13)

    def test_pilih_kandidat_reserves_pita_free_beam_slot_and_strips_downstream_cuts(self):
        body_dasar = (
            '#import "/template_jurnal.typ": *\n'
            "#kolom[\n#pm(1);First page paragraph.#pe(1)\n\n"
            "#pm(2);Page five paragraph before object.#pe(2)\n]\n"
            '#gambar("fig1.png", lebar-word: 412.0pt, penuh: true, di-tempat: true, keputusan: "@K1@", label: [Figure 1.], isi: [Cap 1])\n'
            "#kolom[\n#pm(3);Page seven paragraph after object.#pe(3)\n]\n"
        )
        pos_mock = {
            "pm-1": (1, 1, 76.535, 102.4),
            "pm-2": (2, 5, 76.535, 102.4),
            "pm-3": (3, 7, 76.535, 102.4),
            "objek-info-1": ((1, 466.0), 6, 76.535, 259.9),
        }

        # Bagian 1: pita-free beam slot tetap memberi ruang untuk kandidat 0-pita walau ada 1 kiri_buruk
        def fake_nilai_slot(teks, body_path, workdir, penuh_obj, skala):
            Path(body_path).write_text(teks, encoding="utf-8")
            Path(workdir, "_skala.pdf").write_bytes(b"")
            if "skala: 0.790" in teks:
                u = {
                    "halaman": 8,
                    "kolom": [{"hal": 6, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                              {"hal": 6, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False}],
                    "tunggal": [], "grid": [], "masalah": [], "lulus": True,
                }
            elif "skala: 0.800" in teks:
                u = {
                    "halaman": 8,
                    "kolom": [{"hal": 6, "kol": 0, "kurang": 11.0, "akhir_baseline": 749.2, "kosong": False},
                              {"hal": 6, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False}],
                    "tunggal": [], "grid": [],
                    "masalah": [
                        "Kolom kiri hlm fisik 6: sisa 11.00 pt (target 0 pt)",
                        "Baris tunggal ekstra A",
                        "Baris tunggal ekstra B",
                        "Baris tunggal ekstra C",
                    ],
                    "lulus": False,
                }
            else:
                u = {
                    "halaman": 8,
                    "kolom": [{"hal": 6, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                              {"hal": 6, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False}],
                    "tunggal": [], "grid": [],
                    "masalah": [
                        "Pita teks 2 baris hlm fisik 6",
                        "Halaman 6 kosong 44 pt di bagian bawah",
                        "Baris tunggal ekstra 1",
                        "Baris tunggal ekstra 2",
                    ],
                    "lulus": False,
                }
            return 0, {"ketat": u, "teks": teks}, pos_mock

        def fake_calon_slot(body, kp, pos, u):
            if kp[1].get("skala") == 0.800:
                return [{1: {"jenis": "tempat", "skala": 0.790}}]
            return []

        kand_slot = [
            (0, {1: {"jenis": "bawah"}}),
            (0, {1: {"jenis": "atas"}}),
            (0, {1: {"jenis": "tempat", "skala": 0.800}}),
        ]
        stat1 = {"label": ["Figure 1."], "peta_objek": [(1, 2, 3)], "bagian": []}
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-pita-slot-") as td:
            (Path(td) / "main.typ").write_text('#show: artikel.with(cfg, meta, header-grid: 0pt)\n', encoding="utf-8")
            with mock.patch.object(engine, "nilai_tata_letak", side_effect=fake_nilai_slot), \
                 mock.patch.object(engine, "pita_kecil", return_value=[]), \
                 mock.patch.object(engine, "qa_tata_letak", side_effect=lambda *a, **k: ([], [], [])), \
                 mock.patch.object(engine, "spesifikasi_potong_layout", return_value=[]), \
                 mock.patch.object(engine, "cari_tarik_kata", return_value=[]), \
                 mock.patch.object(engine, "calon_objek_ketat", side_effect=fake_calon_slot), \
                 mock.patch.object(engine, "halaman_kosong_bawah", return_value=[]), \
                 mock.patch.object(engine, "halaman_akhir_tipis", return_value=None), \
                 mock.patch.dict(engine.os.environ, {"ALIGN_MAX_EVAL": "12", "ALIGN_BEAM": "3"}):
                kp1 = engine.pilih_kandidat(
                    body_dasar, str(Path(td) / "body.typ"), td, {1: {"jenis": "tempat"}}, kand_slot, {}, [], stat1
                )
        self.assertTrue(stat1["alignment_pencarian"]["lulus"], stat1["alignment_pencarian"])
        self.assertAlmostEqual(kp1[1]["skala"], 0.790, places=3)

        # Bagian 2: pita_moves di objek hal 6 membersihkan potongan hilir hal 7 sambil menjaga potongan hulu hal 5
        def fake_nilai_strip(teks, body_path, workdir, penuh_obj, skala):
            Path(body_path).write_text(teks, encoding="utf-8")
            Path(workdir, "_skala.pdf").write_bytes(b"")
            has_upstream = "#colbreak()\n\n#pm(2)" in teks
            has_downstream = "#colbreak()\n\n#pm(3)" in teks
            changed_obj = ('keputusan: "apung", nomor: 1' in teks) or ("skala:" in teks)
            solved = changed_obj and has_upstream and not has_downstream
            masalah = [] if solved else ["Halaman fisik 6 hanya berisi 2 baris teks di sekitar objek (min. 10)"]
            u = {
                "halaman": 8,
                "kolom": [{"hal": 6, "kol": 0, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False},
                          {"hal": 6, "kol": 1, "kurang": 0.0, "akhir_baseline": 760.2, "kosong": False}],
                "tunggal": [], "grid": [], "masalah": masalah, "lulus": not masalah,
            }
            return 0, {"ketat": u, "teks": teks}, pos_mock

        def fake_pita_strip(pdf, pos, penuh, teks=""):
            t_cur = teks or Path(pdf).with_name("body.typ").read_text(encoding="utf-8")
            if 'keputusan: "tempat", nomor: 1' in t_cur and "skala:" not in t_cur:
                return [{"hal": 6, "letak": "total", "baris": 2, "atas": None, "bawah": None, "objek": [1]}]
            return []

        stat2 = {
            "label": ["Figure 1."],
            "peta_objek": [(1, 2, 3)],
            "bagian": [],
            "resep_layout": {"keputusan": {1: {"jenis": "tempat"}}, "header": 0, "potongan": [("putus", 2), ("putus", 3)]},
        }
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-cut-strip-") as td:
            (Path(td) / "main.typ").write_text('#show: artikel.with(cfg, meta, header-grid: 0pt)\n', encoding="utf-8")
            with mock.patch.object(engine, "nilai_tata_letak", side_effect=fake_nilai_strip), \
                 mock.patch.object(engine, "pita_kecil", side_effect=fake_pita_strip), \
                 mock.patch.object(engine, "qa_tata_letak", side_effect=lambda *a, **k: ([], [], [])), \
                 mock.patch.object(engine, "spesifikasi_potong_layout", return_value=[]), \
                 mock.patch.object(engine, "cari_tarik_kata", return_value=[]), \
                 mock.patch.object(engine, "calon_objek_ketat", return_value=[]), \
                 mock.patch.object(engine, "halaman_kosong_bawah", return_value=[]), \
                 mock.patch.object(engine, "halaman_akhir_tipis", return_value=None), \
                 mock.patch.object(engine, "ukuran_gambar", return_value=(442.2, 458.9, 458.9, 1717)), \
                 mock.patch.dict(engine.os.environ, {"ALIGN_MAX_EVAL": "12"}):
                engine.pilih_kandidat(
                    body_dasar, str(Path(td) / "body.typ"), td, {1: {"jenis": "tempat"}}, [], {}, [], stat2
                )
        self.assertTrue(stat2["alignment_pencarian"]["lulus"], stat2["alignment_pencarian"])
        self.assertEqual(stat2["layout_terpilih"]["potongan"], [("putus", 2)])

    def test_susun_teks_pindah_pita_before_consecutive_table_tempat_and_tunda(self):
        body_dasar = (
            "#kolom[\n"
            "#pm(71);The coding matrix in Figure 4 shows how data were grouped into three "
            "persuasive communication strategies derived from interview transcripts, "
            "observation notes, and documentation.#pe(71)\n\n"
            "]\n"
            '#tabel(keputusan: "@K1@", penuh: true)[\n'
            "  #table(columns: 2, [A], [B])\n"
            "]\n"
            "#kolom[\n"
            "]\n"
            '#tabel(keputusan: "@K2@", penuh: true)[\n'
            "  #table(columns: 2, [C], [D])\n"
            "]\n"
            "#kolom[\n"
            "#pm(72);Table 4 illustrates operationalization.#pe(72)\n\n"
            "#pm(73);Figure 5 illustrates communication.#pe(73)\n"
            "]\n"
        )
        kp_tempat = {
            1: {
                "jenis": "pindah_pita",
                "mode": "belah_par",
                "n_pm": 71,
                "teks_baris": "persuasive communication strategies derived",
            },
            2: {"jenis": "tempat"},
        }
        res_tempat = engine.susun_teks(body_dasar, kp_tempat)
        self.assertIn("#pe(71)#linebreak(justify: true)", res_tempat)
        i_t1 = res_tempat.find('nomor: 1')
        i_pf = res_tempat.find("#lanjutan[#pf(71, 1);persuasive communication strategies derived")
        i_tbl2 = res_tempat.find('#tabel(keputusan: "tempat", nomor: 2')
        self.assertGreater(i_pf, i_t1)
        self.assertGreater(i_tbl2, i_pf)
        seg_antara = res_tempat[res_tempat.find("]\n#kolom[\n", i_t1):i_tbl2]
        self.assertIn("#lanjutan[#pf(71, 1);", seg_antara)
        self.assertTrue(seg_antara.rstrip().endswith("]"))
        self.assertEqual(res_tempat.count("["), res_tempat.count("]"))

        kp_tunda = {
            1: dict(kp_tempat[1]),
            2: {"jenis": "tunda", "target": 73},
        }
        res_tunda = engine.susun_teks(body_dasar, kp_tunda)
        i_lanj = res_tunda.find("#lanjutan[#pf(71, 1);persuasive communication strategies derived")
        i_pm72 = res_tunda.find("#pm(72);")
        i_t2_t = res_tunda.find('keputusan: "apung", nomor: 2')
        i_pm73 = res_tunda.find("#pm(73);")
        self.assertNotIn(-1, (i_lanj, i_pm72, i_t2_t, i_pm73))
        self.assertLess(i_lanj, i_pm72)
        self.assertLess(i_t2_t, i_pm73)
        self.assertNotIn("]\n#kolom[\n", res_tunda[i_lanj:i_pm72])
        self.assertEqual(res_tunda.count("["), res_tunda.count("]"))

    def test_pindah_pita_atas_tabel_supports_putus_par_before_consecutive_table_and_kolom_lanjut(self):
        body_consec = (
            "#kolom[\n"
            "#pm(1);Only ribbon paragraph.#pe(1)\n\n"
            "]\n"
            '#tabel(keputusan: "@K1@", penuh: true)[\n'
            "  #table(columns: 2, [A], [B])\n"
            "]\n"
            "#kolom[\n"
            "]\n"
            '#tabel(keputusan: "@K2@", penuh: true)[\n'
            "  #table(columns: 2, [C], [D])\n"
            "]\n"
            "#kolom[\n"
            "#pm(2);After tables.#pe(2)\n"
            "]\n"
        )
        res = engine.susun_teks(
            body_consec,
            {
                1: {"jenis": "pindah_pita", "mode": "putus_par", "n_pm": 1, "teks_baris": ""},
                2: {"jenis": "tempat"},
            },
        )
        self.assertNotRegex(res, r"#kolom\[\s*\]")
        self.assertLess(res.find('nomor: 1'), res.find("#pm(1);Only ribbon paragraph."))
        self.assertLess(res.find("#pm(1);Only ribbon paragraph."), res.find('nomor: 2'))
        self.assertEqual(res.count("["), res.count("]"))

        body_lanjut = (
            "#kolom[\n"
            "#pm(10);Stay before.#pe(10)\n\n"
            "#pm(11);Short ribbon paragraph.#pe(11)\n\n"
            "]\n"
            '#tabel(keputusan: "@K1@", penuh: true)[\n'
            "  #table(columns: 2, [A], [B])\n"
            "]\n"
            "#kolom-lanjut[\n"
            "#pm(12);Tail paragraph.#pe(12)\n"
            "]\n"
        )
        res_lanjut = engine.pindah_pita_atas_tabel(body_lanjut, 1, "putus_par", 11, "")
        self.assertLess(res_lanjut.find("#tabel("), res_lanjut.find("#pm(11);Short ribbon paragraph."))
        self.assertLess(res_lanjut.find("#pm(11);Short ribbon paragraph."), res_lanjut.find("#pm(12);Tail paragraph."))
        self.assertEqual(res_lanjut.count("["), res_lanjut.count("]"))

    def test_calon_objek_ketat_prioritizes_column_deficit_page_over_earlier_non_column_issue(self):
        body = (
            '#kolom[\n#pm(1);Body.#pe(1)\n]\n'
            '#gambar("media/fig1.png", lebar-word: 412.0pt, penuh: true, di-tempat: true, keputusan: "@K1@", nomor: 1, label: [Figure 1.], isi: [Cap 1])\n'
            '#kolom[\n#pm(2);Middle.#pe(2)\n]\n'
            '#gambar("media/fig2.png", lebar-word: 412.0pt, penuh: true, di-tempat: true, keputusan: "@K2@", nomor: 2, label: [Figure 2.], isi: [Cap 2])\n'
        )
        kp = {1: {"jenis": "tempat"}, 2: {"jenis": "tunda", "target": 3}}
        pos = {
            "objek-info-1": ((1, 322.0), 5, 76.535, 102.4),
            "objek-info-2": ((2, 322.0), 16, 76.535, 102.4),
        }
        u = {
            "halaman": 20,
            "kolom": [
                {"hal": 5, "kol": 0, "kurang": 0.0, "kosong": False, "baris_terlihat": 8},
                {"hal": 5, "kol": 1, "kurang": 0.0, "kosong": False, "baris_terlihat": 8},
                {"hal": 16, "kol": 0, "kurang": 0.0, "kosong": False, "baris_terlihat": 36},
                {"hal": 16, "kol": 1, "kurang": 33.0, "kosong": False, "baris_terlihat": 34},
            ],
            "tunggal": [],
            "grid": [],
            "masalah": [
                "Halaman 5 hanya berisi 8 baris teks per kolom di sekitar objek (min. 10)",
                "Kolom kanan hlm fisik 16: sisa 33.00 pt (maks. 11 pt)",
            ],
        }
        orig_awal = engine.HALAMAN_AWAL_CETAK[0]
        try:
            engine.HALAMAN_AWAL_CETAK[0] = None
            with mock.patch.object(engine, "ukuran_gambar", return_value=(442.2, 322.0, 322.0, 1717)):
                first = next(engine.calon_objek_ketat(body, kp, pos, u))
        finally:
            engine.HALAMAN_AWAL_CETAK[0] = orig_awal
        self.assertNotEqual(first[2], kp[2])
        self.assertEqual(first[1], kp[1])

    def test_putuskan_objek_shrinks_figure_crossing_heading_when_table_on_heading_page(self):
        body_dasar = (
            '#import "/template_jurnal.typ": *\n'
            "#kolom[\n"
            "#pm(70);Intro paragraph.#pe(70)\n\n"
            "]\n"
            '#tabel(jumlah-kolom: 4, penuh: true, di-tempat: true, keputusan: "@K1@", label: [Table 4.], isi: [Cap T])[\n'
            "  #table(columns: 2, [A], [B])\n"
            "]\n"
            "#kolom[\n"
            "#pm(74);Body paragraph before figure.#pe(74)\n\n"
            '#gambar("media/fig5.png", lebar-word: 412.0pt, penuh: true, di-tempat: true, keputusan: "@K2@", label: [Figure 5.], isi: [Cap F])\n'
            "= #pm(75);CONCLUSION#pe(75)\n"
            "#pm(76);Closing text.#pe(76)\n"
            "]\n"
        )
        keputusan = {1: {"jenis": "tempat"}, 2: {"jenis": "tunda", "target": 75}}
        peta_objek = [(1, 70, 74), (2, 74, 75)]
        pos_mock = {
            "objek-posisi-1": ("posisi", 16, 76.535, 102.4),
            "objek-info-1": ([1, 238.0], 16, 76.535, 102.4),
            "objek-akhir-1": ("akhir", 16, 76.535, 340.4),
            "objek-posisi-2": ("posisi", 17, 76.535, 102.4),
            "objek-info-2": ([2, 322.0], 17, 76.535, 102.4),
            "pm-70": (70, 15, 76.535, 500.0),
            "pm-74": (74, 16, 76.535, 450.0),
            "pm-75": (75, 16, 76.535, 650.2),
            "pm-76": (76, 16, 76.535, 661.2),
        }
        with tempfile.TemporaryDirectory(dir=BASE, prefix="test-jdl-shrink-") as td:
            body_path = str(Path(td) / "body.typ")
            pdf_path = str(Path(td) / "out.pdf")
            (Path(td) / "main.typ").write_text("", encoding="utf-8")
            with mock.patch.object(engine, "kueri_posisi", return_value=(pos_mock, "")), \
                 mock.patch.object(engine, "jalankan", return_value=(0, "", "")), \
                 mock.patch.object(engine, "pita_kecil", return_value=[]), \
                 mock.patch.object(engine, "lubang_kolom", return_value=[]), \
                 mock.patch.object(engine, "ukuran_gambar", return_value=(442.2, 322.0, 322.0, 1717)):
                kp_res, _ = engine.putuskan_objek(body_dasar, body_path, td, pdf_path, keputusan, peta_objek)
        self.assertIn("skala", kp_res[2], kp_res)
        self.assertGreaterEqual(kp_res[2]["skala"], 0.70)
        self.assertLessEqual(kp_res[2]["skala"], 0.80)


if __name__ == "__main__":
    unittest.main(verbosity=2)
