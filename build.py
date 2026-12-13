#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build.py — naskah .docx  →  PDF siap terbit (pandoc + Typst), tanpa Word/Scribus.

Pemakaian:
    python3 build.py naskah.docx --jurnal bsscd --volume 5 --nomor 3 --tahun 2026 \
        --halaman-awal 253 [--meta meta_ojs.json] [--keluar hasil/]

Alur:
  1. pandoc  : docx → AST JSON (+ ekstrak gambar)
  2. build.py: pisahkan metadata halaman 1, klasifikasikan isi (judul bagian,
               sub-bagian, gambar+keterangan, tabel+keterangan, daftar,
               kutipan wawancara, referensi) → AST baru berisi panggilan template
  3. pandoc  : AST → body.typ
  4. typst   : main.typ (template_jurnal.typ + config jurnal + meta) → PDF
  5. QA      : gerbang otomatis → qa.json, exit 0 = LULUS, 2 = DITAHAN

Hanya pustaka standar Python (3.8+). QA teks memakai PyMuPDF bila terpasang.
"""
import argparse
import gc     # FIX-MEMORI-GC: lepas memori PyMuPDF saat cache teks dibersihkan
import glob   # FIX-QA-TATA-LETAK
import json
import math   # FIX-KEPUTUSAN-LUAR
import os
import re
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
PANDOC = os.environ.get("PANDOC_BIN", "pandoc")
TYPST = os.environ.get("TYPST_BIN", "typst")
def cari_soffice():
    """FIX-SOFFICE-CARI: LibreOffice dari SOFFICE_BIN, PATH, atau lokasi instalasi umum
    (Windows tidak menambahkan folder LibreOffice ke PATH)."""
    import shutil
    if os.environ.get("SOFFICE_BIN"):
        return os.environ["SOFFICE_BIN"]
    for nama in ("soffice", "libreoffice", "soffice.exe"):
        p = shutil.which(nama)
        if p:
            return p
    calon = [os.path.join(os.environ.get(v, ""), "LibreOffice", "program", "soffice.exe")
             for v in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")]
    calon += [r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
              "/Applications/LibreOffice.app/Contents/MacOS/soffice",
              "/usr/bin/soffice", "/usr/local/bin/soffice", "/opt/libreoffice/program/soffice"]
    for p in calon:
        if p and os.path.isfile(p):
            return p
    return "soffice"


SOFFICE = cari_soffice()   # FIX-CHART


def cari_php():
    """FIX-NORMALISASI: PHP CLI dari PHP_BIN, PATH, atau lokasi instalasi umum (XAMPP, Laragon,
    WAMP, CloudLinux/Hostinger)."""
    import glob
    import shutil
    if os.environ.get("PHP_BIN"):
        return os.environ["PHP_BIN"]
    for nama in ("php", "php.exe"):
        p = shutil.which(nama)
        if p:
            return p
    calon = [r"C:\xampp\php\php.exe", r"C:\php\php.exe", "/usr/bin/php", "/usr/local/bin/php",
             "/opt/homebrew/bin/php"]
    for pola in (r"C:\laragon\bin\php\*\php.exe", r"C:\wamp64\bin\php\*\php.exe",
                 "/opt/alt/php*/usr/bin/php", "/opt/cpanel/ea-php*/root/usr/bin/php"):
        calon += sorted(glob.glob(pola), reverse=True)
    for p in calon:
        if os.path.isfile(p):
            return p
    return None


def normalisasi_naskah(docx, workdir, laporan):
    """FIX-NORMALISASI: rapikan struktur naskah Word dengan normalisasi.php (judul/paragraf/entri
    referensi yang digabung Shift+Enter, judul sebaris, track changes, komentar, kontrol konten, ...)
    sebelum dibaca pandoc. Bila PHP tidak tersedia, naskah asli dipakai apa adanya."""
    skrip = os.path.join(BASE, "normalisasi.php")
    php = cari_php()
    if not os.path.isfile(skrip) or not php:
        pesan = "Normalisasi naskah dilewati: " + (
            "normalisasi.php tidak ada di samping build.py" if not os.path.isfile(skrip)
            else "PHP tidak ditemukan (pasang PHP atau isi PHP_BIN)")
        laporan["peringatan"].append(pesan)
        cetak("   !! " + pesan)
        return docx
    hasil = os.path.join(workdir, "_normal.docx")
    lap_path = os.path.join(workdir, "normalisasi.json")
    rc, out, err = jalankan([php, skrip, docx, hasil, "--laporan", lap_path, "--diam"], cwd=workdir)
    try:
        with open(lap_path, encoding="utf-8") as f:
            lap = json.load(f)
    except (OSError, ValueError):
        lap = {"ok": False, "galat": (err or out or "tanpa keterangan").strip()[:300]}
    if rc != 0 or not lap.get("ok") or not os.path.isfile(hasil):
        pesan = "Normalisasi naskah gagal, naskah asli dipakai: " + str(lap.get("galat", "") or "tanpa keterangan")
        laporan["peringatan"].append(pesan)
        cetak("   !! " + pesan)
        return docx
    laporan["normalisasi"] = lap.get("perubahan", [])
    cetak("   normalisasi: " + ("{} perubahan".format(len(lap["perubahan"])) if lap.get("perubahan")
                              else "naskah sudah rapi, tidak ada yang diubah"))
    for p in lap.get("perubahan", []):
        cetak("   normalisasi: " + p["jenis"] + (": " + p["teks"] if p.get("teks") else ""))
    for p in lap.get("peringatan", []):
        laporan["peringatan"].append("Naskah: " + p)
        cetak("   ! " + p)
    # FIX-PROFIL-IDEAL: rapor kesesuaian naskah dengan profil naskah ideal, per bagian
    laporan["rapor_naskah"] = lap.get("rapor", [])
    if lap.get("rapor"):
        cetak("   Rapor kesesuaian dengan profil naskah ideal:")
        for r in lap["rapor"]:
            cetak("     [{}] {}{}".format(r["status"].upper(), r["bagian"],
                                         (": " + r["catatan"]) if r.get("catatan") else ""))
    return hasil
EDISI = {1: "March", 2: "June", 3: "September", 4: "December"}

LEBAR_KOLOM_PT = 213.6
LEBAR_TEKS_PT = 442.2           # = LEBAR-TEKS di template_jurnal.typ
BARIS_TABEL_PANJANG = 28        # > ini → tabel di halaman 1-kolom tersendiri
# FIX-POTONG-KHUSUS: target potong kolom manual per naskah (kalibrasi tata letak).
# Isi: (halaman cetak/footer, kolom 0=kiri 1=kanan, jumlah baris yang dipindah).
# Dikosongkan untuk naskah lain; diisi di main() hanya untuk naskah yang ditargetkan.
POTONG_KHUSUS = []
HALAMAN_AWAL_CETAK = [None]
LEBAR_TEKS_WORD = [468.0]       # FIX-LEBAR-TABEL: diisi dari sectPr docx di main()
CHART_LEBAR = {}                # FIX-UKURAN-CHART: nama png chart -> lebar tampil (pt)
CHART_EFEKTIF = {}              # FIX-QA-CHART: nama png chart -> ukuran teks efektif (pt)
CHART_EFEKTIF_SKALA = set()     # FIX-QA-CHART: chart yang skala objeknya sudah diterapkan
UKURAN_NARASI_PT = 11.0
UKURAN_TABEL_PT = 10.0


def edisi_jurnal(cfg_path, nomor):
    """FIX-EDISI-CFG: bulan terbitan dari config jurnal; default EDISI (Maret/Juni/Sept/Des)."""
    with open(cfg_path, encoding="utf-8") as f:
        peta = json.load(f).get("edisi") or EDISI
    peta = {int(k): v for k, v in peta.items()}
    if nomor not in peta:
        sys.exit("Nomor {} tidak berlaku untuk jurnal ini (pilihan: {})".format(
            nomor, ", ".join("{}={}".format(k, v) for k, v in sorted(peta.items()))))
    return peta[nomor]


def lebar_teks_word(docx):
    """FIX-LEBAR-TABEL: lebar area teks naskah Word (pt) = pgSz - pgMar kiri - kanan."""
    import zipfile
    try:
        x = zipfile.ZipFile(docx).read("word/document.xml").decode("utf-8")
        sect = re.findall(r"<w:sectPr[ >].*?</w:sectPr>", x, flags=re.S)[-1]
        w = int(re.search(r'<w:pgSz [^>]*w:w="(\d+)"', sect).group(1))
        kiri = int(re.search(r'<w:pgMar [^>]*w:left="(\d+)"', sect).group(1))
        kanan = int(re.search(r'<w:pgMar [^>]*w:right="(\d+)"', sect).group(1))
        return (w - kiri - kanan) / 20.0
    except Exception:
        return 468.0

# ======================================================================
#  Utilitas AST pandoc
# ======================================================================
def stringify(x):
    if isinstance(x, list):
        return "".join(stringify(i) for i in x)
    if not isinstance(x, dict):
        return ""
    t = x.get("t")
    c = x.get("c")
    if t == "Str":
        return c
    if t in ("Space", "SoftBreak", "LineBreak"):
        return " "
    if t == "Math":
        return c[1]
    if t in ("Code", "RawInline"):
        return c[1]
    if t in ("Image", "Link"):
        return stringify(c[1])
    if t == "Quoted":
        return '"' + stringify(c[1]) + '"'
    if t in ("Cite", "Span"):
        return stringify(c[1])
    if t in ("Note",):
        return ""
    if isinstance(c, list):
        return stringify(c)
    return ""


def raw_b(s):
    return {"t": "RawBlock", "c": ["typst", s]}


def raw_i(s):
    return {"t": "RawInline", "c": ["typst", s]}


def normalkan_tabel_html(ast):
    """Baca tabel HTML sebagai AST Table; jangan serahkan HTML ke writer Typst."""
    def jalan(x):
        if isinstance(x, list):
            hasil = []
            for v in x:
                if isinstance(v, dict) and v.get("t") in ("RawBlock", "CodeBlock"):
                    c = v["c"]
                    if re.match(r"\s*<table\b", c[1], re.I):
                        rc, out, err = jalankan([PANDOC, "-f", "html", "-t", "json"],
                                                input=c[1].encode("utf-8"))
                        if rc:
                            raise ValueError("Tabel HTML tidak dapat dibaca: " + err)
                        bs = json.loads(out)["blocks"]
                        if not any(b.get("t") == "Table" for b in bs):
                            raise ValueError("Tabel HTML tidak menghasilkan AST Table")
                        hasil.extend(jalan(bs))
                        continue
                hasil.append(jalan(v))
            return hasil
        if isinstance(x, dict):
            return {k: jalan(v) for k, v in x.items()}
        return x
    return jalan(ast)


def tabel_ast_typst(ast, workdir):
    """Writer native: Pandoc Typst versi lama meratakan rowspan/colspan menjadi sel kosong."""
    cache = {}
    def jalan(x):
        if isinstance(x, list):
            return [jalan(v) for v in x]
        if not isinstance(x, dict):
            return x
        if x.get("t") != "Table":
            return {k: jalan(v) for k, v in x.items()}
        c = x["c"]
        rows = list(c[3][1])
        for body in c[4]:
            rows.extend(body[2])
            rows.extend(body[3])
        rows.extend(c[5][1])
        occupied, cells = set(), []
        head_rows = len(c[3][1]) or min(1, len(rows))
        if any(y + cell[2] > head_rows for y, row in enumerate(rows[:head_rows]) for cell in row[1]):
            head_rows = 0  # rowspan melintasi batas kepala tidak boleh dipotong oleh table.header
        for y, row in enumerate(rows):
            if y == 0 and head_rows:
                cells.append("  table.header(")
            if y == head_rows and head_rows:
                cells.append("  ),")
            col = 0
            for cell in row[1]:
                while (col, y) in occupied:
                    col += 1
                rs, cs = cell[2:4]
                if rs < 1 or cs < 1 or col + cs > len(c[2]):
                    raise ValueError("Span sel tabel Pandoc tidak sah")
                key = json.dumps(cell[4], sort_keys=True)
                if key not in cache:
                    doc = {"pandoc-api-version": ast["pandoc-api-version"], "meta": {},
                           "blocks": jalan(cell[4])}
                    rc, out, err = jalankan([PANDOC, "-f", "json", "-t", "typst", "--wrap=none"],
                                           input=json.dumps(doc).encode("utf-8"), cwd=workdir)
                    if rc:
                        raise ValueError("Isi sel tabel gagal dikonversi: " + err)
                    cache[key] = out.strip()
                cells.append("  table.cell(x: {}, y: {}, rowspan: {}, colspan: {})[{}],".format(
                    col, y, rs, cs, cache[key]))
                occupied.update((xx, yy) for xx in range(col, col + cs) for yy in range(y, y + rs))
                col += cs
        if head_rows and head_rows == len(rows):
            cells.append("  ),")
        return raw_b("#figure(align(center)[#table(\n  columns: {},\n{}\n)], kind: table)".format(
            len(c[2]), "\n".join(cells)))
    return jalan(ast)


def plain(inl):
    return {"t": "Plain", "c": inl}


def inlines_of(block):
    if block.get("t") in ("Para", "Plain"):
        return block["c"]
    return None


def buka_blok_pandoc(blocks):
    """Buka kutipan indentasi di bagian depan dan kutipan yang memuat gambar.

    Pandoc dapat menggabungkan beberapa paragraf Word berindentasi menjadi satu
    BlockQuote, termasuk penulis/afiliasi atau gambar dan keterangannya. Kutipan
    biasa di badan naskah tetap dipertahankan sebagai kutipan.
    """
    hasil = []
    depan = True
    referensi = False
    for b in blocks:
        t = b.get("t")
        inl = inlines_of(b) or (b["c"][2] if t == "Header" else [])
        teks = stringify(inl).strip()
        if t == "Header" and teks and is_header(teks, ketat=True):
            depan = False
            referensi = bersih_nomor(teks).upper() in ("REFERENCES", "REFERENCE", "DAFTAR PUSTAKA", "RUJUKAN")
        narasi = t == "BlockQuote" and all(
            v.get("t") in ("Para", "Plain") and len(stringify(v)) > 220
            and not re.match(r'^[\s]*[“‘\"\']', stringify(v))
            and not only_wrapped(inlines_of(v) or [], "Emph")
            and not is_wawancara(inlines_of(v) or []) for v in b["c"])
        if t == "BlockQuote" and (depan or referensi or narasi or any(
                '"t": "Image"' in json.dumps(x) for x in b["c"])):
            hasil.extend(b["c"])
        else:
            hasil.append(b)
        if re.match(r"^(?:key[\s\-]*words?|kata[\s\-]*(?:kata[\s\-]*)?kunci)\b", teks, re.I):
            depan = False
    return hasil


def only_wrapped(inl, tag):
    """True bila seluruh isi (selain spasi) terbungkus satu jenis format (Strong/Emph)."""
    isi = [i for i in inl if i.get("t") not in ("Space", "SoftBreak")]
    return bool(isi) and all(i.get("t") == tag for i in isi)


def unwrap(inl, tag):
    out = []
    for i in inl:
        if i.get("t") == tag:
            out.extend(i["c"])
        else:
            out.append(i)
    return out


def drop_prefix(inl, n):
    """Buang n karakter pertama (versi stringify) dari daftar inline."""
    out = list(inl)
    while out and n > 0:
        first = out[0]
        s = stringify(first)
        if len(s) <= n:
            n -= len(s)
            out.pop(0)
        elif first.get("t") == "Str":
            out[0] = {"t": "Str", "c": first["c"][n:]}
            n = 0
        elif first.get("t") in ("Strong", "Emph"):
            sisa = drop_prefix(first["c"], n)
            out[0] = {"t": first["t"], "c": sisa}
            n = 0
        else:
            break
    while out and out[0].get("t") in ("Space", "SoftBreak"):
        out.pop(0)
    return out


# FIX-SUB-NOMOR: nomor sub-bab ("2.1", "2.1.", "3.2.1") dibuang sesuai gaya jurnal
RE_NOMOR_SUB = re.compile(r"^\s*\d+(?:\.\d+)+\.?\s+(?=\S)")


def buang_nomor_sub(inl):
    m = RE_NOMOR_SUB.match(stringify(inl))
    return drop_prefix(inl, len(m.group(0))) if m else inl


def ke_typst_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def ukuran_ke_pt(v):
    if not v:
        return 0.0
    m = re.match(r"([\d.]+)\s*(in|cm|mm|pt|px|%)?", v)
    if not m:
        return 0.0
    n = float(m.group(1))
    u = m.group(2) or "px"
    return {"in": 72.0, "cm": 28.3465, "mm": 2.83465, "pt": 1.0, "px": 0.75}.get(u, 0.0) * n


# ======================================================================
#  Aturan klasifikasi (dipindahkan dari word_to_json.py / json_to_scribus.py)
# ======================================================================
KATA_BAGIAN = [
    "INTRODUCTION", "PENDAHULUAN", "METHOD", "METHODS", "METODE",
    "RESEARCH METHOD", "RESEARCH METHODS", "RESULT", "RESULTS", "HASIL", "PEMBAHASAN",
    "RESULT AND DISCUSSION", "RESULTS AND DISCUSSION", "HASIL DAN PEMBAHASAN",
    "DISCUSSION", "CONCLUSION", "CONCLUSIONS", "KESIMPULAN", "REFERENCES", "REFERENCE",
    "DAFTAR PUSTAKA", "DECLARATION", "ACKNOWLEDGEMENT", "ACKNOWLEDGEMENTS",
    "AUTHOR CONTRIBUTIONS",
    # FIX-JUDUL-DEKLARASI: judul lengkap dari MAIN_HEADERS json_to_scribus.py (cocok persis)
    "DECLARATION OF GENERATIVE AI USAGE IN THE WRITING PROCESS",
    "STATEMENT ON THE USE OF GENERATIVE AI IN THE WRITING PROCESS",
    "DECLARATION ON THE USE OF GENERATIVE AI IN THE WRITING PROCESS",
    "STATEMENT ON GENERATIVE AI",
    "AUTHORS' DECLARATION OF AI USE",
    # FIX-BAGIAN-LUAS: lampiran sesudah REFERENCES, variasi lain, bahasa Melayu (sejalan normalisasi.php)
    "APPENDIX", "APPENDICES", "LAMPIRAN", "ATTACHMENT", "ATTACHMENTS", "SUPPLEMENTARY MATERIAL",
    # (Literature Review, Tinjauan Pustaka, Landasan Teori, Findings, dsb. TIDAK dimasukkan: sering
    # menjadi sub-bab; bila ditulis KAPITAL tetap dikenali sebagai bagian lewat aturan baris kapital)
    "METODOLOGI", "METHODOLOGY", "RESEARCH METHODOLOGY", "METODE PENELITIAN", "MATERIALS AND METHODS",
    "BAHAN DAN METODE", "RESEARCH METHODS AND MATERIALS",
    "METHODS AND MATERIALS", "RESULTS AND ANALYSIS", "ANALYSIS AND DISCUSSION", "RESULTS AND DISCUSSIONS",
    "FINDINGS AND DISCUSSION", "SIMPULAN", "PENUTUP", "CONCLUSION AND RECOMMENDATION",
    "CONCLUSIONS AND RECOMMENDATIONS", "KESIMPULAN DAN SARAN", "BIBLIOGRAPHY", "DAFTAR RUJUKAN",
    "ACKNOWLEDGMENT", "ACKNOWLEDGMENTS",
    "PENGENALAN", "KAEDAH", "KAEDAH KAJIAN", "METODOLOGI KAJIAN", "DAPATAN", "DAPATAN KAJIAN", "PERBINCANGAN",
    "DAPATAN DAN PERBINCANGAN", "RUJUKAN", "PENGHARGAAN",
]
BAGIAN_REFERENSI = {"REFERENCES", "REFERENCE", "DAFTAR PUSTAKA", "BIBLIOGRAPHY", "DAFTAR RUJUKAN", "RUJUKAN"}
BAGIAN_WAJIB = [
    ("INTRODUCTION", "PENDAHULUAN"),
    ("METHOD", "METHODS", "METODE", "RESEARCH METHOD", "RESEARCH METHODS"),
    ("RESULT", "RESULTS", "HASIL", "RESULT AND DISCUSSION", "RESULTS AND DISCUSSION",
     "HASIL DAN PEMBAHASAN", "DISCUSSION"),
    ("CONCLUSION", "CONCLUSIONS", "KESIMPULAN"),
    ("REFERENCES", "REFERENCE", "DAFTAR PUSTAKA"),
]
SAMPAH = {"top of form", "bottom of form", "skip to main content", "print this page",
          "atas formulir", "bawah formulir"}


def bersih_nomor(t):
    # FIX-NOMOR: hanya buang penomoran ("1.", "2.1", "IV.", "-", "•"), bukan huruf I/V/X awal kata
    # FIX-JUDUL-BULLET: judul Word dapat diawali bullet (▪, ●, ○, ...) + NBSP; samakan dengan
    # n_tanpa_nomor() di normalisasi.php agar INTRODUCTION dikenali sebagai bagian wajib.
    return re.sub(r"^\s*(?:(?:\d+(?:\.\d+)*\.?|[IVXLC]+\.)\s+|[\-•▪●○◦‣·■□➢]\s*)", "", t).strip()


def teks_judul(inl):
    """FIX-JUDUL-BERSIH: teks judul tanpa catatan kaki/komentar dan karakter tak terlihat
    (spasi tak-putus, zero-width, BOM) yang membuat judul tidak dikenali."""
    bersih = [x for x in (inl or []) if x.get("t") != "Note"]
    t = stringify(bersih).replace("\xa0", " ").replace("\u200b", "").replace("\ufeff", "")
    return re.sub(r"\s+", " ", t).strip()


def is_header(teks, ketat=False):
    stripped = bersih_nomor(teks)
    clean = re.sub(r"\s+", " ", stripped.upper().replace("\xa0", " ")).strip()
    if not any(c.isalpha() for c in clean):
        return False
    semua_kapital = stripped == stripped.upper()
    # FIX-JUDUL-BERSIH: nama bagian baku dicocokkan tanpa batas panjang
    for k in KATA_BAGIAN:
        if clean == k:
            return True
        # FIX-ACKNOWLEDGMENT: toleransi jika teks memiliki karakter tersembunyi/spasi
        if k in ("ACKNOWLEDGMENT", "ACKNOWLEDGEMENT") and clean.startswith(k):
            return True
        if (clean.startswith(k + " ") or clean.startswith(k + ":")) and semua_kapital:
            return True
    if ketat or len(clean) >= 80:
        return False
    # Cadangan seperti json_to_scribus: baris KAPITAL pendek = judul bagian
    return semua_kapital and 3 < len(stripped) <= 80 and not stripped[0].isdigit() \
        and not stripped.endswith(".")


# FIX-BAGIAN-AKHIR: judul bagian penutup sebelum REFERENCES yang ditulis penulis dengan berbagai
# cara (deklarasi penggunaan AI, ucapan terima kasih, pendanaan, konflik kepentingan, kontribusi
# penulis, ketersediaan data, etika)
RE_BAGIAN_AKHIR = re.compile(
    r"\b(DECLARATION|DECLARATIONS|DEKLARASI|PERNYATAAN|DISCLOSURE|STATEMENT|GENERATIVE|"
    r"ARTIFICIAL INTELLIGENCE|AI|GENAI|ACKNOWLEDG\w*|UCAPAN TERIMA KASIH|TERIMA KASIH|FUNDING|"
    r"PENDANAAN|CONFLICTS? OF INTEREST|COMPETING INTERESTS?|KONFLIK KEPENTINGAN|"
    r"AUTHORS?'? ?CONTRIBUTIONS?|CREDIT|KONTRIBUSI PENULIS|DATA AVAILABILITY|KETERSEDIAAN DATA|"
    r"ETHICS?|ETHICAL|ETIKA|ETIK)\b",
    re.I)


def judul_bagian_akhir(teks):
    """FIX-BAGIAN-AKHIR: True bila teks pendek (bukan kalimat) mengandung kata kunci bagian penutup."""
    t = teks.strip()
    return 0 < len(t) <= 160 and not re.search(r"[\.;,]$", t) and len(t.split()) <= 20 \
        and bool(RE_BAGIAN_AKHIR.search(t))


RE_KETERANGAN = re.compile(r"^((?:Figure|Fig\.?|Gambar|Table|Tabel)\s+\d+[\.:])\s*", re.I)


def is_caption(t):
    t = t.strip()
    return len(t) <= 600 and bool(RE_KETERANGAN.match(t))


# FIX-KET-LEMAH: keterangan tanpa tanda baca sesudah nomor ("Figure 3 Network Visualization").
# Hanya diterima bila pendek DAN bersebelahan langsung dengan gambar/tabelnya (lihat Tahap 2);
# kalimat narasi seperti "Table 1 summarizes ..." tetap paragraf.
RE_KET_LEMAH = re.compile(r"^((?:Figure|Fig\.?|Gambar|Table|Tabel)\s+\d+)\s+(?=\S)", re.I)


def is_caption_lemah(t):
    t = t.strip()
    return len(t) <= 150 and not RE_KETERANGAN.match(t) and bool(RE_KET_LEMAH.match(t))


def is_tabel_caption(t):
    return bool(re.match(r"^(Table|Tabel)\b", t.strip(), re.I))


RE_NOMOR_RUMUS = re.compile(r"^\(\s*(\d{1,3}(?:[\.\-]\d{1,3})?[a-z]?)\s*\)$")
_ID_RUMUS = r"\d{1,3}(?:[\.\-]\d{1,3})?[a-z]?"
RE_NOMOR_RUMUS_INPUT = re.compile(
    r"^(?:(?:Eq|Equation|Pers|Persamaan)\.?\s*)?"
    r"(?:\(\s*(?P<p>" + _ID_RUMUS + r")\s*\)|\[\s*(?P<b>" + _ID_RUMUS + r")\s*\])$",
    re.I,
)
RE_NOMOR_RUMUS_POLOS = re.compile(r"^(" + _ID_RUMUS + r")$")
RE_OPERATOR_RUMUS = re.compile(
    r"=|\\frac|\\sum|\\int|\\prod|\\lim|\\le|\\leq|\\ge|\\geq|<|>|\\approx|\\equiv|"
    r"\\sim|\\simeq|\\propto|\\neq|\\ne|\\to|\\rightarrow|\\Rightarrow|\\leftrightarrow|"
    r"\\Leftrightarrow|\\pm|\\mp|\\in|\\subset|\\subseteq|\\sqrt|\\partial|\\nabla|"
    r"[≤≥≈≠→⇒±×÷∑∫∏√]"
)
RE_NOMOR_RUMUS_TEX = re.compile(
    r"(?:"
    r"(?P<sep>(?:\\[ ,;:!>]|\\q?quad|~|\s|\\text\{[\s\u00a0\t\.…]*\}|&)+)"
    r"(?:\\text\{\s*(?:Eq|Equation|Pers|Persamaan)\.?\s*\}\s*)?"
    r"(?:(?:\\left)?\(\s*(?P<n1>" + _ID_RUMUS + r")\s*(?:\\right)?\)"
    r"|(?:\\left)?\[\s*(?P<n2>" + _ID_RUMUS + r")\s*(?:\\right)?\])"
    r"|(?:\\[ ,;:!>]|\\q?quad|~|\s)*\\text\{[\s\u00a0\t\.…]+(?:(?:Eq|Equation|Pers|Persamaan)\.?\s*)?"
    r"(?:\(\s*(?P<n3>" + _ID_RUMUS + r")\s*\)|\[\s*(?P<n4>" + _ID_RUMUS + r")\s*\])\s*\}"
    r"|(?:\\[ ,;:!>]|\\q?quad|~|\s)*\\#\s*"
    r"(?:\\text\{\s*)?(?:(?:\\left)?\(\s*(?P<n5>" + _ID_RUMUS + r")\s*(?:\\right)?\)"
    r"|(?:\\left)?\[\s*(?P<n6>" + _ID_RUMUS + r")\s*(?:\\right)?\])(?:\s*\})?"
    r")\s*$",
    re.I,
)


def _ekstrak_nomor_rumus(teks, izinkan_polos=False):
    t = re.sub(r"[\s\u00a0\u200b\ufeff]+", " ", teks or "").strip()
    m = RE_NOMOR_RUMUS_INPUT.match(t)
    if m:
        return m.group("p") or m.group("b")
    if izinkan_polos:
        mp = RE_NOMOR_RUMUS_POLOS.match(t)
        if mp:
            return mp.group(1)
    return None


def _ratakan_inl_rumus(inl):
    hasil = []
    for x in (inl or []):
        if not isinstance(x, dict):
            continue
        t = x.get("t")
        if t in ("Strong", "Emph"):
            hasil.extend(_ratakan_inl_rumus(x.get("c")))
        elif t == "Span":
            c = x.get("c")
            if isinstance(c, list) and len(c) >= 2:
                hasil.extend(_ratakan_inl_rumus(c[1]))
        else:
            hasil.append(x)
    return hasil


def _pisah_nomor_dalam_tex(tex):
    m = RE_NOMOR_RUMUS_TEX.search(tex)
    if not m or m.start() <= 0:
        return tex, None
    sep = m.group("sep")
    if sep == " ":
        sebelum = tex[:m.start()].rstrip()
        if re.search(
            r"(?:[=+\-*/<>,(\[{^_]|\\(?:times|cdot|pm|mp|le|leq|ge|geq|neq|ne|approx|equiv|sim))\s*$",
            sebelum,
        ):
            return tex, None
    nomor = next(
        (g for g in (m.group("n1"), m.group("n2"), m.group("n3"), m.group("n4"), m.group("n5"), m.group("n6")) if g),
        None,
    )
    if not nomor:
        return tex, None
    return tex[:m.start()], nomor


def rumus_teks(t):
    """FIX-RUMUS-TEKS: persamaan yang diketik sebagai teks biasa (mis. model regresi
    "ln_y = b0 + b1x1 + ... + e", "Yit = α + β1Xit + ε", "FV = (MVE + Debt) / TA") -> True."""
    t = t.strip()
    m = re.match(r"^(\S[^=]{0,40}?)\s?=\s?\S", t)
    if not m or len(t) > 900 or re.search(r"[a-z]{3,}\.\s+[A-Z]", t):
        return False
    lhs = m.group(1).strip()
    if ":" in lhs or lhs.endswith((",", ";", ".")):
        return False
    if re.match(r"^(?:Table|Tabel|Figure|Fig\.?|Gambar|Note|Notes|Source|Sumber|Hypothesis|Hipotesis|H\d)\b", lhs, re.I):
        return False
    if re.search(r"\b(the|and|of|is|are|was|were|with|from|that|this|where|yang|dan|adalah|dengan|dari|untuk)\b", t, re.I):
        return False
    operator = len(re.findall(r"\s[+\-−×·/÷*]\s|[+−×÷√∑∫]", t))
    kata = re.findall(r"[A-Za-z]{4,}", t)
    if operator >= 3 and len(kata) < 4 * operator + 4:
        return True
    if operator >= 1 and len(t) <= 200 and len(lhs.split()) <= 3:
        ada_simbol = bool(re.search(r"[α-ωΑ-Ω∈∑∫√≤≥≈≠±×÷²³⁰¹⁴⁵⁶⁷⁸⁹ᵢⱼₘₖ]", t))
        ada_rasio = bool(re.search(r"[A-Za-z0-9)\]]\s*[/×*÷]\s*[A-Za-z0-9(\[]", t[m.end() - 1:]))
        if (ada_simbol and len(kata) <= 6) or (operator >= 2 and len(kata) <= 4) or (ada_rasio and len(kata) <= 4):
            return True
    return False


def rumus_bernomor(inl):
    """FIX-RUMUS-BERNOMOR: paragraf yang hanya berisi satu rumus (+ nomor opsional) -> (tex, nomor)
    atau None. Mendukung:
    - Skenario 1: rumus berdiri sendiri tanpa nomor (nomor=None -> penomoran otomatis Typst)
    - Skenario 3: rumus + TAB / spasi manual / NBSP / ptab + nomor "(n)" / "[n]" / "Eq. (n)",
      termasuk tanda baca penghubung (koma/titik/titik-koma), leader "...", nomor di dalam OMML
      ("\\text{  (n)}", "\\#(n)", "\\quad(n)"), maupun beberapa fragmen Math bersebelahan."""
    flat = _ratakan_inl_rumus(inl)

    def _is_ws_inl(x):
        return x.get("t") in ("Space", "SoftBreak", "LineBreak") or (
            x.get("t") == "Str" and not re.sub(r"[\s\u00a0\u200b\ufeff]+", "", x["c"])
        )

    idx_math = [i for i, x in enumerate(flat) if x.get("t") == "Math"]
    if not idx_math:
        return None
    if any(not _is_ws_inl(x) for x in flat[:idx_math[0]]):
        return None

    if len(idx_math) == 1:
        tex = flat[idx_math[0]]["c"][1]
        is_display = flat[idx_math[0]]["c"][0]["t"] == "DisplayMath"
    else:
        bagian = [flat[idx_math[0]]["c"][1]]
        for k in range(len(idx_math) - 1):
            gap = flat[idx_math[k] + 1 : idx_math[k + 1]]
            g_txt = re.sub(
                r"[\s\u00a0\u200b\ufeff]+", "",
                "".join(stringify(x) for x in gap if not _is_ws_inl(x)),
            )
            if not re.match(r"^[,;:=+\-−×·/()\[\]]{0,3}$", g_txt):
                return None
            if g_txt == ",":
                bagian.append(r",\quad " + flat[idx_math[k + 1]]["c"][1])
            elif g_txt == ";":
                bagian.append(r";\quad " + flat[idx_math[k + 1]]["c"][1])
            elif g_txt:
                bagian.append(f" {g_txt} " + flat[idx_math[k + 1]]["c"][1])
            else:
                bagian.append(r"\quad " + flat[idx_math[k + 1]]["c"][1])
        tex = "".join(bagian)
        is_display = any(flat[i]["c"][0]["t"] == "DisplayMath" for i in idx_math)

    sisa_raw = flat[idx_math[-1] + 1 :]
    sisa_non_ws = [x for x in sisa_raw if not _is_ws_inl(x)]
    teks_sisa = re.sub(r"[\u200b\ufeff]+", "", "".join(stringify(x) for x in sisa_non_ws)).strip()

    first_non_ws_str = next((x["c"] for x in sisa_non_ws if x.get("t") == "Str"), "")
    ada_pemisah = (
        any(_is_ws_inl(x) for x in sisa_raw[: len(sisa_raw) - len(sisa_non_ws)])
        or any(_is_ws_inl(x) for x in sisa_raw)
        or bool(re.match(r"^(?:[\s\u00a0]|[,;:]|\.{2,}|\u2026+)", first_non_ws_str))
    )

    nomor = None
    if not teks_sisa or teks_sisa in (",", ".", ";"):
        tex, nomor = _pisah_nomor_dalam_tex(tex)
    else:
        teks_num = re.sub(r"^(?:[,;:]|\.{1,}|\u2026+)[\s\u00a0]*", "", teks_sisa).strip()
        if teks_num != teks_sisa and re.match(r"^(?:\.{2,}|\u2026+)", teks_sisa):
            ada_pemisah = True
        nomor = _ekstrak_nomor_rumus(teks_num, izinkan_polos=False)
        if nomor is None:
            return None
        if not ada_pemisah and not is_display and not RE_OPERATOR_RUMUS.search(tex):
            return None

    if nomor is None and not is_display and not RE_OPERATOR_RUMUS.search(tex):
        return None
    tex = re.sub(r"(?:\\[ ,;:!]|\\q?quad|~|\s)+$", "", tex)
    if not tex.strip():
        return None
    return tex, nomor


def _ambil_grup_berimbang(s, pos):
    """Ambil grup argumen berimbang sesudah perintah TeX (mis. ``\\lbrack ... \\rbrack``,
    ``(...)``, ``[...]``) mulai indeks ``pos``; kembalikan ``(isi, akhir)`` atau ``None``."""
    n = len(s)
    while pos < n:
        if s[pos] in (" ", "\t"):
            pos += 1
        elif s.startswith("\\ ", pos):
            pos += 2
        else:
            break
    if pos >= n:
        return None
    pasangan = (
        (r"\left\lbrack", r"\right\rbrack"),
        (r"\left[", r"\right]"),
        (r"\lbrack", r"\rbrack"),
        (r"\left(", r"\right)"),
        (r"\left\{", r"\right\}"),
        ("[", "]"),
        ("(", ")"),
        (r"\{", r"\}"),
    )
    buka, tutup = next(((b, t) for b, t in pasangan if s.startswith(b, pos)), (None, None))
    if not buka:
        return None
    i = pos + len(buka)
    awal_isi = i
    depth = 1
    tunggal = len(buka) == 1
    while i < n:
        if tunggal and s[i] == "\\":
            i += 2
            continue
        if s.startswith(tutup, i):
            depth -= 1
            if depth == 0:
                isi = s[awal_isi:i]
                return (isi, i + len(tutup)) if isi.strip() else None
            i += len(tutup)
        elif s.startswith(buka, i):
            depth += 1
            i += len(buka)
        else:
            i += 1
    return None


def _bersihkan_tex_math(tex):
    """Perbaiki konstruksi TeX berargumen kosong dari OMML Word (mis. ``\\sqrt{}\\lbrack ... \\rbrack``)
    agar Pandoc menghasilkan sintaks math Typst yang valid dan tidak gagal kompilasi."""
    if not tex:
        return tex
    pola_sqrt = re.compile(r"\\sqrt(\[[^\[\]]*\])?\{\s*\}")
    for _ in range(16):
        m = pola_sqrt.search(tex)
        if not m:
            break
        opt = m.group(1) or ""
        grup = _ambil_grup_berimbang(tex, m.end())
        if grup:
            isi, akhir = grup
            isi_bersih = _bersihkan_tex_math(isi).strip()
            ganti = f"\\sqrt{opt}{{{isi_bersih}}}"
            tex = tex[:m.start()] + ganti + tex[akhir:]
        else:
            ganti = f"\\sqrt{opt}{{\\;}}" if opt else r"\text{√}"
            tex = tex[:m.start()] + ganti + tex[m.end():]
    tex = re.sub(r"\\hat\{\s*\}", r"\\text{^}", tex)
    tex = re.sub(r"\\tilde\{\s*\}", r"\\text{~}", tex)
    tex = re.sub(
        r"\\(?:vec|dot|ddot|dddot|acute|grave|breve|check|overline|underline|"
        r"widehat|widetilde|overbrace|underbrace|cancel)\{\s*\}",
        "",
        tex,
    )
    tex = re.sub(r"\\(?:d|t)?frac\{\s*\}\{\s*\}", r"\\text{/}", tex)
    tex = re.sub(r"\\((?:d|t)?frac)\{\s*\}\{", r"\\\1{\\;}{", tex)
    tex = re.sub(r"\\((?:d|t)?frac)\{([^{}]+)\}\{\s*\}", r"\\\1{\2}{\\;}", tex)
    tex = re.sub(r"\\(?:mathbf|mathrm|mathit|mathsf|mathtt|mathcal|mathbb|operatorname)\{\s*\}", "", tex)
    return tex


def _sanitasi_math_ast(node):
    """Terapkan ``_bersihkan_tex_math`` pada seluruh node ``Math`` dalam AST Pandoc."""
    if isinstance(node, list):
        for x in node:
            _sanitasi_math_ast(x)
    elif isinstance(node, dict):
        if node.get("t") == "Math" and isinstance(node.get("c"), list) and len(node["c"]) >= 2:
            node["c"][1] = _bersihkan_tex_math(node["c"][1])
        else:
            for v in node.values():
                _sanitasi_math_ast(v)


def _cari_span_math_typst(teks):
    """Temukan rentang ``$...$`` Typst secara akurat (mengabaikan ``\\$`` dan string ``\"...\"``).
    Mengembalikan daftar ``(start, end, inner, is_display)``."""
    spans = []
    n = len(teks)
    i = 0
    in_str = False
    while i < n:
        ch = teks[i]
        if ch == "\\":
            i += 2
            continue
        if ch == '"':
            in_str = not in_str
            i += 1
            continue
        if not in_str and ch == "$":
            start = i
            j = i + 1
            in_mstr = False
            closed = False
            while j < n:
                mc = teks[j]
                if mc == "\\":
                    j += 2
                    continue
                if mc == '"':
                    in_mstr = not in_mstr
                    j += 1
                    continue
                if not in_mstr and mc == "$":
                    inner = teks[start + 1 : j]
                    is_disp = inner.startswith(" ") and inner.endswith(" ")
                    spans.append((start, j + 1, inner, is_disp))
                    i = j + 1
                    closed = True
                    break
                if not in_mstr and teks.startswith("\n\n", j):
                    break
                j += 1
            if not closed:
                endl = teks.find("\n", start + 1)
                end = n if endl == -1 else endl
                spans.append((start, end, teks[start + 1 : end], True))
                i = end
            continue
        i += 1
    return spans


def _uji_math_typst(daftar_expr, workdir):
    """Kembalikan himpunan ekspresi math Typst unik yang gagal dikompilasi Typst."""
    unik = list(dict.fromkeys(e for e in daftar_expr if e))
    if not unik:
        return set()

    def _kompilasi_batch(items):
        tmp_typ = os.path.join(workdir, "_cek_math_tmp.typ")
        tmp_pdf = os.path.join(workdir, "_cek_math_tmp.pdf")
        try:
            with open(tmp_typ, "w", encoding="utf-8") as f:
                f.write("#set page(width: 200mm, height: auto)\n" + "\n\n".join(items) + "\n")
            rc, _, _ = jalankan([
                TYPST, "compile", "--root", BASE,
                "--font-path", os.path.join(BASE, "fonts"), tmp_typ, tmp_pdf,
            ])
            return rc == 0
        finally:
            for p in (tmp_typ, tmp_pdf):
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass

    if _kompilasi_batch(unik):
        return set()
    gagal = set()

    def _isolasi(sub):
        if not sub or _kompilasi_batch(sub):
            return
        if len(sub) == 1:
            gagal.add(sub[0])
            return
        mid = len(sub) // 2
        _isolasi(sub[:mid])
        _isolasi(sub[mid:])

    _isolasi(unik)
    return gagal


def _escape_typst_teks_fallback(s):
    return "".join(("\\" + c if c in '\\#*_[]$<>@`' else c) for c in s)


_SIMBOL_TYPST_KE_TEKS = (
    ("plus.minus", "±"), ("dot.op", "·"), ("lt.eq", "≤"), ("gt.eq", "≥"),
    ("eq.not", "≠"), ("arrow.r", "→"), ("dots.h", "…"), ("dots.c", "…"),
    ("Sigma", "Σ"), ("Delta", "Δ"), ("Omega", "Ω"),
    ("sigma", "σ"), ("mu", "μ"), ("alpha", "α"), ("beta", "β"),
    ("gamma", "γ"), ("delta", "δ"), ("epsilon", "ε"), ("lambda", "λ"),
    ("theta", "θ"), ("pi", "π"), ("omega", "ω"), ("rho", "ρ"),
    ("tau", "τ"), ("phi", "φ"), ("psi", "ψ"), ("eta", "η"), ("chi", "χ"),
    ("times", "×"), ("approx", "≈"), ("infinity", "∞"), ("prime", "′"),
    ("sum", "∑"), ("integral", "∫"), ("product", "∏"), ("in", "∈"),
)


def _math_typst_ke_teks_italic(inner):
    """Konversi ekspresi math Typst yang rusak menjadi teks biasa yang aman di-render italic."""
    t = inner.strip()
    t = re.sub(r"\broot\s*\([^,()]*,\s*\)", "√", t)
    t = re.sub(r"\bsqrt\s*\(\s*\)", "√", t)
    t = re.sub(r"\b(?:med|thin|thick|quad|wide)\b", " ", t)
    t = re.sub(r"\\([\/\[\]\(\)\{\}])", r"\1", t)
    for k, v in _SIMBOL_TYPST_KE_TEKS:
        t = re.sub(r"(?<![A-Za-z0-9_.])" + re.escape(k) + r"(?![A-Za-z0-9_])", v, t)
    pola_bungkus = re.compile(r"\b(bold|italic|upright|lr|abs|norm|sqrt)\(")
    for _ in range(16):
        m = pola_bungkus.search(t)
        if not m:
            break
        fn = m.group(1)
        i = m.end()
        depth = 1
        while i < len(t) and depth > 0:
            if t[i] == "(":
                depth += 1
            elif t[i] == ")":
                depth -= 1
            i += 1
        if depth != 0:
            t = t[:m.start()] + ("√(" if fn == "sqrt" else "") + t[m.end():]
        else:
            isi = t[m.end() : i - 1].strip()
            ganti = f"√({isi})" if fn == "sqrt" else isi
            t = t[:m.start()] + ganti + t[i:]
    t = re.sub(r"\s*,\s*", ", ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        t = "[persamaan]"
    return _escape_typst_teks_fallback(t)


def _validasi_math_typst(body, workdir, laporan=None):
    """Uji ekspresi math di ``body`` memakai Typst; ekspresi yang gagal dikompilasi
    otomatis dialihkan ke teks miring (italic) agar dokumen tetap bisa dirender."""
    if not body:
        return body

    def _ganti_raw_tex(m):
        pm_pfx = m.group(1) or ""
        isi_tex = m.group(2).strip()
        pe_sfx = m.group(3) or ""
        teks_aman = _escape_typst_teks_fallback(re.sub(r"\s+", " ", isi_tex))
        if laporan is not None:
            laporan["peringatan"].append(
                "Persamaan gagal dikompilasi Pandoc dan dialihkan ke teks miring (italic): {}".format(isi_tex[:80])
            )
        return f'#rumus-teks[{pm_pfx}#text(style: "italic")[{teks_aman}]{pe_sfx}]'

    body = re.sub(
        r'(?m)^(#pm\(\d+\);)?\\\$\\\$([^\n]*\\[^\n]*)\\\$\\\$(#pe\(\d+\))?\s*$',
        _ganti_raw_tex,
        body,
    )

    spans = _cari_span_math_typst(body)
    if not spans:
        return body
    gagal = _uji_math_typst([body[s:e] for s, e, _, _ in spans], workdir)
    if not gagal:
        return body

    re_sebelum_nomor = re.compile(r'(#pm\(\d+\);)?#rumus-nomor\("([^"]+)"\)\[$')
    re_sesudah_nomor = re.compile(r'^\]\s*(#pe\(\d+\))?')
    re_sebelum_pm = re.compile(r'^[ \t]*(#pm\(\d+\);)?$')
    re_sesudah_pe = re.compile(r'^[ \t]*(#pe\(\d+\))?[ \t]*$')

    catat = set()
    for start, end, inner, is_display in reversed(spans):
        expr = body[start:end]
        if expr not in gagal:
            continue
        teks_aman = _math_typst_ke_teks_italic(inner)
        if expr not in catat and laporan is not None:
            catat.add(expr)
            laporan["peringatan"].append(
                "Persamaan gagal dikompilasi Typst dan dialihkan ke teks miring (italic): {}".format(
                    re.sub(r"\s+", " ", inner.strip())[:80]
                )
            )
        # Kasus A: #rumus-nomor("(n)")[$ ... $]
        awal_baris = body.rfind("\n", 0, start) + 1
        akhir_baris = body.find("\n", end)
        if akhir_baris == -1:
            akhir_baris = len(body)
        m_pre_nom = re_sebelum_nomor.search(body[awal_baris:start])
        m_post_nom = re_sesudah_nomor.match(body[end:akhir_baris])
        if m_pre_nom and m_post_nom and body[awal_baris : awal_baris + m_pre_nom.start()].strip() == "" \
                and body[end + m_post_nom.end() : akhir_baris].strip() == "":
            pm_pfx = m_pre_nom.group(1) or ""
            nom = m_pre_nom.group(2)
            pe_sfx = m_post_nom.group(1) or ""
            rep = f'#rumus-teks[{pm_pfx}#text(style: "italic")[{teks_aman}]#h(1fr);#text(style: "normal")[{nom}]{pe_sfx}]'
            body = body[:awal_baris] + rep + body[akhir_baris:]
            continue
        # Kasus B: rumus display berdiri sendiri pada satu baris
        if is_display:
            m_pm = re_sebelum_pm.match(body[awal_baris:start])
            m_pe = re_sesudah_pe.match(body[end:akhir_baris])
            if m_pm and m_pe:
                pm_pfx = m_pm.group(1) or ""
                pe_sfx = m_pe.group(1) or ""
                rep = f'#rumus-teks[{pm_pfx}#text(style: "italic")[{teks_aman}]{pe_sfx}]'
                body = body[:awal_baris] + rep + body[akhir_baris:]
                continue
        # Kasus C: rumus inline / di dalam sel tabel
        body = body[:start] + f'#text(style: "italic")[{teks_aman}]' + body[end:]
    return body


RE_PANEL = re.compile(r"\(?([a-hA-H]|[ivx]{1,3})\)\.?")


def label_panel(t):
    """FIX-PANEL-LABEL: paragraf yang hanya berisi label panel gambar, mis. "(a)", "(b) (c)",
    "a) Isometric view   b) Plan view". Hasil: daftar label, atau None."""
    t = re.sub(r"\s+", " ", t.replace("\xa0", " ")).strip()
    if not t or len(t) > 90 or not RE_PANEL.match(t) or t.endswith((".", ",", ";", ":")) and len(t) > 4:
        return None
    awal = [m.start() for m in RE_PANEL.finditer(t)
            if m.start() == 0 or t[m.start() - 1] == " "]
    if not awal or awal[0] != 0:
        return None
    # FIX-LABEL-PANEL-LIST: satu label dengan teks panjang, mis. "(a) Division of authority
    # subdomain", adalah butir daftar -- bukan label panel gambar. Label panel tunggal hanya
    # untuk teks pendek ("(a)", "a) Plan view"); deskripsi panjang berarti daftar.
    if len(awal) < 2 and len(t) > 20:
        return None
    bagian = [t[a:b].strip() for a, b in zip(awal, awal[1:] + [len(t)])]
    if any(len(x) > 40 for x in bagian):
        return None
    return bagian


RE_KUTIP_BUKA = re.compile(r'^[“"„«]')
RE_KUTIP_TUTUP = re.compile(r'[”"»]')
RE_CATATAN_AWAL = re.compile(r"^(?:(?:Notes?|Source|Sources|Sumber|Catatan|Keterangan)\s*[\.:]|\*+\s*\S)", re.I)
RE_REF_AWAL = re.compile(r"^[A-Z][A-Za-z'\-]+,\s+[A-Z]\..*\(\d{4}[a-z]?\)")
RE_ATRIBUSI_KURUNG = re.compile(
    r"\(\s*(?:"
    r"(?:key\s+)?(?:informant|informan|participant|partisipan|respondent|responden|interviewee|narasumber|subject|subjek|patient|pasien|caregiver|family|keluarga|volunteer|kader|nurse|perawat|doctor|dokter|midwife|bidan|teacher|guru|student|siswa|mahasiswa|official|staff|staf)\b[^)]{0,45}"
    r"|[A-Z]{1,3}\s*\d{1,2}[a-z]?\s*[,;:\-–—]\s*(?:interview|wawancara|informant|informan|participant|partisipan|respondent|responden|fgd|key\s+informant)\b[^)]{0,35}"
    r")\)\s*\.?$",
    re.I,
)
RE_ATRIBUSI_VERBA = re.compile(
    r"^[\s,;:\-–—\.]*(?:"
    r"(?:as\s+)?(?:stated|said|explained|noted|expressed|recalled|remarked|added|emphasized|reported|shared|replied|answered|told|mentioned|described|commented|observed|asserted|continued|concluded)\s+(?:by\s+)?(?:the\s+)?(?:(?:key\s+)?(?:informant|informan|participant|partisipan|respondent|responden|interviewee|narasumber|family\s+member|mother|father|nurse|doctor|midwife|official|teacher|student|patient|volunteer|staff|speaker)|[A-Z]{1,3}\d{1,2}[a-z]?\b)"
    r"|(?:ungkap|ujar|kata|tutur|jelas|papar|tambah|sebut|tegas|sambung|jawab|cerita)\s+(?:dari\s+)?(?:(?:informan|partisipan|responden|narasumber|ibu|bapak|pasien|keluarga|perawat|dokter|bidan|guru|siswa|mahasiswa)|[A-Z]{1,3}\d{1,2}[a-z]?\b)"
    r")",
    re.I,
)


def _statistik_emph(inl, in_emph=False):
    """Hitung (huruf_miring, total_huruf) alfanumerik secara rekursif pada inline Pandoc."""
    e_ch, tot_ch = 0, 0
    for x in inl or []:
        xt = x.get("t")
        xc = x.get("c")
        if xt == "Str":
            n = len(re.sub(r"[^\w]", "", xc))
            tot_ch += n
            if in_emph:
                e_ch += n
        elif xt == "Emph":
            a, b = _statistik_emph(xc, True)
            e_ch += a
            tot_ch += b
        elif xt == "Quoted" and isinstance(xc, list) and len(xc) >= 2:
            a, b = _statistik_emph(xc[1], in_emph)
            e_ch += a
            tot_ch += b
        elif xt in ("Strong", "Underline", "Strikeout", "Superscript", "Subscript", "SmallCaps") and isinstance(xc, list):
            a, b = _statistik_emph(xc, in_emph)
            e_ch += a
            tot_ch += b
        elif xt in ("Span", "Link") and isinstance(xc, list) and len(xc) >= 2:
            a, b = _statistik_emph(xc[1], in_emph)
            e_ch += a
            tot_ch += b
    return e_ch, tot_ch


def _diawali_emph(inl, in_emph=False):
    """True bila token isi terlihat pertama (di luar tanda kutip/spasi pembuka) berada di dalam Emph."""
    for x in inl or []:
        xt = x.get("t")
        xc = x.get("c")
        if xt in ("Space", "SoftBreak", "LineBreak"):
            continue
        if xt == "Str":
            if re.fullmatch(r'[\s“”"„«»\'‘’\(\[\-–—]+', xc or ""):
                continue
            return in_emph
        if xt == "Emph":
            res = _diawali_emph(xc, True)
            if res is not None:
                return res
        elif xt == "Quoted" and isinstance(xc, list) and len(xc) >= 2:
            res = _diawali_emph(xc[1], in_emph)
            if res is not None:
                return res
        elif xt in ("Strong", "Underline", "Strikeout", "Superscript", "Subscript", "SmallCaps") and isinstance(xc, list):
            res = _diawali_emph(xc, in_emph)
            if res is not None:
                return res
        elif xt in ("Span", "Link") and isinstance(xc, list) and len(xc) >= 2:
            res = _diawali_emph(xc[1], in_emph)
            if res is not None:
                return res
        else:
            return in_emph
    return None


def _lepas_emph(inl):
    """Lepas bungkus Emph secara rekursif agar #wawancara[...] bersih di Typst."""
    out = []
    for x in inl or []:
        xt = x.get("t")
        xc = x.get("c")
        if xt == "Emph":
            out.extend(_lepas_emph(xc))
        elif xt == "Quoted" and isinstance(xc, list) and len(xc) >= 2:
            out.append({"t": "Quoted", "c": [xc[0], _lepas_emph(xc[1])]})
        elif xt in ("Strong", "Underline", "Strikeout", "Superscript", "Subscript", "SmallCaps") and isinstance(xc, list):
            out.append({"t": xt, "c": _lepas_emph(xc)})
        elif xt == "Span" and isinstance(xc, list) and len(xc) >= 2:
            out.append({"t": "Span", "c": [xc[0], _lepas_emph(xc[1])]})
        else:
            out.append(x)
    return out


def is_wawancara(inl):
    """Deteksi paragraf transkrip wawancara (kutipan miring + opsional atribusi informan)."""
    t = stringify(inl).strip()
    if not t:
        return False
    if is_hipotesis(t) or is_caption(t) or is_caption_lemah(t):
        return False
    if RE_CATATAN_AWAL.match(t) or RE_REF_AWAL.match(t):
        return False
    if only_wrapped(inl, "Emph") and RE_KUTIP_BUKA.match(t):
        return True
    ec, tc = _statistik_emph(inl)
    if tc == 0:
        return False
    ratio = ec / tc
    starts_emph = bool(_diawali_emph(inl))
    if RE_KUTIP_BUKA.match(t) and starts_emph:
        closes = [m.start() for m in RE_KUTIP_TUTUP.finditer(t) if m.start() > 0]
        if closes:
            last_q = closes[-1]
            tail = t[last_q + 1:].strip()
            quoted_alnum = len(re.sub(r"[^\w]", "", t[1:last_q]))
            explicit_attr = bool(tail and (RE_ATRIBUSI_KURUNG.search(tail) or RE_ATRIBUSI_VERBA.match(tail)))
            tail_ok = (
                not tail
                or (re.fullmatch(r"[\.,;:\-–—\)]+", tail) is not None)
                or explicit_attr
                or (len(tail) <= 75 and len(tail.split()) <= 10 and not re.search(r"[.!?]\s+[A-Z]", tail))
            )
            if tail_ok and quoted_alnum >= 12:
                if ratio >= 0.65 or (ratio >= 0.45 and explicit_attr):
                    return True
    if starts_emph and ratio >= 0.75 and len(t) >= 60:
        if RE_ATRIBUSI_KURUNG.search(t):
            return True
        closes = [m.start() for m in RE_KUTIP_TUTUP.finditer(t) if m.start() >= 20]
        if closes:
            tail = t[closes[-1] + 1:].strip()
            if tail and (RE_ATRIBUSI_KURUNG.search(tail) or RE_ATRIBUSI_VERBA.match(tail)):
                return True
    return False


# FIX-HIPOTESIS: deteksi paragraf hipotesis ("H1: ...", "H1. ...", "H1a: ...", "H0: ...", "Ha: ...",
# "H1 – ...", "Hypothesis 1: ...", "Hipotesis 1: ..."). Wajib ada pemisah eksplisit agar kalimat
# narasi seperti "H1 was supported..." atau rentang "H1 - H5 were tested..." tidak ikut terformat.
RE_HIPOTESIS = re.compile(
    r"^(H(?:\d{1,2}[a-z]?|a))\s*(?:([:\.])\s+(?=\S)|([\-–—])\s+(?!H\d)(?=\S))"
)
RE_HIPOTESIS_KATA = re.compile(
    r"^(?:Hypothesis|Hipotesis)\s+(?:\d{1,2}[a-z]?|0|a)\s*[:\.\-–—]\s+(?=\S)",
    re.I,
)


def is_hipotesis(teks):
    """True bila teks paragraf diawali label/frasa hipotesis berpemisah eksplisit."""
    t = (teks or "").strip()
    return bool(RE_HIPOTESIS.match(t) or RE_HIPOTESIS_KATA.match(t))


# ======================================================================
#  Metadata halaman 1
# ======================================================================
def sentence_case(text):
    """Sama dengan _to_sentence_case Scribus, tetapi singkatan KAPITAL dipertahankan."""
    keluar = []
    for i, bag in enumerate(re.split(r"(:\s*)", text)):
        if re.match(r":\s*", bag):
            keluar.append(bag)
            continue
        kata = bag.split(" ")
        hasil = []
        for j, w in enumerate(kata):
            if len(w) > 1 and w.isupper():
                hasil.append(w)                       # ESG, SLR, ASEAN …
            elif j == 0:
                hasil.append(w[:1].upper() + w[1:].lower())
            else:
                hasil.append(w.lower())
        keluar.append(" ".join(hasil))
    return "".join(keluar)


def _kapital_sub_kata_kunci(sub, wajib_kapital):
    if not sub:
        return ""
    m = re.match(r"^([(\[\"'‘“]*)(.*?)([)\],.;:\"'”’!?]*)$", sub)
    awal, inti, akhir = m.groups() if m else ("", sub, "")
    if not inti:
        return sub
    huruf = [c for c in inti if c.isalpha()]
    if not huruf:
        return sub
    if len(huruf) >= 2 and all(c.isupper() for c in huruf):
        return awal + inti + akhir
    if any(c.isupper() for c in inti[1:]):
        return awal + inti + akhir
    if wajib_kapital:
        return awal + inti[:1].upper() + inti[1:].lower() + akhir
    return awal + inti.lower() + akhir


def sentence_case_kata_kunci(teks):
    t = re.sub(r"\s+", " ", str(teks or "").strip())
    if not t:
        return ""
    kata = t.split(" ")
    hasil = []
    for i, token in enumerate(kata):
        parts = re.split(r"([\-–/])", token)
        sub_indices = [idx for idx in range(0, len(parts), 2) if parts[idx]]
        pos_sub = {idx: s_i for s_i, idx in enumerate(sub_indices)}
        out_parts = []
        for idx, p in enumerate(parts):
            if idx % 2 == 1:
                out_parts.append(p)
            elif not p:
                out_parts.append(p)
            else:
                s_i = pos_sub[idx]
                wajib_sub = (i == 0 and s_i == 0)
                out_parts.append(_kapital_sub_kata_kunci(p, wajib_sub))
        hasil.append("".join(out_parts))
    return " ".join(hasil)


def format_kata_kunci(daftar):
    return [sentence_case_kata_kunci(x) for x in (daftar or []) if str(x or "").strip()]


def apa_penulis(nama_list):
    hasil = []
    for n in nama_list:
        bag = n.split()
        if len(bag) == 1:
            hasil.append(bag[0])
            continue
        inisial = []
        for p in bag[:-1]:
            if "-" in p:
                inisial.append("-".join(s[0].upper() + "." for s in p.split("-") if s))
            else:
                inisial.append(p[0].upper() + ".")
        hasil.append("{}, {}".format(bag[-1], " ".join(inisial)))
    if not hasil:
        return "Author"
    if len(hasil) == 1:
        return hasil[0]
    return "{}, & {}".format(", ".join(hasil[:-1]), hasil[-1])


def header_penulis(nama_list):
    akhir = [n.split()[-1] for n in nama_list if n.split()]
    if not akhir:
        return "Author"
    if len(akhir) == 1:
        return akhir[0]
    if len(akhir) == 2:
        return "{} & {}".format(akhir[0], akhir[1])
    return "{} et al.".format(akhir[0])


def urai_penulis(inl):
    """Baris penulis: nama (Strong/Str) + nomor afiliasi (Superscript)."""
    potongan = []          # (teks, is_super)
    def jalan(xs, sup=False):
        for x in xs:
            t = x.get("t")
            if t == "Superscript":
                potongan.append((stringify(x["c"]), True))
            elif t in ("Strong", "Emph", "Span"):
                jalan(x["c"] if t != "Span" else x["c"][1], sup)
            else:
                potongan.append((stringify(x), False))
    jalan(inl)
    penulis, nama, tanda = [], "", ""
    def simpan():
        n = re.sub(r"[\d\*†‡¹²³⁴⁵⁶⁷⁸⁹⁰]+", "", nama).strip(" ,&")
        if n:
            penulis.append({"nama": n, "afiliasi": tanda.replace("*", "").strip(","),
                            "korespondensi": "*" in tanda})
    for teks, sup in potongan:
        if sup:
            tanda += teks
            continue
        # FIX-PENULIS-SUPERSKRIP: pemisah koma kadang ikut superskrip ("Anangkota^1,^ Billy ...") ->
        # teks nama sesudah nomor superskrip memulai penulis baru
        if tanda and nama.strip() and re.match(r"^\s*[A-Za-z\u00C0-\u024F]", teks):
            simpan()
            nama, tanda = "", ""
        bagian = re.split(r"\s*(?:,|;|&|\band\b)\s*", teks)
        for k, b in enumerate(bagian):
            if k > 0:
                simpan()
                nama, tanda = "", ""
            m = re.match(r"^(.*?)([\d\*]+)$", b)       # nomor ditulis tanpa superscript
            if m and m.group(1).strip():
                nama += m.group(1)
                tanda += m.group(2)
            else:
                nama += b
    simpan()
    return penulis


RE_INSTITUSI = re.compile(r"univ|institut|college|school|facult|fakultas|department|departemen|jurusan|"
                         r"program|stud(?:y|i)|politekni|polytechnic|acad|akademi|sekolah|hospital|rumah sakit|"
                         r"ministry|kementerian|cent(?:er|re)|laborator|research|badan|lembaga|@|abstra|"
                         r"received|keywords?|kata kunci|corresponding|street|jalan|jl\.", re.I)


def _teks_super(inl):
    hasil = []
    for x in inl or []:
        if x.get("t") == "Superscript":
            hasil.append(stringify(x["c"]))
        elif x.get("t") in ("Strong", "Emph", "Underline"):
            hasil += _teks_super(x["c"])
        elif x.get("t") == "Span":
            hasil += _teks_super(x["c"][1])
    return hasil


def _daftar_nama(t):
    """True bila teks (tanpa nomor) berupa daftar nama orang: tiap bagian 1-7 kata berhuruf kapital."""
    t = re.sub(r"[\d\*†‡¹²³⁴⁵⁶⁷⁸⁹⁰]+", " ", t)
    bagian = [b.strip() for b in re.split(r"\s*(?:,|;|&|\band\b|\bdan\b)\s*", t) if b.strip()]
    if not bagian:
        return False
    for b in bagian:
        kata = b.split()
        if not 1 <= len(kata) <= 7 or b.endswith(":"):
            return False
        if sum(1 for w in kata if w[:1].isupper()) < max(1, len(kata) - 1):
            return False
    return True


def baris_penulis(b, t, berikut=""):
    """FIX-DEPAN-TERPECAH: paragraf berisi daftar nama penulis tanpa kata institusi: bernomor
    superskrip (atau angka/bintang menempel di nama), atau tanpa nomor bila berisi >= 2 nama, atau
    satu nama yang langsung diikuti baris institusi/email."""
    if not t or len(t) > 400 or RE_INSTITUSI.search(t) or not _daftar_nama(t):
        return False
    inl = inlines_of(b) or []
    if any(re.search(r"[\d\*†‡]", s) for s in _teks_super(inl)) or \
            re.search(r"[A-Za-z][\d\*]+(?:\s*,|\s*$)", t):
        return True
    nama = [x for x in re.split(r"\s*(?:,|;|&|\band\b|\bdan\b)\s*", t) if x.strip()]
    return len(nama) >= 2 or bool(berikut and RE_INSTITUSI.search(berikut))


def lanjutan_penulis(b, t, sebelumnya=""):
    """Paragraf lanjutan baris penulis (nama yang terpotong Enter ke baris berikutnya)."""
    if not t or RE_INSTITUSI.search(t) or not _daftar_nama(t):
        return False
    return baris_penulis(b, t) or bool(re.search(r"(?:,|;|&|\band|\bdan)\s*$", sebelumnya.strip()))


RE_ABSTRAK_STRUKTUR = (r"^(Purpose|Objectives?|Aims?|Background|Introduction|Context|Tujuan|Latar\s+belakang)"
                       r"(\s+(of\s+the\s+study|and\s+\w+))?\s*:")


def _stringify_abstrak(x):
    """Seperti stringify(), namun mempertahankan LineBreak (Shift+Enter) sebagai '\\n'."""
    if isinstance(x, list):
        return "".join(_stringify_abstrak(i) for i in x)
    if not isinstance(x, dict):
        return ""
    t = x.get("t")
    c = x.get("c")
    if t == "Str":
        return c
    if t in ("Space", "SoftBreak"):
        return " "
    if t == "LineBreak":
        return "\n"
    if t == "Math":
        return c[1]
    if t in ("Code", "RawInline"):
        return c[1]
    if t in ("Image", "Link"):
        return _stringify_abstrak(c[1])
    if t == "Quoted":
        return '"' + _stringify_abstrak(c[1]) + '"'
    if t in ("Cite", "Span"):
        return _stringify_abstrak(c[1])
    if t in ("Note",):
        return ""
    if isinstance(c, list):
        return _stringify_abstrak(c[-1] if t in ("Strong", "Emph", "Underline", "Strikeout",
                                                 "Superscript", "Subscript", "SmallCaps") else c)
    return ""


def _teks_blok_abstrak(b):
    inl = inlines_of(b) or (b["c"][2] if b.get("t") == "Header" else [])
    teks = _stringify_abstrak(inl)
    return re.sub(r"[ \t]*\n[ \t]*", "\n", teks).strip()


def urai_depan(blocks):
    """Kembalikan (meta, indeks_awal_isi). Mengikuti mesin-status word_to_json.py."""
    meta = {"judul": "", "penulis": [], "afiliasi": [], "email": "", "riwayat": {},
            "abstrak": "", "kata_kunci": []}
    # FIX-DEPAN-HEADING: paragraf bagian depan yang diberi gaya Heading oleh penulis (mis. abstrak
    # bergaya Heading 1) tetap dibaca teksnya
    teks_blok = [(i, b, stringify(inlines_of(b) or (b["c"][2] if b.get("t") == "Header" else [])))
                 for i, b in enumerate(blocks)]
    isi = [(i, b, t.strip()) for i, b, t in teks_blok if t.strip()]
    if not isi:
        return meta, 0
    # FIX-DEPAN-TERPECAH: judul boleh terdiri dari beberapa paragraf (judul + anak judul, atau judul
    # yang di-Enter) dan baris penulis boleh terpecah ke beberapa paragraf. Baris penulis dikenali dari
    # cirinya (nama + nomor superskrip, tanpa kata institusi); semua paragraf sebelumnya = judul.
    a_pen = None
    for k in range(1, min(len(isi), 7)):
        if isi[k - 1][2].rstrip().endswith(":"):
            continue                                   # sesudah "Judul:" = anak judul
        if baris_penulis(isi[k][1], isi[k][2], isi[k + 1][2] if k + 1 < len(isi) else ""):
            a_pen = k
            break
    if a_pen is not None:
        meta["judul"] = re.sub(r"\s+", " ", " ".join(x[2] for x in isi[:a_pen])).strip()
        b_pen = a_pen + 1
        while b_pen < len(isi) and b_pen - a_pen < 4 and \
                lanjutan_penulis(isi[b_pen][1], isi[b_pen][2], isi[b_pen - 1][2]):
            b_pen += 1
        inl_pen = []
        for x in isi[a_pen:b_pen]:
            if inl_pen:
                inl_pen.append({"t": "Space"})
            inl_pen.extend(inlines_of(x[1]) or [])
        meta["penulis"] = urai_penulis(inl_pen)
        pos = b_pen
    else:
        meta["judul"] = isi[0][2]
        pos = 1
        if len(isi) > 1 and "univ" not in isi[1][2].lower() and "abstract" not in isi[1][2].lower():
            meta["penulis"] = urai_penulis(inlines_of(isi[1][1]) or [])
            pos = 2
    mode, abstrak = "afiliasi", []
    for k in range(pos, len(isi)):
        i, b, t = isi[k]
        if t.lower() in SAMPAH:
            continue
        # FIX-KATA-KUNCI-VARIAN: Keywords / Key words / Keyword / Kata kunci / Kata-kata kunci;
        # bila label berdiri sendiri, kata kunci diambil dari paragraf berikutnya.
        POLA_KK = r"^(key[\s\-]*words?|kata[\s\-]*(?:kata[\s\-]*)?kunci)\b[\s:\.\-–—]*"
        if re.match(POLA_KK, t, re.I):
            kw = re.sub(POLA_KK, "", t, flags=re.I)
            return_index = i + 1
            if not kw.strip() and k + 1 < len(isi):
                kw, return_index = isi[k + 1][2], isi[k + 1][0] + 1
            meta["kata_kunci"] = [x.strip().rstrip(".") for x in re.split(r"[;,]", kw) if x.strip()]
            meta["abstrak"] = "\n\n".join(abstrak)
            return meta, return_index
        if is_header(t, ketat=True):
            meta["abstrak"] = "\n\n".join(abstrak)
            return meta, i
        # FIX-ABSTRAK-BARIS: "Abstract"/"ABSTRAK" di baris sendiri (tanpa titik dua) juga penanda abstrak
        m_abs = re.search(r"(Abstract|Abstrak)\s*[:\.]", t, re.I) or \
            re.fullmatch(r"(Abstract|Abstrak)\s*[:\.]?", t, re.I)
        # FIX-ABSTRAK-TERSTRUKTUR: abstrak tanpa judul "Abstract" yang langsung dimulai dengan
        # sub-judul terstruktur ("Purpose:", "Background:", "Objectives:", "Tujuan:", ...)
        if mode == "afiliasi" and not m_abs and re.match(RE_ABSTRAK_STRUKTUR, t):
            t_abs = _teks_blok_abstrak(b)
            if t_abs:
                abstrak.append(t_abs)
            mode = "abstrak"
            continue
        if mode == "afiliasi" and m_abs:
            t_abs = _teks_blok_abstrak(b)
            m_abs2 = re.search(r"(Abstract|Abstrak)\s*[:\.]", t_abs, re.I) or \
                re.fullmatch(r"(Abstract|Abstrak)\s*[:\.]?", t_abs, re.I)
            sisa = t_abs[m_abs2.end():].strip() if m_abs2 else t[m_abs.end():].strip()
            if sisa:
                abstrak.append(sisa)
            mode = "abstrak"
            continue
        if mode == "abstrak":
            t_abs = _teks_blok_abstrak(b)
            abstrak.append(re.sub(r"^(Abstract|Abstrak)\s*[:\.]?\s*", "", t_abs, flags=re.I))
            continue
        # mode afiliasi: afiliasi / email / riwayat
        m_hist = re.search(r"Received\s*:", t, re.I)
        if m_hist:
            h = t[m_hist.start():]
            for kunci, pola in (("diterima", r"Received\s*:\s*([^;]+)"),
                                ("disetujui", r"Accepted\s*:\s*([^;]+)"),
                                ("terbit", r"(?:Online\s+)?Published\s*:\s*([^;]+)")):
                mm = re.search(pola, h, re.I)
                if mm:
                    meta["riwayat"][kunci] = mm.group(1).strip().rstrip(".")
            continue
        m_mail = re.search(r"[\w\.\-]+@[\w\.\-]+\.\w+", t)
        if m_mail and re.search(r"corresponding|e-?mail", t, re.I):
            meta["email"] = m_mail.group(0)
            continue
        # FIX-NOMOR-AFILIASI: nomor afiliasi ("1Postgraduate ...", "2 Master ...") disimpan
        m_no = re.match(r"^\s*(\d{1,2}|[a-e])(?=\s|[A-Z])\s*", t)
        meta.setdefault("afiliasi_nomor", []).append(m_no.group(1) if m_no else "")
        meta["afiliasi"].append(re.sub(r"^[\d\*]+\s*", "", t).replace("*", "").strip())
    meta["abstrak"] = "\n\n".join(abstrak)
    return meta, len(blocks)


# ======================================================================
#  Transformasi isi
# ======================================================================
def penanda_daftar(gaya, nomor):
    if gaya == "LowerAlpha":
        return chr(96 + nomor) + "."
    if gaya == "UpperAlpha":
        return chr(64 + nomor) + "."
    if gaya in ("LowerRoman", "UpperRoman"):
        nilai = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                 (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
        r, n = "", nomor
        for v, s in nilai:
            while n >= v:
                r += s
                n -= v
        return (r.lower() if gaya == "LowerRoman" else r) + "."
    return str(nomor) + "."


def gabung_inline_item(item_blocks):
    out = []
    for b in item_blocks:
        inl = inlines_of(b)
        if inl is None:
            continue
        if out:
            out.append({"t": "Space"})
        out.extend(inl)
    return out


def ganti_emf(path):
    """FIX-EMF: jalur gambar EMF/WMF -> PNG hasil ubah_emf."""
    return re.sub(r"\.(?:emf|wmf)$", ".png", path, flags=re.I)


def bagian_gambar(img, workdir):
    """(jalur, lebar pt, tinggi pt) satu elemen Image pandoc; tinggi dari atribut Word, atau dari
    rasio piksel bila tidak ada."""
    attr = dict(img["c"][0][2])
    path = img["c"][2][0]
    w = ukuran_ke_pt(attr.get("width", "")) or 0.0
    h = ukuran_ke_pt(attr.get("height", "")) or 0.0
    if w and not h:
        try:
            from PIL import Image
            with Image.open(os.path.join(workdir, ganti_emf(path))) as im:
                h = w * im.size[1] / float(im.size[0])
        except Exception:
            h = w * 0.6
    return path, w, h


def font_label_panel(ukuran_px):
    """FIX-PANEL-LABEL: font serif untuk label panel (a)/(b) yang digambar ke PNG gabungan."""
    from PIL import ImageFont
    calon = []
    for d in (os.path.join(BASE, "fonts"), "/usr/share/fonts", "C:/Windows/Fonts"):
        if os.path.isdir(d):
            for akar, _, berkas in os.walk(d):
                for b in berkas:
                    if b.lower() in ("times.ttf", "liberationserif-regular.ttf", "dejavuserif.ttf"):
                        calon.append((("times.ttf", "liberationserif-regular.ttf", "dejavuserif.ttf")
                                      .index(b.lower()), os.path.join(akar, b)))
    for _, f in sorted(calon):
        try:
            return ImageFont.truetype(f, ukuran_px)
        except Exception:
            pass
    try:
        return ImageFont.load_default(ukuran_px)
    except TypeError:
        return ImageFont.load_default()


def susun_gambar(baris, workdir, nomor, label_baris=None, slot_pt=None):
    """FIX-GAMBAR-GABUNG: gabungkan beberapa gambar menjadi satu PNG 300 dpi sesuai ukuran
    tampil di Word: tiap baris = gambar berdampingan (jarak 6 pt), baris-baris ditumpuk
    (jarak 4 pt) dan diletakkan di tengah. Hasil: jalur relatif terhadap workdir.
    FIX-PANEL-LABEL: label_baris {indeks baris: ["(a)", "(b)"]} digambar di bawah baris itu
    (satu label per gambar bila jumlahnya sama, selain itu satu baris di tengah); ukurannya
    dihitung agar tampil +-9.5 pt setelah gambar diskalakan ke lebar slot_pt."""
    from PIL import Image, ImageDraw
    label_baris = label_baris or {}
    px = lambda pt: max(1, int(round(pt * 300 / 72.0)))
    lebar = max(sum(w for _, w, _ in r) + 6.0 * (len(r) - 1) for r in baris)
    fs = 9.5 * (lebar / slot_pt if slot_pt else 1.0)
    fs = min(max(fs, 7.0), 24.0)
    t_lbl = fs * 1.35
    tinggi = sum(max(h for _, _, h in r) for r in baris) + 4.0 * (len(baris) - 1) + \
        sum(t_lbl for k in range(len(baris)) if label_baris.get(k))
    kanvas = Image.new("RGB", (px(lebar), px(tinggi)), "white")
    pena = ImageDraw.Draw(kanvas)
    font = font_label_panel(px(fs)) if label_baris else None

    def tulis(teks, x_tengah, y_atas):
        try:
            l, t, r_, b = pena.textbbox((0, 0), teks, font=font)
        except AttributeError:
            (r_, b), l, t = pena.textsize(teks, font=font), 0, 0
        pena.text((px(x_tengah) - (r_ - l) / 2 - l, px(y_atas) + (px(t_lbl) - (b - t)) / 2 - t),
                  teks, fill="black", font=font)
    y = 0.0
    for k, r in enumerate(baris):
        lebar_r = sum(w for _, w, _ in r) + 6.0 * (len(r) - 1)
        x = (lebar - lebar_r) / 2
        tinggi_r = max(h for _, _, h in r)
        pusat = []
        for path, w, h in r:
            with Image.open(os.path.join(workdir, ganti_emf(path))) as im:
                im = im.convert("RGBA")
                lapis = Image.new("RGBA", im.size, "white")
                lapis.alpha_composite(im)
                kanvas.paste(lapis.convert("RGB").resize((px(w), px(h)), Image.LANCZOS),
                             (px(x), px(y + (tinggi_r - h) / 2)))
            pusat.append(x + w / 2)
            x += w + 6.0
        y += tinggi_r
        lbl = label_baris.get(k)
        if lbl:
            if len(lbl) == len(r):
                for teks, xc in zip(lbl, pusat):
                    tulis(teks, xc, y)
            else:
                tulis("   ".join(lbl), lebar / 2, y)
            y += t_lbl
        y += 4.0
    keluar = os.path.join("media", "gabung_{}.png".format(nomor))
    kanvas.save(os.path.join(workdir, keluar), dpi=(300, 300))
    return keluar


TANPA_INDENT = set()      # FIX-INDENT-LANJUTAN: awalan teks paragraf Word tanpa indent baris pertama


def kunci_paragraf(teks):
    return re.sub(r"[^a-z0-9]", "", teks.lower())[:60]


def baca_indent_word(docx):
    """FIX-INDENT-LANJUTAN: awalan teks (kunci_paragraf) semua paragraf docx yang TIDAK memiliki
    indent baris pertama (w:ind firstLine pada paragraf, atau pada style-nya bila tidak ada)."""
    import zipfile
    hasil = set()
    try:
        z = zipfile.ZipFile(docx)
        doc = z.read("word/document.xml").decode("utf-8")
        gaya = z.read("word/styles.xml").decode("utf-8")
    except Exception:
        return hasil
    ind_gaya = {}
    for m in re.finditer(r'<w:style [^>]*w:styleId="([^"]+)".*?</w:style>', gaya, flags=re.S):
        mi = re.search(r'<w:ind [^>]*w:firstLine="(\d+)"', m.group(0))
        ind_gaya[m.group(1)] = int(mi.group(1)) if mi else 0
    for p in re.findall(r"<w:p[ >].*?</w:p>", doc, flags=re.S):
        teks_w = "".join(re.findall(r"<w:t[^>]*>([^<]*)", p))
        teks_wm = "".join(re.findall(r"<(?:w|m):t[^>]*>([^<]*)", p))
        if not teks_wm.strip():
            continue
        ppr = re.search(r"<w:pPr>.*?</w:pPr>", p, flags=re.S)
        ppr = ppr.group(0) if ppr else ""
        mi = re.search(r"<w:ind [^>]*>", ppr)
        if mi and ("w:firstLine=" in mi.group(0) or "w:hanging=" in mi.group(0)):
            m2 = re.search(r'w:firstLine="(\d+)"', mi.group(0))
            indent = int(m2.group(1)) if m2 else 0
        else:
            ms = re.search(r'<w:pStyle w:val="([^"]+)"', ppr)
            indent = ind_gaya.get(ms.group(1) if ms else "Normal", ind_gaya.get("Normal", 0))
        if indent < 20:
            if teks_w.strip():
                hasil.add(kunci_paragraf(teks_w))
            if teks_wm.strip():
                hasil.add(kunci_paragraf(teks_wm))
    return hasil


def _buka_tabel_pembungkus(blk):
    """Buka tabel 1-sel pembungkus layout Word yang menyembunyikan tabel isi di dalamnya."""
    if not isinstance(blk, dict) or blk.get("t") != "Table":
        return None
    c = blk["c"]
    baris = list(c[3][1]) + [r for bd in c[4] for r in list(bd[2]) + list(bd[3])] + list(c[5][1])
    sel_isi = []
    for row in baris:
        for cell in row[1]:
            non_kosong = [x for x in cell[4] if x.get("t") not in ("Para", "Plain") or stringify(x).strip()]
            if non_kosong:
                sel_isi.append(non_kosong)
    if len(sel_isi) != 1:
        return None
    dalam_tabel = [x for x in sel_isi[0] if x.get("t") == "Table"]
    if len(dalam_tabel) != 1:
        return None
    inner = dalam_tabel[0]
    if c[1][1] and not inner["c"][1][1]:
        inner["c"][1][1] = c[1][1]
    return sel_isi[0]


def _tabel_rumus(blk):
    """Deteksi tabel layout Word berisi persamaan matematika (+ nomor "(n)" opsional).
    Mengembalikan daftar item {"jenis": "rumus", ...} bila seluruh baris hanya rumus, atau None."""
    if not isinstance(blk, dict) or blk.get("t") != "Table":
        return None
    c = blk["c"]
    ket_cap = stringify([x for b in (c[1][1] or []) for x in (inlines_of(b) or [])]).strip()
    if ket_cap:
        return None
    baris = list(c[3][1]) + [r for bd in c[4] for r in list(bd[2]) + list(bd[3])] + list(c[5][1])
    if not (1 <= len(baris) <= 20):
        return None

    def _teks_sel(inl):
        return re.sub(r"[\s\u00a0\u200b\ufeff]+", " ", stringify(inl)).strip()

    def _sel_rumus(inl):
        rb = rumus_bernomor(inl)
        if rb:
            return rb[0], rb[1]
        isi = [x for x in _ratakan_inl_rumus(inl)
               if x.get("t") not in ("Space", "SoftBreak", "LineBreak")
               and not (x.get("t") == "Str" and (
                   not re.sub(r"[\s\u00a0\u200b\ufeff]+", "", x["c"])
                   or x["c"].strip() in (",", ".", ";")))]
        math_nodes = [x for x in isi if x.get("t") == "Math"]
        if len(math_nodes) == 1 and len(isi) == 1:
            tex = re.sub(r"(?:\\[ ,;:!]|\\q?quad|~|\s)+$", "", math_nodes[0]["c"][1])
            if tex.strip():
                return tex, None
        return None

    hasil = []
    for row in baris:
        cells = row[1]
        if not (1 <= len(cells) <= 3):
            return None
        non_kosong = []
        for idx_col, cell in enumerate(cells):
            blks = cell[4]
            if any(not isinstance(b, dict) or b.get("t") not in ("Para", "Plain") for b in blks):
                return None
            inl_sel = [x for b in blks for x in (inlines_of(b) or []) if isinstance(x, dict)]
            if _teks_sel(inl_sel) or any(x.get("t") == "Math" for x in _ratakan_inl_rumus(inl_sel)):
                non_kosong.append((idx_col, inl_sel))
        if len(non_kosong) == 1:
            _, sel_inl = non_kosong[0]
            if not any(x.get("t") == "Math" for x in _ratakan_inl_rumus(sel_inl)):
                return None
            res = _sel_rumus(sel_inl)
            if not res:
                return None
            tex, nomor = res
            hasil.append({"jenis": "rumus", "tex": tex, "nomor": nomor, "inl": sel_inl})
        elif len(non_kosong) == 2:
            (ia, a), (ib, b_inl) = non_kosong
            polos_b = len(cells) == 3 and ia == 1 and ib == 2
            polos_a = len(cells) == 3 and ia == 0 and ib == 1
            na = _ekstrak_nomor_rumus(_teks_sel(a), izinkan_polos=polos_a)
            nb = _ekstrak_nomor_rumus(_teks_sel(b_inl), izinkan_polos=polos_b)
            if nb and not na:
                res = _sel_rumus(a)
                if not res or res[1] is not None:
                    return None
                hasil.append({"jenis": "rumus", "tex": res[0], "nomor": nb, "inl": a})
            elif na and not nb:
                res = _sel_rumus(b_inl)
                if not res or res[1] is not None:
                    return None
                hasil.append({"jenis": "rumus", "tex": res[0], "nomor": na, "inl": b_inl})
            else:
                return None
        else:
            return None
    return hasil if hasil else None


def ubah_isi(blocks, workdir, laporan, di_tempat=False):
    """Kembalikan daftar blok baru + statistik untuk QA."""
    # --- Tahap 1: daftar item berjenis ---
    # FIX-DIV-BUKA: paragraf yang dibungkus Div (kontrol konten/gaya khusus Word) diproses
    # seperti paragraf biasa
    def buka_div(bs):
        hasil = []
        for x in bs:
            if x.get("t") == "Div":
                hasil.extend(buka_div(x["c"][1]))
            elif x.get("t") == "Table":
                buka = _buka_tabel_pembungkus(x)
                if buka is not None:
                    hasil.extend(buka_div(buka))
                else:
                    hasil.append(x)
            else:
                hasil.append(x)
        return hasil

    # FIX-JUDUL-DALAM-PARAGRAF: judul yang diketik dalam paragraf lain lewat Shift+Enter
    # (mis. "...ucapan terima kasih.<br><br>**DECLARATION OF GENERATIVE AI ...**") dipisah
    # menjadi paragraf sendiri agar dikenali sebagai judul
    def segmen_judul(seg):
        isi = [x for x in seg if x.get("t") not in ("Space", "SoftBreak")]
        if not isi:
            return False
        teks = teks_judul(seg)
        tebal = all(x.get("t") == "Strong" for x in isi)
        kapital = teks == teks.upper()
        if is_header(teks, ketat=True) and (tebal or kapital):
            return True
        return tebal and judul_bagian_akhir(bersih_nomor(teks))

    def pecah_judul(bs):
        hasil = []
        for x in bs:
            if x.get("t") not in ("Para", "Plain") or not any(i.get("t") == "LineBreak" for i in x["c"]):
                hasil.append(x)
                continue
            segs = [[]]
            for i in x["c"]:
                if i.get("t") == "LineBreak":
                    segs.append([])
                else:
                    segs[-1].append(i)
            if not any(segmen_judul(s) for s in segs):
                hasil.append(x)
                continue
            kumpul = []

            def tutup():
                while kumpul and kumpul[-1].get("t") in ("LineBreak", "Space", "SoftBreak"):
                    kumpul.pop()
                while kumpul and kumpul[0].get("t") in ("LineBreak", "Space", "SoftBreak"):
                    kumpul.pop(0)
                if kumpul:
                    hasil.append({"t": x["t"], "c": list(kumpul)})
                kumpul.clear()
            for n, s in enumerate(segs):
                if segmen_judul(s):
                    tutup()
                    hasil.append({"t": "Para", "c": s})
                else:
                    if n and kumpul:
                        kumpul.append({"t": "LineBreak"})
                    kumpul.extend(s)
            tutup()
        return hasil
    blocks = pecah_judul(buka_div(blocks))
    items = []
    idx_tbl_word = 0
    di_ref_s1 = False
    for b in blocks:
        t = b.get("t")
        if t == "Table":
            cur_i_word = idx_tbl_word
            idx_tbl_word += 1
            eq_items = _tabel_rumus(b)
            if eq_items:
                items.extend(eq_items)
                continue
            # FIX-KET-TABEL-PANDOC: keterangan Word yang dikenali pandoc sebagai caption tabel
            # dijadikan item keterangan biasa (di atas tabel), caption pandoc dikosongkan.
            ket_pd = stringify([x for blk in (b["c"][1][1] or []) for x in (inlines_of(blk) or [])]).strip()
            if ket_pd and is_caption(ket_pd):
                inl_pd = [x for blk in b["c"][1][1] for x in (inlines_of(blk) or [])]
                items.append({"jenis": "ket", "teks": ket_pd, "inl": inl_pd})
                b["c"][1] = [None, []]
            items.append({"jenis": "tabel", "blok": b, "i_word": cur_i_word})
            continue
        if t == "Figure":
            # FIX-BLOK-FIGURE: blok Figure pandoc (gambar + keterangan Word yang dikenali pandoc)
            baris_f = [[bagian_gambar(x, workdir) for x in (inlines_of(blk) or []) if x.get("t") == "Image"]
                       for blk in b["c"][2]]
            baris_f = [r for r in baris_f if r]
            inl_f = [x for blk in (b["c"][1][1] or []) for x in (inlines_of(blk) or [])]
            if baris_f:
                items.append({"jenis": "gambar", "path": baris_f[0][0][0], "baris": baris_f, "ket": None,
                              "lebar": max(sum(w for _, w, _ in r) + 6.0 * (len(r) - 1) for r in baris_f)})
            if inl_f and is_caption(stringify(inl_f).strip()):
                items.append({"jenis": "ket", "teks": stringify(inl_f).strip(), "inl": inl_f})
            elif inl_f:
                items.append({"jenis": "para", "inl": inl_f, "blok": {"t": "Para", "c": inl_f}})
            continue
        if t == "Header":
            lvl, inl = b["c"][0], b["c"][2]
            teks = teks_judul(inl)
            # FIX-HEADER-ISI: style Heading pada paragraf gambar / keterangan / kosong
            # (artikel 388) bukan judul bagian -> proses sebagai paragraf biasa.
            if any(x.get("t") == "Image" for x in inl) or not teks or is_caption(teks) \
                    or is_caption_lemah(teks):
                b, t = {"t": "Para", "c": inl}, "Para"
        if t == "Header":
            lvl, inl = b["c"][0], b["c"][2]
            teks = teks_judul(inl)
            if lvl == 1 or is_header(teks):
                teks_bag = bersih_nomor(teks).upper()
                di_ref_s1 = teks_bag in BAGIAN_REFERENSI
                items.append({"jenis": "bagian", "teks": teks_bag})
            else:
                # FIX-HEADING-L4: Heading 4+ Word (sub-sub-sub bagian) dipertahankan sebagai
                # tingkatnya sendiri agar spasi antarjudul bertingkat tidak disisipi #celah().
                items.append({"jenis": "sub" if lvl == 2 else
                              ("subsub" if lvl == 3 else "subsubsub"), "inl": inl})
            continue
        if t in ("OrderedList", "BulletList"):
            # FIX-DAFTAR-JUDUL: judul bagian yang diketik sebagai item List Paragraph
            # (artikel 388: INTRODUCTION, LITERATURE REVIEW, RESEARCH METHODS) atau deklarasi akhir
            daftar_item = b["c"][1] if t == "OrderedList" else b["c"]
            inl_item = [gabung_inline_item(it) for it in daftar_item]
            teks_item = [teks_judul(inl_it) for inl_it in inl_item]
            if teks_item and all(
                    x and (is_header(x, ketat=True)
                           or ((only_wrapped(inl_it, "Strong") or x == x.upper())
                               and judul_bagian_akhir(bersih_nomor(x))))
                    for x, inl_it in zip(teks_item, inl_item)):
                for x in teks_item:
                    teks_bag = bersih_nomor(x).upper()
                    di_ref_s1 = teks_bag in BAGIAN_REFERENSI
                    items.append({"jenis": "bagian", "teks": teks_bag})
                continue
            # FIX-PANEL-DAFTAR: label panel "(a) (b)" yang dibaca pandoc sebagai daftar huruf
            if t == "OrderedList" and b["c"][0][1]["t"] in ("LowerAlpha", "UpperAlpha", "LowerRoman"):
                tanda = [penanda_daftar(b["c"][0][1]["t"], b["c"][0][0] + n).rstrip(".") for n in range(len(teks_item))]
                gabung_lbl = " ".join("({}) {}".format(tn, tx).strip() for tn, tx in zip(tanda, teks_item))
                lbl_p = label_panel(gabung_lbl)
                if lbl_p:
                    items.append({"jenis": "panel_lbl", "label": lbl_p,
                                  "inl": [{"t": "Str", "c": gabung_lbl}],
                                  "blok": {"t": "Para", "c": [{"t": "Str", "c": gabung_lbl}]}})
                    continue
            items.append({"jenis": "daftar", "blok": b})
            continue
        # ==========================================================
        # TAMBAHKAN 3 BARIS INI:
        # Ubah BlockQuote dari Word langsung menjadi panggilan #wawancara
        # Ubah BlockQuote dari Word langsung menjadi panggilan #wawancara
        if t == "BlockQuote":
            anak_q = b["c"] if (len(b["c"]) > 1 and all(x.get("t") in ("Para", "Plain") for x in b["c"])) else None
            daftar_q = [ch["c"] for ch in anak_q] if anak_q else [gabung_inline_item(b["c"])]
            for inl_q in daftar_q:
                teks_q = stringify(inl_q).strip()
                if not teks_q:
                    continue
                # FIX-KET-KUTIPAN: keterangan "Table 3. ..." yang ber-indent (dibaca pandoc sebagai
                # kutipan) tetap keterangan
                if is_caption(teks_q) or is_caption_lemah(teks_q):
                    items.append({"jenis": "ket", "teks": teks_q, "inl": inl_q,
                                  "lemah": not is_caption(teks_q), "blok": {"t": "Para", "c": inl_q}})
                    continue
                if rumus_teks(teks_q):                      # FIX-RUMUS-TEKS
                    items.append({"jenis": "rumus_teks", "inl": unwrap(inl_q, "Emph")})
                    continue
                # FIX-ACK-BLOCKQUOTE: pandoc kadang membaca judul ber-indent sebagai BlockQuote.
                # Jika teksnya adalah judul bagian yang sah, jadikan bagian, bukan wawancara.
                if is_header(teks_q, ketat=True) or judul_bagian_akhir(bersih_nomor(teks_q)):
                    teks_bag = bersih_nomor(teks_q).upper()
                    di_ref_s1 = teks_bag in BAGIAN_REFERENSI
                    items.append({"jenis": "bagian", "teks": teks_bag, "asli": teks_q, "inl": inl_q})
                    continue
                if di_ref_s1:
                    items.append({"jenis": "para", "inl": inl_q, "blok": {"t": "Para", "c": inl_q}})
                    continue
                items.append({"jenis": "wawancara", "inl": _lepas_emph(inl_q)})
            continue
        # ==========================================================
        inl = inlines_of(b)
        if inl is None:
            items.append({"jenis": "lain", "blok": b})
            continue
        teks = stringify(inl).strip()
        gambar = [x for x in inl if x.get("t") == "Image"]
        if gambar:
            # FIX-PANEL: semua gambar dalam satu paragraf = satu baris panel (berdampingan)
            baris_g = [bagian_gambar(x, workdir) for x in gambar]
            items.append({"jenis": "gambar", "path": gambar[0]["c"][2][0],
                          "lebar": sum(x[1] for x in baris_g) + 6.0 * (len(baris_g) - 1),
                          "baris": [baris_g], "ket": None})
            sisa = [x for x in inl if x.get("t") != "Image"]
            teks_sisa = stringify(sisa).strip()
            if teks_sisa and is_caption(teks_sisa):          # FIX-KET-SEPARAGRAF
                items.append({"jenis": "ket", "teks": teks_sisa, "inl": sisa})
            elif teks_sisa:
                items.append({"jenis": "para", "inl": sisa, "blok": {"t": "Para", "c": sisa}})
            continue
        if not teks or teks.lower() in SAMPAH:
            continue
        rb = rumus_bernomor(inl)
        if rb:                                          # FIX-RUMUS-BERNOMOR
            items.append({"jenis": "rumus", "tex": rb[0], "nomor": rb[1], "inl": inl})
            continue
        if rumus_teks(teks) and not any(x.get("t") == "Math" for x in inl):   # FIX-RUMUS-TEKS
            items.append({"jenis": "rumus_teks", "inl": unwrap(inl, "Emph")})
            continue
        lbl_panel = label_panel(teks)
        if lbl_panel:                                   # FIX-PANEL-LABEL: "(a)", "(b) (c)"
            items.append({"jenis": "panel_lbl", "label": lbl_panel, "inl": inl, "blok": b})
            continue
        if is_caption(teks):
            items.append({"jenis": "ket", "teks": teks, "inl": inl})
            continue
        # FIX-KET-CATATAN: keterangan panjang yang memuat "Note." di paragraf yang sama ->
        # keterangan + paragraf catatan terpisah
        if RE_KETERANGAN.match(teks) and len(teks) > 300:
            pisah = next((k for k, x in enumerate(inl) if k > 0 and
                          re.match(r"(Note|Notes|Catatan|Source|Sumber)\s*[\.:]", stringify(x).strip())), None)
            if pisah and is_caption(stringify(inl[:pisah]).strip()):
                items.append({"jenis": "ket", "teks": stringify(inl[:pisah]).strip(), "inl": inl[:pisah]})
                items.append({"jenis": "para", "inl": inl[pisah:], "blok": {"t": "Para", "c": inl[pisah:]}})
                continue
        if is_caption_lemah(teks):
            items.append({"jenis": "ket", "teks": teks, "inl": inl, "lemah": True, "blok": b})
            continue
        # FIX-JUDUL-POLOS: nama bab baku (Introduction, Methods, ...) dikenali walau tidak tebal
        teks_j = teks_judul(inl)                          # FIX-JUDUL-BERSIH
        if is_header(teks_j) and (only_wrapped(inl, "Strong") or teks_j == teks_j.upper()) \
                or is_header(teks_j, ketat=True):
            teks_bag = bersih_nomor(teks_j).upper()
            di_ref_s1 = teks_bag in BAGIAN_REFERENSI
            items.append({"jenis": "bagian", "teks": teks_bag, "asli": teks_j, "inl": inl})
            continue
        if only_wrapped(inl, "Strong") and len(teks) < 150 and not teks.endswith(".") \
                and not is_hipotesis(teks):
            items.append({"jenis": "sub", "inl": unwrap(inl, "Strong")})
            continue
        # FIX-JUDUL-POLOS: sub-bab bernomor "2.1 Judul" / "2.1.3 Judul" walau tidak tebal
        m_sub = RE_NOMOR_SUB.match(teks)
        if m_sub and len(teks) < 150 and not teks.endswith(".") and teks[len(m_sub.group(0)):][:1].isupper():
            items.append({"jenis": "sub" if m_sub.group(0).strip().rstrip(".").count(".") == 1 else "subsub",
                          "inl": inl})
            continue
        if not di_ref_s1 and is_wawancara(inl):
            items.append({"jenis": "wawancara", "inl": _lepas_emph(inl)})
            continue
        if only_wrapped(inl, "Emph") and len(teks) < 150 and not teks.endswith(".") \
                and not is_hipotesis(teks):
            items.append({"jenis": "subsub", "inl": unwrap(inl, "Emph")})
            continue
        # FIX-QA-SUB-POLOS: baris pendek tanpa tanda baca akhir, tidak tebal/miring/bernomor
        # = kemungkinan sub-bab tanpa format -> ditahan QA (tidak ditebak)
        polos = (3 <= len(teks) <= 100 and len(teks.split()) <= 12 and teks[:1].isupper()
                 and not re.search(r"[\.\?!:;,]$", teks))
        items.append({"jenis": "para", "inl": inl, "blok": b, "calon_sub": polos})

    # --- Tahap 1.15 (FIX-SUB-NAMA-BAKU): "Result"/"Discussion" huruf campuran tepat di bawah bagian
    # KAPITAL "RESULT AND DISCUSSION" adalah sub-bab (bukan bagian kedua), bila judul bagian naskah
    # ditulis kapital.
    kapital = sum(1 for it in items if it["jenis"] == "bagian" and it.get("asli", it["teks"]) ==
                  it.get("asli", it["teks"]).upper())
    induk = None
    for k, it in enumerate(items):
        if it["jenis"] != "bagian":
            continue
        asli = it.get("asli")
        if asli and asli != asli.upper() and kapital >= 2 and induk and it["teks"] != induk \
                and re.search(r"\b{}\b".format(re.escape(it["teks"])), induk):
            items[k] = {"jenis": "sub", "inl": unwrap(it["inl"], "Strong")}
            continue
        induk = it["teks"]
    # --- Tahap 1.2 (FIX-BAGIAN-AKHIR): judul penutup sebelum REFERENCES (deklarasi AI, ucapan terima
    # kasih, pendanaan, ...) yang dibaca sebagai sub-bab/paragraf tebal -> judul bagian. Hanya di
    # antara bagian KESIMPULAN (atau bagian ke-3 dst.) dan REFERENCES.
    i_ref = next((k for k, it in enumerate(items)
                  if it["jenis"] == "bagian" and it["teks"] in BAGIAN_REFERENSI), None)
    if i_ref is not None:
        i_kes = max((k for k, it in enumerate(items[:i_ref]) if it["jenis"] == "bagian" and
                     any(it["teks"].startswith(x) for x in ("CONCLUSION", "KESIMPULAN", "PENUTUP", "SIMPULAN",
                                                             "CLOSING", "DISCUSSION", "PEMBAHASAN"))),
                    default=None)
        if i_kes is not None:
            for k in range(i_kes + 1, i_ref):
                it = items[k]
                if it["jenis"] not in ("sub", "subsub", "subsubsub", "para") or not it.get("inl"):
                    continue
                tj = teks_judul(it["inl"])
                tebal = it["jenis"] in ("sub", "subsub", "subsubsub") or only_wrapped(it["inl"], "Strong") \
                    or (tj == tj.upper() and any(c.isalpha() for c in tj))
                if tebal and judul_bagian_akhir(tj):
                    items[k] = {"jenis": "bagian", "teks": bersih_nomor(tj).upper()}

    # --- Tahap 1.3 (FIX-KET-APA): label "Table 2" / "Figure 3" di paragraf sendiri + judul di
    # paragraf berikutnya (gaya APA 7) -> satu keterangan "Table 2. Judul"
    RE_LABEL_SAJA = re.compile(r"^((?:Figure|Fig\.?|Gambar|Table|Tabel)\s+\d+)\s*[\.:]?$", re.I)
    k = 0
    while k + 1 < len(items):
        it, nx = items[k], items[k + 1]
        m_l = RE_LABEL_SAJA.match(stringify(it.get("inl") or []).strip()) \
            if it["jenis"] in ("para", "sub", "subsub", "subsubsub", "ket") else None
        if m_l and nx["jenis"] in ("para", "sub", "subsub", "subsubsub") and nx.get("inl"):
            judul = unwrap(unwrap(nx["inl"], "Emph"), "Strong")
            t_judul = stringify(judul).strip()
            if 0 < len(t_judul) <= 250 and not is_caption(t_judul):
                inl_k = [{"t": "Str", "c": m_l.group(1) + "."}, {"t": "Space"}] + judul
                items[k] = {"jenis": "ket", "teks": stringify(inl_k).strip(), "inl": inl_k}
                del items[k + 1]
        k += 1

    # --- Tahap 1.4 (FIX-TABEL-PANEL): "Table 2." + "Panel A. ..." + tabel + "Panel B. ..." + tabel
    # = satu tabel berpanel: judul panel ikut di dalam objek tabel, tabel-tabel panel digabung.
    RE_PANEL_TBL = re.compile(r"^(Panel|Bagian)\s+([A-Z]|\d+|[IVX]+)\b")
    for k, it in enumerate(items):
        if it["jenis"] in ("para", "sub", "subsub", "subsubsub") and k + 1 < len(items) and \
                items[k + 1]["jenis"] == "tabel":
            tk = stringify(it.get("inl") or []).strip()
            if len(tk) < 120 and RE_PANEL_TBL.match(tk):
                it["jenis"] = "panel_tbl"
    rapat = []
    for k, it in enumerate(items):
        if it["jenis"] == "panel_tbl":
            items[k + 1]["judul_panel"] = it["inl"]
            continue
        if it["jenis"] == "tabel" and it.get("judul_panel") and rapat and rapat[-1]["jenis"] == "tabel" \
                and (rapat[-1].get("judul_panel") or rapat[-1].get("panel")):
            rapat[-1].setdefault("panel", []).append(it)
            continue
        rapat.append(it)
    items = rapat

    # --- Tahap 1.5 (FIX-GAMBAR-GABUNG) ---
    # Gambar yang berurutan tanpa teks di antaranya (gambar + strip "Note." EMF, panel bertumpuk)
    # digabung menjadi SATU gambar; strip tipis tepat sesudah tabel = catatan tabel itu.
    gabung = []
    for it in items:
        sebelumnya = gabung[-1] if gabung else None
        if it["jenis"] == "panel_lbl":
            # FIX-PANEL-LABEL: label panel di bawah satu baris gambar -> ikut digambar ke PNG
            if sebelumnya is not None and sebelumnya["jenis"] == "gambar" and \
                    len(sebelumnya["baris"]) - 1 not in sebelumnya.setdefault("label_baris", {}):
                sebelumnya["label_baris"][len(sebelumnya["baris"]) - 1] = it["label"]
                continue
            it = {"jenis": "para", "inl": it["inl"], "blok": it["blok"]}
        if it["jenis"] == "gambar" and sebelumnya is not None:
            tipis = all(h / w < 0.25 for (_, w, h) in it["baris"][0] if w)
            if sebelumnya["jenis"] == "gambar":
                sebelumnya["baris"] += it["baris"]
                sebelumnya["lebar"] = max(sebelumnya["lebar"], it["lebar"])
                continue
            if sebelumnya["jenis"] == "tabel" and tipis:
                sebelumnya.setdefault("catatan", []).extend(p for (p, _, _) in it["baris"][0])
                continue
        gabung.append(it)
    items = gabung

    # --- Tahap 2: pasangkan keterangan dengan gambar/tabel ---
    for k, it in sorted(enumerate(items), key=lambda kv: bool(kv[1].get("lemah"))):
        if it["jenis"] != "ket":
            continue
        tabel = is_tabel_caption(it["teks"])
        urutan = range(k + 1, min(k + 4, len(items))) if tabel else \
            list(range(k - 1, max(k - 4, -1), -1)) + list(range(k + 1, min(k + 3, len(items))))
        if it.get("lemah"):
            urutan = [j for j in ([k + 1] if tabel else [k - 1, k + 1]) if 0 <= j < len(items)]
        for j in urutan:
            sasaran = items[j]
            if sasaran["jenis"] == ("tabel" if tabel else "gambar") and not sasaran.get("ket"):
                sasaran["ket"] = it
                it["jenis"] = "terpakai"
                break
            if sasaran["jenis"] in ("bagian", "sub"):
                break
        if it["jenis"] == "ket":
            # Tabel yang dikirim penulis sebagai gambar: "Table N." di atas sebuah gambar
            for j in range(k + 1, min(k + (2 if it.get("lemah") else 3), len(items))):
                if items[j]["jenis"] == "gambar" and not items[j].get("ket"):
                    items[j]["ket"] = it
                    it["jenis"] = "terpakai"
                    break
        if it["jenis"] == "ket" and it.get("lemah"):
            it["jenis"] = "para"            # bukan keterangan: kalimat biasa
            continue
        if it["jenis"] == "ket":
            laporan["masalah"].append("Keterangan tanpa gambar/tabel: " + it["teks"][:60])
            it["jenis"] = "para"
            it["blok"] = {"t": "Para", "c": it["inl"]}

    # FIX-CATATAN-OBJEK: paragraf "Note." / "Source:" / "Sumber:" tepat sesudah gambar/tabel
    # (sesudah keterangannya) menjadi catatan objek itu, bukan paragraf narasi.
    RE_CATATAN = re.compile(r"^((Notes?|Source|Sources|Sumber|Catatan|Keterangan)\s*[\.:]|\*+\s*\S|[a-c†‡]\s?[\)\.]?\s*p\s*[<>=])", re.I)
    k = 0
    while k < len(items):
        it = items[k]
        if it["jenis"] in ("gambar", "tabel"):
            j = k + 1
            while j < len(items) and items[j]["jenis"] == "terpakai":
                j += 1
            while j < len(items) and items[j]["jenis"] == "para" and \
                    RE_CATATAN.match(stringify(items[j]["inl"]).strip()) and \
                    len(stringify(items[j]["inl"])) < 1500:
                it.setdefault("catatan_teks", []).append(
                    [{"t": "Space"} if x.get("t") in ("LineBreak", "SoftBreak") else x for x in items[j]["inl"]])
                items[j]["jenis"] = "terpakai"
                j += 1
        k += 1

    # FIX-HIPOTESIS: paragraf hipotesis tunggal maupun berurutan ("H1: ...", "H1. ...", "H1 – ...",
    # "Hypothesis 1: ...", "Hipotesis 1: ...") diformat tanpa indentasi dan berjarak 11pt (#celah).
    di_ref_hip = False
    for it in items:
        if it["jenis"] == "bagian":
            di_ref_hip = it["teks"] in BAGIAN_REFERENSI
            continue
        if di_ref_hip or it["jenis"] != "para" or not it.get("inl"):
            continue
        mentah = stringify(it["inl"])
        teks_s = mentah.strip()
        m_h = RE_HIPOTESIS.match(teks_s)
        if m_h:
            sep = m_h.group(2) or m_h.group(3)
            lbl = m_h.group(1) + (" " + sep if sep in ("-", "–", "—") else sep)
            it["jenis"] = "berlabel"
            it["label"] = lbl
            it["hipotesis"] = True
            it["inl_isi"] = drop_prefix(it["inl"], len(mentah) - len(mentah.lstrip()) + len(m_h.group(0)))
        elif RE_HIPOTESIS_KATA.match(teks_s):
            it["hipotesis_para"] = True
            it["calon_sub"] = False

    # FIX-LABEL-GANTUNG: >= 2 paragraf berurutan berlabel sama ("QA1: ...", "H1: ...", "RQ2: ...")
    # menjadi daftar berlabel dengan tab stop 25pt dan baris lanjutan menggantung.
    RE_LABEL = re.compile(r"^([A-Za-z]{1,4})(\d{1,2}[a-z]?)\s*:\s+(?=\S)")
    k = 0
    while k < len(items):
        m0 = RE_LABEL.match(stringify(items[k].get("inl") or []).strip()) if items[k]["jenis"] == "para" else None
        if not m0:
            k += 1
            continue
        j = k
        while j < len(items) and items[j]["jenis"] == "para":
            mm = RE_LABEL.match(stringify(items[j]["inl"]).strip())
            if not mm or mm.group(1) != m0.group(1):
                break
            j += 1
        if j - k >= 2:
            for it in items[k:j]:
                mentah = stringify(it["inl"])
                mm = RE_LABEL.match(mentah.strip())
                it["jenis"], it["label"] = "berlabel", mm.group(1) + mm.group(2) + ":"
                it["inl_isi"] = drop_prefix(it["inl"], len(mentah) - len(mentah.lstrip()) + len(mm.group(0)))
        k = max(j, k + 1)

    # FIX-REF-TAHUN-DOI: gabung entri referensi yang terpotong karena tahun hanya muncul di
    # dalam URL/DOI, dan bersihkan LineBreak tengah kalimat ("These preconditions are:" +
    # "cohesive customary authority...").
    di_ref_awal = False
    prev_ref = None
    for it in items:
        if it["jenis"] == "bagian":
            di_ref_awal = it["teks"] in BAGIAN_REFERENSI
            prev_ref = None
            continue
        if it["jenis"] != "para" or not it.get("inl"):
            prev_ref = None
            continue
        if di_ref_awal:
            t_bersih = re.sub(r"https?://\S+|10\.\d{4,9}/\S+", "", stringify(it["inl"])).strip()
            if prev_ref is not None and not RE_REF_TAHUN.search(t_bersih):
                prev_ref["inl"].extend([{"t": "Space"}] + it["inl"])
                it["jenis"] = "terpakai"
                continue
            prev_ref = it
        else:
            inl_baru = []
            for idx_i, tok in enumerate(it["inl"]):
                if tok.get("t") == "LineBreak":
                    sisa_t = stringify(it["inl"][idx_i + 1:]).lstrip()
                    if sisa_t and sisa_t[0].islower():
                        inl_baru.append({"t": "Space"})
                        continue
                inl_baru.append(tok)
            it["inl"] = inl_baru
            if it.get("blok") and it["blok"].get("t") in ("Para", "Plain"):
                it["blok"]["c"] = inl_baru

    # FIX-JUDUL-OBJEK: judul bab/sub-bab tidak boleh terpisah dari paragraf isinya oleh objek lebar
    # (tabel/gambar) yang memutus #kolom[...] tepat sesudah judul.
    # - Objek yang sudah dirujuk pada paragraf sebelum judul ditempatkan sebelum judul.
    # - Objek yang belum dirujuk digeser ke sesudah paragraf isi pertama di bawah judul.
    items = [it for it in items if it["jenis"] != "terpakai"]
    JENIS_JUDUL = ("bagian", "sub", "subsub", "subsubsub")
    JENIS_OBJEK = ("tabel", "gambar")
    JENIS_ISI = ("para", "daftar", "wawancara", "berlabel", "rumus", "rumus_teks")

    def _objek_sudah_dirujuk(obj, teks_sebelum):
        ket = obj.get("ket")
        if not ket:
            return False
        m = RE_KETERANGAN.match(ket["teks"].strip()) or RE_KET_LEMAH.match(ket["teks"].strip())
        if not m:
            return False
        m_lbl = re.match(r"^(Table|Tabel|Figure|Fig\.?|Gambar)\s+(\d+)", m.group(1), re.I)
        if not m_lbl:
            return False
        kata, angka = m_lbl.group(1), m_lbl.group(2)
        if kata.lower().startswith("tab"):
            pola = rf"\b(?:Table|Tables|Tabel)\s+{angka}\b"
        else:
            pola = rf"\b(?:Figure|Figures|Fig\.?|Gambar)\s+{angka}\b"
        return bool(re.search(pola, teks_sebelum, re.I))

    reordered = []
    i_ord = 0
    while i_ord < len(items):
        if items[i_ord]["jenis"] in JENIS_JUDUL:
            i_obj = i_ord
            while i_obj < len(items) and items[i_obj]["jenis"] in JENIS_JUDUL:
                i_obj += 1
            i_after = i_obj
            while i_after < len(items) and items[i_after]["jenis"] in JENIS_OBJEK:
                i_after += 1
            if i_after > i_obj and i_after < len(items) and items[i_after]["jenis"] in JENIS_ISI:
                heading_grp = items[i_ord:i_obj]
                obj_grp = items[i_obj:i_after]
                first_body = items[i_after]
                teks_sbl = " ".join(
                    stringify(x.get("inl") or [])
                    for x in reordered
                    if x["jenis"] in JENIS_ISI and x.get("inl")
                )
                o_sbl = []
                for ob in obj_grp:
                    if _objek_sudah_dirujuk(ob, teks_sbl):
                        o_sbl.append(ob)
                    else:
                        break
                o_ssd = obj_grp[len(o_sbl):]
                reordered.extend(o_sbl + heading_grp + [first_body] + o_ssd)
                i_ord = i_after + 1
                continue
        reordered.append(items[i_ord])
        i_ord += 1
    items = reordered

    # --- Tahap 3: keluarkan blok ---
    # FIX-DI-TEMPAT: objek lebar memutus #kolom[...] agar tetap di posisi naskah
    out = [raw_b("#kolom[")] if di_tempat else []

    def putus_kolom(fungsi_objek):
        if di_tempat:
            out.append(raw_b("]"))
        fungsi_objek()
        if di_tempat:
            out.append(raw_b("#kolom["))
    sebelum = None
    rumus_sebelum = False
    pertama = True
    di_referensi = False
    stat = {"bagian": [], "gambar": 0, "tabel": 0, "label": []}

    def label_dan_isi(ket, cadangan):
        if not ket:
            return cadangan, []
        m = RE_KETERANGAN.match(ket["teks"].strip()) or RE_KET_LEMAH.match(ket["teks"].strip())
        label = re.sub(r"\s+", " ", m.group(1).replace("\xa0", " "))     # FIX-LABEL-NBSP
        label = label[:-1] + "." if label.endswith(":") else label
        label = label if label.endswith(".") else label + "."           # FIX-KET-LEMAH
        label = re.sub(r"^Fig\.?\s+", "Figure ", label, flags=re.I)      # FIX-FIG-FIGURE
        # FIX-KET-REGULER: isi keterangan tidak tebal (hanya label "Table 1." yang tebal)
        isi_ket = unwrap(drop_prefix(unwrap(ket["inl"], "Strong"), len(m.group(0))), "Strong")
        # FIX-KET-REGULER-ISI: caption yang seluruhnya dimiringkan di Word dibuka bungkus Emph-nya
        # agar tidak menjadi #emph[...] untuk seluruh isi (template tetap menegakkannya).
        if only_wrapped(isi_ket, "Emph"):
            isi_ket = unwrap(isi_ket, "Emph")
        return label, isi_ket

    kosakata = kosakata_naskah(items)                 # FIX-SUBSUB-KALIMAT
    for idx_it, it in enumerate(items):
        j = it["jenis"]
        berikut = items[idx_it + 1]["jenis"] if idx_it + 1 < len(items) else None
        if j == "terpakai":
            continue
        if j == "bagian":
            # FIX-JUDUL-BERURUTAN: dua judul berturutan (level apa pun) TANPA celah pemisah.
            if not pertama and sebelum not in ("bagian", "sub", "subsub", "subsubsub"):
                out.append(raw_b("#celah()"))
            pertama = False
            di_referensi = it["teks"] in BAGIAN_REFERENSI
            stat["bagian"].append(it["teks"])
            out.append({"t": "Header", "c": [1, ["", [], []], [{"t": "Str", "c": it["teks"]}]]})
        elif j == "sub":
            # FIX-JUDUL-BERURUTAN: judul level 2 sesudah judul level 1/2 tanpa celah.
            if sebelum not in ("bagian", "sub"):
                out.append(raw_b("#celah()"))
            out.append({"t": "Header", "c": [2, ["", [], []], buang_nomor_sub(it["inl"])]})
        elif j == "subsub":
            # FIX-JUDUL-BERURUTAN: judul level 3 sesudah judul level 1-3 tanpa celah.
            if sebelum not in ("bagian", "sub", "subsub"):
                out.append(raw_b("#celah()"))
            out.append({"t": "Header", "c": [3, ["", [], []],
                                             kalimat_subsub(buang_nomor_sub(it["inl"]), kosakata)]})
        elif j == "subsubsub":
            # FIX-HEADING-L4: judul level 4 sesudah judul level 1-4 tanpa celah.
            if sebelum not in ("bagian", "sub", "subsub", "subsubsub"):
                out.append(raw_b("#celah()"))
            out.append({"t": "Header", "c": [4, ["", [], []],
                                             kalimat_subsub(buang_nomor_sub(it["inl"]), kosakata)]})
        elif j == "gambar":
            stat["gambar"] += 1
            stat["gambar_sumber"] = stat.get("gambar_sumber", 0) + sum(len(r) for r in it["baris"])
            if sum(len(r) for r in it["baris"]) > 1 or it.get("label_baris"):   # FIX-GAMBAR-GABUNG
                slot = 442.2 if it["lebar"] > LEBAR_KOLOM_PT * 1.25 else LEBAR_KOLOM_PT
                it["path"] = susun_gambar(it["baris"], workdir, stat["gambar"],
                                          it.get("label_baris"), slot)
            jalur = os.path.join(workdir, ganti_emf(it["path"]))
            rel = "/" + os.path.relpath(jalur, BASE).replace(os.sep, "/")
            label, isi = label_dan_isi(it.get("ket"), "")
            if not it.get("ket"):
                # FIX-GAMBAR-TANPA-KET: gambar tanpa keterangan (mis. rumus yang ditempel sebagai
                # gambar) ditata tanpa nomor "Figure N." -> peringatan, bukan masalah
                laporan["peringatan"].append("Gambar ke-{} tanpa keterangan: ditata tanpa nomor "
                                             "(periksa apakah memang bukan Figure)".format(stat["gambar"]))
            stat["label"].append(label)
            penuh_g = it["lebar"] > LEBAR_KOLOM_PT * 1.25
            argdt = "di-tempat: true, " if di_tempat else ""   # FIX-KOLOM-DI-TEMPAT
            if penuh_g:
                # FIX-GAMBAR-TINGGI-SEMPIT: gambar lebar di Word yang (setelah dibatasi BATAS-TINGGI)
                # tampil tidak lebih lebar dari satu kolom -> ditata satu kolom, bukan selebar
                # halaman dengan ruang kosong di kiri-kanannya
                try:
                    from PIL import Image
                    with Image.open(jalur) as im_g:
                        wpx, hpx = im_g.size
                    if 442.2 * hpx / float(wpx) > batas_tinggi() and \
                            batas_tinggi() * wpx / float(hpx) <= LEBAR_KOLOM_PT * 1.25:
                        penuh_g = False
                        argdt = "penuh: false, " + argdt
                except Exception:
                    pass
            lebar_chart = CHART_LEBAR.get(os.path.basename(it["path"]))   # FIX-UKURAN-CHART
            if lebar_chart:
                penuh_g = lebar_chart > LEBAR_KOLOM_PT
                argdt = "lebar-tampil: {:.1f}pt, penuh: {}, {}".format(
                    lebar_chart, "true" if penuh_g else "false",
                    "di-tempat: true, " if di_tempat else "")
            cat_g = []
            for n_c, c_inl in enumerate(it.get("catatan_teks", [])):    # FIX-CATATAN-OBJEK
                cat_g += ([raw_i("#parbreak()")] if n_c else []) + c_inl
            blok_g = plain([raw_i('#gambar({}, lebar-word: {:.1f}pt, {}label: [{}], isi: ['.format(
                ke_typst_str(rel), it["lebar"], argdt, label))] + isi
                + ([raw_i("], catatan: [")] + cat_g if cat_g else []) + [raw_i("])")])
            if penuh_g:
                putus_kolom(lambda: out.append(blok_g))
            else:
                out.append(blok_g)
        elif j == "tabel":
            stat["tabel"] += 1
            i_word = it.get("i_word", stat.get("tabel_pandoc", 0))  # FIX-GARIS-TABEL: indeks tabel docx
            stat["tabel_pandoc"] = stat.get("tabel_pandoc", 0) + 1 + len(it.get("panel", []))
            tb = it["blok"]["c"]
            jml_kolom = len(tb[2])
            baris = sum(len(body[3]) for body in tb[4]) + len(tb[3][1])
            for pn in it.get("panel", []):                  # FIX-TABEL-PANEL
                baris += sum(len(body[3]) for body in pn["blok"]["c"][4]) + len(pn["blok"]["c"][3][1]) + 1
            label, isi = label_dan_isi(it.get("ket"), "Table {}.".format(stat["tabel"]))
            if not it.get("ket"):
                # FIX-TABEL-TANPA-KET: caption memang tidak ada di naskah Word (bukan gagal
                # ekstraksi). Nomor "Table N." tetap tampil; QA cukup memberi peringatan.
                laporan["peringatan"].append(
                    "Tabel ke-{} tanpa keterangan di naskah: nomor tabel tetap ditampilkan, "
                    "keterangan perlu dilengkapi penulis.".format(stat["tabel"]))
            stat["label"].append(label)
            # FIX-TABEL-TERPOTONG: di mode di-tempat semua tabel memakai #tabel (terpotong di tempat)
            fungsi = "tabel-panjang" if (baris > BARIS_TABEL_PANJANG and not di_tempat) else "tabel"
            # FIX-LEBAR-TABEL: penuh bila lebar tabel di Word > 1,25 x kolom (aturan gambar Scribus)
            fraksi = [c[1].get("c") for c in tb[2] if c[1].get("t") == "ColWidth"]
            if len(fraksi) == jml_kolom:
                lebar_tb = sum(fraksi) * LEBAR_TEKS_WORD[0]
                for pn in it.get("panel", []):              # FIX-TABEL-PANEL: panel terlebar
                    fr_p = [c[1].get("c") for c in pn["blok"]["c"][2] if c[1].get("t") == "ColWidth"]
                    lebar_tb = max(lebar_tb, sum(fr_p) * LEBAR_TEKS_WORD[0])
                    jml_kolom = max(jml_kolom, len(pn["blok"]["c"][2]))
                arg_penuh = "penuh: {}, ".format("true" if lebar_tb > LEBAR_KOLOM_PT * 1.25 else "false")
            else:
                arg_penuh = ""          # lebar tidak diketahui -> aturan jumlah kolom lama
            # FIX-TABEL-ISI: lebar tabel menurut ISI-nya (bukan lebar Word): muat satu kolom bila lebar
            # alaminya <= kolom, atau bila hanya sedikit lebih lebar dan teks panjang di sel boleh dipecah
            # menjadi 2+ baris (lebar minimum = kata terpanjang tiap kolom muat di kolom)
            # FIX-TABEL-SOFT-HYPHEN: soft hyphen HANYA untuk blok Table (bukan Chart/paragraf).
            if it["blok"].get("t") == "Table":
                _soft_hyphen_ast(it["blok"])
            for pn in it.get("panel", []):
                if pn["blok"].get("t") == "Table":
                    _soft_hyphen_ast(pn["blok"])
            ukur_t = lebar_isi_tabel([it["blok"]] + [pn["blok"] for pn in it.get("panel", [])])
            lebar_kol_t = None
            if ukur_t:
                alami, minimum, per_tabel = ukur_t
                # satu kolom bila tiap bagian tabel muat di kolom dengan sel paling banyak 2 baris
                hasil_k = [bagi_lebar_kolom(nat, mn, LEBAR_KOLOM_PT) for nat, mn in per_tabel]
                satu_kolom = all(h is not None and h[1] <= 1.7 for h in hasil_k) and jml_kolom <= 6
                wadah = LEBAR_KOLOM_PT if satu_kolom else 442.2
                if not satu_kolom:
                    hasil_k = [bagi_lebar_kolom(nat, mn, wadah) for nat, mn in per_tabel]
                if all(h is not None for h in hasil_k):
                    lebar_kol_t = [[w / wadah for w in h[0]] for h in hasil_k]
                arg_penuh = "penuh: {}, ".format("false" if satu_kolom else "true")
            arg = "" if fungsi == "tabel-panjang" else "jumlah-kolom: {}, {}".format(jml_kolom, arg_penuh)
            arg += "kepala: {}, ".format(max(1, len(tb[3][1])))      # FIX-KEPALA-TEBAL
            if i_word < len(GARIS_TABEL) and not GARIS_TABEL[i_word]:
                arg += "garis-baris: false, "             # FIX-GARIS-TABEL: tanpa garis antarbaris
            penuh_t = fungsi == "tabel-panjang" or "penuh: true" in arg or \
                (arg_penuh == "" and jml_kolom > 3)
            if di_tempat:   # FIX-KOLOM-DI-TEMPAT: objek satu kolom juga di tempat
                arg += "di-tempat: true, "
            def tulis_tabel():
                out.append(plain([raw_i("#{}({}label: [{}], isi: [".format(fungsi, arg, label))]
                                 + isi + [raw_i("])[")]))
                # FIX-TABEL-PENUH: proporsi kolom dari Word dinormalkan ke 100% tempatnya
                for bagian_t in [it] + it.get("panel", []):
                    spek = bagian_t["blok"]["c"][2]
                    # FIX-TABEL-ISI: lebar kolom mengikuti isi (dihitung bagi_lebar_kolom); bila tak
                    # terhitung, auto (Typst)
                    i_bag = ([it] + it.get("panel", [])).index(bagian_t)
                    fr_isi = lebar_kol_t[i_bag] if lebar_kol_t and i_bag < len(lebar_kol_t) else None
                    for c in spek:
                        c[1] = {"t": "ColWidthDefault"}
                    # pandoc menormalkan persentase lebar kolom ke 100% -> lebar pt ditulis sesudah
                    # konversi (lihat FIX-TABEL-PT di main)
                    stat.setdefault("lebar_tabel", []).append(
                        [round(f * (LEBAR_KOLOM_PT if "penuh: false" in arg else 442.2), 1) for f in fr_isi]
                        if fr_isi and len(fr_isi) == len(spek) else None)
                    if bagian_t.get("judul_panel"):          # FIX-TABEL-PANEL: judul panel
                        if bagian_t is not it:
                            out.append(raw_b("#v(6pt)"))
                        out.append(plain([raw_i("#block(below: 4pt, strong[")]
                                         + unwrap(bagian_t["judul_panel"], "Strong") + [raw_i("])")]))
                    out.append(bagian_t["blok"])
                if it.get("catatan_teks"):                       # FIX-CATATAN-OBJEK
                    isi_c = []
                    for n_c, c_inl in enumerate(it["catatan_teks"]):
                        isi_c += ([raw_i("#parbreak()")] if n_c else []) + c_inl
                    out.append(plain([raw_i("#catatan-objek[")] + isi_c + [raw_i("]")]))
                for c_path in it.get("catatan", []):            # FIX-GAMBAR-GABUNG: catatan tabel
                    c_rel = "/" + os.path.relpath(os.path.join(workdir, ganti_emf(c_path)), BASE).replace(os.sep, "/")
                    out.append(raw_b('#v(4pt)\n#image({}, width: 100%)'.format(ke_typst_str(c_rel))))
                    stat["gambar_sumber"] = stat.get("gambar_sumber", 0) + 1
                out.append(raw_b("]"))
            if penuh_t:
                putus_kolom(tulis_tabel)
            else:
                tulis_tabel()
        elif j == "daftar":
            b = it["blok"]
            # FIX-CELAH-DAFTAR: beri jarak 11 pt sebelum daftar, kecuali daftar langsung
            # mengikuti judul (semua level, penomoran a./b. = lanjutan judul) atau melanjutkan
            # daftar sebelumnya.
            if sebelum not in ("sub", "subsub", "subsubsub", "daftar"):
                out.append(raw_b("#celah()"))
            # FIX-BUTIR-REKAT: daftar sesudah judul sub/subsub (atau lanjutan daftar) yang
            # diikuti paragraf isi tidak boleh terpisah dari paragraf itu ke kolom berikutnya.
            if b["t"] == "OrderedList":
                mulai, gaya = b["c"][0][0], b["c"][0][1]["t"]
                daftar = b["c"][1]
            else:
                mulai, gaya, daftar = 1, None, b["c"]
            # FIX-BUTIR-REKAT-BARIS: daftar satu item / item terakhir yang pendek (≈1 baris)
            # diikuti paragraf -> sticky agar tidak terdampar sendirian di dasar kolom.
            teks_item = [stringify(gabung_inline_item(x)).strip() for x in daftar]
            pendek = bool(teks_item) and len(teks_item[-1]) <= 60
            rekat = berikut == "para" and (
                sebelum in ("sub", "subsub", "subsubsub", "daftar")
                or len(daftar) == 1 or pendek)
            for n, item in enumerate(daftar):
                tanda = penanda_daftar(gaya, mulai + n) if gaya else "•"
                rekat_item = rekat and n == len(daftar) - 1
                out.append(plain([raw_i("#butir([{}]{})[".format(
                    tanda, ", rekat: true" if rekat_item else ""))]
                                 + gabung_inline_item(item) + [raw_i("]")]))
        elif j == "wawancara":
            out.append(plain([raw_i("#wawancara[")] + it["inl"] + [raw_i("]")]))
        elif j == "berlabel":     # FIX-LABEL-GANTUNG & FIX-HIPOTESIS
            if it.get("hipotesis") and sebelum not in ("bagian", "sub", "subsub", "subsubsub"):
                out.append(raw_b("#celah()"))
            out.append(plain([raw_i("#label-gantung([{}])[".format(it["label"]))] + it["inl_isi"] + [raw_i("]")]))
        elif j == "rumus_teks":                              # FIX-RUMUS-TEKS
            out.append(plain([raw_i("#rumus-teks[")] + it["inl"] + [raw_i("]")]))
        elif j == "rumus":                                   # FIX-RUMUS-BERNOMOR
            m_ = {"t": "Math", "c": [{"t": "DisplayMath"}, it["tex"]]}
            if it["nomor"]:
                out.append({"t": "Para", "c": [raw_i('#rumus-nomor("({})")['.format(it["nomor"])), m_,
                                                raw_i("]")]})
            else:
                out.append({"t": "Para", "c": [m_]})
        elif j == "para":
            if di_referensi:
                bagian_ref = pecah_entri_referensi(it["inl"])          # FIX-REF-SEPARAGRAF
                if len(bagian_ref) > 1:
                    stat["ref_dipisah"] = stat.get("ref_dipisah", 0) + len(bagian_ref) - 1
                for bag in bagian_ref:
                    out.append(plain([raw_i("#referensi[")] + bag + [raw_i("]")]))
            else:
                if it.get("calon_sub"):     # FIX-QA-SUB-POLOS
                    laporan["masalah"].append(
                        "Kemungkinan sub-bab tanpa format: \"{}\" (tebalkan atau beri nomor, mis. "
                        "2.1, di naskah)".format(stringify(it["inl"]).strip()[:60]))
                # FIX-HIPOTESIS & FIX-INDENT-LANJUTAN: hipotesis kata ("Hypothesis 1: ...") maupun
                # paragraf lanjutan tanpa indent baris pertama -> hilangkan indent 25pt.
                if it.get("hipotesis_para"):
                    if sebelum not in ("bagian", "sub", "subsub", "subsubsub"):
                        out.append(raw_b("#celah()"))
                    if it["blok"].get("t") == "Para":
                        it["blok"]["c"] = [raw_i("#h(-25pt)")] + it["blok"]["c"]
                else:
                    teks_p = stringify(it["inl"]).lstrip()
                    kunci_penuh = kunci_paragraf(teks_p)
                    kunci_non_math = kunci_paragraf(stringify([x for x in it["inl"] if x.get("t") != "Math"]))
                    tanpa_ind = kunci_penuh in TANPA_INDENT or (bool(kunci_non_math) and kunci_non_math in TANPA_INDENT)
                    lanjutan_rumus = rumus_sebelum and bool(teks_p) and teks_p[0].islower()
                    if it["blok"].get("t") == "Para" and (
                            lanjutan_rumus
                            or ((sebelum in ("wawancara", "daftar", "berlabel") or rumus_sebelum) and tanpa_ind)):
                        it["blok"]["c"] = [raw_i("#h(-25pt)")] + it["blok"]["c"]
                out.append(it["blok"])
        else:
            out.append(it["blok"])
        rumus_sebelum = j in ("rumus", "rumus_teks") or j == "para" and bool(it.get("inl")) and all(
            x.get("t") in ("Math", "Space", "SoftBreak") for x in it["inl"]) and any(
            x.get("t") == "Math" and x["c"][0].get("t") == "DisplayMath" for x in it["inl"])
        sebelum = j
    if di_tempat:
        out.append(raw_b("]"))
    if stat.get("ref_dipisah"):                       # FIX-REF-SEPARAGRAF
        laporan["peringatan"].append("Referensi: {} entri yang diketik bersambung dalam satu paragraf "
                                     "dipisah menjadi entri tersendiri".format(stat["ref_dipisah"]))
    # FIX-PENANDA: penanda posisi nol-lebar #pm(n); di awal setiap paragraf/judul/butir/
    # referensi (mode di-tempat). Dipakai untuk identitas paragraf, keputusan objek, dan QA
    # urutan. peta_objek: (nomor objek, penanda terakhir sebelum objek, penanda sesudahnya).
    stat["peta_objek"] = []
    if di_tempat:
        n_pm, tunggu, n_obj = 0, [], 0
        for blk in out:
            t = blk.get("t")
            tanda = None
            if t == "Header":
                n_pm += 1
                blk["c"][2] = [raw_i("#pm({});".format(n_pm))] + blk["c"][2]
                tanda = n_pm
            elif t == "Para":
                n_pm += 1
                blk["c"] = [raw_i("#pm({});".format(n_pm))] + blk["c"]
                tanda = n_pm
            elif t == "Plain" and blk["c"] and blk["c"][0].get("t") == "RawInline":
                kepala = blk["c"][0]["c"][1]
                if kepala.startswith(("#butir(", "#referensi[", "#wawancara[", "#label-gantung(", "#rumus-teks[")):
                    n_pm += 1
                    blk["c"] = [blk["c"][0], raw_i("#pm({});".format(n_pm))] + blk["c"][1:]
                    tanda = n_pm
                elif re.match(r"#(gambar|tabel)\(", kepala):
                    n_obj += 1
                    tunggu.append([n_obj, n_pm, None])
            if tanda is not None:
                if t == "Header":
                    blk["c"][2].append(raw_i("#pe({})".format(tanda)))
                elif t == "Para":
                    blk["c"].append(raw_i("#pe({})".format(tanda)))
                else:
                    blk["c"].insert(len(blk["c"]) - 1, raw_i("#pe({})".format(tanda)))
                for o in tunggu:
                    if o[2] is None:
                        o[2] = tanda
                stat["peta_objek"] += [tuple(o) for o in tunggu if o[2] is not None]
                tunggu = [o for o in tunggu if o[2] is None]
        stat["peta_objek"] += [tuple(o) for o in tunggu]
    _sanitasi_math_ast(out)
    return out, stat


# ======================================================================
#  QA otomatis
# ======================================================================
def sesuaikan_chart_skala(body_path):
    """FIX-QA-CHART: skala objek #gambar (mis. 0.800 dari optimasi ukuran) ikut memperkecil
    teks chart. Terapkan sekali ke CHART_EFEKTIF agar peringatan QA memakai ukuran nyata."""
    try:
        with open(body_path, encoding="utf-8") as f:
            isi = f.read()
    except OSError:
        return
    for m in re.finditer(r'#gambar\("([^"]*chart_render_[^"]+)"[^\n]*?\bskala: ([\d.]+)', isi):
        nama = os.path.basename(m.group(1))
        if nama in CHART_EFEKTIF and nama not in CHART_EFEKTIF_SKALA:
            CHART_EFEKTIF[nama] *= float(m.group(2))
            CHART_EFEKTIF_SKALA.add(nama)


def qa(pdf, meta, stat, laporan, teks_sumber, peringatan_typst):
    hasil = {"status": "LULUS", "masalah": list(laporan["masalah"]),
             "peringatan": list(laporan["peringatan"]) + peringatan_typst}
    if laporan.get("normalisasi"):                       # FIX-NORMALISASI: jejak perubahan naskah
        hasil["normalisasi"] = laporan["normalisasi"]
    if laporan.get("rapor_naskah"):                      # FIX-PROFIL-IDEAL
        hasil["rapor_naskah"] = laporan["rapor_naskah"]
    # FIX-QA-CHART: chart yang teksnya menjadi terlalu kecil setelah dibatasi lebar halaman
    # (mis. chart asli berfont kecil pada kanvas lebar) -> peringatan, bukan penahan.
    for nama, pt in sorted(CHART_EFEKTIF.items()):
        if pt < 8.0:
            hasil["peringatan"].append(
                "Chart {}: ukuran teks efektif {:.1f} pt (< 8 pt); pertimbangkan memperbesar "
                "chart atau menyederhanakan label".format(nama, pt))

    for kunci in ("judul", "abstrak", "email"):
        if not str(meta.get(kunci, "")).strip():
            hasil["masalah"].append("Metadata kosong: " + kunci)
    if not meta.get("penulis"):
        hasil["masalah"].append("Metadata kosong: penulis")
    if len(meta.get("kata_kunci", [])) < 3:
        hasil["masalah"].append("Kata kunci kurang dari 3")
    # GANTI MENJADI:
    for k in ("diterima", "disetujui", "terbit"):
      if not meta.get("riwayat", {}).get(k):
        hasil["peringatan"].append("Riwayat artikel kosong: " + k)
    for grup in BAGIAN_WAJIB:
        if not any(any(b == g or b.startswith(g + " ") for g in grup) for b in stat["bagian"]):
            hasil["masalah"].append("Bagian wajib tidak ditemukan: " + grup[0])
    if any("unknown font" in p for p in peringatan_typst):
        hasil["masalah"].append("Font tidak ditemukan (lihat peringatan Typst)")
    if any("did not converge" in p for p in peringatan_typst):   # FIX-QA-KONVERGEN
        hasil["masalah"].append("Tata letak Typst tidak konvergen (posisi bisa tidak konsisten)")

    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz  # PyMuPDF lama
        except ImportError:
            hasil["masalah"].append("PyMuPDF tidak terpasang: pemeriksaan isi PDF tidak bisa dijalankan")
            fitz = None
    if fitz:
        with fitz.open(pdf) as doc:          # FIX-MEMORI-FITZ
            hasil["halaman"] = doc.page_count
            semua = []
            for i, pg in enumerate(doc):
                t = pg.get_text()
                semua.append(t)
                isi_bersih = re.sub(r"\s+", " ", t)
                if re.search(r"<\s*/?\s*(?:table|thead|tbody|tr|td|th)\b|#table\s*\(|table\.cell\s*\(", isi_bersih, re.I):
                    hasil["masalah"].append("Markup tabel mentah tercetak di halaman {}".format(i + 1))
                # buang header/footer berjalan
                if i > 0 and len(isi_bersih) < 200 and not pg.get_images():
                    hasil["masalah"].append("Halaman {} (hampir) kosong".format(i + 1))
                for img in pg.get_image_info():
                    w_pt = img["bbox"][2] - img["bbox"][0]
                    if w_pt > 30 and img.get("width"):
                        dpi = img["width"] / (w_pt / 72.0)
                        if dpi < 150:
                            hasil["peringatan"].append(
                                "Gambar beresolusi rendah ({:.0f} dpi) di halaman {}".format(dpi, i + 1))
        n_akhir_tipis = halaman_akhir_tipis(pdf)        # FIX-HAL-AKHIR-TIPIS
        if n_akhir_tipis is not None:
            hasil["masalah"].append("Halaman terakhir hanya berisi {} baris".format(n_akhir_tipis))
        for h_k, k_k in halaman_kosong_bawah(pdf):        # FIX-RUANG-KOSONG
            hasil["masalah"].append("Halaman {} kosong {:.0f} pt di bagian bawah".format(h_k, k_k))
        for h_l, n_l in baris_luber(pdf):                # FIX-TEKS-LUBER
            hasil["masalah"].append("{} baris teks melewati dasar kolom di halaman {}".format(n_l, h_l))
        hasil["masalah"].extend(teks_tumpuk_objek(pdf))
        # FIX-QA-SOFT-HYPHEN: soft hyphen tidak terlihat di PDF; jangan dianggap teks hilang.
        pdf_teks = re.sub(r"\s+", " ", " ".join(semua)).replace("\xad", "")
        # FIX-QA-HURUF: judul bagian di PDF ditulis KAPITAL; bandingkan tanpa membedakan huruf.
        kata_pdf = {w.lower() for w in re.findall(r"[A-Za-z]{4,}", pdf_teks)}
        kata_src = re.findall(r"[A-Za-z]{4,}", teks_sumber)
        if kata_src:
            hilang = [w for w in kata_src if w.lower() not in kata_pdf]
            cakupan = 1 - len(hilang) / float(len(kata_src))
            hasil["cakupan_teks"] = round(cakupan, 4)
            if cakupan < 0.995:
                hasil["masalah"].append("Teks hilang di PDF: cakupan {:.2%}, contoh: {}".format(
                    cakupan, ", ".join(sorted(set(hilang))[:8])))
        for lbl in stat["label"]:
            if lbl not in pdf_teks:
                hasil["masalah"].append("Label tidak ditemukan di PDF: " + lbl)
    if hasil["masalah"]:
        hasil["status"] = "DITAHAN"
    return hasil


# ======================================================================
#  Utama
# ======================================================================
def jalankan_soffice(berkas, outdir):
    """FIX-SOFFICE-PROFIL: LibreOffice dengan profil pengguna sendiri per proses build (dua build
    bersamaan dengan profil yang sama saling mengunci dan konversinya gagal); dicoba ulang sekali."""
    import tempfile
    profil = os.path.join(tempfile.gettempdir(), "lo_profil_{}".format(os.getpid()))
    os.makedirs(profil, exist_ok=True)
    # FIX-SOFFICE-FONT: HOME profil sementara membuat font pengguna (~/.fonts) tidak terlihat
    # oleh LibreOffice, sehingga teks chart jatuh ke font pengganti (mis. LiberationSerif).
    # Tautkan direktori font pengguna ke profil agar Times New Roman (dan font naskah lain)
    # tetap dipakai saat chart dirender.
    home_asli = os.path.expanduser("~")
    for nama_font in (".fonts", os.path.join(".local", "share", "fonts")):
        sumber = os.path.join(home_asli, nama_font)
        tujuan = os.path.join(profil, nama_font)
        if os.path.isdir(sumber) and not os.path.exists(tujuan):
            try:
                os.makedirs(os.path.dirname(tujuan), exist_ok=True)
                os.symlink(sumber, tujuan)
            except OSError:
                pass
    url = "file://" + ("/" if not profil.startswith("/") else "") + profil.replace(os.sep, "/")
    pdf = os.path.join(outdir, os.path.splitext(os.path.basename(berkas))[0] + ".pdf")
    # FIX-SOFFICE-PYTHONHOME: LibreOffice membawa Python sendiri. PYTHONHOME/PYTHONPATH dari
    # lingkungan build (Anaconda/venv) membuat "Could not find platform independent libraries".
    # Bersihkan variabel Python dan arahkan HOME/TEMP ke profil LibreOffice yang writable.
    env = os.environ.copy()
    for var in ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE", "PYTHONEXECUTABLE"):
        env.pop(var, None)
    env["HOME"] = profil
    env["USERPROFILE"] = profil
    env["TMP"] = tempfile.gettempdir()
    env["TEMP"] = tempfile.gettempdir()
    env["PYTHONNOUSERSITE"] = "1"
    env["SAL_USE_VCLPLUGIN"] = "svp"
    for _ in range(2):
        rc, out, err = jalankan([SOFFICE, "-env:UserInstallation=" + url, "--headless",
                                 "--convert-to", "pdf", "--outdir", outdir, berkas], env=env)
        if rc == 0 and os.path.isfile(pdf):
            break
    return rc, out, err


def potong_gambar_word(docx_in, workdir, laporan):
    """FIX-CROP-WORD: gambar yang dipotong (crop) di Word (<a:srcRect l= t= r= b=>) dibaca pandoc
    sebagai gambar utuh sehingga muncul ruang kosong/bagian yang disembunyikan penulis. Tiap
    gambar ber-crop dipotong dengan PIL ke berkas media baru dan srcRect dibuang."""
    import zipfile
    import io
    with zipfile.ZipFile(docx_in) as z:
        isi = {n: z.read(n) for n in z.namelist()}
    doc = isi["word/document.xml"].decode("utf-8")
    pola = re.compile(r'(<a:blip\b[^>]*?r:embed="([^"]+)"[^>]*?(?:/>|>(?:(?!<a:blip\b).)*?</a:blip>))\s*'
                      r'<a:srcRect\b([^>]*)/>', flags=re.S)
    if not pola.search(doc):
        return docx_in
    rels = isi["word/_rels/document.xml.rels"].decode("utf-8")
    target = dict(re.findall(r'<Relationship [^>]*?Id="([^"]+)"[^>]*?Target="([^"]+)"', rels))
    target.update({a: b for b, a in re.findall(r'<Relationship [^>]*?Target="([^"]+)"[^>]*?Id="([^"]+)"', rels)})
    from PIL import Image
    n = [0]

    def ganti(m):
        blip, rid, attr = m.group(1), m.group(2), m.group(3)
        f = dict((k, int(v)) for k, v in re.findall(r'\b([ltrb])="(-?\d+)"', attr))
        l, t, r, b = (max(0, f.get(k, 0)) / 100000.0 for k in "ltrb")
        nama = target.get(rid)
        if not nama or l + r >= 0.98 or t + b >= 0.98 or (l + t + r + b) < 0.002:
            return blip
        jalur = "word/" + nama.lstrip("/") if not nama.startswith("word/") else nama
        if jalur not in isi:
            return blip
        try:
            im = Image.open(io.BytesIO(isi[jalur]))
            im.load()
            W, H = im.size
            kotak = (int(round(W * l)), int(round(H * t)), int(round(W * (1 - r))), int(round(H * (1 - b))))
            hasil = im.crop(kotak)
            if hasil.mode not in ("RGB", "RGBA", "L"):
                hasil = hasil.convert("RGBA")
            buf = io.BytesIO()
            hasil.save(buf, "PNG")
        except Exception as e:
            laporan["peringatan"].append("Crop gambar {} gagal: {}".format(nama, e))
            return blip
        n[0] += 1
        baru = "media/crop_{}.png".format(n[0])
        isi["word/" + baru] = buf.getvalue()
        rid_baru = "rIdCrop{}".format(n[0])
        rels_tambah.append('<Relationship Id="{}" Type="http://schemas.openxmlformats.org/officeDocument/'
                           '2006/relationships/image" Target="{}"/>'.format(rid_baru, baru))
        return blip.replace('r:embed="{}"'.format(rid), 'r:embed="{}"'.format(rid_baru))
    rels_tambah = []
    doc = pola.sub(ganti, doc)
    if not n[0]:
        return docx_in
    rels = rels.replace("</Relationships>", "".join(rels_tambah) + "</Relationships>")
    ctypes = isi["[Content_Types].xml"].decode("utf-8")
    if 'Extension="png"' not in ctypes:
        ctypes = ctypes.replace("<Default ", '<Default Extension="png" ContentType="image/png"/><Default ', 1)
    isi["word/document.xml"] = doc.encode("utf-8")
    isi["word/_rels/document.xml.rels"] = rels.encode("utf-8")
    isi["[Content_Types].xml"] = ctypes.encode("utf-8")
    keluar = os.path.join(workdir, "_naskah_crop.docx")
    with zipfile.ZipFile(keluar, "w", zipfile.ZIP_DEFLATED) as z:
        for nama, data in isi.items():
            z.writestr(nama, data)
    laporan["peringatan"].append("{} gambar dipotong sesuai crop Word".format(n[0]))
    return keluar


def elemen_body(body):
    """FIX-BENTUK-WORD: rentang (awal, akhir, jenis) elemen tingkat atas <w:body> (paragraf, tabel,
    lainnya). Paragraf di dalam textbox/tabel tidak dihitung sebagai elemen tingkat atas."""
    hasil, i, n = [], 0, len(body)
    pola = re.compile(r"<(/?)w:(p|tbl|sdt)([ >/])")
    while i < n:
        m = pola.search(body, i)
        if not m:
            break
        if m.group(1):                                   # penutup liar
            i = m.end()
            continue
        jenis, awal = m.group(2), m.start()
        if body[m.start():m.start() + 200].split(">", 1)[0].endswith("/"):
            hasil.append((awal, body.index(">", awal) + 1, jenis))
            i = body.index(">", awal) + 1
            continue
        dalam, j = 0, awal
        buka = re.compile(r"<(/?)w:{}([ >/])".format(jenis))
        while True:
            mm = buka.search(body, j)
            if not mm:
                j = n
                break
            tag_akhir = body.index(">", mm.start())
            swa = body[tag_akhir - 1] == "/"
            if mm.group(1):
                dalam -= 1
            elif not swa:
                dalam += 1
            j = tag_akhir + 1
            if dalam == 0:
                break
        hasil.append((awal, j, jenis))
        i = j
    return hasil


def teks_tampak(xml):
    """Teks paragraf di luar gambar/textbox (mc:AlternateContent, txbxContent, pict)."""
    x = re.sub(r"<mc:AlternateContent>.*?</mc:AlternateContent>|<w:txbxContent>.*?</w:txbxContent>"
               r"|<w:pict>.*?</w:pict>", "", xml, flags=re.S)
    return "".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", x))


def render_bentuk_docx(docx_in, workdir, laporan):
    """FIX-BENTUK-WORD: diagram yang disusun dari shape/textbox Word (wps:wsp, wpg, VML) dan
    dijangkarkan ke paragraf-paragraf KOSONG tidak dibaca pandoc. Tiap kelompok paragraf kosong
    berisi shape (boleh diselingi paragraf kosong, maks. 6) dirender LibreOffice sebagai satu
    gambar (dipangkas ke isi gambarnya) dan menggantikan paragraf-paragraf itu."""
    import zipfile
    with zipfile.ZipFile(docx_in) as z:
        isi = {nm: z.read(nm) for nm in z.namelist()}
    doc = isi["word/document.xml"].decode("utf-8")
    if not re.search(r"<wps:wsp\b|<wpg:wgp\b|<v:shape\b|<v:group\b", doc):
        return docx_in, 0
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    a_body, z_body = doc.index("<w:body>") + len("<w:body>"), doc.index("</w:body>")
    body = doc[a_body:z_body]
    sect = re.search(r"<w:sectPr[ >].*?</w:sectPr>", body, flags=re.S)
    sect = re.sub(r"<w:(?:header|footer)Reference\b[^>]*/>|<w:titlePg\s*/>", "", sect.group(0) if sect else "")
    el = elemen_body(body)

    def bentuk(x):
        # FIX-GRUP-GAMBAR: grup Word berisi potongan gambar (+ shape/teks) juga dirender jadi satu gambar
        utama = re.sub(r"<mc:Fallback>.*?</mc:Fallback>", "", x, flags=re.S)
        return bool(re.search(r"<wps:wsp\b|<wpg:wgp\b|<v:shape\b|<v:group\b|<v:line\b|<v:oval\b|<v:rect\b", x)) \
            and ("pic:pic" not in utama or bool(re.search(r"<wpg:wgp\b.*?<pic:pic\b", utama, flags=re.S)))
    kosong = [e[2] == "p" and not teks_tampak(body[e[0]:e[1]]).strip() for e in el]
    ada = [e[2] == "p" and kosong[k] and bentuk(body[e[0]:e[1]]) for k, e in enumerate(el)]
    kelompok, k = [], 0
    while k < len(el):
        if not ada[k]:
            k += 1
            continue
        a, b, j = k, k, k + 1
        while j < len(el) and kosong[j] and j - b <= 6:
            if ada[j]:
                b = j
            j += 1
        kelompok.append((a, b))
        k = b + 1
    if not kelompok:
        return docx_in, 0
    tmp = os.path.join(workdir, "_bentuk")
    os.makedirs(tmp, exist_ok=True)
    rels = isi["word/_rels/document.xml.rels"].decode("utf-8")
    ganti, n = [], 0
    for g, (a, b) in enumerate(kelompok, 1):
        potong = body[el[a][0]:el[b][1]]
        mini = os.path.join(tmp, "bentuk{}.docx".format(g))
        with zipfile.ZipFile(mini, "w", zipfile.ZIP_DEFLATED) as z:
            for nm, data in isi.items():
                if nm == "word/document.xml":
                    data = (doc[:a_body] + potong + sect + doc[z_body:]).encode("utf-8")
                z.writestr(nm, data)
        rc, out, err = jalankan_soffice(mini, tmp)
        pdf = mini[:-5] + ".pdf"
        if rc != 0 or not os.path.isfile(pdf):
            laporan["masalah"].append("Diagram shape ke-{} gagal dirender LibreOffice ({}): {}".format(
                g, SOFFICE, (err or out or "kode {}".format(rc)).strip()[-200:]))
            continue
        with fitz.open(pdf) as pdf_doc:      # FIX-MEMORI-FITZ
            hal = pdf_doc[0]
            kotak = None
            for d in hal.get_drawings():
                kotak = d["rect"] if kotak is None else kotak | d["rect"]
            for blk in hal.get_text("dict")["blocks"]:
                kotak = fitz.Rect(blk["bbox"]) if kotak is None else kotak | fitz.Rect(blk["bbox"])
            if kotak is None or kotak.is_empty or kotak.width < 20 or kotak.height < 20:
                continue
            nama_png = "bentuk_render_{}.png".format(g)
            hal.get_pixmap(dpi=300, clip=kotak + (-2, -2, 2, 2)).save(os.path.join(tmp, nama_png))
        with open(os.path.join(tmp, nama_png), "rb") as f:
            isi["word/media/" + nama_png] = f.read()
        rid = "rIdBentuk{}".format(g)
        rels = rels.replace("</Relationships>",
            '<Relationship Id="{}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            'Target="media/{}"/></Relationships>'.format(rid, nama_png))
        cx, cy = int((kotak.width + 4) * 12700), int((kotak.height + 4) * 12700)
        par = ('<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:drawing>'
               '<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
               '<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{id}" name="{n}"/>'
               '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
               '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
               '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
               '<pic:nvPicPr><pic:cNvPr id="0" name="{n}"/><pic:cNvPicPr/></pic:nvPicPr>'
               '<pic:blipFill><a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="{r}"/>'
               '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
               '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
               '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
               '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>').format(
                   cx=cx, cy=cy, id=90000 + g, n=nama_png, r=rid)
        ganti.append((el[a][0], el[b][1], par))
        n += 1
    for p0, p1, par in sorted(ganti, reverse=True):
        body = body[:p0] + par + body[p1:]
    doc = doc[:a_body] + body + doc[z_body:]
    ctypes = isi["[Content_Types].xml"].decode("utf-8")
    if 'Extension="png"' not in ctypes:
        ctypes = ctypes.replace("<Default ", '<Default Extension="png" ContentType="image/png"/><Default ', 1)
    isi["word/document.xml"] = doc.encode("utf-8")
    isi["word/_rels/document.xml.rels"] = rels.encode("utf-8")
    isi["[Content_Types].xml"] = ctypes.encode("utf-8")
    keluar = os.path.join(workdir, "_naskah_bentuk.docx")
    with zipfile.ZipFile(keluar, "w", zipfile.ZIP_DEFLATED) as z:
        for nm, data in isi.items():
            z.writestr(nm, data)
    if n:
        laporan["peringatan"].append("{} diagram shape/textbox Word dirender sebagai gambar".format(n))
    return keluar, n


def baca_garis_tabel(docx):
    """FIX-GARIS-TABEL: untuk tiap tabel tingkat atas docx -> True bila Word menggambar garis
    antarbaris (insideH pada tabel/gaya tabel, atau border sel pada sebagian besar baris tengah)."""
    import zipfile
    try:
        z = zipfile.ZipFile(docx)
        doc = z.read("word/document.xml").decode("utf-8")
        gaya = z.read("word/styles.xml").decode("utf-8")
    except Exception:
        return []
    def ada_garis(x):
        return bool(re.search(r'<w:insideH w:val="(?!nil|none)', x or ""))
    gaya_h = {m.group(1): ada_garis(m.group(0)) for m in
              re.finditer(r'<w:style [^>]*w:styleId="([^"]+)".*?</w:style>', gaya, flags=re.S)}
    a_body = doc.index("<w:body>") + len("<w:body>")
    body = doc[a_body:doc.index("</w:body>")]
    hasil = []
    for p0, p1, jenis in elemen_body(body):
        if jenis != "tbl":
            continue
        t = body[p0:p1]
        tpr = re.search(r"<w:tblPr>.*?</w:tblPr>", t, flags=re.S)
        tpr = tpr.group(0) if tpr else ""
        st = re.search(r'<w:tblStyle w:val="([^"]+)"', tpr)
        if re.search(r"<w:tblBorders>", tpr):
            garis = ada_garis(tpr)
        else:
            garis = gaya_h.get(st.group(1), False) if st else False
        baris = re.findall(r"<w:tr[ >].*?</w:tr>", t, flags=re.S)
        tengah = baris[2:-1]
        if tengah:
            bergaris = sum(1 for r in tengah if re.search(r'<w:(?:top|bottom) w:val="(?!nil|none)', r))
            if bergaris >= 0.5 * len(tengah):
                garis = True
            elif re.search(r"<w:tcBorders>", "".join(tengah)) and bergaris == 0:
                garis = False
        hasil.append(garis)
    return hasil


GARIS_TABEL = []        # FIX-GARIS-TABEL: diisi di main() dari docx
_FONT_UKUR = {}


def bagi_lebar_kolom(nat, mn, tersedia):
    """FIX-TABEL-ISI: lebar tiap kolom (pt). Muat -> lebar alami; tidak muat -> kolom terlebar
    dipadatkan sampai batas c yang sama (water-filling), tidak di bawah kata terpanjangnya.
    Hasil (lebar, maks. jumlah baris pecahan per sel) atau None bila minimum pun tidak muat."""
    if sum(nat) <= tersedia:
        return list(nat), 1.0
    if sum(mn) > tersedia:
        return None
    lo, hi = 0.0, max(nat)
    for _ in range(50):
        c = (lo + hi) / 2
        if sum(min(n, max(c, m)) for n, m in zip(nat, mn)) > tersedia:
            hi = c
        else:
            lo = c
    lebar = [min(n, max(lo, m)) for n, m in zip(nat, mn)]
    sisa = tersedia - sum(lebar)
    if sisa > 0:                       # sisa dibagi ke kolom yang dipadatkan
        padat = [i for i, (w, n) in enumerate(zip(lebar, nat)) if w < n]
        for i in padat:
            lebar[i] += sisa / len(padat)
    baris = max((n - 8.0) / max(w - 8.0, 1.0) for n, w in zip(nat, lebar))
    return lebar, baris


def _soft_hyphen(t):
    """FIX-TABEL-KATA-PANJANG: sisipkan soft hyphen pada token panjang yang benar-benar
    tak bisa dipecah: camelCase, singkatan bergaya CamelCASE, atau token dengan pemisah
    / . - _ # @. Kata normal (organizations, institutionalization) tidak disentuh."""
    def satu(m):
        w = m.group(0)
        if len(w) <= 12:
            return w
        camel = bool(re.search(r"[a-z][A-Z]|[A-Z]{2,}[a-z]", w))
        # FIX-TABEL-KATA-PANJANG: pemisah / . - _ # @ hanya untuk token mirip identitas/URL
        # (mengandung digit atau _#@), bukan senyawa biasa seperti "company-linked" atau
        # "jumping/boomerang" yang sudah punya titik patah alami dan tidak boleh menambah baris.
        simbol = bool(re.search(r"[/.\-_#@]", w)) and (
            bool(re.search(r"\d", w)) or bool(re.search(r"[_#@]", w))
            or bool(re.search(r"https?://|www\.|doi\.?", w, re.I)))
        if not (camel or simbol):
            return w
        w = re.sub(r"(?<=[a-z])(?=[A-Z])", "\xad", w)
        w = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "\xad", w)
        w = re.sub(r"(?<=[/.\-_])(?=\S)", "\xad", w)
        return w
    return re.sub(r"\S{13,}", satu, t)


def _soft_hyphen_ast(x):
    """Terapkan _soft_hyphen ke semua token Str pada AST tabel (rekursif)."""
    if isinstance(x, list):
        for y in x:
            _soft_hyphen_ast(y)
    elif isinstance(x, dict):
        if x.get("t") == "Str":
            x["c"] = _soft_hyphen(x["c"])
        for v in x.values():
            _soft_hyphen_ast(v)


def lebar_isi_tabel(tabel_list, ukuran=UKURAN_TABEL_PT, inset=11.0):
    """FIX-TABEL-ISI: (lebar alami, lebar minimum) tabel pandoc dalam pt untuk font isi tabel (10 pt):
    alami = jumlah lebar teks terpanjang tiap kolom (tanpa pemecahan baris), minimum = jumlah
    lebar kata terpanjang tiap kolom. Sel gabungan (colspan > 1) diabaikan. None bila gagal."""
    try:
        from PIL import ImageFont
        if "f" not in _FONT_UKUR:
            fnt = font_label_panel(100)
            _FONT_UKUR["f"] = fnt if hasattr(fnt, "getlength") else None
        f = _FONT_UKUR["f"]
        if f is None:
            return None
        ukur = lambda t: f.getlength(t) * ukuran / 100.0
        alami_t, minimum_t, kolom_t = 0.0, 0.0, []
        for tb in tabel_list:
            c = tb["c"]
            n = len(c[2])
            nat, mn = [0.0] * n, [0.0] * n
            kepala_r = list(c[3][1])
            baris = kepala_r + [r for body in c[4] for r in list(body[2]) + list(body[3])]
            sisa_rs = [0] * n           # FIX-TABEL-ROWSPAN: kolom yang masih ditempati sel gabungan vertikal
            for i_r, row in enumerate(baris):
                kol = 0
                if i_r == len(kepala_r):
                    sisa_rs = [0] * n
                for cell in row[1]:
                    while kol < n and sisa_rs[kol] > 0:
                        kol += 1
                    span = cell[3]
                    for c_ in range(kol, min(n, kol + span)):
                        sisa_rs[c_] = max(sisa_rs[c_], cell[2])
                    if span == 1 and kol < n:
                        for blk in cell[4]:
                            if blk.get("t") == "Table":
                                sub = lebar_isi_tabel([blk], ukuran, inset)
                                if sub:
                                    nat[kol] = max(nat[kol], sub[0])
                                    mn[kol] = max(mn[kol], sub[1])
                                continue
                            t = stringify(inlines_of(blk) or blk).strip()
                            # judul kolom boleh pecah (seperti di Word): hanya kata terpanjangnya
                            # yang menentukan lebar alami
                            if i_r >= len(kepala_r):
                                nat[kol] = max(nat[kol], ukur(t))
                            else:
                                max_w = max((ukur(w) * 1.06 for w in re.split(r"[ \t\n\xad]+", t)), default=0)
                                nat[kol] = max(nat[kol], max_w, ukur(t) / 2.0)
                            for w in re.split(r"[ \t\n\xad]+", t):  # spasi tak-putus = satu kata; soft hyphen = titik patah
                                mn[kol] = max(mn[kol], ukur(w))
                    kol += span
                sisa_rs = [max(0, x - 1) for x in sisa_rs]
            alami_t = max(alami_t, sum(x + inset for x in nat))
            minimum_t = max(minimum_t, sum(x + inset for x in mn))
            kolom_t.append(([x + inset for x in nat], [x + inset for x in mn]))
        return alami_t, minimum_t, kolom_t
    except Exception:
        return None


def render_chart_docx(docx_in, workdir, laporan, font_chart=None, ukuran_chart=11.0):
    """FIX-CHART: chart asli Word (c:chart) tidak dibaca pandoc. Tiap chart dirender
    LibreOffice dari docx mini (hanya paragraf chart itu), dipangkas ke kotak grafiknya,
    lalu digantikan gambar PNG di salinan docx. Ukuran tampil (wp:extent) tidak diubah."""
    import zipfile
    with zipfile.ZipFile(docx_in) as z:
        isi = {n: z.read(n) for n in z.namelist()}
    doc = isi["word/document.xml"].decode("utf-8")
    # FIX-SMARTART: SmartArt (diagram) dan kanvas gambar Word juga tidak dibaca pandoc -> dirender
    # dengan cara yang sama; ukuran tampilnya tetap ukuran Word (tanpa penyesuaian font chart).
    pola_chart = (r'<a:graphic [^>]*>\s*<a:graphicData uri="http://schemas.(?:openxmlformats.org/drawingml/2006/'
                  r'(?:chart|diagram)|microsoft.com/office/word/2010/wordprocessingCanvas)">.*?</a:graphic>')
    if not re.search(pola_chart, doc, flags=re.S):
        return docx_in, 0
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    awal, akhir = doc.index("<w:body>") + len("<w:body>"), doc.index("</w:body>")
    body = doc[awal:akhir]
    sect = re.search(r"<w:sectPr[ >].*?</w:sectPr>", body, flags=re.S)
    sect = sect.group(0) if sect else ""
    # FIX-CHART-HEADER: header/footer naskah penulis ikut tercetak dan terpotong ke gambar chart
    sect = re.sub(r"<w:(?:header|footer)Reference\b[^>]*/>|<w:titlePg\s*/>", "", sect)
    paras = re.findall(r"<w:p[ >].*?</w:p>", body, flags=re.S)
    para_chart = [x for x in paras if re.search(pola_chart, x, flags=re.S)]
    doc_asli = doc          # FIX-CHART-MINI: doc mutasi mengganti chart1; mini docx harus dari aslinya
    rels = isi["word/_rels/document.xml.rels"].decode("utf-8")
    # FIX-CHART-TNR: ganti jenis huruf chart ke font narasi, tetapi JANGAN paksa ukuran (sz).
    # Ukuran asli dipertahankan agar LibreOffice menata label pada kanvas chart aslinya;
    # memaksa 11 pt membuat label sumbu/legenda bertabrakan dan legenda terpotong.
    if font_chart:
        tx = ('<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr>'
              '<a:latin typeface="{f}"/><a:ea typeface="{f}"/><a:cs typeface="{f}"/>'
              '</a:defRPr></a:pPr><a:endParaRPr lang="en-US"/></a:p></c:txPr>').format(f=font_chart)
        for nama in [n for n in isi if re.match(r"word/charts/chart\d+\.xml$", n)]:
            x = isi[nama].decode("utf-8")
            x = re.sub(r'(<a:(?:latin|ea|cs) typeface=")[^"]*(")', r"\g<1>{}\2".format(font_chart), x)
            ujung = x.rfind("</c:chart>")   # FIX-CHART-TNR2: jangan timpa variabel akhir (</w:body>)
            ekor = re.sub(r"<c:txPr>.*?</c:txPr>", "", x[ujung:], flags=re.S)
            if "<c:externalData" in ekor:
                ekor = ekor.replace("<c:externalData", tx + "<c:externalData", 1)
            elif "<c:printSettings" in ekor:
                ekor = ekor.replace("<c:printSettings", tx + "<c:printSettings", 1)
            else:
                ekor = ekor.replace("</c:chartSpace>", tx + "</c:chartSpace>", 1)
            isi[nama] = (x[:ujung] + ekor).encode("utf-8")
    ctypes = isi["[Content_Types].xml"].decode("utf-8")
    if 'Extension="png"' not in ctypes:
        ctypes = ctypes.replace("<Default ", '<Default Extension="png" ContentType="image/png"/><Default ', 1)
    tmp = os.path.join(workdir, "_chart")
    os.makedirs(tmp, exist_ok=True)

    def _par_chart_terisolasi(par_xml, drawing_xml):
        m_ext = re.search(r"<wp:extent\b[^>]*/>", drawing_xml)
        m_gr = re.search(pola_chart, drawing_xml, flags=re.S)
        if m_ext and m_gr:
            m_docpr = re.search(r"<wp:docPr\b[^>]*(?:/>|>.*?</wp:docPr>)", drawing_xml, flags=re.S)
            docpr = m_docpr.group(0) if m_docpr else '<wp:docPr id="1" name="Chart"/>'
            return (
                '<w:p><w:r><w:drawing>'
                '<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
                ' distT="0" distB="0" distL="0" distR="0">'
                '{ext}<wp:effectExtent l="0" t="0" r="0" b="0"/>{docpr}<wp:cNvGraphicFramePr/>{gr}'
                '</wp:inline></w:drawing></w:r></w:p>'
            ).format(ext=m_ext.group(0), docpr=docpr, gr=m_gr.group(0))
        return re.sub(
            r"<w:r\b[^>]*>.*?</w:r>",
            lambda mr: mr.group(0) if re.search(pola_chart, mr.group(0), flags=re.S) else "",
            par_xml,
            flags=re.S,
        )

    n = 0
    for k, par in enumerate(para_chart, 1):
        jenis_g = "chart" if "drawingml/2006/chart" in par else "diagram"
        m_draw = re.search(r"<w:drawing\b[^>]*>(?:(?!</w:drawing>).)*?" + pola_chart + r".*?</w:drawing>", par, flags=re.S)
        drawing_xml = m_draw.group(0) if m_draw else par
        par_mini = _par_chart_terisolasi(par, drawing_xml)
        mini = os.path.join(tmp, "{}{}.docx".format(jenis_g, k))
        with zipfile.ZipFile(mini, "w", zipfile.ZIP_DEFLATED) as z:
            for nama, data in isi.items():
                if nama == "word/document.xml":
                    # FIX-CHART-MINI: indeks awal/akhir dihitung pada doc ASLI; memakai doc yang
                    # sudah dimutasi membuat mini docx chart berikutnya rusak (gagal dimuat).
                    data = (doc_asli[:awal] + par_mini + sect + doc_asli[akhir:]).encode("utf-8")
                z.writestr(nama, data)
        rc, out, err = jalankan_soffice(mini, tmp)
        pdf = mini[:-5] + ".pdf"
        if rc != 0 or not os.path.isfile(pdf):
            laporan["masalah"].append("Chart ke-{} gagal dirender LibreOffice: {}".format(k, (err or out)[-200:]))
            continue
        with fitz.open(pdf) as pdf_doc:      # FIX-MEMORI-FITZ
            hal = pdf_doc[0]
            kotak = None
            for g in hal.get_drawings():
                kotak = g["rect"] if kotak is None else kotak | g["rect"]
            for blk in hal.get_text("dict")["blocks"]:
                kotak = fitz.Rect(blk["bbox"]) if kotak is None else kotak | fitz.Rect(blk["bbox"])
            if kotak is None or kotak.is_empty:
                laporan["masalah"].append("Chart ke-{} kosong setelah dirender".format(k))
                continue
            nama_png = "{}_render_{}.png".format(jenis_g, k)
            hal.get_pixmap(dpi=300, clip=kotak + (-2, -2, 2, 2)).save(os.path.join(tmp, nama_png))
            # FIX-UKURAN-CHART: skala tampil = font narasi / font terbanyak asli chart.
            # Ukuran asli dipakai sebagai dasar agar layout internal chart (label/legenda)
            # tetap proporsional; template membatasi lebar tampil ke LEBAR-TEKS.
            ukuran = []
            for blk in hal.get_text("dict")["blocks"]:
                for baris in blk.get("lines", []):
                    for sp in baris["spans"]:
                        ukuran += [sp["size"]] * len(sp["text"].strip())
            median = sorted(ukuran)[len(ukuran) // 2] if ukuran else None
            skala = UKURAN_NARASI_PT / median if median else 1.0
            if jenis_g == "chart":
                alami = kotak.width + 4
                CHART_LEBAR[nama_png] = alami * skala
                if median:
                    # FIX-QA-CHART: ukuran efektif setelah template membatasi lebar ke LEBAR-TEKS
                    tampil = min(alami * skala, LEBAR_TEKS_PT)
                    CHART_EFEKTIF[nama_png] = median * tampil / alami
        with open(os.path.join(tmp, nama_png), "rb") as f:
            isi["word/media/" + nama_png] = f.read()
        rid = "rIdChartRender{}".format(k)
        rels = rels.replace("</Relationships>",
            '<Relationship Id="{}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            'Target="media/{}"/></Relationships>'.format(rid, nama_png))
        gambar = ('<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                  '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                  '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                  '<pic:nvPicPr><pic:cNvPr id="0" name="{n}"/><pic:cNvPicPr/></pic:nvPicPr>'
                  '<pic:blipFill><a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="{r}"/>'
                  '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                  '<pic:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
                  '</a:graphicData></a:graphic>').format(n=nama_png, r=rid)
        teks_par = "".join(re.findall(
            r"<w:t[^>]*>([^<]*)", re.sub(r"<w:drawing\b[^>]*>.*?</w:drawing>", "", par, flags=re.S)
        )).strip()
        is_ket_par = bool(teks_par) and (
            is_caption(teks_par) or (is_caption_lemah(teks_par) and not teks_par.endswith("."))
        )
        if teks_par and "<wp:anchor" in drawing_xml and not is_ket_par and m_draw:
            # Pisahkan chart mengambang dari paragraf narasi agar pandoc membacanya di posisi urut
            m_ext = re.search(r"<wp:extent\b[^>]*/>", drawing_xml)
            ext_tag = m_ext.group(0) if m_ext else '<wp:extent cx="{}" cy="{}"/>'.format(
                int((kotak.width + 4) * 12700), int((kotak.height + 4) * 12700))
            m_docpr = re.search(r"<wp:docPr\b[^>]*(?:/>|>.*?</wp:docPr>)", drawing_xml, flags=re.S)
            docpr_tag = m_docpr.group(0) if m_docpr else '<wp:docPr id="{}" name="{}"/>'.format(80000 + k, nama_png)
            par_img = (
                '<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:drawing>'
                '<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
                ' distT="0" distB="0" distL="0" distR="0">'
                '{ext}<wp:effectExtent l="0" t="0" r="0" b="0"/>{docpr}<wp:cNvGraphicFramePr/>{gr}'
                '</wp:inline></w:drawing></w:r></w:p>'
            ).format(ext=ext_tag, docpr=docpr_tag, gr=gambar)
            par_teks = par.replace(drawing_xml, "", 1)
            m_posv = re.search(r"<wp:positionV\b[^>]*>.*?<wp:posOffset>(-?\d+)</wp:posOffset>", drawing_xml, flags=re.S)
            sebelum_par = bool(m_posv and int(m_posv.group(1)) < 0)
            par_baru = (par_img + par_teks) if sebelum_par else (par_teks + par_img)
        else:
            par_baru = re.sub(pola_chart, lambda m: gambar, par, count=1, flags=re.S)
        doc = doc.replace(par, par_baru, 1)
        n += 1
    isi["word/document.xml"] = doc.encode("utf-8")
    isi["word/_rels/document.xml.rels"] = rels.encode("utf-8")
    isi["[Content_Types].xml"] = ctypes.encode("utf-8")
    keluar = os.path.join(workdir, "_naskah_chart.docx")
    with zipfile.ZipFile(keluar, "w", zipfile.ZIP_DEFLATED) as z:
        for nama, data in isi.items():
            z.writestr(nama, data)
    return keluar, n


def ubah_emf(workdir, laporan):
    """FIX-EMF: gambar EMF/WMF (vektor Windows) tidak dapat ditampilkan Typst. Tiap berkas
    dikonversi lewat LibreOffice ke PDF, dirender 300 dpi, lalu dipotong ke isi gambarnya
    (LibreOffice menaruhnya di halaman A4) dan disimpan sebagai PNG di folder yang sama."""
    berkas = [f for f in glob.glob(os.path.join(workdir, "media", "**", "*"), recursive=True)
              if f.lower().endswith((".emf", ".wmf"))]
    if not berkas:
        return
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    from PIL import Image, ImageChops
    tmp = os.path.join(workdir, "_emf")
    os.makedirs(tmp, exist_ok=True)
    for f in berkas:
        rc, _, err = jalankan_soffice(f, tmp)
        pdf = os.path.join(tmp, os.path.splitext(os.path.basename(f))[0] + ".pdf")
        if rc != 0 or not os.path.isfile(pdf):
            laporan["masalah"].append("Gambar {} (EMF/WMF) gagal dikonversi: {}".format(
                os.path.basename(f), err.strip()[-200:]))
            continue
        with fitz.open(pdf) as pdf_doc:      # FIX-MEMORI-FITZ
            pix = pdf_doc[0].get_pixmap(dpi=300)
        im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        bb = ImageChops.difference(im, Image.new("RGB", im.size, "white")).getbbox()
        if bb:
            im = im.crop((max(0, bb[0] - 4), max(0, bb[1] - 4),
                          min(im.width, bb[2] + 4), min(im.height, bb[3] + 4)))
        im.save(os.path.splitext(f)[0] + ".png", dpi=(300, 300))
    laporan["peringatan"].append("{} gambar EMF/WMF dikonversi ke PNG 300 dpi".format(len(berkas)))


def _tutup_kolom_sebelum(teks, p):
    """True hanya bila ']\\n' tepat sebelum indeks `p` menutup blok #kolom[...] /
    #kolom-lanjut[...], bukan penutup ']' milik #tabel(...)[...] yang tepat sebelumnya."""
    if p < 2 or teks[p - 2:p] != "]\n":
        return False
    k_idx = -1
    for m in re.finditer(r"^#kolom(?:-lanjut)?(?:\([^)\n]*\))?\[", teks[:p - 1], flags=re.M):
        k_idx = m.end() - 1
    if k_idx < 0:
        return False
    return akhir_kurung_typst(teks, k_idx) == p - 2


def gabung_kolom_apung(teks, keputusan):
    """FIX-APUNG-GABUNG: objek selebar halaman yang mengapung tidak perlu memutus kolom.
    Pola ']\\n<objek-apung>+\\n#kolom[\\n' digabung sehingga float dipicu dari dalam kolom dan
    teks mengalir utuh tanpa menumpuk dua segmen #kolom[...] pada halaman yang sama."""
    apung_keys = {k for k, v in keputusan.items() if v == "apung"}
    if not apung_keys:
        return teks
    while True:
        digabung = False
        for k in sorted(apung_keys):
            i = teks.find('"@K{}@"'.format(k))
            if i < 0:
                continue
            p = teks.rfind("\n", 0, i) + 1                      # awal baris objek
            if not _tutup_kolom_sebelum(teks, p):
                continue                                         # objek satu kolom / bukan awal celah
            cur = p
            jumlah_obj = 0
            ketemu_kolom = False
            while cur < len(teks):
                while cur < len(teks) and teks[cur] == "\n":
                    cur += 1
                if teks.startswith("#kolom[\n", cur):
                    ketemu_kolom = jumlah_obj > 0
                    break
                eol = teks.find("\n", cur)
                baris = teks[cur:len(teks) if eol < 0 else eol]
                mk = re.search(r'"@K(\d+)@"', baris)
                if not mk:
                    break
                obj_k = int(mk.group(1))
                if obj_k not in apung_keys:
                    break
                p_o, q_o = blok_objek(teks, obj_k)
                if p_o != cur or q_o <= cur:
                    break
                cur = q_o
                jumlah_obj += 1
            if ketemu_kolom:
                teks = teks[:p - 2] + teks[p:cur] + teks[cur + len("#kolom[\n"):]
                digabung = True
                break
        if not digabung:
            break
    return teks


def kueri_posisi(main):
    """Semua metadata berlabel -> {label tanpa <> (FIX-KUNCI-LABEL): (nilai, halaman, x, y)}."""
    kueri = ('query(metadata).filter(it => it.has("label")).map(it => (str(it.label), it.value, '
             'it.location().page(), it.location().position().x.pt(), it.location().position().y.pt()))')
    rc, out, err = jalankan([TYPST, "eval", "--root", BASE, "--font-path",
                             os.path.join(BASE, "fonts"), "--in", main, kueri])
    if rc != 0:
        return None, err[-300:]
    return {lbl: (nilai, hal, x, y) for lbl, nilai, hal, x, y in json.loads(out)}, ""


def blok_objek(teks, k):
    """(awal, akhir) teks pemanggilan objek k (#gambar satu baris; #tabel s.d. baris ']')."""
    i = teks.find('"@K{}@"'.format(k))
    p = teks.rfind("\n", 0, i) + 1
    if teks.startswith("#tabel(", p):
        q = teks.find("\n]\n", i)
        return p, q + 3
    q = teks.find("\n", i)
    return p, q + 1


def objek_penuh(panggil):
    """FIX-OBJEK-PENUH: True bila objek selebar halaman (aturan sama dengan template)."""
    if "penuh: true" in panggil:
        return True
    if "penuh: false" in panggil:
        return False
    m = re.search(r"lebar-word: ([\d.]+)pt", panggil)
    if m:
        return float(m.group(1)) > LEBAR_KOLOM_PT * 1.25
    m = re.search(r"jumlah-kolom: (\d+)", panggil)
    return bool(m) and int(m.group(1)) > 3


def objek_penuh_teks(teks, k):
    """FIX-UKUR-PENUH: True bila objek k pada teks body (nomor: k) selebar halaman.
    Dipakai ukur_kolom untuk mengecualikan isi tabel/gambar selebar halaman dari
    pengukuran kolom kiri/kanan (sel tabel tidak boleh menutupi kolom kiri yang pendek)."""
    m = re.search(r"#(?:gambar|tabel)\([^\n]*\bnomor: {}\b".format(k), teks)
    if not m:
        return False
    i = teks.rfind("\n", 0, m.start()) + 1
    j = teks.find("\n", m.start())
    return objek_penuh(teks[i:j if j >= 0 else len(teks)])


def objek_frozen_teks(teks, k):
    """True bila objek k pada teks body (nomor: k) memiliki parameter frozen: true, freeze-x:, atau freeze-y:."""
    if not teks:
        return False
    pola = re.compile(r"#(?:gambar|tabel|tabel-panjang)\((.*?)\)", re.DOTALL)
    for m in pola.finditer(teks):
        isi_arg = m.group(1)
        if re.search(r"\bnomor:\s*{}\b".format(k), isi_arg):
            if re.search(r"\bfrozen:\s*true\b", isi_arg):
                return True
            for fz_m in re.finditer(r"\bfreeze-([xy]):\s*(-?[\d.]+)pt", isi_arg):
                try:
                    if abs(float(fz_m.group(2))) > 0.05:
                        return True
                except ValueError:
                    pass
    return False


def _iter_blok_beku(teks):
    """Iterasi (args_str, blok_isi) untuk setiap panggilan #beku(...)[...] dan #beku-kol(...)[...]."""
    if not teks or ("#beku(" not in teks and "#beku-kol(" not in teks):
        return
    idx = 0
    while True:
        p1 = teks.find("#beku(", idx)
        p2 = teks.find("#beku-kol(", idx)
        if p1 < 0 and p2 < 0:
            break
        if p2 >= 0 and (p1 < 0 or p2 < p1):
            pos_beku = p2
            is_kol = True
            kp = pos_beku + len("#beku-kol")
        else:
            pos_beku = p1
            is_kol = False
            kp = pos_beku + len("#beku")
        kedalaman = 1
        j = kp + 1
        while j < len(teks) and kedalaman > 0:
            if teks[j] == "(":
                kedalaman += 1
            elif teks[j] == ")":
                kedalaman -= 1
            j += 1
        if kedalaman != 0:
            idx = pos_beku + 1
            continue
        args_str = teks[kp + 1:j - 1]
        pos_c = j
        while pos_c < len(teks) and teks[pos_c].isspace():
            pos_c += 1
        if pos_c >= len(teks) or teks[pos_c] != "[":
            idx = j
            continue
        isi_bag = []
        ok_blok = False
        while pos_c < len(teks) and teks[pos_c] == "[":
            kedalaman = 1
            k = pos_c + 1
            while k < len(teks) and kedalaman > 0:
                if teks[k] == "[":
                    kedalaman += 1
                elif teks[k] == "]":
                    kedalaman -= 1
                k += 1
            if kedalaman != 0:
                break
            isi_bag.append(teks[pos_c + 1:k - 1])
            ok_blok = True
            pos_c = k
            if not is_kol:
                break
            while pos_c < len(teks) and teks[pos_c].isspace():
                pos_c += 1
        if ok_blok:
            yield args_str, " ".join(isi_bag)
            idx = pos_c
        else:
            idx = pos_beku + 1


def pm_beku_teks(teks):
    """Set nomor pm (int) yang dibungkus #beku(...) / #beku-kol(...) dalam body.typ."""
    hasil = set()
    for _, blok_isi in _iter_blok_beku(teks):
        for m in re.finditer(r"#pm\((\d+)\)|#pf\((\d+),\s*\d+\)", blok_isi):
            hasil.add(int(m.group(1) or m.group(2)))
    return hasil


def pm_beku_bergeser_teks(teks):
    """Set nomor pm (int) dalam #beku/#beku-kol(dx, dy, ...) yang benar-benar digeser (dx != 0 atau dy != 0)."""
    hasil = set()
    for args_str, blok_isi in _iter_blok_beku(teks):
        m_xy = re.match(r"^\s*(-?[\d.]+)\s*pt\s*,\s*(-?[\d.]+)\s*pt\b", args_str)
        if m_xy:
            try:
                if abs(float(m_xy.group(1))) <= 0.05 and abs(float(m_xy.group(2))) <= 0.05:
                    continue
            except ValueError:
                pass
        for m in re.finditer(r"#pm\((\d+)\)|#pf\((\d+),\s*\d+\)", blok_isi):
            hasil.add(int(m.group(1) or m.group(2)))
    return hasil


def pm_leading_teks(teks):
    """Set nomor pm (int) dengan leading != 0pt (#set par atau #beku/#beku-kol freeze-leading) dalam body.typ."""
    if not teks or ("leading:" not in teks and "leadings:" not in teks):
        return set()
    hasil = set()
    for line in teks.splitlines():
        if "#set" not in line or "leading:" not in line:
            continue
        ml = re.search(r"#set\s+par\([^)]*\bleading\s*:\s*(-?[\d.]+)\s*pt", line)
        if not ml:
            continue
        try:
            val = float(ml.group(1))
        except ValueError:
            continue
        if abs(val) <= 0.0005:
            continue
        for mp in re.finditer(r"#pm\((\d+)\)|#pf\((\d+),\s*\d+\)", line):
            hasil.add(int(mp.group(1) or mp.group(2)))
    for args_str, blok_isi in _iter_blok_beku(teks):
        ada_leading = False
        m_fl = re.search(r"\bfreeze-leading\s*:\s*(-?[\d.]+)\s*pt", args_str)
        if m_fl:
            try:
                if abs(float(m_fl.group(1))) > 0.0005:
                    ada_leading = True
            except ValueError:
                pass
        if not ada_leading:
            m_fls = re.search(r"\bfreeze-leadings\s*:\s*\(([^)]*)\)", args_str)
            if m_fls:
                for it in m_fls.group(1).split(","):
                    it = it.strip()
                    if it in ("", "none", "auto"):
                        continue
                    try:
                        if abs(float(it.replace("pt", "").strip())) > 0.0005:
                            ada_leading = True
                            break
                    except ValueError:
                        pass
        if ada_leading:
            for mp in re.finditer(r"#pm\((\d+)\)|#pf\((\d+),\s*\d+\)", blok_isi):
                hasil.add(int(mp.group(1) or mp.group(2)))
    return hasil


def _rentang_pm_terkecuali(pos, pm_set):
    """Rentang [(hal, kol, y_a, y_b), ...] bagi blok #pm(n)/#pf(n, k) yang diizinkan off-grid."""
    rentang = []
    if not pos or not pm_set:
        return rentang
    for n in pm_set:
        v = pos.get("pm-{}".format(n))
        if v:
            h_pm = v[1]
            kol_pm = 0 if v[2] < 300 else 1
            y_a = v[3] - 2.0
            ve = pos.get("frag-akhir-{}-0".format(n))
            if ve:
                h_e = ve[1]
                kol_e = 0 if ve[2] < 300 else 1
                if (h_e, kol_e) == (h_pm, kol_pm):
                    # Di Typst nyata #pe() berada di baseline (ve[3] - v[3] > 4pt);
                    # jangan telan baris pertama paragraf berikutnya pada ve[3] + 11pt.
                    y_b = (ve[3] + 2.5) if (ve[3] - v[3] > 4.0) else (ve[3] + 13.0)
                    rentang.append((h_pm, kol_pm, y_a, y_b))
                else:
                    rentang.append((h_pm, kol_pm, y_a, 770.0))
                    rentang.append((h_e, kol_e, 100.0, ve[3] + 2.5))
            else:
                rentang.append((h_pm, kol_pm, y_a, y_a + 50.0))
        prefix_fa = "frag-awal-{}-".format(n)
        k_indices = []
        for lbl in pos:
            if lbl.startswith(prefix_fa):
                try:
                    ki = int(lbl[len(prefix_fa):])
                    if ki >= 1:
                        k_indices.append(ki)
                except ValueError:
                    pass
        for ki in sorted(k_indices):
            fa = pos.get("frag-awal-{}-{}".format(n, ki))
            if not fa:
                continue
            h_a = fa[1]
            kol_a = 0 if fa[2] < 300 else 1
            y_fa = fa[3] - 2.0
            fe = pos.get("frag-akhir-{}-{}".format(n, ki))
            if fe:
                h_e = fe[1]
                kol_e = 0 if fe[2] < 300 else 1
                if (h_e, kol_e) == (h_a, kol_a):
                    y_fe = (fe[3] + 2.5) if (fe[3] - fa[3] > 4.0) else (fe[3] + 13.0)
                    rentang.append((h_a, kol_a, y_fa, y_fe))
                else:
                    rentang.append((h_a, kol_a, y_fa, 770.0))
                    rentang.append((h_e, kol_e, 100.0, fe[3] + 2.5))
            else:
                rentang.append((h_a, kol_a, y_fa, y_fa + 50.0))
    return rentang


def tabel_tinggi(pos, k, batas=330.0):
    """FIX-TABEL-TINGGI: tabel (di tempat) yang tidak muat dalam satu halaman (tinggi > separuh
    area teks 660 pt) atau yang sudah terpotong lintas halaman tidak boleh dijadikan float
    (float tidak bisa dipotong sehingga isinya meluber keluar halaman); tetap di aliran teks
    dan dipotong lintas halaman. Tinggi dihitung dari penanda awal/akhir tabel."""
    ATAS, BAWAH = 102.4, 841.89 - 79.0
    P, A = pos.get("objek-posisi-{}".format(k)), pos.get("objek-akhir-{}".format(k))
    I = pos.get("objek-info-{}".format(k))
    if not P or not A:
        return False
    awal = I if I and I[1] >= P[1] else P
    if A[1] > awal[1]:
        return True                 # FIX-TABEL-TINGGI: sudah terpotong -> jangan dijadikan float
    tinggi = A[3] - awal[3]
    return tinggi > batas


def judul_bagian_sesudah(body, n):
    """FIX-OBJEK-JUDUL: nomor penanda (#pm) judul bagian utama (= JUDUL) pertama pada/sesudah
    paragraf n; objek tidak boleh tampil melewati judul ini."""
    if not n:
        return None
    nomor = [int(m.group(1)) for m in re.finditer(r"^= #pm\((\d+)\);", body, flags=re.M)]
    return min([x for x in nomor if x >= n], default=None)


# FIX-REF-SEPARAGRAF: beberapa entri referensi diketik dalam SATU paragraf tanpa Enter
RE_REF_TAHUN = re.compile(r"\((?:\d{4}[a-z]?|n\.\s?d\.)(?:,[^)]{0,30})?\)")
RE_REF_PENULIS = re.compile(r"[A-ZÀ-Ý][a-zà-ÿ'’\-]+(?:[\s\-][A-ZÀ-Ý][a-zà-ÿ'’\-]+)*,\s(?:[A-Z]\.\s?)+")
_KATA_ORG = r"(?:[A-ZÀ-Ý][\w&'’\-]*,?|of|and|for|on|the|in|&|\([A-Z]{2,}\))"
RE_REF_ORG = re.compile(_KATA_ORG + r"(?:\s" + _KATA_ORG + r"){0,14}\.\s\((?:\d{4}|n\.\s?d\.)")


def pecah_entri_referensi(inl):
    """FIX-REF-SEPARAGRAF: pisahkan entri referensi yang tergabung dalam satu paragraf. Titik pisah =
    awal token sesudah akhir entri (titik+spasi atau URL/DOI) yang berbentuk "Nama, I." atau nama lembaga
    "... . (" dan diikuti tahun dalam kurung; bagian sebelumnya harus sudah memuat tahun."""
    teks, awal = "", []
    for x in inl:
        awal.append(len(teks))
        teks += stringify([x]) if x.get("t") not in ("Space", "SoftBreak", "LineBreak") else " "
    titik, mulai = [], 0
    for i in range(2, len(inl)):
        x, sbl = inl[i], inl[i - 1]
        if x.get("t") not in ("Str", "Emph", "Strong", "Span") or sbl.get("t") not in ("Space", "SoftBreak", "LineBreak"):
            continue
        prev = inl[i - 2]
        pt = teks[awal[i - 2]:awal[i - 1]].strip()
        akhir_entri = pt.endswith((".", ")")) or prev.get("t") == "Link" or \
            re.search(r"https?://|^www\.|doi\.org|^doi:", pt)
        if not akhir_entri:
            continue
        sisa = teks[awal[i]:]
        if not (RE_REF_PENULIS.match(sisa) or RE_REF_ORG.match(sisa)):
            continue
        th = RE_REF_TAHUN.search(sisa[:220])
        if not th or not RE_REF_TAHUN.search(teks[awal[mulai]:awal[i]]):
            continue
        titik.append(i)
        mulai = i
    if not titik:
        return [inl]
    hasil, a = [], 0
    for t in titik:
        bag = inl[a:t]
        while bag and bag[-1].get("t") in ("Space", "SoftBreak", "LineBreak"):
            bag = bag[:-1]
        hasil.append(bag)
        a = t
    hasil.append(inl[a:])
    return hasil


def kosakata_naskah(items):
    """FIX-SUBSUB-KALIMAT: hitungan (kata ditulis huruf kecil, kata ditulis kapital di TENGAH kalimat)
    dari paragraf isi naskah -> membedakan nama diri (Sulu, Indonesia) dari kata biasa."""
    from collections import Counter
    kecil, tengah = Counter(), Counter()
    for it in items:
        if it.get("jenis") != "para" or not it.get("inl"):
            continue
        kata = re.findall(r"[^\s]+", stringify(it["inl"]))
        for i, w in enumerate(kata):
            for bag in re.split(r"[-–—/]", re.sub(r"^[\W_]+|[\W_]+$", "", w)):
                if not bag:
                    continue
                if bag.islower():
                    kecil[bag] += 1
                elif i > 0 and bag[:1].isupper() and not re.search(r"[.!?:][\"'”’)]*$", kata[i - 1]):
                    tengah[bag] += 1
    return kecil, tengah


def kalimat_subsub(inl, kosakata):
    """FIX-SUBSUB-KALIMAT: sub-sub-judul dalam Sentence case (hanya huruf pertama kata pertama kapital),
    tanpa mengubah singkatan (CBM, ASEAN, ReCAAP) dan nama diri (kata yang di naskah lebih sering ditulis
    kapital di tengah kalimat, atau yang menyambung nama diri sebelumnya: "Sulu Sea")."""
    kecil, tengah = kosakata
    st = {"pertama": True, "nama": False}

    def satu(ib):
        """True bila bagian kata ini diubah ke huruf kecil."""
        if not ib or not ib[:1].isupper() or len(ib) < 2 or ib[1:] != ib[1:].lower():
            st["nama"] = bool(ib) and ib[:1].isupper()          # singkatan / CamelCase = nama
            return False
        diri = tengah[ib] > 0 and (tengah[ib] >= kecil[ib.lower()] or st["nama"])
        st["nama"] = diri
        return not diri

    def ubah(w):
        if not re.sub(r"^[\W_]+|[\W_]+$", "", w):
            return w
        bagian = re.split(r"([-–—/])", w)
        hasil = []
        for i, b in enumerate(bagian):
            ib = re.sub(r"^[\W_]+|[\W_]+$", "", b)
            if st["pertama"] and ib:
                st["pertama"] = False                        # huruf pertama kata pertama tetap
                st["nama"] = False
            elif ib and satu(ib):
                b = b.replace(ib, ib.lower(), 1)
            hasil.append(b)
        return "".join(hasil)

    def jalan(xs):
        out = []
        for x in xs:
            t = x.get("t")
            if t == "Str":
                out.append({"t": "Str", "c": ubah(x["c"])})
            elif t in ("Emph", "Strong", "Underline", "SmallCaps"):
                out.append({"t": t, "c": jalan(x["c"])})
            elif t == "Span":
                out.append({"t": t, "c": [x["c"][0], jalan(x["c"][1])]})
            else:
                out.append(x)
        return out
    return jalan(inl)


def judul_bagian_sebelum(body, n):
    """FIX-OBJEK-JUDUL: penanda judul bagian utama terakhir sebelum paragraf n (awal bagian objek)."""
    if not n:
        return None
    nomor = [int(m.group(1)) for m in re.finditer(r"^= #pm\((\d+)\);", body, flags=re.M)]
    return max([x for x in nomor if x < n], default=None)


def kolom_akhir_tidak_seimbang(teks):
    """Akhir dokumen mengisi kiri dahulu; sisa ruang hanya boleh di kanan."""
    pembuka = list(re.finditer(r"^#kolom(?:-lanjut)?(?:\([^\n]*\))?\[", teks, re.M))
    if not pembuka:
        return teks
    m = pembuka[-1]
    return teks[:m.start()] + "#kolom-lanjut[" + teks[m.end():]


def _mundur_sebelum_judul(teks, pos):
    """Mundurkan titik sisip ke sebelum judul (= #pm...) dan #celah() di atasnya
    agar objek lebar tidak pernah memisahkan judul dari paragraf pertamanya."""
    while pos > 0:
        cur = pos
        while cur > 0 and teks[cur - 1:cur] == "\n":
            ls = teks.rfind("\n", 0, cur - 1) + 1
            if teks[ls:cur - 1].strip():
                break
            cur = ls
        prev_start = teks.rfind("\n", 0, cur - 1) + 1 if cur > 0 else 0
        prev_line = teks[prev_start:cur - 1] if cur > 0 else ""
        if re.match(r"^=+\s+#pm\(", prev_line) or prev_line == "#celah()":
            pos = prev_start
            continue
        break
    return pos


def _sebelumnya_judul(teks, nomor):
    """True bila baris non-kosong/non-#celah() tepat sebelum #pm(nomor) adalah judul."""
    m = re.search(r"#pm\({}\);".format(nomor), teks)
    if not m:
        return False
    ls = teks.rfind("\n", 0, m.start()) + 1
    pre = _mundur_sebelum_judul(teks, ls)
    return pre < ls and bool(re.search(r"^=+\s+#pm\(", teks[pre:ls], re.M))


def susun_teks(body_dasar, keputusan, hapus=None, akhir_seimbang=False):
    """FIX-ATURAN-OBJEK: terapkan keputusan ke teks body.
    tempat = di posisi naskah; lanjut = segmen teks SEBELUM objek tidak diseimbangkan
    (kolom kiri penuh, kanan boleh menggantung) sehingga objek mulai di atas halaman berikut;
    kecil = gambar raster diperkecil (skala); tunda = float dipicu dari paragraf pertama
    halaman berikut (objek tidak pernah mendahului teks sebelumnya). hapus = objek yang
    dihilangkan sementara (probe untuk mencari paragraf target penundaan)."""
    teks = body_dasar
    # FIX-CELAH-GAMBAR-DAFTAR: float selebar halaman yang langsung diikuti daftar: celah 11 pt
    # yang semula di atas daftar dipindah ke sesudah float, bukan dihapus, agar jarak
    # paragraf->daftar tetap ada tanpa membuat grup daftar tidak muat di dasar kolom.
    teks = re.sub(r'#celah\(\)\n(#gambar\([^\n]*keputusan: (?:"@K\d+@"|"apung")[^\n]*\))\n\n(#butir\()',
                  r'\1\n\n#celah()\n\2', teks)
    # FIX-TABEL-GESER & FIX-SANDWICH-GESER: objek selebar halaman tetap di aliran teks tetapi
    # dimulai di paragraf target; mendukung beberapa objek berurutan menuju target yang sama
    # (mis. Figure 1 + Table 4 menempel rapat setelah teks di puncak halaman).
    daftar_geser = []
    for k in sorted(keputusan):
        kp = keputusan[k]
        if kp["jenis"] not in ("geser", "pindah_pita") or k == hapus or not kp.get("target"):
            continue
        p, q = blok_objek(teks, k)
        if not _tutup_kolom_sebelum(teks, p) or not teks.startswith("#kolom[\n", q):
            continue
        objek = teks[p:q]
        teks = teks[:p - 2] + teks[q + len("#kolom[\n"):]
        daftar_geser.append((k, kp["target"], objek))
    for k, tgt_k, objek in daftar_geser:
        t = teks.find("#pm({});".format(tgt_k))
        if t < 0:
            continue
        t = teks.rfind("\n", 0, t) + 1
        t = _mundur_sebelum_judul(teks, t)
        teks = teks[:t] + "]\n" + objek + "#kolom[\n" + teks[t:]
    teks = re.sub(r"#kolom\[\s*\]\n", "", teks)
    # FIX-PITA-TABEL-ATAS: pita teks di atas tabel lintas halaman dipindah ke segmen sesudah tabel
    for k in sorted(keputusan):
        kp = keputusan[k]
        if kp["jenis"] != "pindah_pita" or k == hapus or not kp.get("n_pm"):
            continue
        teks = pindah_pita_atas_tabel(teks, k, kp["mode"], kp["n_pm"], kp.get("teks_baris", ""))
    teks = re.sub(r"#kolom\[\s*\]\n", "", teks)
    # FIX-URUTAN-TUNDA: urut naik -> objek tunda dengan paragraf pemicu yang sama tersusun sesuai
    # urutan naskah (yang disisipkan belakangan berada sesudah yang lebih dulu)
    for k in sorted(keputusan):
        kp = keputusan[k]
        if kp["jenis"] != "tunda" and k != hapus:
            continue
        teks = gabung_kolom_apung(teks, {k: "apung"})
        p, q = blok_objek(teks, k)
        objek, teks = teks[p:q], teks[:p] + teks[q:]
        if k == hapus:
            continue
        t = teks.find("#pm({});".format(kp["target"]))
        if t < 0:
            teks = teks[:p] + objek + teks[p:]          # target tak ada: kembalikan
            continue
        t = _mundur_sebelum_judul(teks, teks.rfind("\n", 0, t) + 1)
        teks = teks[:t] + objek + "\n" + teks[t:]
    # FIX-APUNG-BERURUTAN: gabungkan semua segmen #kolom[...] yang hanya dipisahkan
    # oleh satu atau lebih objek apung (atas/bawah/tunda) sebelum placeholder @K..@ diganti,
    # agar dua blok #kolom[...] tidak menumpuk pada halaman yang sama dan memecah aliran teks.
    apung_semua = {
        k: "apung" for k, kp in keputusan.items()
        if kp["jenis"] in ("atas", "bawah", "tunda") and k != hapus
    }
    if apung_semua:
        teks = gabung_kolom_apung(teks, apung_semua)
    while True:
        m_gab = None
        for m_k in re.finditer(r"\]\n\s*#kolom\[\n", teks):
            if _tutup_kolom_sebelum(teks, m_k.start() + 2):
                m_gab = m_k
                break
        if m_gab is None:
            break
        sep = "" if teks[:m_gab.start()].endswith("\n\n") else "\n"
        teks = teks[:m_gab.start()] + sep + teks[m_gab.end():]
    for k in sorted(keputusan):
        kp = keputusan[k]
        if kp["jenis"] == "lanjut" and k != hapus:
            p, _ = blok_objek(teks, k)
            s = teks.rfind("#kolom[", 0, p)
            if s >= 0:
                teks = teks[:s] + "#kolom-lanjut[" + teks[s + len("#kolom["):]
        if kp["jenis"] == "tunda":
            # FIX-TUNDA-BAWAH: gambar satu kolom yang ditunda (atau objek tunda dengan letak="bawah"
            # untuk memecah tumpukan 3 objek berurutan) diletakkan di dasar halaman/kolom.
            blok_k = body_dasar[slice(*blok_objek(body_dasar, k))]
            nilai = "bawah" if (
                kp.get("letak") == "bawah"
                or (blok_k.startswith("#gambar(") and not objek_penuh(blok_k))
            ) else "apung"
        else:
            nilai = kp["jenis"] if kp["jenis"] in ("atas", "bawah") else "tempat"
        # FIX-OPTIMASI-SKALA: skala hanya untuk #gambar (#tabel tidak punya argumen skala)
        p_k = teks.find('"@K{}@"'.format(k))
        gbr = teks.startswith("#gambar(", teks.rfind("\n", 0, p_k) + 1)
        tambahan = ', skala: {:.3f}'.format(kp["skala"]) if "skala" in kp and gbr else ""
        teks = teks.replace('"@K{}@"'.format(k), '"{}"{}, nomor: {}'.format(nilai, tambahan, k))  # FIX-NOMOR-OBJEK
    # FIX-CELAH-AWAL-KOLOM: celah sebelum judul tepat di awal segmen kolom (sesudah objek lebar)
    # membuat judul turun satu baris dan tidak sejajar dengan baris pertama kolom sebelahnya
    teks = re.sub(r"(^#kolom(?:-lanjut)?(?:\([^)\n]*\))?\[\n)#celah\(\)\n", r"\1", teks, flags=re.M)
    # FIX-CELAH-GAMBAR-DAFTAR-AKHIR: float yang ditunda disisipkan sebelum #pm daftar, sehingga
    # celah yang semula di atas daftar berpindah ke atas float. Pindahkan ke sesudah float
    # agar jarak paragraf->daftar tetap terlihat.
    teks = re.sub(r'#celah\(\)\n(#gambar\([^\n]*keputusan: "[^"]+"[^\n]*\))\n\n(#butir\()',
                  r'\1\n\n#celah()\n\2', teks)
    return teks if akhir_seimbang else kolom_akhir_tidak_seimbang(teks)


def tabel_baris_body(teks, k):
    """FIX-TABEL-PANJANG-INFLOW: jumlah baris tabel sebenarnya pada pemanggilan objek k.
    Pandoc dapat menulis satu baris tabel per baris sumber (sel inline: "[..], [..]") ATAU
    satu sel per baris (table.cell(...)). Hitung sesuai format yang dipakai agar tidak
    menghitung sel sebagai baris atau membagi baris yang sudah benar."""
    blk = teks[slice(*blok_objek(teks, k))]
    if not blk.startswith("#tabel("):
        return 0
    i = blk.find("#table(")
    if i < 0:
        return 0
    m_kol = re.search(r"jumlah-kolom:\s*(\d+)", blk[:i])
    jml_kol = max(1, int(m_kol.group(1))) if m_kol else 1
    isi = blk[i:]
    # Format baris-per-baris: tiap baris tabel dimulai dengan "[" (sel inline).
    baris_inline = sum(1 for ln in isi.splitlines() if ln.strip().startswith("["))
    if baris_inline:
        return baris_inline
    # Format sel-per-baris: hitung table.cell(...) lalu bagi dengan jumlah kolom.
    jml_sel = sum(1 for ln in isi.splitlines()
                  if ln.strip().startswith(("table.cell(", "[")))
    return int(math.ceil(jml_sel / float(jml_kol)))


def _tabel_lintas_sejati(body, k, info, akhir, tabel_panjang=()):
    """True hanya bila tabel benar-benar terlalu tinggi untuk satu halaman (tidak boleh diapungkan),
    bukan tabel ringkas (< 15 baris & tinggi total <= 560 pt) yang kebetulan terpotong di dasar halaman."""
    if k in tabel_panjang:
        return True
    if not (akhir and info and akhir[1] != info[1]):
        return False
    if tabel_baris_body(body, k) >= 15 or (akhir[1] - info[1]) >= 2:
        return True
    tinggi_total = max(0.0, 762.0 - info[3]) + max(0.0, akhir[3] - 102.4)
    return tinggi_total > 560.0


def label_dan_nomor(body_dasar, k):
    """FIX-URUTAN-LABEL: (keluarga, nomor) objek dari label "Figure 3." / "Table 2."."""
    blk = body_dasar[slice(*blok_objek(body_dasar, k))]
    m = re.search(r"label: \[(Figure|Gambar|Table|Tabel)\s+(\d+)", blk)
    if not m:
        return None
    fam = "fig" if m.group(1).lower() in ("figure", "gambar") else "tab"
    return fam, int(m.group(2))


def urutan_label_buruk(body_dasar, pos):
    """FIX-URUTAN-LABEL: pasangan (k_bawah, k_atas) yang objek bernomor lebih tinggi tampil
    di halaman/posisi lebih awal daripada objek bernomor lebih rendah pada keluarga yang sama.
    Hanya berlaku untuk Figure/Gambar (aturan urutan gambar), bukan tabel."""
    fams = {}
    for k in sorted(pos):
        m = re.match(r"objek-info-(\d+)$", k)
        if not m:
            continue
        kk = int(m.group(1))
        ln = label_dan_nomor(body_dasar, kk)
        if ln and ln[0] == "fig":
            fams.setdefault("fig", []).append((ln[1], kk))
    for lst in fams.values():
        lst.sort()
        for (n1, k1), (n2, k2) in zip(lst, lst[1:]):
            I1, I2 = pos.get("objek-info-{}".format(k1)), pos.get("objek-info-{}".format(k2))
            if I1 and I2 and (I2[1], I2[3]) < (I1[1], I1[3]):
                yield k1, k2


def putuskan_objek(body_dasar, body_path, workdir, pdf, keputusan, peta_objek):
    """FIX-ATURAN-OBJEK: kompilasi berulang; objek dinilai berurutan dan hanya objek PERTAMA
    yang belum benar yang dinaikkan satu tingkat: tempat -> lanjut -> kecil (raster) -> tunda.
    Tabel: tempat -> lanjut (tabel boleh terpotong, tidak pernah ditunda)."""
    BAWAH, ATAS = 841.89 - 79.0, 102.4
    cetak("4a. Menentukan posisi objek (di tempat / atas / bawah / halaman berikut)")
    log = LogCetak()
    main = os.path.join(workdir, "main.typ")
    sesudah = {k: n for (k, _, n) in peta_objek}
    coba_atas = set()       # FIX-ATAS-SAMA: objek yang sudah dicoba ke atas halaman penandanya
    coba_lubang = set()
    # FIX-PITA-ATURAN: objek selebar halaman & PDF ukur untuk pemeriksaan pita teks
    penuh_obj = {k: objek_penuh(body_dasar[slice(*blok_objek(body_dasar, k))]) for k in keputusan}
    # FIX-TABEL-PANJANG-INFLOW: tabel >=15 baris selalu in-flow; biarkan Typst memotongnya
    tabel_panjang = {k for k in keputusan if tabel_baris_body(body_dasar, k) >= 15}
    pdf_pita = os.path.join(workdir, "_pita.pdf")

    def tulis(teks):
        with open(body_path, "w", encoding="utf-8") as f:
            f.write(teks)

    for putaran in range(6 * len(keputusan) + 4):
        teks = susun_teks(body_dasar, keputusan)
        tulis(teks)
        pos, err = kueri_posisi(main)
        if pos is None:
            log.append("Kueri posisi objek gagal: " + err)
            # FIX-TIDAK-KONVERGEN: objek di tempat yang posisinya berosilasi (tata letak Typst
            # tidak konvergen) -> coba objek itu ke atas, lalu dasar, halaman yang sama; objek
            # dicoba berurutan (selebar halaman dulu) sampai dokumen dapat disusun lagi.
            pulih = None
            calon_k = sorted(
                (k for k in keputusan
                 if keputusan[k]["jenis"] in ("tempat", "kecil")
                 and not body_dasar[slice(*blok_objek(body_dasar, k))].startswith("#tabel(")),
                key=lambda k: (not penuh_obj.get(k), k))
            for k in calon_k:
                for arah in ("atas", "bawah"):
                    coba = dict(keputusan)
                    coba[k] = dict(keputusan[k], jenis=arah)
                    coba[k].pop("target", None)
                    tulis(susun_teks(body_dasar, coba))
                    pos, err2 = kueri_posisi(main)
                    if pos is not None:
                        pulih = (k, coba[k])
                        break
                if pulih:
                    break
            if not pulih:
                break
            keputusan[pulih[0]] = pulih[1]
            log.append("Objek {} -> {} (tata letak di tempat tidak konvergen)".format(pulih[0], pulih[1]["jenis"]))
            continue
        ubah = None
        luber_k = {k_l for k_l, _, _ in objek_luber(pos)}       # FIX-OBJEK-LUBER
        for k in sorted(keputusan):
            kp = keputusan[k]
            if k in tabel_panjang:
                # FIX-TABEL-PANJANG-INFLOW: tabel panjang tidak boleh mengapung/geser;
                # paksa in-flow agar Typst memotongnya di batas halaman. "pindah_pita" juga
                # in-flow (tabel tetap di tempat, hanya teks pita yang dipindah).
                if kp.get("jenis") not in ("tempat", "geser", "pindah_pita", "bawah"):
                    ubah = (k, {"jenis": "tempat"})
                    break
                continue
            # FIX-ATAS-SAMA: objek yang dipicu dari paragraf pertama halaman penandanya harus benar-benar
            # tampil di halaman itu; bila tidak (tidak muat), barulah ditunda ke atas halaman berikutnya
            if kp["jenis"] == "tunda" and kp.get("maju_hal") and kp.get("lanjut"):
                I_m = pos.get("objek-info-{}".format(k))
                if not (I_m and I_m[1] == kp["maju_hal"] and k not in luber_k):
                    h_jdl_m = judul_bagian_sesudah(body_dasar, sesudah.get(k))
                    if h_jdl_m is not None and kp["lanjut"] > h_jdl_m:
                        ubah = (k, {"jenis": "tunda", "target": kp["target"], "maju": True})
                        log.append("Objek {}: ditahan di atas hlm {} agar tidak melewati judul bagian".format(
                            k, kp["maju_hal"]))
                    else:
                        ubah = (k, {"jenis": "tunda", "target": kp["lanjut"]})
                        log.append("Objek {}: tidak muat di atas hlm {} -> ke atas halaman berikutnya".format(
                            k, kp["maju_hal"]))
                    break
                continue
            if kp["jenis"] in ("tunda", "geser", "pindah_pita"):
                continue
            P, I = pos.get("objek-posisi-{}".format(k)), pos.get("objek-info-{}".format(k))
            if not P or not I:
                continue
            (_, hp, xp, yp), (nilai, ho, xo, yo) = P, I
            kolom_obj = not objek_penuh(body_dasar[slice(*blok_objek(body_dasar, k))])   # FIX-OBJEK-PENUH
            if kolom_obj:     # objek satu kolom: bandingkan per kolom
                kol = lambda x: 0 if x < 300 else 1
                ok = (ho, kol(xo)) == (hp, kol(xp)) and yo >= yp - 1
                kol_brk = (hp, 1) if kol(xp) == 0 else (hp + 1, 0)
                ok = ok or (BAWAH - yp < 11.5 and (ho, kol(xo)) == kol_brk and yo < ATAS + 30)
            else:
                ok = (ho == hp and yo >= yp - 1) or (BAWAH - yp < 11.5 and ho == hp + 1 and yo < ATAS + 30)
            if kp["jenis"] in ("atas", "bawah"):      # FIX-PITA-ATURAN: cukup di halaman penandanya
                ok = ho == hp
            if ok and k not in luber_k:
                continue
            awal, akhir_b = blok_objek(body_dasar, k)
            panggil = body_dasar[awal:akhir_b]
            tabel = panggil.startswith("#tabel(")
            chart = "chart_render_" in panggil
            # FIX-GRID-RATA: aturan lama "objek tetap di tempat, teks sebelumnya diregangkan"
            # (FIX-ATURAN-OBJEK2) dihapus: peregangan merusak kesejajaran baris kiri-kanan.
            # Objek yang tidak muat diperkecil (kecil) atau ditunda; sisanya oleh optimasi_skala.
            R = BAWAH - yp
            if kp["jenis"] == "tempat" and tabel and tabel_tinggi(pos, k):
                # FIX-TABEL-GESER: tabel tinggi yang tidak bisa dimulai di sisa halaman penandanya
                # (melompat ke halaman berikutnya, menyisakan ruang kosong) -> posisinya di aliran teks
                # digeser ke paragraf pertama halaman berikutnya: paragraf sesudahnya mengisi ruang itu.
                if ho > hp:
                    ubah = (k, {"jenis": "geser"})
                else:
                    log.append("Tabel {}: tinggi/terpotong -> tetap di tempat (dipotong lintas halaman)".format(k))
                    continue
            if kp["jenis"] == "tempat" and tabel and not ubah and not tabel_tinggi(pos, k):
                ubah = (k, {"jenis": "tunda"})
                log.append("Tabel {} -> tunda (ringkas 1 halaman; ke puncak halaman berikut)".format(k))
            if ubah and ubah[1]["jenis"] == "geser":
                pass
            elif kp["jenis"] == "tempat" and chart:
                ubah = (k, {"jenis": "tunda"})
            elif kp["jenis"] == "tempat" and not tabel and not chart:
                # kecil: hitung skala gambar agar blok muat di sisa ruang dari penandanya
                m = re.search(r'#gambar\("([^"]+)"', panggil)
                skala = 0.0
                try:
                    from PIL import Image
                    with Image.open(os.path.join(BASE, m.group(1).lstrip("/"))) as im:
                        wpx, hpx = im.size
                    penuh = "penuh: true" in panggil or (
                        "penuh: false" not in panggil and
                        float(re.search(r"lebar-word: ([\d.]+)pt", panggil).group(1)) > LEBAR_KOLOM_PT * 1.25)
                    lebar = 442.2 if penuh else LEBAR_KOLOM_PT
                    
                    # UBAH MENJADI:
                    h_img_asli = lebar * hpx / float(wpx)
                    # Jika gambar selebar halaman menyisakan ruang tanggung (1 s.d. 5 baris),
                    # kecilkan gambar agar sisa ruang di bawahnya bertambah minimal 7 baris (77 pt)
                    ruang_tersisa = 660.0 - (h_img_asli + 33.0)
                    baris_tersisa = math.floor(ruang_tersisa / 11.0)
                    if penuh and 1 <= baris_tersisa <= 5:
                        h_target = 660.0 - (7 * 11.0) - 33.0
                        skala = h_target / h_img_asli
                    else:
                        ruang = math.floor((BAWAH - yp) / 11.0 + 0.001) * 11 - 22
                        skala = (ruang - 11.0) / h_img_asli
                    
                    
                except Exception as e:
                    log.append("Skala objek {} tak terhitung: {}".format(k, e))
                if kp["jenis"] == "tempat" and kolom_obj and skala < 0.7:
                    skala = 0.0
                ubah = (k, {"jenis": "kecil", "skala": skala}) if 0.7 <= skala < 1 else None
                log.append("Objek {}: sisa {:.0f} pt di hlm {}, tinggi {:.0f} pt, "
                           "skala perlu {:.2f}".format(k, R, hp, float(nilai[1]), skala))   # FIX-LOG-KEPUTUSAN
                if ubah is None:
                    ubah = (k, {"jenis": "tunda"})
            elif kp["jenis"] == "kecil":
                ubah = (k, {"jenis": "tunda"})
            elif kp["jenis"] in ("atas", "bawah"):     # FIX-PITA-ATURAN: tak muat di halamannya
                ubah = (k, {"jenis": "tunda"})
            if ubah and ubah[1]["jenis"] in ("tunda", "geser"):
                # probe tanpa objek: paragraf pertama sesudah penanda objek yang mulai di
                # halaman/kolom berikutnya menjadi pemicu float.
                tulis(susun_teks(body_dasar, keputusan, hapus=k))
                pos2, err = kueri_posisi(main)
                target = None
                if pos2:
                    P2 = pos2.get("objek-posisi-{}".format(k))
                    for n in range(sesudah.get(k) or 10 ** 9, 10 ** 6):
                        q = pos2.get("pm-{}".format(n))
                        if q is None:
                            break
                        if kolom_obj:
                            lewat = (q[1], 0 if q[2] < 300 else 1) > (hp, 0 if xp < 300 else 1)
                        else:
                            lewat = q[1] > hp
                        if lewat:
                            target = n
                            break
                if target is None:
                    log.append("Objek {}: tidak ada paragraf untuk penundaan; tetap di tempat".format(k))
                    ubah = None
                    continue
                # FIX-ATAS-SAMA: urutan aturan objek = di tempat -> atas halaman yang sama -> ... -> atas halaman
                # berikutnya. Sebelum ditunda, objek dipicu dari paragraf pertama halaman penandanya (tetap di
                # dalam bagiannya) agar naik ke atas halaman itu; hasilnya diperiksa pada putaran berikutnya.
                if ubah[1]["jenis"] == "tunda" and kp["jenis"] in ("tempat", "kecil") and k not in coba_atas \
                        and pos2 and "target" not in ubah[1] and not tabel:
                    coba_atas.add(k)
                    h_sbl0 = judul_bagian_sebelum(body_dasar, sesudah.get(k)) or 0
                    awal_h = [int(kk[3:]) for kk, q in pos2.items() if kk.startswith("pm-") and q[1] == hp
                              and h_sbl0 < int(kk[3:]) < (sesudah.get(k) or 0)]
                    if awal_h:
                        min_awal = min(awal_h)
                        def _halangi_maju(k_sbl):
                            kp_sbl = keputusan[k_sbl]
                            I_sbl = pos2.get("objek-info-{}".format(k_sbl))
                            if penuh_obj.get(k) and I_sbl and I_sbl[1] == hp:
                                return True
                            if kp_sbl.get("jenis") in ("tunda", "tempat", "geser"):
                                ref_t = kp_sbl.get("target") or sesudah.get(k_sbl) or 0
                                if ref_t > min_awal:
                                    return True
                            return False
                        if any(_halangi_maju(k_sbl) for k_sbl in keputusan
                               if k_sbl < k and penuh_obj.get(k_sbl) == penuh_obj.get(k)):
                            awal_h = []
                    if awal_h:
                        ubah = (k, {"jenis": "tunda", "target": min(awal_h), "maju": True, "maju_hal": hp,
                                    "lanjut": target})
                        log.append("Objek {}: dicoba ke atas hlm {} (halaman penandanya)".format(k, hp))
                        break
                # FIX-OBJEK-JUDUL: penundaan tidak boleh melewati judul bagian berikutnya (mis. gambar
                # akhir HASIL tidak boleh tampil sesudah judul KESIMPULAN): coba dulu ke atas halaman
                # penandanya; bila sudah, objek dipicu tepat sebelum judul itu.
                h_jdl = judul_bagian_sesudah(body_dasar, sesudah.get(k))
                if h_jdl is not None and target > h_jdl and ubah[1]["jenis"] == "geser":
                    target = h_jdl                  # tabel tetap sebelum judul bagian berikutnya
                elif h_jdl is not None and target > h_jdl and pos2:
                    # dipicu dari paragraf pertama halaman penandanya -> objek naik ke atas halaman itu,
                    # teks sebelum penanda mengalir di bawahnya, judul bagian menyusul sesudah objek
                    # ... tetapi tidak sebelum judul bagian objek itu sendiri (tetap di bagiannya)
                    h_sbl = judul_bagian_sebelum(body_dasar, sesudah.get(k)) or 0
                    awal_hal = [int(kk[3:]) for kk, q in pos2.items() if kk.startswith("pm-") and q[1] == hp
                                and int(kk[3:]) > h_sbl]
                    maju = min(awal_hal) if awal_hal else None
                    if maju is not None and maju < (sesudah.get(k) or 0):
                        target = maju
                        ubah[1]["maju"] = True
                        log.append("Objek {}: ke atas hlm {} (dipicu paragraf {}) agar tidak melewati judul "
                                   "bagian".format(k, hp, maju))
                    else:
                        target = h_jdl
                        log.append("Objek {}: penundaan dibatasi sebelum judul bagian (paragraf {})".format(k, h_jdl))
                ubah[1]["target"] = target
            if ubah:
                break
        if not ubah:
            # FIX-PITA-ATURAN: semua objek sudah benar posisinya -> periksa pita teks < 5 baris.
            # Pita di atas objek -> objek ke atas halaman yang sama; pita di bawah -> ke dasarnya;
            # pita di antara dua objek -> objek atas naik (atau objek bawah turun). Objek yang
            # sudah atas/bawah dan masih melanggar -> ditunda ke atas halaman berikut.
            rc_p, _, _ = jalankan([TYPST, "compile", "--root", BASE, "--font-path",
                                   os.path.join(BASE, "fonts"), main, pdf_pita])
            for pt in (pita_kecil(pdf_pita, pos, penuh_obj) if rc_p == 0 else []):
                if pt["letak"] == "tengah":
                    # FIX-SANDWICH-BAWAH: bila masih ada teks di bawah objek kedua (objek bawah
                    # berada di tengah halaman sehingga teks terjepit di antara dua objek), dorong
                    # objek bawah ke dasar halaman agar kedua porsi teks menyatu di atasnya.
                    k_a, k_b = pt["atas"], pt["bawah"]
                    j_a = keputusan.get(k_a, {}).get("jenis")
                    j_b = keputusan.get(k_b, {}).get("jenis")
                    I_b = pos.get("objek-info-{}".format(k_b))
                    A_b = pos.get("objek-akhir-{}".format(k_b))
                    lintas_b = _tabel_lintas_sejati(body_dasar, k_b, I_b, A_b, tabel_panjang)
                    if pt.get("ada_bawah") and not lintas_b and j_b in ("tempat", "kecil"):
                        kp_b = dict(keputusan[k_b], jenis="bawah")
                        for mk in ("target", "mode", "n_pm", "teks_baris", "maju", "maju_hal", "lanjut", "letak"):
                            kp_b.pop(mk, None)
                        ubah = (k_b, kp_b)
                        log.append("Objek {}: teks terjepit {} baris di antara Objek {} dan Objek {} di hlm {} "
                                   "-> dorong Objek {} ke dasar halaman".format(
                                       k_b, pt["baris"], k_a, k_b, pt["hal"], k_b))
                        break
                    # FIX-SANDWICH-RULE: teks < 7 baris terjepit di antara Objek k_atas dan k_bawah.
                    # Solusi 1: bila k_atas adalah float (tunda/atas) dan k_bawah adalah objek in-flow
                    # (tempat/geser) serta baris teks >= 3, ubah k_atas menjadi 'geser' ke target k_bawah
                    # sehingga teks naik ke puncak halaman (sebelum k_atas) dan k_atas menempel rapat
                    # dengan k_bawah.
                    if (j_a in ("tunda", "atas") and j_b in ("tempat", "geser")
                            and pt["baris"] >= PITA_TEPI_MIN
                            and not body_dasar[slice(*blok_objek(body_dasar, k_a))].startswith("#tabel(")):
                        tgt_b = keputusan.get(k_b, {}).get("target") or sesudah.get(k_b)
                        if tgt_b:
                            kp_baru = dict(keputusan[k_a], jenis="geser", target=tgt_b)
                            # Kompensasi selisih jejak in-flow (+22pt) vs apung (+8pt) agar tinggi blok
                            # objek pertama tetap sama dan tidak mendorong tabel di bawahnya.
                            I_a = pos.get("objek-info-{}".format(k_a))
                            uk_a = ukuran_gambar(body_dasar[slice(*blok_objek(body_dasar, k_a))])
                            if I_a and uk_a:
                                sk_lama = keputusan[k_a].get("skala", 1.0)
                                t_info = float(I_a[0][1]) if isinstance(I_a[0], (list, tuple)) else float(I_a[4] if len(I_a) > 4 else uk_a[1])
                                tetap_a = t_info - uk_a[1] * sk_lama
                                bonus_rapat = 11.0 if body_dasar[slice(*blok_objek(body_dasar, k_b))].startswith("#tabel(") else 0.0
                                jejak_apung = math.ceil((t_info + 8.0) / 11.0 - 0.001) * 11.0 + bonus_rapat
                                for s_int in range(int(round(sk_lama * 100)), 69, -1):
                                    s_coba = s_int / 100.0
                                    jejak_tempat = math.ceil((uk_a[1] * s_coba + tetap_a + 22.0) / 11.0 - 0.001) * 11.0
                                    if jejak_tempat <= jejak_apung:
                                        kp_baru["skala"] = s_coba
                                        break
                            ubah = (k_a, kp_baru)
                            log.append("Objek {}: teks terjepit {} baris di hlm {} dipindah ke atas "
                                       "halaman (sebelum objek) agar rapat dengan Objek {}".format(
                                           k_a, pt["baris"], pt["hal"], k_b))
                            break
                    if j_a == "tunda" and keputusan[k_a].get("maju") and keputusan[k_a].get("lanjut"):
                        h_jdl_a = judul_bagian_sesudah(body_dasar, sesudah.get(k_a))
                        tgt_lanjut = keputusan[k_a]["lanjut"]
                        if h_jdl_a is None or tgt_lanjut <= h_jdl_a:
                            ubah = (k_a, {"jenis": "tunda", "target": tgt_lanjut})
                            log.append("Objek {}: batalkan maju ke atas hlm {} karena menjepit {} baris "
                                       "teks dengan Objek {}".format(k_a, pt["hal"], pt["baris"], k_b))
                            break
                y_mulai_pt = 100.0
                if pt["letak"] == "tengah" and pt.get("atas"):
                    I_atas = pos.get("objek-info-{}".format(pt["atas"]))
                    A_atas = pos.get("objek-akhir-{}".format(pt["atas"]))
                    if A_atas and A_atas[1] == pt["hal"]:
                        y_mulai_pt = A_atas[3]
                    elif I_atas and I_atas[1] == pt["hal"]:
                        tg_atas = float(I_atas[0][1]) if isinstance(I_atas[0], (list, tuple)) and len(I_atas[0]) > 1 else 0.0
                        y_mulai_pt = I_atas[3] + tg_atas
                if pt["letak"] == "total":
                    calon = [(n_o, "tunda") for n_o in reversed(pt["objek"])]
                elif pt["letak"] == "atas":
                    calon = [(pt["bawah"], "atas")]
                elif pt["letak"] == "bawah":
                    calon = [(pt["atas"], "bawah")]
                else:
                    if pt.get("ada_bawah") or keputusan.get(pt["atas"], {}).get("jenis") in ("atas", "tunda", "geser"):
                        calon = [(pt["bawah"], "bawah"), (pt["atas"], "atas"), (pt["bawah"], "tunda")]
                    else:
                        calon = [(pt["atas"], "atas"), (pt["bawah"], "bawah"), (pt["bawah"], "tunda")]
                for k2, arah in calon:
                    j2 = keputusan.get(k2, {}).get("jenis")
                    I2, P2 = pos.get("objek-info-{}".format(k2)), pos.get("objek-posisi-{}".format(k2))
                    A2 = pos.get("objek-akhir-{}".format(k2))
                    if _tabel_lintas_sejati(body_dasar, k2, I2, A2, tabel_panjang):
                        # FIX-PITA-TABEL-ATAS: tabel lintas halaman tidak bisa diapungkan;
                        # pita teks di atasnya dipindah ke segmen sesudah tabel, atau digeser ke halaman berikut.
                        if pt["letak"] in ("atas", "tengah") and j2 in ("tempat", "geser") and I2:
                            info_pita = cari_pita_atas_tabel(pdf_pita, pos, pt["hal"], k2, teks, y_mulai=y_mulai_pt)
                            if info_pita:
                                ubah = (k2, dict(keputusan[k2], jenis="pindah_pita", mode=info_pita[0],
                                                 n_pm=info_pita[1], teks_baris=info_pita[2]))
                                log.append("Objek {}: pita teks {} baris di atas tabel hlm {} "
                                           "dipindah ke bawah tabel".format(k2, pt["baris"], pt["hal"]))
                                break
                        continue                    # FIX-TABEL-PANJANG-INFLOW: jangan diapungkan
                    if not I2 or not P2:
                        continue                                # posisi tidak terbaca
                    h_jdl2 = judul_bagian_sesudah(body_dasar, sesudah.get(k2))
                    if (pt["letak"] in ("atas", "tengah") and j2 == "tempat" and arah == "tunda"
                            and body_dasar[slice(*blok_objek(body_dasar, k2))].startswith("#tabel(")):
                        info_pita = cari_pita_atas_tabel(pdf_pita, pos, pt["hal"], k2, teks, y_mulai=y_mulai_pt)
                        if info_pita:
                            ubah = (k2, {"jenis": "pindah_pita", "mode": info_pita[0],
                                         "n_pm": info_pita[1], "teks_baris": info_pita[2]})
                            log.append("Objek {}: pita teks {} baris di atas tabel hlm {} "
                                       "dipindah ke bawah tabel".format(k2, pt["baris"], pt["hal"]))
                            break
                    if j2 in ("tempat", "kecil") and arah != "tunda":
                        ubah = (k2, {"jenis": arah})
                    elif j2 == "geser" and pt["letak"] == "atas" \
                            and k2 not in tabel_panjang and not tabel_tinggi(pos, k2) \
                            and keputusan[k2].get("target"):
                        ubah = (k2, {"jenis": "tunda", "target": keputusan[k2]["target"]})
                    elif j2 in ("atas", "bawah") or (arah == "tunda" and j2 in ("tempat", "kecil")):
                        tulis(susun_teks(body_dasar, keputusan, hapus=k2))
                        pos2, _ = kueri_posisi(main)
                        for n in range(sesudah.get(k2) or 10 ** 9, 10 ** 6):
                            q = (pos2 or {}).get("pm-{}".format(n))
                            if q is None:
                                break
                            if q[1] > P2[1]:
                                tgt2 = min(n, h_jdl2) if h_jdl2 is not None else n
                                ubah = (k2, dict(keputusan[k2], jenis="tunda", target=tgt2))
                                break
                    elif j2 == "tunda" and arah == "tunda":
                        # FIX-PITA-TOTAL-MULTI: dua objek tunda yang menumpuk di satu halaman
                        # (pita total) belum tertangani oleh cabang di atas. Kalau target objek
                        # ini sudah berada di halaman SESUDAH halaman objeknya, coba objek lain
                        # di calon; kalau belum, majukan target tunda ke paragraf pertama
                        # halaman sesudah halaman objek sekarang.
                        target_lama = keputusan[k2].get("target")
                        if I2[1] > pt["hal"]:
                            continue
                        tulis(susun_teks(body_dasar, keputusan, hapus=k2))
                        pos2, _ = kueri_posisi(main)
                        for n in range(sesudah.get(k2) or 10 ** 9, 10 ** 6):
                            q = (pos2 or {}).get("pm-{}".format(n))
                            if q is None:
                                break
                            if q[1] > pt["hal"]:
                                tgt2 = min(n, h_jdl2) if h_jdl2 is not None else n
                                if tgt2 == target_lama:
                                    break
                                ubah = (k2, dict(keputusan[k2], jenis="tunda", target=tgt2))
                                break
                    if ubah:
                        log.append("Objek {}: pita teks {} baris ({}) di hlm {}".format(
                            k2, pt["baris"], pt["letak"], pt["hal"]))
                        break
                if ubah:
                    break
            if not ubah and rc_p == 0:
                for lb in lubang_kolom(pdf_pita, pos, penuh_obj, teks):
                    if lb["selisih"] <= 44.0:
                        continue
                    h_lb = lb["hal"]
                    for h_cari in (h_lb, h_lb + 1):
                        for k_b in sorted(keputusan):
                            if (penuh_obj.get(k_b) and k_b not in tabel_panjang and k_b not in coba_lubang
                                    and keputusan[k_b].get("jenis") == "tempat"):
                                I_b = pos.get("objek-info-{}".format(k_b))
                                A_b = pos.get("objek-akhir-{}".format(k_b))
                                if (I_b and I_b[1] == h_cari
                                        and (h_cari != h_lb or I_b[3] > 130)
                                        and (not A_b or A_b[1] == h_cari)):
                                    coba_lubang.add(k_b)
                                    ubah = (k_b, {"jenis": "bawah"})
                                    log.append("Objek {} -> bawah (tutup lubang kolom hlm {}, {:.0f} pt)".format(
                                        k_b, h_lb, lb["selisih"]))
                                    break
                        if ubah:
                            break
                    if ubah:
                        break
        if not ubah:
            break
        keputusan[ubah[0]] = ubah[1]
        log.append("Objek {} -> {}".format(ubah[0], ubah[1]["jenis"]))
    # FIX-URUTAN-ANTAROBJEK: objek sejenis (Figure/Table/gambar penuh tanpa label) yang ditunda
    # tidak boleh tampil sesudah objek berikutnya -> jaga urutan pemicu dan posisi tampil.
    def keluarga(k):
        ln = label_dan_nomor(body_dasar, k)
        if ln:
            return ln[0]
        blk = body_dasar[slice(*blok_objek(body_dasar, k))]
        if blk.startswith("#gambar(") and "label: []" in blk and penuh_obj.get(k):
            return "fig_unlabeled"
        return ""

    def nomor(k):
        ln = label_dan_nomor(body_dasar, k)
        if ln:
            return ln[1]
        if keluarga(k) == "fig_unlabeled":
            return k
        return None

    for _ in range(len(keputusan) * 2):
        tulis(susun_teks(body_dasar, keputusan))
        pos, _ = kueri_posisi(main)
        if pos is None:
            break
        ubah = None
        for k1 in sorted(keputusan):
            if keputusan[k1]["jenis"] != "tunda":
                continue
            I1 = pos.get("objek-info-{}".format(k1))
            for k2 in sorted(keputusan):
                if k2 == k1 or not keluarga(k1) or keluarga(k2) != keluarga(k1) \
                        or nomor(k1) is None or nomor(k2) is None or nomor(k2) <= nomor(k1):
                    continue
                I2 = pos.get("objek-info-{}".format(k2))
                if not I1 or not I2:
                    continue
                sama = penuh_obj.get(k1) == penuh_obj.get(k2)
                if (I2[1], I2[3] if sama else 0) < (I1[1], I1[3] if sama else 0):
                    t1 = keputusan[k1].get("target")
                    t2 = keputusan[k2].get("target")
                    if keputusan[k2]["jenis"] == "tunda" and t1 and t2 and t1 > t2:
                        # k1 diberi target lebih besar daripada k2 karena k2 belum dipindah saat k1 di-probe;
                        # tarik k1 ke target k2 agar k1 mendahului k2.
                        ubah = (k1, dict(keputusan[k1], jenis="tunda", target=t2))
                        break
                    elif t2 != t1:
                        ubah = (k2, dict(keputusan[k2], jenis="tunda", target=t1))
                        break
            if ubah:
                break
        if not ubah:
            break
        keputusan[ubah[0]] = ubah[1]
        log.append("Objek {} -> tunda (menjaga urutan sesudah objek sebelumnya)".format(ubah[0]))
    # FIX-PASANGAN-GAMBAR-PADAT & FIX-OBJEK-MELEWATI-JUDUL:
    # Bila dua/lebih gambar penuh ditempatkan pada halaman atau target paragraf yang sama
    # sehingga jejak gabungannya menyisakan terlalu sedikit baris teks (< PITA_TOTAL_MIN + 4 baris
    # per kolom, yang dapat menyebabkan halaman kosong teks saat subjudul lengket atau mendorong
    # objek melewati judul bagian utama berikutnya seperti CONCLUSION), perkecil skalanya bersama
    # (>= 0.70) agar menyisakan minimal PITA_TOTAL_MIN + 4 baris teks (154 pt).
    for _ in range(4):
        tulis(susun_teks(body_dasar, keputusan))
        pos, _ = kueri_posisi(main)
        if pos is None:
            break
        diubah_jdl = False
        batas_ruang = 660.0 - (PITA_TOTAL_MIN + 4) * 11.0
        # Kumpulkan grup gambar penuh yang berbagi halaman tampil ATAU berbagi target tunda,
        # serta halaman padat berisi >= 1 gambar penuh + >= 1 tabel penuh satu halaman.
        grup_kandidat = []
        seen_grup = []
        per_hlm = {}
        per_tgt = {}
        per_hlm_semua_gbr = {}
        per_hlm_tetap = {}
        for k in sorted(keputusan):
            if not penuh_obj.get(k):
                continue
            blk_k = body_dasar[slice(*blok_objek(body_dasar, k))]
            I_k = pos.get("objek-info-{}".format(k))
            A_k = pos.get("objek-akhir-{}".format(k))
            jns_k = keputusan[k].get("jenis")
            if blk_k.startswith("#gambar(") and "chart_render_" not in blk_k:
                if I_k and jns_k in ("tunda", "atas", "bawah", "tempat"):
                    per_hlm_semua_gbr.setdefault(I_k[1], []).append(k)
                if jns_k == "tunda":
                    if I_k:
                        per_hlm.setdefault(I_k[1], []).append(k)
                    tgt_k = keputusan[k].get("target")
                    if tgt_k is not None:
                        per_tgt.setdefault((tgt_k, bool(keputusan[k].get("maju"))), []).append(k)
            elif blk_k.startswith("#tabel(") or "chart_render_" in blk_k:
                if not I_k or (A_k and A_k[1] != I_k[1]):
                    continue
                h_pg = I_k[1]
                h_fix = (A_k[3] - I_k[3]) if (A_k and A_k[1] == h_pg) else (
                    float(I_k[0][1]) if isinstance(I_k[0], (list, tuple)) else 0.0
                )
                extra_fix = 22.0 if jns_k == "tempat" else 8.0
                per_hlm_tetap[h_pg] = per_hlm_tetap.get(h_pg, 0.0) + math.ceil(
                    (h_fix + extra_fix) / 11.0 - 0.001
                ) * 11.0
        for h_pg, g in sorted(per_hlm.items()):
            if len(g) >= 2 and g not in seen_grup:
                seen_grup.append(g)
                grup_kandidat.append((g, per_hlm_tetap.get(h_pg, 0.0)))
        for g in list(per_tgt.values()):
            if len(g) >= 2 and g not in seen_grup:
                seen_grup.append(g)
                grup_kandidat.append((g, 0.0))
        for k in sorted(keputusan):
            if keputusan[k].get("jenis") != "tunda" or not penuh_obj.get(k):
                continue
            if not body_dasar[slice(*blok_objek(body_dasar, k))].startswith("#gambar("):
                continue
            I_k = pos.get("objek-info-{}".format(k))
            h_jdl = judul_bagian_sesudah(body_dasar, sesudah.get(k))
            t_jdl = pos.get("pm-{}".format(h_jdl)) if h_jdl is not None else None
            if I_k and t_jdl and (I_k[1], I_k[3]) > (t_jdl[1], t_jdl[3]):
                k_prevs = [
                    kp for kp in sorted(keputusan)
                    if kp < k and keputusan[kp].get("jenis") == "tunda" and penuh_obj.get(kp)
                    and body_dasar[slice(*blok_objek(body_dasar, kp))].startswith("#gambar(")
                    and judul_bagian_sesudah(body_dasar, sesudah.get(kp)) == h_jdl
                    and (pos.get("objek-info-{}".format(kp)) or (None, None))[1] == t_jdl[1]
                ]
                if k_prevs:
                    g_jdl = sorted(k_prevs + [k])
                    if g_jdl not in seen_grup:
                        seen_grup.append(g_jdl)
                        grup_kandidat.append((g_jdl, per_hlm_tetap.get(t_jdl[1], 0.0)))
                elif per_hlm_tetap.get(t_jdl[1], 0.0) > 0 and [k] not in seen_grup:
                    seen_grup.append([k])
                    grup_kandidat.append(([k], per_hlm_tetap[t_jdl[1]]))
        for h_pg, gbrs in sorted(per_hlm_semua_gbr.items()):
            if gbrs and per_hlm_tetap.get(h_pg, 0.0) > 0 and gbrs not in seen_grup:
                seen_grup.append(gbrs)
                grup_kandidat.append((gbrs, per_hlm_tetap[h_pg]))

        for sebagian, jejak_lain in grup_kandidat:
            tinggi_asli = []
            jejak_kini = jejak_lain
            for kk in sebagian:
                uk = ukuran_gambar(body_dasar[slice(*blok_objek(body_dasar, kk))])
                I_kk = pos.get("objek-info-{}".format(kk))
                if uk and I_kk:
                    sk_kini = keputusan[kk].get("skala", 1.0)
                    t_kini = I_kk[4] if len(I_kk) > 4 else (I_kk[0][1] if isinstance(I_kk[0], (list, tuple)) else uk[1] * sk_kini)
                    t_tetap = max(0.0, float(t_kini) - uk[1] * sk_kini)
                    extra_kk = 22.0 if keputusan[kk].get("jenis") == "tempat" else 8.0
                    tinggi_asli.append((kk, uk[1], t_tetap, extra_kk))
                    jejak_kini += math.ceil((float(t_kini) + extra_kk) / 11.0 - 0.001) * 11.0
            if len(tinggi_asli) != len(sebagian):
                continue
            if jejak_kini <= batas_ruang:
                continue
            skala_pilih = None
            for s_int in range(95, 69, -1):
                s = s_int / 100.0
                total_jejak = jejak_lain + sum(
                    math.ceil((h_a * s + t_t + ex_k) / 11.0 - 0.001) * 11.0
                    for _, h_a, t_t, ex_k in tinggi_asli
                )
                if total_jejak <= batas_ruang:
                    skala_pilih = s
                    break
            if skala_pilih is None:
                skala_pilih = 0.72 if jejak_lain > 0 else 0.75
            for kk, _, _, _ in tinggi_asli:
                if jejak_lain > 0 and skala_pilih >= keputusan[kk].get("skala", 1.0):
                    continue
                if keputusan[kk].get("skala") != skala_pilih:
                    keputusan[kk] = dict(keputusan[kk], skala=skala_pilih)
                    diubah_jdl = True
            if diubah_jdl:
                log.append("Objek {}: diperkecil ke {:.0%} agar muat bersama minimal {} baris teks/kolom"
                           .format(sebagian, skala_pilih, PITA_TOTAL_MIN + 4))
                break
        if not diubah_jdl:
            break
    # FIX-TUMPUK-3-OBJEK: bila 3+ objek selebar halaman menumpuk berturut-turut (di puncak
    # halaman yang sama ATAU objek dasar halaman sebelumnya diikuti >= 2 objek puncak halaman
    # berikutnya), pindahkan objek tunda terakhir ke dasar halaman ("bawah").
    tulis(susun_teks(body_dasar, keputusan))
    pos_tumpuk, _ = kueri_posisi(main)
    if pos_tumpuk:
        per_hlm_penuh = {}
        for k in sorted(keputusan):
            if not penuh_obj.get(k):
                continue
            I_t = pos_tumpuk.get("objek-info-{}".format(k))
            if I_t:
                per_hlm_penuh.setdefault(I_t[1], []).append((I_t[3], k))
        bottom_pages = {
            h_pg for h_pg, item_h in per_hlm_penuh.items()
            if any(
                keputusan[k].get("jenis") == "bawah"
                or (keputusan[k].get("jenis") == "tunda" and keputusan[k].get("letak") == "bawah")
                for _, k in item_h
            )
        }
        for h_pg, item_h in sorted(per_hlm_penuh.items()):
            if h_pg in bottom_pages:
                continue
            item_h.sort()
            objs_h = [k for _, k in item_h]
            top_stack = [
                k for k in objs_h
                if keputusan[k].get("jenis") == "atas"
                or (keputusan[k].get("jenis") == "tunda" and keputusan[k].get("letak") != "bawah")
            ]
            chain_len = len(top_stack) + (1 if (h_pg - 1) in bottom_pages else 0)
            if chain_len >= 3 and len(top_stack) >= 2:
                k_last = top_stack[-1]
                I_last = pos_tumpuk.get("objek-info-{}".format(k_last))
                A_last = pos_tumpuk.get("objek-akhir-{}".format(k_last))
                if (keputusan[k_last].get("jenis") == "tunda"
                        and not _tabel_lintas_sejati(body_dasar, k_last, I_last, A_last, tabel_panjang)):
                    kp_lama = keputusan[k_last]
                    keputusan[k_last] = dict(kp_lama, letak="bawah")
                    tulis(susun_teks(body_dasar, keputusan))
                    pos_chk, _ = kueri_posisi(main)
                    I_chk = pos_chk.get("objek-info-{}".format(k_last)) if pos_chk else None
                    if I_chk and I_chk[1] == h_pg:
                        pos_tumpuk = pos_chk
                        bottom_pages.add(h_pg)
                        log.append("Objek {}: tunda diletakkan di dasar hlm {} untuk memecah tumpukan {} objek berurutan".format(
                            k_last, h_pg, chain_len))
                    else:
                        keputusan[k_last] = kp_lama
    tulis(susun_teks(body_dasar, keputusan))
    return keputusan, log


def garis_catatan_kaki(hal):
    """FIX-CATATAN-KAKI: posisi y garis pemisah catatan kaki (garis pendek mendatar di tepi kiri
    area teks, bagian bawah halaman) atau None. Hanya garis 50-150 pt, tanpa garis horizontal
    lain di y yang sama, dan ada teks <= 9,5 pt di bawahnya (bukan garis tabel/footer)."""
    garis = []
    for d in hal.get_drawings():
        r = d["rect"]
        if r.height < 1.0 and r.width > 20:
            garis.append(r)
    for r in garis:
        if not (50 <= r.width <= 150 and abs(r.x0 - 76.5) < 2.0 and 450 < r.y0 < 765):
            continue
        if any(g is not r and g.height < 1.0 and g.width > 20 and abs(g.y0 - r.y0) < 1.0
               for g in garis):
            continue
        kecil = False
        for bl in hal.get_text("dict")["blocks"]:
            for l in bl.get("lines", []):
                sp = [x for x in l["spans"] if x["text"].strip()]
                if sp and r.y0 < sp[0]["origin"][1] < r.y0 + 60 and sp[0]["size"] <= 9.5:
                    kecil = True
                    break
            if kecil:
                break
        if kecil:
            return r.y0
    return None


def catatan_kaki_semua(pdf):
    """FIX-MEMORI-FITZ: posisi garis catatan kaki semua halaman; dokumen dibuka & ditutup sekali."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    hasil = {}
    with fitz.open(pdf) as doc:
        for i, hal in enumerate(doc, 1):
            y = garis_catatan_kaki(hal)
            if y is not None:
                hasil[i] = y
    return hasil


_CACHE_TEKS = {}
_CACHE_TEKS_CLEARS = [0]


def blok_teks(pdf, h):
    """FIX-ANALISIS-CEPAT: blok teks halaman h (mulai 1) tanpa data gambar, dibaca sekali per
    berkas PDF (cache menurut jalur, waktu ubah & ukuran) untuk semua pemeriksaan tata letak."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    st = os.stat(pdf)
    kunci = (pdf, st.st_mtime_ns, st.st_size)
    if kunci not in _CACHE_TEKS:
        _CACHE_TEKS.clear()
        _CACHE_TEKS_CLEARS[0] += 1
        if _CACHE_TEKS_CLEARS[0] % 25 == 0:
            gc.collect()                 # FIX-MEMORI-GC: buang dokumen/cache PDF lama secara berkala
        flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
        with fitz.open(pdf) as doc:
            _CACHE_TEKS[kunci] = [p.get_text("dict", flags=flags)["blocks"] for p in doc]
    return _CACHE_TEKS[kunci][h - 1]


_CACHE_TERLIHAT = {}


def baris_teks_terlihat(pdf, h):
    """Baris dari glyph yang dicat PDF; origin span adalah baseline, bukan kotak layout."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    st = os.stat(pdf)
    key = (os.path.abspath(pdf), st.st_mtime_ns, st.st_size)
    if key not in _CACHE_TERLIHAT:
        _CACHE_TERLIHAT.clear()
        pages = []
        with fitz.open(pdf) as doc:
            for page in doc:
                rows = {}
                crop = page.rect
                cx0, cy0, cx1, cy1 = crop.x0, crop.y0, crop.x1, crop.y1
                for trace in page.get_texttrace():
                    # PDF rendering mode 3 = invisible; opacity 0 juga tidak dicat.
                    if trace["type"] not in (0, 1) or trace["opacity"] <= 0:
                        continue
                    tsize = trace["size"]
                    tfont = trace["font"]
                    groups = {}
                    for code, _, origin, bbox in trace["chars"]:
                        if not (0 <= code <= 0x10ffff):
                            continue
                        ox, oy = origin
                        bx0, by0, bx1, by1 = bbox
                        if not (bx1 > bx0 and by1 > by0 and bx1 > cx0 and bx0 < cx1 and by1 > cy0 and by0 < cy1):
                            continue
                        if not (-1e7 < ox < 1e7 and -1e7 < oy < 1e7 and -1e7 < bx0 and bx1 < 1e7 and -1e7 < by0 and by1 < 1e7):
                            continue
                        ch = chr(code)
                        ry = round(oy, 3)
                        is_ink = ch.isprintable() and not ch.isspace()
                        g = groups.get(ry)
                        if g is None:
                            if is_ink:
                                groups[ry] = [[ch], ox, oy, bx0, by0, bx1, by1, True]
                            else:
                                groups[ry] = [[ch], 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, False]
                        else:
                            g[0].append(ch)
                            if is_ink:
                                if not g[7]:
                                    g[1], g[2], g[3], g[4], g[5], g[6], g[7] = ox, oy, bx0, by0, bx1, by1, True
                                else:
                                    if bx0 < g[3]:
                                        g[3] = bx0
                                    if by0 < g[4]:
                                        g[4] = by0
                                    if bx1 > g[5]:
                                        g[5] = bx1
                                    if by1 > g[6]:
                                        g[6] = by1
                    for g in groups.values():
                        if not g[7]:
                            continue
                        # Asal span menentukan kolom. Ujung kanan kata bisa melampaui 300 pt.
                        x, y = g[1], g[2]
                        kol = 0 if x < 300 else 1
                        span = dict(text="".join(g[0]), origin=(x, y),
                                    size=tsize, font=tfont, bbox=(g[3], g[4], g[5], g[6]))
                        rows.setdefault((kol, round(y, 3)), []).append(span)
                lines = []
                for (kol, _), spans in sorted(rows.items()):
                    spans.sort(key=lambda s: s["origin"][0])
                    bbox = (min(s["bbox"][0] for s in spans), min(s["bbox"][1] for s in spans),
                            max(s["bbox"][2] for s in spans), max(s["bbox"][3] for s in spans))
                    lines.append(dict(kol=kol, bbox=bbox, spans=spans))
                pages.append(lines)
        _CACHE_TERLIHAT[key] = pages
    return _CACHE_TERLIHAT[key][h - 1]


def baris_narasi_terlihat(pdf, h):
    """Teks isi 11 pt, termasuk yang sudah melewati footer; jangan disembunyikan batas y."""
    hasil = []
    for line in baris_teks_terlihat(pdf, h):
        spans = [s for s in line["spans"] if abs(s["size"] - 11) <= 0.2
                 and s["origin"][1] > 102.4]
        if not spans:
            continue
        bbox = (min(s["bbox"][0] for s in spans), min(s["bbox"][1] for s in spans),
                max(s["bbox"][2] for s in spans), max(s["bbox"][3] for s in spans))
        hasil.append(dict(kol=line["kol"], bbox=bbox, spans=spans))
    return hasil


def baseline_target_sama(pasangan, delta):
    """Izin footer harus dibuktikan oleh dua baseline teks, bukan ukuran objek."""
    return (len(pasangan) == 2 and {x["kol"] for x in pasangan} == {0, 1}
            and all(not x["kosong"] and x.get("baris_terlihat", 0) > 0
                    and x.get("akhir_baseline") is not None
                    and math.isfinite(x["akhir_baseline"])
                    and abs(x["target"] - x["akhir_baseline"] - delta) <= ALIGN_EPS
                    and abs(x["kurang"] - delta) <= ALIGN_EPS for x in pasangan)
            and abs(pasangan[0]["akhir_baseline"] - pasangan[1]["akhir_baseline"]) <= ALIGN_EPS)


PITA_TOTAL_MIN = 10          # FIX-PITA-TOTAL: min. baris teks per kolom di halaman berobjek
PITA_TEPI_MIN = 5            # FIX-PITA-MIN5: min. 5 baris (55 pt) teks di atas objek pertama / di bawah objek terakhir
PITA_TENGAH_MIN = 7          # FIX-SANDWICH-RULE: min. 7 baris (77 pt) teks terjepit di antara dua objek
PITA_TERJEPIT_TENGAH_MIN = 13  # FIX-SANDWICH-BAWAH: bila objek bawah masih di tengah (ada teks di bawahnya), teks terjepit < 13 baris harus mendorong objek bawah ke dasar halaman


def pita_kecil(pdf, pos, penuh, teks=""):
    """FIX-PITA-UKUR & FIX-SANDWICH-RULE: pita teks di tepi halaman (< 3 baris) atau terjepit
    di antara dua objek (< 7 baris / 77 pt). Hasil: daftar dict(hal, letak
    'atas'|'tengah'|'bawah', baris, atas=nomor objek di atas pita, bawah=nomor objek di bawahnya)."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    ATAS, BAWAH = 102.4, 841.89 - 79.0
    jml_hal = _jumlah_halaman(pdf)
    obj = {}
    bersambung = set()       # FIX-TABEL-GESER: halaman awal tabel yang berlanjut ke halaman berikutnya
    for k, v in pos.items():
        m = re.match(r"objek-info-(\d+)$", k)
        if not m or not penuh.get(int(m.group(1)), False):
            continue
        nomor_obj = int(m.group(1))
        if teks and objek_frozen_teks(teks, nomor_obj):
            continue
        n, hal, y0 = nomor_obj, v[1], v[3]
        tinggi = float(v[0][1]) if isinstance(v[0], (list, tuple)) else 0.0
        akhir = pos.get("objek-akhir-{}".format(n))
        y1 = (akhir[3] if akhir[1] == hal else BAWAH) if akhir else y0 + tinggi
        obj.setdefault(hal, []).append((y0, y1, n))
        if akhir and akhir[1] > hal:                 # tabel bersambung ke halaman berikut
            bersambung.add(hal)
            for h in range(hal + 1, akhir[1] + 1):
                obj.setdefault(h, []).append((ATAS, akhir[3] if h == akhir[1] else BAWAH, n))
    def baris(h, kol):
        return [round(l["spans"][0]["origin"][1], 1) for bl in blok_teks(pdf, h)
                for l in bl.get("lines", []) if "".join(s["text"] for s in l["spans"]).strip()
                and abs(l["spans"][0]["size"] - 11) < 0.2
                and ((l["bbox"][2] < 300) if kol == 0 else (l["bbox"][0] >= 290))
                and abs(((l["spans"][0]["origin"][1] - 111.2) % 11 + 5.5) % 11 - 5.5) < 0.3]
    hasil = []
    for hal in sorted(obj):
        if hal > jml_hal:
            continue
        kot = sorted(obj[hal])
        batas = [(ATAS, None)] + [x for o in kot for x in ((o[0], o[2]), (o[1], o[2]))] + [(BAWAH, None)]
        L = [set(baris(hal, 0)), set(baris(hal, 1))]
        total = [0, 0]
        band_n = []
        for i in range(0, len(batas), 2):
            a, z = batas[i][0], batas[i + 1][0]
            for c in (0, 1):
                total[c] += sum(1 for y in L[c] if a < y < z + 1)
            band_n.append(max(sum(1 for y in L[c] if a < y < z + 1) for c in (0, 1)))
        for idx_b in range(0, len(batas), 2):
            (a, n_atas), (z, n_bawah) = batas[idx_b], batas[idx_b + 1]
            n = band_n[idx_b // 2]
            letak = "atas" if n_atas is None else ("bawah" if n_bawah is None else "tengah")
            if hal == 1 and letak == "atas":
                continue
            ada_bawah = letak == "tengah" and (idx_b + 2 < len(batas)) and (band_n[(idx_b + 2) // 2] > 0)
            # FIX-PITA-MIN3 & FIX-SANDWICH-RULE: tepi halaman min. 5 baris; di antara dua objek min. 7 baris
            # (atau < 10 baris bila objek kedua masih di tengah dan menyisakan teks di bawahnya).
            batas_min = (PITA_TERJEPIT_TENGAH_MIN if ada_bawah else PITA_TENGAH_MIN) if letak == "tengah" else PITA_TEPI_MIN
            if 0 < n < batas_min:
                info_pt = dict(hal=hal, letak=letak, baris=n, atas=n_atas, bawah=n_bawah, batas_min=batas_min)
                if letak == "tengah":
                    info_pt["ada_bawah"] = ada_bawah
                hasil.append(info_pt)
        # FIX-PITA-TOTAL: halaman yang memuat objek selebar halaman harus berisi minimal
        # PITA_TOTAL_MIN baris teks per kolom (kecuali tanpa teks sama sekali); bila tidak, teksnya
        # tampak seperti "sisa" di sekitar objek yang hampir sepenuh halaman.
        if 0 < max(total) < PITA_TOTAL_MIN and hal < jml_hal and hal not in bersambung:
            hasil.append(dict(hal=hal, letak="total", baris=max(total), atas=None, bawah=None,
                              objek=sorted(set(o[2] for o in kot))))
    return hasil


REF_PM_AWAL = [None]    # FIX-REF-TUNGGAL3: nomor penanda entri referensi pertama


def baris_tunggal(pdf, pos, teks=""):
    """FIX-TUNGGAL-UKUR: baris tunggal paragraf narasi: widow (baris terakhir paragraf sendirian di
    puncak kolom) dan orphan (baris pertama paragraf sendirian di dasar kolom). Baris judul (tebal)
    tidak dihitung. FIX-BUTIR-TUNGGAL: #butir satu baris di dasar kolom (y > 740) juga dideteksi.
    Hasil: daftar dict(jenis, hal, kol, y=baseline)."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    jml_hal = _jumlah_halaman(pdf)
    awal = set()
    pm_awal = {}
    for k, v in pos.items():
        if k.startswith("pm-"):
            # penanda paragraf narasi ada di atas baris (garis dasar - 8,8 pt); penanda entri
            # referensi (paragraf gantung) tercatat di garis dasar -> keduanya diterima
            n = int(k[3:])
            for yy in (round(v[3] + 8.8), round(v[3])):
                kunci = (v[1], 0 if v[2] < 300 else 1, yy)
                awal.add(kunci)
                pm_awal[kunci] = n
    def mulai(h, c, y):
        return any((h, c, round(y) + d) in awal for d in (-1, 0, 1))
    def pm_mulai(h, c, y):
        for d in (-1, 0, 1):
            n = pm_awal.get((h, c, round(y) + d))
            if n is not None:
                return n
        return None
    butir_pm = set(int(m.group(1)) for m in re.finditer(
        r"#butir\([^)]*\)\[#pm\((\d+)\);", teks or ""))
    pm_beku = pm_beku_teks(teks)
    pm_skip = pm_beku | pm_leading_teks(teks)
    rentang_beku = _rentang_pm_terkecuali(pos, pm_skip)
    # FIX-TUNGGAL-OBJEK: baris di dalam objek (tabel) bukan narasi
    area = area_objek_ketat(pos, teks)
    region = []
    for h in range(1, jml_hal + 1):
        for c in (0, 1):
            ys, rumus_y = {}, []
            for l in baris_narasi_terlihat(pdf, h):
                sp = [x for x in l["spans"] if x["text"].strip()]
                if not sp or abs(sp[0]["size"] - 11) > 0.2 or sp[0]["origin"][1] <= 102.4:
                    continue
                if l["kol"] != c:
                    continue
                y = round(sp[0]["origin"][1], 1)
                if any(rh == h and (rkol == c or rkol == -1) and ya <= y <= yb for rh, rkol, ya, yb in rentang_beku):
                    continue
                if all("math" in x["font"].lower() for x in sp) or \
                        RE_NOMOR_RUMUS.match("".join(x["text"] for x in sp).strip()):
                    rumus_y.append(y)        # FIX-TUNGGAL-RUMUS: isi/nomor rumus display, bukan baris teks
                    continue
                if abs(((y - 111.2) % 11 + 5.5) % 11 - 5.5) > 0.3:
                    continue
                if any(a - 1 < y < z + 1 for a, z in area.get((h, c), [])):
                    continue
                tebal = all("Bold" in x["font"] for x in sp)
                ys[y] = ys.get(y, True) and tebal
            run = []
            for y in sorted(ys):
                # celah karena rumus display bukan batas kolom (FIX-TUNGGAL-RUMUS)
                if run and y - run[-1][0] > 11.6 and not any(run[-1][0] < m < y for m in rumus_y):
                    region.append((h, c, run))
                    run = []
                run.append((y, ys[y]))
            if run:
                region.append((h, c, run))
    hasil = []
    for i, (h, c, run) in enumerate(region):
        (y0, b0) = run[0]
        if not b0 and not mulai(h, c, y0) and (len(run) == 1 or mulai(h, c, run[1][0])):
            hasil.append(dict(jenis="widow", hal=h, kol=c, y=y0))
        (y1, b1) = run[-1]
        # FIX-JUDUL-DASAR: judul (baris tebal) sebagai baris terakhir kolom, isinya di kolom berikut
        ada_beku_bawah = any(
            rh == h and (rkol == c or rkol == -1) and (y1 - 2.0) <= ya <= (y1 + 14.0) and yb > (y1 + 4.0)
            for rh, rkol, ya, yb in rentang_beku
        )
        if b1 and i + 1 < len(region) and not ada_beku_bawah:
            hasil.append(dict(jenis="judul", hal=h, kol=c, y=y1))
        # FIX-BUTIR-TUNGGAL: #butir satu baris yang terdampar di dasar kolom (y > 740).
        if len(run) == 1 and not b1 and y1 > 740 and i + 1 < len(region):
            pm = pm_mulai(h, c, y1)
            if pm is not None and pm in butir_pm:
                hasil.append(dict(jenis="butir", hal=h, kol=c, y=y1, pm=pm))
            elif mulai(h, c, y1):
                h2, c2, run2 = region[i + 1]
                if not mulai(h2, c2, run2[0][0]) and not run2[0][1]:
                    hasil.append(dict(jenis="orphan", hal=h, kol=c, y=y1))
        if len(run) >= 2 and not b1 and mulai(h, c, y1) and i + 1 < len(region):
            h2, c2, run2 = region[i + 1]
            if not mulai(h2, c2, run2[0][0]) and not run2[0][1]:
                hasil.append(dict(jenis="orphan", hal=h, kol=c, y=y1))
    if teks:
        pm_urut = [int(m) for m in re.findall(r"#pm\((\d+)\);", teks)]
        headings = {int(m) for m in re.findall(r"^=+\s+#pm\((\d+)\);", teks, re.M)}
        def _sudah_judul(hj, cj, yj):
            return any(d["jenis"] == "judul" and d["hal"] == hj and d["kol"] == cj and abs(d["y"] - yj) <= 1.5
                       for d in hasil)
        for idx_p, n in enumerate(pm_urut):
            if n not in headings or n in pm_beku:
                continue
            v = pos.get("pm-{}".format(n))
            if not v:
                continue
            ve_key = pos.get("frag-akhir-{}-0".format(n))
            ve = ve_key or v
            h_j, c_j = v[1], (0 if v[2] < 300 else 1)
            # Di Typst nyata #pe() berada di baseline (ve[3] - v[3] > 4pt); pada mock test bisa di top.
            y_hdg_end = ve[3] if (ve_key and ve[1] == v[1] and ve[3] - v[3] > 4.0) else (ve[3] + 8.8)
            ri = next((
                idx_r for idx_r, (hr, cr, run) in enumerate(region)
                if (hr, cr) == (h_j, c_j) and run[0][0] - 2.0 <= y_hdg_end <= run[-1][0] + 2.0
            ), None)
            if ri is None:
                continue
            run = region[ri][2]
            if not ve_key:
                idx_h = next((idx_y for idx_y, (yy, _) in enumerate(run) if abs(yy - y_hdg_end) <= 1.5), None)
                while idx_h is not None and idx_h + 1 < len(run) and run[idx_h + 1][1]:
                    idx_h += 1
                    y_hdg_end = run[idx_h][0]
            next_pm = pm_urut[idx_p + 1] if idx_p + 1 < len(pm_urut) else None
            if next_pm is None or not pos.get("pm-{}".format(next_pm)):
                continue
            if next_pm in headings:
                vn = pos.get("pm-{}".format(next_pm))
                hn, cn, yn = vn[1], (0 if vn[2] < 300 else 1), vn[3] + 8.8
                if ((hn, cn) != (h_j, c_j) or not (run[0][0] - 2.0 <= yn <= run[-1][0] + 2.0)) and not _sudah_judul(h_j, c_j, y_hdg_end):
                    hasil.append(dict(jenis="judul", hal=h_j, kol=c_j, y=round(y_hdg_end, 1), pm=n))
            else:
                bawah = [y for y, _ in run if y > y_hdg_end + 1.0]
                ada_beku_next = (
                    next_pm in pm_skip
                    and any(
                        rh == h_j and (rkol == c_j or rkol == -1)
                        and (y_hdg_end - 2.0) <= ya <= (y_hdg_end + 14.0) and yb > (y_hdg_end + 4.0)
                        for rh, rkol, ya, yb in rentang_beku
                    )
                )
                if len(bawah) == 0 and not ada_beku_next and not _sudah_judul(h_j, c_j, y_hdg_end):
                    hasil.append(dict(jenis="judul", hal=h_j, kol=c_j, y=round(y_hdg_end, 1), pm=n))
                elif len(bawah) == 1:
                    ve_next = pos.get("frag-akhir-{}-0".format(next_pm))
                    v_next = pos.get("pm-{}".format(next_pm))
                    split_next = False
                    if ve_next:
                        y_next_end = (
                            ve_next[3]
                            if (v_next and ve_next[1] == v_next[1] and ve_next[3] - v_next[3] > 4.0)
                            else (ve_next[3] + 8.8)
                        )
                        if (ve_next[1], 0 if ve_next[2] < 300 else 1) != (h_j, c_j) or y_next_end > run[-1][0] + 2.0:
                            split_next = True
                    elif ri + 1 < len(region):
                        h2, c2, run2 = region[ri + 1]
                        if not mulai(h2, c2, run2[0][0]) and not run2[0][1]:
                            split_next = True
                    if split_next and not _sudah_judul(h_j, c_j, y_hdg_end):
                        hasil.append(dict(jenis="judul", hal=h_j, kol=c_j, y=round(y_hdg_end, 1), pm=n))
    # Referensi tetap ditandai untuk diagnostik, tanpa pengecualian widow/orphan.
    awal_ref = pos.get("pm-{}".format(REF_PM_AWAL[0])) if REF_PM_AWAL[0] else None
    if awal_ref:
        batas = (awal_ref[1], 0 if awal_ref[2] < 300 else 1, awal_ref[3] - 2)
        for t in hasil:
            t["ref"] = (t["hal"], t["kol"], t["y"]) >= batas
        # FIX-REF-DUA-BARIS: entri yang terpotong min. 2 baris di kedua sisi (kiri & kanan)
    return hasil


def area_objek(pos):
    """Daerah vertikal objek per halaman {hal: [(y_atas, y_bawah)]} (tabel lintas halaman ikut)."""
    area = {}
    for k, v in pos.items():
        m = re.match(r"objek-info-(\d+)$", k)
        if not m:
            continue
        tinggi = float(v[0][1]) if isinstance(v[0], (list, tuple)) else 0.0
        akhir = pos.get("objek-akhir-{}".format(m.group(1)))
        if akhir:
            for h in range(v[1], akhir[1] + 1):
                y_a, y_z = (v[3] if h == v[1] else 0), (akhir[3] if h == akhir[1] else 900)
                if y_z < y_a:        # tabel satu kolom berlanjut ke kolom kanan halaman yang sama
                    area.setdefault(h, []).extend([(y_a, 900), (0, y_z)])
                else:
                    area.setdefault(h, []).append((y_a, y_z))
        else:
            area.setdefault(v[1], []).append((v[3], v[3] + tinggi))
    return area


def area_objek_ketat(pos, teks):
    """Area per kolom: objek satu kolom tidak menyembunyikan teks kolom sebelahnya."""
    area = {}
    for label, v in pos.items():
        m = re.fullmatch(r"objek-info-(\d+)", label)
        if not m:
            continue
        nomor_obj = int(m[1])
        if objek_frozen_teks(teks, nomor_obj):
            continue
        penuh = objek_penuh_teks(teks, nomor_obj)
        akhir = pos.get("objek-akhir-" + m[1])
        tinggi = float(v[0][1]) if isinstance(v[0], (tuple, list)) else 0.0
        awal_pos = (v[1], 0 if v[2] < 300 else 1)
        akhir_pos = ((akhir[1], 0 if akhir[2] < 300 else 1) if akhir else awal_pos)
        for h in range(v[1], akhir[1] + 1 if akhir else v[1] + 1):
            for kol in (0, 1):
                if not penuh and not awal_pos <= (h, kol) <= akhir_pos:
                    continue
                a = v[3] if h == v[1] and (penuh or kol == awal_pos[1]) else 102.4
                z = (akhir[3] if akhir and h == akhir[1] and (penuh or kol == akhir_pos[1])
                     else v[3] + tinggi if not akhir else 762.4)
                area.setdefault((h, kol), []).append((a, z))
    return area


def baris_luar_grid(pdf, pos, teks):
    """FIX-GRID-QA: baris narasi 11 pt yang baseline-nya tidak di grid 111,2 + 11n pt, sehingga
    tidak sejajar dengan baris kolom sebelahnya. Halaman 1 diukur mulai baris narasi pertama.
    Hasil: daftar dict(hal, kol, baris=jumlah, y=baseline pertama)."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    jml_hal = _jumlah_halaman(pdf)
    area = area_objek_ketat(pos, teks)
    pm_beku = pm_beku_teks(teks)
    pm_skip = pm_beku | pm_leading_teks(teks)
    rentang_beku = _rentang_pm_terkecuali(pos, pm_skip)
    for lbl, v in pos.items():
        mo = re.fullmatch(r"objek-info-(\d+)", lbl)
        if not mo or not objek_frozen_teks(teks, int(mo[1])):
            continue
        nomor = int(mo[1])
        h_ob = v[1]
        kol_ob = 0 if v[2] < 300 else 1
        y_a = v[3] - 2.0
        ak = pos.get("objek-akhir-{}".format(nomor))
        tg = float(v[0][1]) if isinstance(v[0], (tuple, list)) and len(v[0]) > 1 else 0.0
        y_b = ak[3] + 2.0 if ak else (v[3] + tg + 2.0)
        rentang_beku.append((h_ob, kol_ob, y_a, y_b))
    # halaman 1: grid dimulai dari baris narasi pertama (blok judul menggeser fasenya, tetapi
    # kedua kolom tetap harus sejajar satu sama lain)
    pm1 = [v[3] + 8.8 for k, v in pos.items() if k.startswith("pm-") and v[1] == 1]
    mulai1 = min(pm1) - 0.5 if pm1 else 900
    fase = {1: (min(pm1) if pm1 else 111.2)}
    hasil = {}
    for h in range(1, jml_hal + 1):
        for l in baris_narasi_terlihat(pdf, h):
            sp = [x for x in l["spans"] if x["text"].strip()]
            if not sp or abs(sp[0]["size"] - 11) > 0.2 or sp[0]["origin"][1] <= 102.4:
                continue
            if all("math" in x["font"].lower() for x in sp):
                continue                     # isi rumus display, bukan baris teks
            if RE_NOMOR_RUMUS.match("".join(x["text"] for x in sp).strip()):
                continue                     # FIX-RUMUS-BERNOMOR: nomor rumus di tengah tinggi rumus
            y = sp[0]["origin"][1]
            kol_area = l["kol"]
            if any(rh == h and (rkol == kol_area or rkol == -1) and ya <= y <= yb for rh, rkol, ya, yb in rentang_beku):
                continue
            if (h == 1 and y < mulai1) or any(
                    a - 0.1 < y < z + 0.1 for a, z in area.get((h, kol_area), [])):
                continue
            if abs(((y - fase.get(h, 111.2)) % 11 + 5.5) % 11 - 5.5) <= ALIGN_EPS:
                continue
            kol = l["kol"]
            if kol < 0:
                continue
            d = hasil.setdefault((h, kol), dict(hal=h, kol=kol, baris=0, y=y))
            d["baris"] += 1
            d["y"] = min(d["y"], y)
    return [hasil[k] for k in sorted(hasil)]



TARGET_ARTIKEL = "549-3461-1-LE"
TARGET_HALAMAN = (581, 595)


def footer_target(pdf, teks):
    """Pengecualian khusus artikel 549 atau pergeseran umum 11 pt non-akhir."""
    directives = re.findall(r"^#kaki-naik\((\d+), ([\d.]+)pt\)\s*$", teks, re.M)
    if not directives:
        return {}, (["Direktif footer tidak sah"] if "#kaki-naik" in teks else [])
    try:
        with open(os.path.join(os.path.dirname(pdf), "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
        awal = int(meta["terbitan"]["halaman_awal"])
    except (OSError, ValueError, KeyError):
        return {}, ["Metadata izin footer tidak tersedia"]
    hasil, masalah = {}, []
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    with fitz.open(pdf) as doc:
        for h_s, d_s in directives:
            h, d = int(h_s), float(d_s)
            khusus = (meta.get("_artikel_id") == TARGET_ARTIKEL
                      and awal + h - 1 in TARGET_HALAMAN
                      and d in (11.0, 22.0)
                      and 1 <= h <= len(doc))
            umum = (d in (11.0, 22.0) and 1 <= h < len(doc))
            if not (khusus or umum) or h in hasil:
                masalah.append("Izin footer tidak sah di hlm fisik {}".format(h))
                continue
            nyata = any(abs(x["rect"].y0 - (765.5 - d)) <= ALIGN_EPS
                        and abs(x["rect"].width - 442.2) <= 1
                        for x in doc[h - 1].get_drawings())
            if not nyata:
                masalah.append("Footer hlm fisik {} tidak sesuai direktif".format(h))
                continue
            hasil[h] = d
    return hasil, masalah


def _kandidat_kaki_naik(teks, u, pos=None):
    """Daftar (h, target_d) untuk halaman non-akhir yang kedua kolomnya kurang 11/22 pt dan sejajar."""
    if not u or not u.get("halaman"):
        return []
    hal_objek_tengah = set()
    if pos:
        for lbl, v in pos.items():
            mo = re.fullmatch(r"objek-info-(\d+)", lbl)
            if not mo:
                continue
            k = int(mo[1])
            if objek_penuh_teks(teks, k) and not objek_frozen_teks(teks, k) and v[3] > 105.0:
                hal_objek_tengah.add(v[1])
    kandidat = []
    for h in range(1, u["halaman"]):
        if h in hal_objek_tengah:
            continue
        xs = [x for x in u.get("kolom", []) if x.get("hal") == h]
        if len(xs) != 2:
            continue
        xs = sorted(xs, key=lambda x: x.get("kol", 0))
        kiri, kanan = xs[0], xs[1]
        for target_d in (11.0, 22.0):
            if (not kiri.get("kosong") and not kanan.get("kosong")
                    and not kiri.get("penuh_objek") and not kanan.get("penuh_objek")
                    and abs(kiri.get("kurang", 0.0) - target_d) <= ALIGN_EPS
                    and abs(kanan.get("kurang", 0.0) - target_d) <= ALIGN_EPS
                    and kiri.get("akhir_baseline") is not None
                    and kanan.get("akhir_baseline") is not None
                    and abs(kiri["akhir_baseline"] - kanan["akhir_baseline"]) <= ALIGN_EPS):
                pola = r"^#kaki-naik\({},".format(h)
                if not re.search(pola, teks, flags=re.M):
                    kandidat.append((h, target_d))
                break
    return kandidat


def sisipkan_kaki_naik(teks, u, pos=None):
    """Sisipkan #kaki-naik(h, 11.0pt/22.0pt) bila kedua kolom hlm non-akhir kurang dan sejajar."""
    kepala = '#import "/template_jurnal.typ": *\n'
    if kepala not in teks:
        return teks, []
    daftar_h = []
    teks_baru = teks
    for h, target_d in _kandidat_kaki_naik(teks, u, pos=pos):
        pola = r"^#kaki-naik\({},".format(h)
        if not re.search(pola, teks_baru, flags=re.M):
            sisipan = "#kaki-naik({}, {:.1f}pt)\n".format(h, target_d)
            teks_baru = teks_baru.replace(kepala, kepala + sisipan, 1)
            daftar_h.append(h)
    return teks_baru, daftar_h


def tandai_pengecualian_target(kolom, footer):
    """Sisa fisik tetap dicatat; pengecualian hanya jika kedua sisi tepat sama."""
    for h, delta in footer.items():
        pasangan = [x for x in kolom if x["hal"] == h]
        sah = baseline_target_sama(pasangan, delta)
        for x in pasangan:
            x["footer_naik"] = delta
            x["pengecualian_target"] = sah
            x["sisa_ke_footer"] = x["kurang"] - delta
    return kolom




BATAS_KANAN_AKHIR_PT = 200.0
# PROJECT_CONTEXT §5.3: kolom kanan wajib diupayakan 0 pt; toleransi maksimal 1 baris (11 pt).
# Sisa 22 pt (2 baris) dilarang keras. Kolom kiri tetap wajib 0 pt pada semua halaman.
BATAS_KANAN_NONAKHIR_PT = 11.0
TOLERANSI_OBJEK_PENUH_PT = 22.0


def halaman_akhir_referensi(pos, teks):
    """Hanya ujung References yang sebenarnya; halaman di tengahnya tetap wajib penuh."""
    entri = list(re.finditer(r"#referensi\[#pm\((\d+)\)", teks))
    if not entri:
        return set()
    nomor = int(entri[-1][1])
    akhir = [v for label, v in pos.items()
             if re.fullmatch(r"frag-akhir-{}-\d+".format(nomor), label)]
    if not akhir:
        return set()
    v = max(akhir, key=lambda v: (v[1], 0 if v[2] < 300 else 1, v[3]))
    return {v[1]} if v[2] >= 290 else set()


def batas_kanan(hal, jumlah, akhir_referensi=()):
    return BATAS_KANAN_AKHIR_PT if hal == jumlah else BATAS_KANAN_NONAKHIR_PT


def tandai_batas_akhir(kolom, pos, teks, jumlah):
    akhir_ref = halaman_akhir_referensi(pos, teks)
    for x in kolom:
        x["batas_kanan_pt"] = batas_kanan(x["hal"], jumlah, akhir_ref) if x["kol"] == 1 else ALIGN_EPS
        x["izin_akhir"] = ("akhir_dokumen" if x["hal"] == jumlah else
                           None) if x["kol"] == 1 else None
    return kolom


def kolom_sah(x, jumlah):
    gap = x["kurang"]
    if x.get("kosong") or not math.isfinite(gap):
        return False
    if x.get("segmen_objek"):
        return abs(gap) <= TOLERANSI_OBJEK_PENUH_PT + ALIGN_EPS
    if x.get("akhir_seimbang") and x["hal"] == jumlah:
        # Halaman terakhir yang seimbang: sisa ruang dibagi dua kolom karena naskah habis.
        return gap >= -ALIGN_EPS and x.get("baris_terlihat", 0) > 0
    if x.get("pengecualian_target"):
        return (x.get("baris_terlihat", 0) > 0 and x.get("akhir_baseline") is not None
                and abs(x["target"] - x["akhir_baseline"] - x["footer_naik"]) <= ALIGN_EPS)
    batas = x.get("batas_kanan_pt", batas_kanan(x["hal"], jumlah)) if x["kol"] == 1 else ALIGN_EPS
    return -ALIGN_EPS <= gap <= batas + ALIGN_EPS


def pesan_kolom(x, jumlah, halaman_awal=None):
    halaman = "hlm fisik {}".format(x["hal"]) if halaman_awal is None else "hlm {}".format(halaman_awal + x["hal"] - 1)
    batas = x.get("batas_kanan_pt", batas_kanan(x["hal"], jumlah)) if x["kol"] == 1 else ALIGN_EPS
    aturan = "maks. {:.0f} pt".format(batas) if batas > ALIGN_EPS else "target 0 pt"
    if x.get("kosong"):
        return "Kolom {} {}: tidak ada baseline teks terlihat".format(
            "kiri" if x["kol"] == 0 else "kanan", halaman)
    return "Kolom {} {}: sisa {:.2f} pt ({})".format("kiri" if x["kol"] == 0 else "kanan", halaman, x["kurang"], aturan)


def ukur_kolom(pdf, pos, teks, info=None):
    """Ukur HANYA baseline teks terlihat. Kotak objek/padding tidak mengisi kolom."""
    jumlah = _jumlah_halaman(pdf)
    if not pos or not any(k.startswith("pm-") for k in pos):
        raise ValueError("Metadata paragraf tidak lengkap")
    kaki = catatan_kaki_semua(pdf)
    pertama = pos.get("pm-1")
    fase1 = pertama[3] + 8.8 if pertama and pertama[1] == 1 else 111.2
    target_halaman = {}
    for h in range(1, jumlah + 1):
        fase = fase1 if h == 1 else 111.2
        batas_fisik = min(762.4, kaki[h] - 12.8) if h in kaki else 762.4
        target_halaman[h] = fase + math.floor(
            (batas_fisik - 2.2 - fase + 0.001) / 11.0) * 11.0
    # FIX-UKUR-PENUH-BAWAH: objek selebar halaman yang menyentuh dasar area teks menutup
    # KEDUA kolom pada halaman itu (tabel lanjut, tabel/gambar di dasar). Baseline teks
    # terakhir di atasnya bukan ujung kolom; ujung kolom adalah objek yang sama untuk
    # kiri dan kanan, sehingga kedua kolom sejajar penuh. Isi sel tabel tetap tidak
    # dihitung sebagai baseline narasi.
    tutup = set()
    bawah_satu_kol = {}
    for label, v in pos.items():
        m = re.fullmatch(r"objek-info-(\d+)", label)
        if not m:
            continue
        nomor = int(m[1])
        m_obj = re.search(r"#(?:gambar|tabel)\([^\n]*\bnomor: {}\b[^\n]*".format(nomor), teks)
        if not m_obj or objek_frozen_teks(teks, nomor):
            continue
        panggil_obj = m_obj.group(0)
        tinggi = float(v[0][1]) if isinstance(v[0], (tuple, list)) and len(v[0]) > 1 else 0.0
        akhir = pos.get("objek-akhir-{}".format(nomor))
        if akhir:
            h1, y1 = akhir[1], akhir[3]
        else:
            h1, y1 = v[1], v[3] + tinggi
        if objek_penuh(panggil_obj):
            for h in range(v[1], h1 + 1):
                if v[3] > target_halaman[h] + ALIGN_EPS:
                    continue
                # FIX-UKUR-OBJEK-TOLERANSI: objek selebar halaman yang berakhir dalam batas
                # kelonggaran kolom kanan (maks. 2 baris) tetap dianggap menutup kedua kolom.
                # Halaman gambar selebar halaman (mis. Figure 1+2) tidak lagi dilaporkan kosong
                # hanya karena captionnya 9 pt dan baseline 11 pt terakhir berada di atas objek.
                if h < h1 or y1 >= target_halaman[h] - 33.0 - ALIGN_EPS:
                    tutup.add((h, 0))
                    tutup.add((h, 1))
        else:
            kol_o = 0 if v[2] < 300 else 1
            for h in range(v[1], h1 + 1):
                if h not in target_halaman:
                    continue
                if (h > v[1] or v[3] <= target_halaman[h] + ALIGN_EPS) and (
                        h < h1 or y1 >= target_halaman[h] - 33.0 - ALIGN_EPS):
                    y0_h = v[3] if h == v[1] else 102.4
                    fase_h = fase1 if h == 1 else 111.2
                    if y0_h <= fase_h + 11.0 + ALIGN_EPS:
                        tutup.add((h, kol_o))
                    else:
                        if 'keputusan: "bawah"' in panggil_obj:
                            t_r = tinggi + 4.0
                            clr = math.ceil((t_r + 8.0) / 11.0 - 0.001) * 11.0 - t_r
                        elif panggil_obj.startswith("#gambar(") and tinggi > 0:
                            norm_h = math.ceil((tinggi + 22.0) / 11.0 - 0.001) * 11.0
                            clr = (norm_h - tinggi) / 2.0
                        else:
                            clr = 11.0
                        prev = bawah_satu_kol.get((h, kol_o))
                        if prev is None or y0_h < prev[0]:
                            bawah_satu_kol[(h, kol_o)] = (y0_h, clr)
    rentang_beku_semua = _rentang_pm_terkecuali(pos, pm_beku_bergeser_teks(teks))
    for lbl, v in pos.items():
        mo = re.fullmatch(r"objek-info-(\d+)", lbl)
        if not mo or not objek_frozen_teks(teks, int(mo[1])):
            continue
        nomor = int(mo[1])
        h_ob = v[1]
        kol_ob = 0 if v[2] < 300 else 1
        y_a = v[3] - 2.0
        ak = pos.get("objek-akhir-{}".format(nomor))
        tg = float(v[0][1]) if isinstance(v[0], (tuple, list)) and len(v[0]) > 1 else 0.0
        y_b = ak[3] + 2.0 if ak else (v[3] + tg + 2.0)
        rentang_beku_semua.append((h_ob, kol_ob, y_a, y_b))
    hasil = []
    for h in range(1, jumlah + 1):
        fase = fase1 if h == 1 else 111.2
        target = target_halaman[h]
        isi = {0: [], 1: []}
        for line in baris_narasi_terlihat(pdf, h):
            kol = line["kol"]
            for span in line["spans"]:
                y = span["origin"][1]
                if h == 1 and y < fase - ALIGN_EPS:
                    continue
                is_offgrid = abs(((y - fase) % 11 + 5.5) % 11 - 5.5) > ALIGN_EPS
                if is_offgrid and any(rh == h and (rkol == kol or rkol == -1) and ya <= y <= yb for rh, rkol, ya, yb in rentang_beku_semua):
                    continue
                # Jangan memotong pengukuran di footer/batas_fisik: teks yang menabrak
                # footer harus tetap terukur lalu ditahan, bukan hilang dari QA.
                isi[kol].append(y)
        timpang = {}
        obj_penuh_h = []
        for label, v in pos.items():
            m_p = re.fullmatch(r"objek-info-(\d+)", label)
            if not m_p or not objek_penuh_teks(teks, int(m_p[1])):
                continue
            nomor_p = int(m_p[1])
            if objek_frozen_teks(teks, nomor_p):
                continue
            if v[1] == h and v[3] > 102.4 + 5:
                obj_penuh_h.append((v[3], nomor_p, v))
        obj_penuh_h.sort(key=lambda item: item[0])

        batas_atas = 0.0
        for y0, nomor, v in obj_penuh_h:
            rentang_lain = {0: [], 1: []}
            obj_seg = {0: [], 1: []}
            obj_atas = {0: [], 1: []}
            for lbl, vo in pos.items():
                mo = re.fullmatch(r"objek-info-(\d+)", lbl)
                if not mo or int(mo[1]) == nomor:
                    continue
                no = int(mo[1])
                ak = pos.get("objek-akhir-{}".format(no))
                if ak:
                    h_start, y_start = vo[1], vo[3]
                    h_end, y_end = ak[1], ak[3]
                else:
                    tg = float(vo[0][1]) if isinstance(vo[0], (tuple, list)) else 0.0
                    h_start, y_start = vo[1], vo[3]
                    h_end, y_end = vo[1], vo[3] + tg
                if h_start <= h <= h_end:
                    y_a = y_start if h_start == h else 0.0
                    y_b = y_end if h_end == h else target
                    if objek_penuh_teks(teks, no):
                        rentang_lain[0].append((y_a, y_b))
                        rentang_lain[1].append((y_a, y_b))
                    else:
                        kol_vo = 0 if vo[2] < 300 else 1
                        rentang_lain[kol_vo].append((y_a, y_b))
                        if (not objek_frozen_teks(teks, no)
                                and batas_atas - ALIGN_EPS < y_a < y0 + ALIGN_EPS
                                and y_b > batas_atas + ALIGN_EPS):
                            obj_seg[kol_vo].append(min(y_b, y0))
                            obj_atas[kol_vo].append(max(y_a, batas_atas))

            seg_kiri = [y for y in isi[0] if batas_atas < y < y0
                        and not any(ya - ALIGN_EPS <= y <= yb + ALIGN_EPS for ya, yb in rentang_lain[0])]
            seg_kanan = [y for y in isi[1] if batas_atas < y < y0
                         and not any(ya - ALIGN_EPS <= y <= yb + ALIGN_EPS for ya, yb in rentang_lain[1])]
            ada_kiri = bool(seg_kiri or obj_seg[0])
            ada_kanan = bool(seg_kanan or obj_seg[1])
            y_awal_seg = max(batas_atas, 102.4)
            obj_lebih_bawah = (
                (obj_seg[0] and (not seg_kiri or max(obj_seg[0]) > max(seg_kiri) + 2.2 + ALIGN_EPS))
                or (obj_seg[1] and (not seg_kanan or max(obj_seg[1]) > max(seg_kanan) + 2.2 + ALIGN_EPS))
            )
            if seg_kiri and seg_kanan and not obj_lebih_bawah:
                max_kiri = max(seg_kiri)
                max_kanan = max(seg_kanan)
                selisih = abs(max_kiri - max_kanan)
                if max_kanan > max_kiri + ALIGN_EPS:
                    # Aturan 7: Kolom kanan dilarang lebih panjang dari kolom kiri pada segmen mana pun.
                    timpang[0] = max(timpang.get(0, 0.0), max(TOLERANSI_OBJEK_PENUH_PT + 11.0, max_kanan - max_kiri))
                elif selisih > TOLERANSI_OBJEK_PENUH_PT + ALIGN_EPS:
                    timpang[1] = max(timpang.get(1, 0.0), selisih)
            elif ada_kiri or ada_kanan:
                bawah_kiri = max([y + 2.2 for y in seg_kiri] + obj_seg[0], default=y_awal_seg)
                bawah_kanan = max([y + 2.2 for y in seg_kanan] + obj_seg[1], default=y_awal_seg)
                atas_kiri = min([y - 8.8 for y in seg_kiri] + obj_atas[0], default=y_awal_seg)
                atas_kanan = min([y - 8.8 for y in seg_kanan] + obj_atas[1], default=y_awal_seg)
                if ada_kiri and not ada_kanan and bawah_kiri - max(y_awal_seg, atas_kiri) > TOLERANSI_OBJEK_PENUH_PT + ALIGN_EPS:
                    timpang[1] = max(timpang.get(1, 0.0), bawah_kiri - y_awal_seg)
                elif ada_kanan and not ada_kiri and bawah_kanan - max(y_awal_seg, atas_kanan) > TOLERANSI_OBJEK_PENUH_PT + ALIGN_EPS:
                    timpang[0] = max(timpang.get(0, 0.0), max(TOLERANSI_OBJEK_PENUH_PT + 11.0, bawah_kanan - y_awal_seg))
                elif ada_kiri and ada_kanan:
                    if bawah_kanan > bawah_kiri + 11.0 + ALIGN_EPS:
                        timpang[0] = max(timpang.get(0, 0.0), max(TOLERANSI_OBJEK_PENUH_PT + 11.0, bawah_kanan - bawah_kiri))
                    elif bawah_kiri - bawah_kanan > TOLERANSI_OBJEK_PENUH_PT + ALIGN_EPS:
                        timpang[1] = max(timpang.get(1, 0.0), bawah_kiri - bawah_kanan)

            akhir_obj = pos.get("objek-akhir-{}".format(nomor))
            if akhir_obj and akhir_obj[1] == h:
                y1 = akhir_obj[3]
            elif akhir_obj and akhir_obj[1] > h:
                y1 = target
            else:
                tinggi = float(v[0][1]) if isinstance(v[0], (tuple, list)) else 0.0
                y1 = v[3] + tinggi
            batas_atas = max(batas_atas, y1)

        for kol in (0, 1):
            target_ef = target
            if (h, kol) in bawah_satu_kol and (h, kol) not in tutup:
                y0_b, clr_b = bawah_satu_kol[(h, kol)]
                isi_atas = [y for y in isi[kol] if y < y0_b - ALIGN_EPS]
                if isi_atas:
                    akhir = max(isi_atas)
                    target_ef = fase + math.floor((y0_b - clr_b - 2.2 - fase + 0.001) / 11.0) * 11.0
                else:
                    tutup.add((h, kol))
                    akhir = max(isi[kol]) if isi[kol] else None
            else:
                akhir = max(isi[kol]) if isi[kol] else None
            kurang = target_ef - (akhir if akhir is not None else fase - 11.0)
            penuh_objek = (h, kol) in tutup and kurang >= -ALIGN_EPS
            if penuh_objek:
                kurang = 0.0
            segmen_objek = False
            if kol in timpang:
                kurang = timpang[kol]
                penuh_objek = False
                segmen_objek = True
            hasil.append(dict(hal=h, kol=kol, kurang=kurang,
                              target=target, akhir_baseline=akhir,
                              baris_terlihat=len(set(round(y, 3) for y in isi[kol])),
                              kosong=akhir is None and not penuh_objek,
                              penuh_objek=penuh_objek,
                              segmen_objek=segmen_objek,
                              batas=[], seg=0, akhir=h == jumlah))
    # FIX-AKHIR-SEIMBANG: bila sisa naskah tidak cukup untuk mengisi satu kolom penuh,
    # halaman terakhir boleh berakhir seimbang (kiri/kanan sama tinggi, selisih <= 2 baris).
    # Kedua kolom sama-sama pendek karena dokumen memang habis, bukan kolom kiri menggantung.
    if jumlah >= 2:
        kiri = [x for x in hasil if x["hal"] == jumlah and x["kol"] == 0]
        kanan = [x for x in hasil if x["hal"] == jumlah and x["kol"] == 1]
        # Aturan 7: Pada halaman terakhir seimbang, kolom kanan tidak boleh lebih panjang
        # dari kolom kiri (kanan["kurang"] >= kiri["kurang"] - ALIGN_EPS) dan selisih <= 2 baris.
        if (len(kiri) == 1 and len(kanan) == 1 and not kiri[0]["kosong"]
                and not kanan[0]["kosong"] and kiri[0]["baris_terlihat"] > 0
                and kanan[0]["baris_terlihat"] > 0
                and kanan[0]["kurang"] >= kiri[0]["kurang"] - ALIGN_EPS
                and (kanan[0]["kurang"] - kiri[0]["kurang"])
                <= TOLERANSI_OBJEK_PENUH_PT + ALIGN_EPS):
            kiri[0]["akhir_seimbang"] = True
            kanan[0]["akhir_seimbang"] = True
    footer, _ = footer_target(pdf, teks)
    hasil = tandai_pengecualian_target(hasil, footer)
    return tandai_batas_akhir(hasil, pos, teks, jumlah)

KOREKSI_SEIMBANG_PT = -5.5     # = KOREKSI-SEIMBANG di template_jurnal.typ (FIX-SEIMBANG-GENAP)


_CACHE_HALAMAN = {}


def _jumlah_halaman(pdf):
    try:
        st = os.stat(pdf)
        key = (os.path.abspath(pdf), st.st_mtime_ns, st.st_size)
        if key in _CACHE_TERLIHAT:
            return len(_CACHE_TERLIHAT[key])
        if key in _CACHE_HALAMAN:
            return _CACHE_HALAMAN[key]
    except OSError:
        key = None
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    with fitz.open(pdf) as doc:
        n = doc.page_count
    if key is not None:
        if len(_CACHE_HALAMAN) > 8:
            _CACHE_HALAMAN.clear()
        _CACHE_HALAMAN[key] = n
    return n


def _belah_paragraf(t, n, teks_baris):
    """Inti FIX-SEJAJARKAN: pecah paragraf/entri #pm(n) tepat sebelum baris `teks_baris`.
    Hasil (awal, akhir, bag1, bag2, ref) atau None. Markup #emph/#strong yang terbuka ditutup
    di bag1 dan dibuka lagi di bag2; titik potong di dalam tautan, rumus, atau kurung -> None."""
    m = re.search(r"^((?:#referensi\[|#wawancara\[)?)#pm\({}\);".format(n), t, flags=re.M)
    if not m:
        return None
    prefix = m.group(1)
    ref = "wawancara" if "#wawancara[" in prefix else ("referensi" if "#referensi[" in prefix else "")
    awal = m.end()
    akhir = t.find("\n", awal)
    akhir = len(t) if akhir < 0 else akhir
    if ref:
        if not t[awal:akhir].endswith("]"):
            return None
        akhir -= 1
    isi = t[awal:akhir]
    if "#linebreak(justify: true)" in isi:
        return None
    # peta karakter alfanumerik terlihat -> indeks sumber
    peta, alnum, k = [], [], 0
    while k < len(isi):
        if isi[k] == "\\":
            k += 2
            continue
        mt = re.match(r"#(?:emph|strong)\[", isi[k:])
        if mt:
            k += mt.end()
            continue
        if isi[k].isalnum():
            alnum.append(isi[k].lower())
            peta.append(k)
        k += 1
    alnum = "".join(alnum)
    sasaran = "".join(c.lower() for c in teks_baris if c.isalnum())[:24]
    if len(sasaran) < 6:
        return None
    i = alnum.find(sasaran, 1)
    if i <= 0:
        return None
    pos = peta[i]
    while True:                                   # markup pembuka tepat sebelum kata ikut ke bagian 2
        mt = re.search(r"#(?:emph|strong)\[$", isi[:pos])
        if not mt:
            break
        pos = mt.start()
    # periksa konteks pada titik potong
    tumpukan, rumus, k = [], False, 0
    while k < pos:
        if isi[k] == "\\":
            k += 2
            continue
        mt = re.match(r"#(?:emph|strong)\[", isi[k:])
        if mt:
            tumpukan.append(mt.group(0))
            k += mt.end()
            continue
        panggil = re.match(r"#[A-Za-z_][\w-]*\(", isi[k:])
        if panggil:
            tutup = akhir_kurung_typst(isi, k + panggil.end() - 1)
            if tutup is None or tutup >= pos:
                return None
            k = tutup + 1
            continue
        c = isi[k]
        if c == "$":
            rumus = not rumus
        elif c == "[":
            tumpukan.append("[")
        elif c == "]":
            if not tumpukan:
                return None
            tumpukan.pop()
        k += 1
    if rumus or any(x == "[" for x in tumpukan):
        return None
    bag1 = isi[:pos].rstrip() + "]" * len(tumpukan) + "#linebreak()"
    bag2 = "".join(tumpukan) + isi[pos:]
    return awal, akhir, bag1, bag2, ref


def cari_pita_atas_tabel(pdf, pos, hal, k, teks, y_mulai=100.0):
    """FIX-PITA-TABEL-ATAS: cari titik potong untuk memindahkan pita teks 1-4 baris
    di puncak halaman `hal` (di atas tabel `k`) ke segmen kolom sesudah tabel `k`."""
    I = pos.get("objek-info-{}".format(k))
    if not I or I[1] != hal:
        return None
    y_batas = I[3]
    per_y = {}
    for bl in blok_teks(pdf, hal):
        for l in bl.get("lines", []):
            if not (l["spans"] and abs(l["spans"][0]["size"] - 11) < 0.2
                    and y_mulai < l["bbox"][1] < y_batas and l["bbox"][2] < 300):
                continue
            t_l = "".join(sp["text"] for sp in l["spans"]).strip()
            if not t_l:
                continue
            y = round(l["spans"][0]["origin"][1], 1)
            per_y.setdefault(y, []).append((l["bbox"][0], t_l))
    if not per_y:
        return None
    y0, potongan0 = sorted(per_y.items())[0]
    teks_l = " ".join(t for _, t in sorted(potongan0))
    seg_teks = teks
    p_k = -1
    if teks and '"@K{}@"'.format(k) in teks:
        p_k, _ = blok_objek(teks, k)
    elif teks:
        m_tk = re.search(r"#tabel\([^\n]*\bnomor:\s*{}\b".format(k), teks)
        if m_tk:
            p_k = teks.rfind("\n", 0, m_tk.start()) + 1
    if p_k >= 0 and _tutup_kolom_sebelum(teks, p_k):
        seg_open = teks.rfind("#kolom", 0, p_k - 2)
        seg_body = (teks.find("\n", seg_open) + 1) if seg_open >= 0 else 0
        seg_teks = teks[seg_body:p_k - 2]
    for kk, v in pos.items():
        if kk.startswith("pm-") and v[1] == hal and v[2] < 300 and abs((v[3] + 8.8) - y0) <= 1.5:
            n_cand = int(kk[3:])
            if teks and not re.search(r"#pm\({}\);".format(n_cand), seg_teks):
                continue
            return ("putus_par", n_cand, "")
    semua_pm = sorted((v[1], 0 if v[2] < 300 else 1, v[3], int(kk[3:]))
                      for kk, v in pos.items() if kk.startswith("pm-"))
    sebelum = [
        u for u in semua_pm
        if u[0] < hal
        or (u[0] == hal and (
            (u[1] == 0 and u[2] < y0)
            or (y_mulai > 100.5 and u[1] == 1 and u[2] < y_mulai)
        ))
    ]
    if not sebelum:
        return None
    n_cand = sebelum[-1][3]
    if teks:
        if "#pf({},".format(n_cand) in teks:
            return None
        if not re.search(r"#pm\({}\);".format(n_cand), seg_teks):
            return None
    return ("belah_par", n_cand, teks_l)


def pindah_pita_atas_tabel(teks, k, mode, n_pm, teks_baris=""):
    """FIX-PITA-TABEL-ATAS: pindahkan pita teks di atas tabel `k` ke awal `#kolom[` sesudah tabel.
    mode 'putus_par' = pita mulai di awal paragraf (seluruh paragraf dipindah);
    mode 'belah_par' = pita adalah lanjutan paragraf yang dimulai di halaman sebelumnya."""
    p, q = blok_objek(teks, k)
    if not _tutup_kolom_sebelum(teks, p):
        return teks
    m_kol = re.match(r"#kolom(?:-lanjut)?(?:\([^)\n]*\))?\[\n", teks[q:])
    if m_kol:
        sisip = q + m_kol.end()
        tengah = teks[p - 2:sisip]
        belakang = teks[sisip:]
        tutup = ""
    else:
        tengah = teks[p - 2:q] + "#kolom[\n"
        belakang = teks[q:]
        tutup = "]\n"
    seg_open = teks.rfind("#kolom", 0, p - 2)
    seg_body = (teks.find("\n", seg_open) + 1) if seg_open >= 0 else 0
    if mode == "putus_par":
        m = re.search(
            r"^(?:=+\s+|#(?:referensi|wawancara)\[|#(?:label-gantung|butir)\([^\n]*\)\[)?#pm\({}\);".format(n_pm),
            teks[seg_body:p - 2],
            flags=re.M,
        )
        if not m:
            return teks
        mulai_pos = max(seg_body, _mundur_sebelum_judul(teks, seg_body + m.start()))
        potongan = teks[mulai_pos:p - 2].strip()
        sebelum = teks[:mulai_pos].rstrip() + "\n"
        return sebelum + tengah + potongan + "\n\n" + tutup + belakang
    r = _belah_paragraf(teks, n_pm, teks_baris)
    if not r or r[4] or "#pf({},".format(n_pm) in teks:
        return teks
    awal, akhir, bag1, bag2, _ = r
    if awal < seg_body or akhir > p - 2:
        return teks
    ekor_raw = teks[akhir:p - 2]
    if any(tok in ekor_raw for tok in ("#kolom", "#tabel(", "#gambar(")):
        return teks
    bag1 = bag1.removesuffix("#linebreak()") + "#pe({})#linebreak(justify: true)".format(n_pm)
    bag2 = "#pf({}, 1);".format(n_pm) + bag2.replace("#pe({})".format(n_pm),
                                                     "#pe({}, bagian: 1)".format(n_pm))
    depan = teks[:awal] + bag1 + "\n"
    if re.fullmatch(r"\s*#celah\(\)\s*", ekor_raw):
        if not tutup and re.match(r"\s*=", belakang):
            belakang = "#celah()\n" + belakang.lstrip("\n")
        return depan + tengah + "#lanjutan[" + bag2 + "]\n\n" + tutup + belakang
    ekor = ekor_raw.strip()
    tambahan_ekor = (ekor + "\n\n") if ekor else ""
    return depan + tengah + "#lanjutan[" + bag2 + "]\n\n" + tambahan_ekor + tutup + belakang


def potong_paragraf(t, n, teks_baris):
    """Pisah sambil mempertahankan identitas paragraf untuk QA dua baris per fragmen."""
    r = _belah_paragraf(t, n, teks_baris)
    if not r:
        return None
    awal, akhir, bag1, bag2, ref = r
    if "#pf({},".format(n) in t:
        return None
    br = "#linebreak()" if ref else "#linebreak(justify: true)"
    bag1 = bag1.removesuffix("#linebreak()") + "#pe({})".format(n) + br
    bag2 = "#pf({}, 1);".format(n) + bag2.replace("#pe({})".format(n),
                                                               "#pe({}, bagian: 1)".format(n))
    if ref == "wawancara":
        return t[:awal] + bag1 + "]\n#colbreak()\n#wawancara[" + bag2 + "]" + t[akhir + 1:]
    if ref:
        return t[:awal] + bag1 + "]\n#colbreak()\n#lanjutan-ref[" + bag2 + "]" + t[akhir + 1:]
    return t[:awal] + bag1 + "\n\n#colbreak()\n#lanjutan[" + bag2 + "]" + t[akhir:]


def _pecah_awalan_kata_typst(isi, jumlah_kata):
    """Pecah `jumlah_kata` kata pertama dari teks paragraf Typst pada batas aman.

    Menghindari pemotongan di dalam markup `#emph[...]` / `#strong[...]`, literal math
    `$...$`, maupun panggilan `#fungsi(...)`, serta memastikan sisa paragraf sumber
    tetap cukup panjang (>= 10 kata & >= 65 karakter terlihat) agar tidak memicu widow.
    """
    if not isi or not (1 <= jumlah_kata <= 18):
        return None
    tumpukan, rumus, k = [], False, 0
    in_word, kata = False, 0
    cut_pos = None
    n_len = len(isi)
    while k < n_len:
        c = isi[k]
        if c == "\\":
            if not tumpukan and not rumus:
                in_word = True
            k = min(k + 2, n_len)
            continue
        mt = re.match(r"#(?:emph|strong)\[", isi[k:])
        if mt:
            tumpukan.append(mt.group(0))
            in_word = True
            k += mt.end()
            continue
        panggil = re.match(r"#[A-Za-z_][\w-]*\(", isi[k:])
        if panggil:
            tutup = akhir_kurung_typst(isi, k + panggil.end() - 1)
            if tutup is None:
                return None
            if not tumpukan and not rumus:
                in_word = True
            k = tutup + 1
            continue
        if c == "$":
            rumus = not rumus
            in_word = True
            k += 1
            continue
        if c == "[":
            tumpukan.append("[")
            in_word = True
            k += 1
            continue
        if c == "]":
            if not tumpukan:
                return None
            tumpukan.pop()
            k += 1
            continue
        if not tumpukan and not rumus and c.isspace():
            if in_word:
                kata += 1
                in_word = False
                if kata == jumlah_kata:
                    cut_pos = k
                    break
            k += 1
            continue
        if not tumpukan and not rumus:
            in_word = True
        k += 1
    if cut_pos is None:
        return None
    bagian_tarik = isi[:cut_pos].strip()
    sisa = isi[cut_pos:].lstrip()
    if not bagian_tarik or not sisa:
        return None
    if "$" in bagian_tarik or any(tok in bagian_tarik for tok in ("#pm(", "#pf(", "#pe(", "#colbreak", "#tabel", "#gambar", "#rumus")):
        return None
    vis_sisa = re.sub(r"#(?:emph|strong)\[|\]|\\([()\[\]])", lambda m: m.group(1) or "", sisa)
    vis_sisa_bersih = re.sub(r"\s+", " ", vis_sisa).strip()
    if len(vis_sisa_bersih.split()) < 10 or len(vis_sisa_bersih) < 65:
        return None
    return bagian_tarik, sisa


def tarik_kata_paragraf(t, n_tujuan, n_sumber, jumlah_kata):
    """Trik Tarik Kata (Word-Stealing): pindahkan `jumlah_kata` kata awal dari paragraf
    narasi `#pm(n_sumber)` ke akhir `#pm(n_tujuan)` disertai `#linebreak(justify: true)` +
    `#colbreak()`, menjaga kesesuaian fragmen QA dan mencegah widow/orphan baru."""
    if not t or "#pf({},".format(n_tujuan) in t or "#pf({},".format(n_sumber) in t:
        return None
    m1 = re.search(r"^#pm\({}\);([^\n]*)#pe\({}\)$".format(n_tujuan, n_tujuan), t, flags=re.M)
    m2 = re.search(r"^#pm\({}\);([^\n]*)#pe\({}\)$".format(n_sumber, n_sumber), t, flags=re.M)
    if not m1 or not m2 or m1.end() >= m2.start():
        return None
    if t[m1.end():m2.start()].strip():
        return None
    isi_tujuan, isi_sumber = m1.group(1), m2.group(1)
    terlarang = ("#h(-25pt)", "#rumus", "#colbreak", "#linebreak", "#pf(", "#pm(")
    if any(tok in isi_tujuan for tok in terlarang) or any(tok in isi_sumber for tok in terlarang):
        return None
    pecah = _pecah_awalan_kata_typst(isi_sumber, jumlah_kata)
    if not pecah:
        return None
    bagian_tarik, sisa_sumber = pecah
    baris_tujuan_baru = "#pm({});{} {}#pe({})#linebreak(justify: true)".format(
        n_tujuan, isi_tujuan.rstrip(), bagian_tarik.strip(), n_tujuan
    )
    baris_sumber_baru = "#lanjutan[#pm({});{}#pe({})]".format(
        n_sumber, sisa_sumber.lstrip(), n_sumber
    )
    return t[:m1.start()] + baris_tujuan_baru + "\n\n#colbreak()\n" + baris_sumber_baru + t[m2.end():]


def terapkan_potong(t, spec):
    """FIX-SEJAJARKAN: ("putus", n) = #colbreak() sebelum paragraf/judul/entri n;
    ("belah", n, teks) = potong paragraf n sebelum baris `teks`;
    ("tarik", n1, n2, k) = tarik k kata awal dari paragraf n2 ke akhir paragraf n1."""
    if spec[0] == "tarik":
        return tarik_kata_paragraf(t, spec[1], spec[2], spec[3])
    if spec[0] == "belah":
        return potong_paragraf(t, spec[1], spec[2])
    m = re.search(r"^(?:=+ |#referensi\[|#wawancara\[|#rumus-teks\[)?#pm\({}\);".format(spec[1]), t, flags=re.M)
    if not m:
        return None
    return t[:m.start()] + "#colbreak()\n\n" + t[m.start():]


_CACHE_POTONG = {}


def cari_potong(pdf, pos, hal, kol, m, teks, teks_dasar=None):
    """FIX-SEJAJARKAN: titik potong agar m baris terakhir kolom `kol` halaman `hal` pindah ke kolom
    berikut, tanpa menyisakan satu baris di bawah maupun memindah satu baris sendirian. None bila
    tidak mungkin (mis. baris itu bagian tautan/rumus)."""
    if m <= 0:
        return None
    try:
        st_p = os.stat(pdf)
        st_key = (st_p.st_mtime_ns, st_p.st_size)
    except OSError:
        st_key = None
    ckey = (os.path.abspath(pdf) if pdf else "", st_key, id(pos), len(pos), hash(teks))
    ctx = _CACHE_POTONG.get(ckey)
    if ctx is None:
        if len(_CACHE_POTONG) > 2:
            _CACHE_POTONG.clear()
        obj_penuh_list = []
        for lbl, vo in pos.items():
            mo = re.fullmatch(r"objek-info-(\d+)", lbl)
            if not mo or not objek_penuh_teks(teks, int(mo[1])):
                continue
            no = int(mo[1])
            ak = pos.get("objek-akhir-{}".format(no))
            if ak:
                h_start, y_start = vo[1], vo[3]
                h_end, y_end = ak[1], ak[3]
            else:
                tg = float(vo[0][1]) if isinstance(vo[0], (tuple, list)) else 0.0
                h_start, y_start = vo[1], vo[3]
                h_end, y_end = vo[1], vo[3] + tg
            obj_penuh_list.append((h_start, h_end, y_start, y_end))
        ref_ids = {int(n) for n in re.findall(r"#referensi\[#pm\((\d+)\)", teks)}
        awal_by_hk = {}
        semua_pm = []
        for k_pm, v_pm in pos.items():
            if not k_pm.startswith("pm-"):
                continue
            n_pm = int(k_pm[3:])
            kol_pm = 0 if v_pm[2] < 300 else 1
            awal_by_hk.setdefault((v_pm[1], kol_pm), []).append(
                (round(v_pm[3] if n_pm in ref_ids else v_pm[3] + 8.8, 1), n_pm)
            )
            semua_pm.append((v_pm[1], kol_pm, v_pm[3], n_pm))
        for lst_hk in awal_by_hk.values():
            lst_hk.sort()
        semua_pm.sort()
        ctx = {
            "obj_penuh_list": obj_penuh_list,
            "ref_ids": ref_ids,
            "awal_by_hk": awal_by_hk,
            "semua_pm": semua_pm,
            "garis_by_hk": {},
            "jml_hal": _jumlah_halaman(pdf),
        }
        _CACHE_POTONG[ckey] = ctx
    rentang_obj = [
        (y_start if h_start == hal else 0.0, y_end if h_end == hal else 1000.0)
        for h_start, h_end, y_start, y_end in ctx["obj_penuh_list"]
        if h_start <= hal <= h_end
    ]
    garis = ctx["garis_by_hk"].get((hal, kol))
    if garis is None:
        per_y = {}
        for l in baris_narasi_terlihat(pdf, hal):
            if not (l["spans"] and abs(l["spans"][0]["size"] - 11) < 0.2 and l["spans"][0]["origin"][1] > 102.4
                    and l["kol"] == kol):
                continue
            if any(ya - 0.5 <= l["spans"][0]["origin"][1] <= yb + 0.5 for ya, yb in rentang_obj):
                continue
            if all("math" in sp["font"].lower() for sp in l["spans"] if sp["text"].strip()) or \
                    RE_NOMOR_RUMUS.match("".join(sp["text"] for sp in l["spans"]).strip()):
                continue
            y = round(l["spans"][0]["origin"][1], 1)
            per_y.setdefault(y, []).append((l["bbox"][0], "".join(sp["text"] for sp in l["spans"])))
        garis = sorted((y, " ".join(t for _, t in sorted(v))) for y, v in per_y.items())
        ctx["garis_by_hk"][(hal, kol)] = garis
    if len(garis) < m + 2:
        return None
    def awal_baris(h, c):
        return ctx["awal_by_hk"].get((h, c), [])
    mulai = awal_baris(hal, kol)
    awal_y = {round(y): n for y, n in mulai}
    y_l, teks_l = garis[-m]
    ys = [y for y, _ in garis]
    idx = len(garis) - m

    def awal_paragraf_sebelum(y):
        cocok = [(yy, n) for yy, n in mulai if yy <= y + 0.5]
        return cocok[-1] if cocok else (None, None)
    # sisa paragraf di atas titik potong harus >= 2 baris di kolom ini
    y_atas = ys[idx - 1]
    ya, _ = awal_paragraf_sebelum(y_atas)
    baris_atas = sum(1 for y in ys[:idx] if ya is None or y >= ya - 0.5)
    if round(y_l) in awal_y:                         # tepat di awal paragraf -> putus di batas
        if baris_atas < 2:
            return None
        return ("putus", awal_y[round(y_l)])
    yp, n_p = awal_paragraf_sebelum(y_l)
    if n_p is None:                                  # paragraf mulai di kolom/halaman sebelumnya
        semua = ctx["semua_pm"]
        sebelum = [u for u in semua if u[:2] < (hal, kol) or (u[:2] == (hal, kol) and u[2] < y_l)]
        if not sebelum:
            return None
        n_p = sebelum[-1][3]
    baris_n_atas = sum(1 for y in ys[:idx] if yp is None or y >= yp - 0.5)
    if baris_n_atas < 2:
        return None
    # baris paragraf n yang ikut pindah (sampai awal paragraf berikutnya) + lanjutannya >= 2
    pindah_n = 0
    for y in ys[idx:]:
        if round(y) in awal_y and y > y_l + 0.5:
            break
        pindah_n += 1
    if pindah_n == 1 and pindah_n == len(ys[idx:]):
        ve_p = pos.get("frag-akhir-{}-0".format(n_p))
        if ve_p and (ve_p[1], 0 if ve_p[2] < 300 else 1) == (hal, kol):
            return None
        h2, c2 = (hal, 1) if kol == 0 else (hal + 1, 0)
        lanjut = awal_baris(h2, c2)
        garis2 = sorted(round(l["spans"][0]["origin"][1], 1) for l in (baris_narasi_terlihat(pdf, h2) if h2 <= ctx["jml_hal"] else []) if l["spans"] and abs(l["spans"][0]["size"] - 11) < 0.2
                        and l["spans"][0]["origin"][1] > 102.4 and l["kol"] == c2)
        if not garis2 or any(abs(y - garis2[0]) < 0.6 for y, _ in lanjut):
            return None                              # satu baris pindah sendirian
    elif pindah_n == 1:
        return None
    sumber_cek = teks_dasar if (teks_dasar and "#pf({},".format(n_p) in teks) else teks
    if potong_paragraf(sumber_cek, n_p, teks_l) is None:
        return None
    return ("belah", n_p, teks_l)


def cari_tarik_kata(pdf, pos, u, teks):
    """Cari kandidat operator 'tarik' (`('tarik', n1, n2, k)`) pada kolom bermasalah
    (kolom menggantung 1-3 baris atau orphan/fragmen di dasar kolom) dengan mengukur
    lebar baris terakhir dan jumlah kata yang perlu ditarik dari paragraf berikutnya."""
    if not pdf or not os.path.isfile(str(pdf)) or not pos or not teks:
        return
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    COL_W = 213.6
    jml_hal = _jumlah_halaman(pdf)
    area = area_objek_ketat(pos, teks)
    targets = []
    seen_target = set()
    for x in u.get("kolom", []):
        if x.get("penuh_objek") or x.get("kosong"):
            continue
        kurang = float(x.get("kurang") or 0.0)
        if 10.5 <= kurang <= 34.0 and not (x["kol"] == 1 and x["hal"] == u.get("halaman")):
            butuh = max(1, min(2, int(round(kurang / 11.0))))
            key_t = (x["hal"], x["kol"], butuh)
            if key_t not in seen_target:
                seen_target.add(key_t)
                targets.append(key_t)
    for t_item in u.get("tunggal", []):
        jenis_t = t_item.get("jenis")
        if jenis_t == "widow":
            h_prev, c_prev = (t_item["hal"], 0) if t_item["kol"] == 1 else (t_item["hal"] - 1, 1)
            if h_prev >= 1:
                key_t = (h_prev, c_prev, 0)
                if key_t not in seen_target:
                    seen_target.add(key_t)
                    targets.append(key_t)
            continue
        if jenis_t not in ("orphan", "fragmen"):
            continue
        for b_opt in (1, 0):
            key_t = (t_item["hal"], t_item["kol"], b_opt)
            if key_t not in seen_target:
                seen_target.add(key_t)
                targets.append(key_t)
    if not targets:
        return

    pm_all = [int(m) for m in re.findall(r"#pm\((\d+)\);", teks)]
    pair_seen = set()
    for hal, kol, butuh in targets[:6]:
        if not (1 <= hal <= jml_hal):
            continue
        lines_col = []
        for ln in baris_narasi_terlihat(pdf, hal):
            sp = [s for s in ln["spans"] if s["text"].strip()]
            if not sp or abs(sp[0]["size"] - 11) > 0.2 or ln["kol"] != kol:
                continue
            y = sp[0]["origin"][1]
            if y <= 102.4 or any(ya - 0.5 <= y <= yb + 0.5 for ya, yb in area.get((hal, kol), [])):
                continue
            if all("math" in s["font"].lower() for s in sp) or RE_NOMOR_RUMUS.match("".join(s["text"] for s in sp).strip()):
                continue
            lines_col.append((y, ln["bbox"][2] - ln["bbox"][0]))
        if not lines_col:
            continue
        lines_col.sort(key=lambda item: item[0])
        y_last, w_last = lines_col[-1]
        cand_ends = []
        for lbl, ve in pos.items():
            mf = re.fullmatch(r"frag-akhir-(\d+)-0", lbl)
            if not mf:
                continue
            c_ve = 0 if ve[2] < 300 else 1
            if ve[1] == hal and c_ve == kol and ve[3] <= y_last + 3.0:
                cand_ends.append((ve[3], int(mf.group(1))))
        if not cand_ends:
            continue
        y_end, n1 = max(cand_ends)
        if abs(y_end - y_last) > 14.0 or n1 not in pm_all:
            continue
        _, w_end = min(lines_col, key=lambda item: abs(item[0] - y_end))
        idx1 = pm_all.index(n1)
        if idx1 + 1 >= len(pm_all):
            continue
        n2 = pm_all[idx1 + 1]
        if (n1, n2, butuh) in pair_seen:
            continue
        m1 = re.search(r"^#pm\({}\);([^\n]*)#pe\({}\)$".format(n1, n1), teks, flags=re.M)
        m2 = re.search(r"^#pm\({}\);([^\n]*)#pe\({}\)$".format(n2, n2), teks, flags=re.M)
        if not m1 or not m2 or m1.end() >= m2.start() or teks[m1.end():m2.start()].strip():
            continue
        isi2 = m2.group(1)
        exact_ks = []
        for k in range(1, 19):
            pecah = _pecah_awalan_kata_typst(isi2, k)
            if not pecah:
                continue
            bag, _ = pecah
            vis = re.sub(r"#(?:emph|strong)\[|\]|\\([()\[\]])", lambda m: m.group(1) or "", bag)
            w_add = fitz.get_text_length(" " + re.sub(r"\s+", " ", vis).strip(), fontname="tiro", fontsize=11.0)
            total_w = w_end + w_add
            est_extra = int(total_w // COL_W)
            rem_w = total_w - est_extra * COL_W
            if butuh == 0:
                if est_extra == 0 and 0.80 * COL_W <= rem_w <= 0.99 * COL_W:
                    exact_ks.append(k)
            else:
                if est_extra == butuh and 0.76 * COL_W <= rem_w <= 0.99 * COL_W:
                    exact_ks.append(k)
        cands_k = []
        for k0 in exact_ks:
            for dk in (k0, k0 - 1, k0 + 1):
                if 1 <= dk <= 18 and dk not in cands_k:
                    cands_k.append(dk)
        emitted = 0
        for k in cands_k:
            if tarik_kata_paragraf(teks, n1, n2, k) is not None:
                pair_seen.add((n1, n2, butuh))
                yield ("tarik", n1, n2, k)
                emitted += 1
                if emitted >= 3:
                    break


def ratakan_kolom(teks, body_path, workdir, laporan):
    """Pencarian titik putus sah; tidak mengubah spasi, penalti widow, atau footer."""
    import time
    main = os.path.join(workdir, "main.typ")
    pdf = os.path.join(workdir, "_ukur.pdf")
    antre = [teks]
    dilihat = set()
    terbaik = None
    mulai = time.monotonic()
    for _ in range(3):
        anak = []
        for sumber in antre:
            if sumber in dilihat:
                continue
            dilihat.add(sumber)
            with open(body_path, "w", encoding="utf-8") as f:
                f.write(sumber)
            rc, _, err = jalankan([TYPST, "compile", "--root", BASE, "--font-path",
                                    os.path.join(BASE, "fonts"), main, pdf])
            pos, _ = kueri_posisi(main) if rc == 0 else (None, "")
            if pos is None or "did not converge" in err:
                continue
            ukuran = ukur_layout_ketat(pdf, pos, sumber)
            nilai = kunci_layout_ketat(ukuran)
            if terbaik is None or nilai < terbaik[0]:
                terbaik = (nilai, sumber, ukuran)
            if ukuran["lulus"]:
                break
            anak.extend(calon_potong_ketat(sumber, pdf, pos, ukuran))
            if time.monotonic() - mulai > min(30, BATAS_WAKTU[0]):
                break
        if terbaik and terbaik[2]["lulus"]:
            break
        antre = list(dict.fromkeys(anak))[:6]
        if not antre:
            break
    if terbaik is None:
        raise RuntimeError("Perataan gagal: kompilasi atau metadata tidak sah")
    with open(body_path, "w", encoding="utf-8") as f:
        f.write(terbaik[1])
    return terbaik[1], terbaik[2]["kolom"]




# Semua batas di bawah adalah batas pengukuran, bukan izin menyisakan baris.
ALIGN_EPS = 0.05
KANAN_MAKS_PT = BATAS_KANAN_NONAKHIR_PT
WAKTU_KANDIDAT_DETIK = 240
BATAS_WAKTU = [WAKTU_KANDIDAT_DETIK]
N_KANDIDAT = 4


def fragmen_paragraf_ketat(pdf, pos, teks):
    """Hitung fragmen berdasarkan identitas paragraf asli, termasuk hasil colbreak manual."""
    import bisect
    area = area_objek_ketat(pos, teks)
    lebar = {k: v for k, v in pos.items() if k.startswith("objek-info-")
             and objek_penuh_teks(teks, int(k.rsplit("-", 1)[1]))}

    def urut(h, kol, y):
        pita = sum(v[1] == h and v[3] < y for v in lebar.values())
        return (h, pita, kol, y)

    baris = {}
    for h in range(1, _jumlah_halaman(pdf) + 1):
        for line in baris_narasi_terlihat(pdf, h):
            sp = [s for s in line["spans"] if s["text"].strip()]
            if not sp or abs(sp[0]["size"] - 11) > 0.2:
                continue
            x0, y0, x1, _ = line["bbox"]
            kol = line["kol"]
            y = sp[0]["origin"][1]
            if kol < 0 or y <= 102.4:
                continue
            if all("math" in s["font"].lower() for s in sp):
                continue
            if any(a - 0.1 <= y <= b + 0.1 for a, b in area.get((h, kol), [])):
                continue
            key = urut(h, kol, round(y, 2))
            baris[key] = True
    starts, ends = {}, {}
    for label, v in pos.items():
        m = re.fullmatch(r"frag-(awal|akhir)-(\d+)-(\d+)", label)
        if m:
            target = starts if m[1] == "awal" else ends
            target[(int(m[2]), int(m[3]))] = v
    expected = set(int(n) for n in re.findall(r"#pm\((\d+)\)", teks))
    headings = set(int(n) for n in re.findall(r"^=+ #pm\((\d+)\)", teks, re.M))
    pm_beku = pm_beku_teks(teks)
    masalah, tunggal = [], []
    start_urut = {
        k: urut(v[1], 0 if v[2] < 300 else 1, v[3] - 0.1)
        for k, v in starts.items()
    }
    sorted_starts = sorted(start_urut.values())
    sorted_baris = sorted(baris)
    for n in sorted(expected):
        if n in pm_beku:
            continue
        bagian = sorted(key for key in starts if key[0] == n)
        if not bagian or any(key not in ends for key in bagian):
            masalah.append("Penanda akhir paragraf {} tidak lengkap".format(n))
            continue
        if n in headings:
            continue
        counts = {}
        for key in bagian:
            a, b = starts[key], ends[key]
            lo = start_urut[key]
            hi = urut(b[1], 0 if b[2] < 300 else 1, b[3] + 8.9)
            idx_next = bisect.bisect_right(sorted_starts, lo)
            batas_berikut = sorted_starts[idx_next] if idx_next < len(sorted_starts) else None
            i_line = bisect.bisect_left(sorted_baris, lo)
            while i_line < len(sorted_baris):
                line = sorted_baris[i_line]
                if line > hi or (batas_berikut is not None and line >= batas_berikut):
                    break
                counts.setdefault(line[:3], set()).add(line[-1])
                i_line += 1
        if not counts:
            sumber = next((line for line in teks.splitlines()
                           if "#pm({})".format(n) in line), "")
            if "$" not in sumber and "#rumus" not in sumber:
                masalah.append("Baris paragraf {} tidak dapat diukur".format(n))
        if len(counts) > 1:
            for (h, _, kol), ys in counts.items():
                if len(ys) == 1:
                    tunggal.append(dict(jenis="fragmen", hal=h, kol=kol,
                                        y=min(ys), pm=n))
    if set(starts) != set(ends):
        masalah.append("Pasangan penanda fragmen tidak lengkap")
    return tunggal, masalah


def ukur_layout_ketat(pdf, pos, teks):
    """Satu gerbang untuk pencarian dan PDF final; gagal tertutup jika metadata hilang."""
    jumlah = _jumlah_halaman(pdf)
    kolom = ukur_kolom(pdf, pos, teks)
    masalah = []
    for x in kolom:
        gap = x["kurang"]
        if not math.isfinite(gap):
            masalah.append("Koordinat kolom tidak sah")
        elif not kolom_sah(x, jumlah):
            masalah.append(pesan_kolom(x, jumlah))
    if len(kolom) != 2 * jumlah:
        masalah.append("Pengukuran kedua kolom tidak lengkap")
    float_bawah_kiri = set()
    for lbl_o, vo in pos.items():
        mo = re.fullmatch(r"objek-info-(\d+)", lbl_o)
        if not mo:
            continue
        no = int(mo[1])
        if objek_penuh_teks(teks, no) or not re.search(r"#(?:gambar|tabel)\([^\n]*\bnomor: {}\b".format(no), teks):
            continue
        if vo[2] < 290:
            tg_o = float(vo[0][1]) if isinstance(vo[0], (tuple, list)) and len(vo[0]) > 1 else 0.0
            if tg_o == 0:
                ak_o = pos.get("objek-akhir-{}".format(no))
                y1_o = (ak_o[3] if ak_o[1] == vo[1] else 762.4) if ak_o else vo[3]
            else:
                y1_o = vo[3] + tg_o
            if y1_o >= 720.0:
                float_bawah_kiri.add(vo[1])
    for h_cek in range(1, jumlah + 1):
        xs_h = [x for x in kolom if x["hal"] == h_cek]
        if len(xs_h) == 2 and h_cek not in float_bawah_kiri:
            kr_h = next((x for x in xs_h if x["kol"] == 0), None)
            kn_h = next((x for x in xs_h if x["kol"] == 1), None)
            if (kr_h and kn_h and not kr_h.get("penuh_objek") and not kn_h.get("penuh_objek")
                    and kr_h.get("akhir_baseline") is not None
                    and kn_h.get("akhir_baseline") is not None
                    and kn_h["akhir_baseline"] > kr_h["akhir_baseline"] + ALIGN_EPS):
                masalah.append("Kolom kanan lebih panjang dari kolom kiri hlm fisik {}".format(h_cek))
    grid = baris_luar_grid(pdf, pos, teks)
    tunggal = baris_tunggal(pdf, pos, teks)
    ekstra, galat = fragmen_paragraf_ketat(pdf, pos, teks)
    for t in ekstra:
        sama = next((z for z in tunggal if z["hal"] == t["hal"]
                     and z["kol"] == t["kol"] and abs(z["y"] - t["y"]) < 1), None)
        if sama is None:
            tunggal.append(t)
        else:
            sama.setdefault("pm", t["pm"])
    masalah += galat
    pm_beku = pm_beku_teks(teks)
    for t in tunggal:
        if t.get("pm") and t.get("pm") in pm_beku:
            continue
        masalah.append("Baris tunggal ({}) hlm fisik {}, kolom {}, paragraf {}".format(
            t["jenis"], t["hal"], "kiri" if t["kol"] == 0 else "kanan", t.get("pm", "?")))
    for g in grid:
        masalah.append("{} baris di luar grid hlm fisik {}, kolom {}".format(
            g["baris"], g["hal"], g["kol"]))
    for h, n in baris_luber(pdf):
        masalah.append("{} baris melewati dasar hlm fisik {}".format(n, h))
    for k, h, lebih in objek_luber(pos, teks):
        masalah.append("Objek {} meluber {:.2f} pt di hlm fisik {}".format(k, lebih, h))
    masalah += teks_tumpuk_objek(pdf, pos, teks)
    if re.search(r"#set\s+text\([^)\n]*(?:tracking|spacing|widow:\s*0%|orphan:\s*0%)", teks):
        masalah.append("Aturan tipografi terlarang dalam body")
    _, footer_galat = footer_target(pdf, teks)
    masalah += footer_galat
    for x in kolom:
        if x.get("footer_naik") and not x.get("pengecualian_target"):
            masalah.append("Footer hlm fisik {} dinaikkan tanpa kesejajaran kedua kolom".format(x["hal"]))
    for h in sorted({x["hal"] for x in kolom if x.get("footer_naik")}):
        xs = [x for x in kolom if x["hal"] == h]
        if len(xs) == 2 and all(x["akhir_baseline"] is not None for x in xs):
            beda = abs(xs[0]["akhir_baseline"] - xs[1]["akhir_baseline"])
            if beda > ALIGN_EPS:
                masalah.append("Baseline teks tidak sejajar hlm fisik {}: selisih {:.2f} pt".format(h, beda))
    pengecualian = [dict(hal=x["hal"], footer_naik=x["footer_naik"],
                        sisa_fisik=x["kurang"]) for x in kolom
                    if x["kol"] == 0 and x.get("pengecualian_target")]
    return dict(halaman=jumlah, kolom=kolom, tunggal=tunggal, grid=grid,
                pengecualian=pengecualian,
                masalah=list(dict.fromkeys(masalah)), lulus=not masalah)


def kunci_layout_ketat(u):
    """Kunci ranking: kolom kiri pendek adalah pelanggaran wajib, bukan sekadar
    kekurangan estetis; jangan pernah menukarnya dengan beberapa kolom kanan pendek."""
    kiri = sum(1 for x in u["kolom"]
               if x["kol"] == 0 and not kolom_sah(x, u["halaman"]))
    fatal = sum(1 for m in u.get("masalah", [])
                if "melewati dasar" in m or "tidak konvergen" in m.lower()
                or "menabrak" in m or "Footer hlm fisik" in m)
    sisa = sum(abs(x["kurang"]) for x in u["kolom"]
               if not kolom_sah(x, u["halaman"]))
    return (len(u["masalah"]) + 999 * (kiri + fatal), round(sisa, 4), u["halaman"])


def calon_potong_ketat(teks, pdf, pos, u):
    """Coba titik putus di halaman bermasalah dan sebelumnya; min. dua baris per fragmen."""
    buruk = sorted({x["hal"] for x in u["kolom"]
                    if not kolom_sah(x, u["halaman"])}
                   | {t["hal"] for t in u["tunggal"]})
    halaman = sorted({h for p in buruk[:2] for h in (p - 1, p) if h >= 1})
    hasil = []
    for h in halaman:
        for kol in (0, 1):
            for m in (1, 2, 3):
                spec = cari_potong(pdf, pos, h, kol, m, teks)
                if not spec:
                    continue
                # Satu belahan manual per paragraf; pecahan alami tetap bisa lintas halaman.
                if spec[0] == "belah" and "#pf({},".format(spec[1]) in teks:
                    continue
                t = terapkan_potong(teks, spec)
                if t and t != teks:
                    hasil.append(t)
    return hasil


def calon_objek_ketat(body, keputusan, pos, u):
    import copy
    kol_buruk = (
        {x["hal"] for x in u["kolom"] if not kolom_sah(x, u["halaman"])}
        | {t["hal"] for t in u["tunggal"]}
        | {g["hal"] for g in u["grid"]}
    )
    buruk_keras = set(kol_buruk)
    awal_c = HALAMAN_AWAL_CETAK[0] or 1
    for m_str in u.get("masalah", []):
        if "Halaman terakhir" in m_str:
            buruk_keras.add(u["halaman"])
        for h_m in re.findall(r"hlm(?: fisik)? (\d+)|Halaman(?: fisik)? (\d+)", m_str):
            h_val = int(h_m[0] or h_m[1])
            h_fis = h_val - awal_c + 1 if awal_c > 1 and h_val >= awal_c else h_val
            if 1 <= h_fis <= u["halaman"]:
                buruk_keras.add(h_fis)
    pita_hal = {}
    for m_str in u.get("masalah", []):
        m_pt = re.search(
            r"Pita teks(?:\s+terjepit)?\s+(?:hanya\s+)?(\d+)\s+baris.*?(?:hlm(?:\s+fisik)?|Halaman)\s+(\d+)",
            m_str, re.I,
        )
        if m_pt:
            b_val, h_val = int(m_pt.group(1)), int(m_pt.group(2))
            h_fis = h_val - awal_c + 1 if awal_c > 1 and h_val >= awal_c else h_val
            if 1 <= h_fis <= u["halaman"]:
                batas_b = PITA_TENGAH_MIN if "terjepit" in m_str.lower() else PITA_TOTAL_MIN
                pita_hal[h_fis] = max(pita_hal.get(h_fis, 0), max(1, batas_b - b_val))
        m_hl = re.search(r"Halaman(?:\s+fisik)?\s+(\d+)\s+hanya berisi\s+(\d+)\s+baris", m_str, re.I)
        if m_hl:
            h_val, b_val = int(m_hl.group(1)), int(m_hl.group(2))
            h_fis = h_val - awal_c + 1 if awal_c > 1 and h_val >= awal_c else h_val
            if 1 <= h_fis <= u["halaman"]:
                pita_hal[h_fis] = max(pita_hal.get(h_fis, 0), max(1, PITA_TOTAL_MIN - b_val))
    buruk_lunak = {x["hal"] for x in u["kolom"]
                   if x["kol"] == 1 and x["hal"] != u["halaman"] and x["kurang"] > ALIGN_EPS}
    buruk = buruk_keras if buruk_keras else buruk_lunak
    tambahan_k = set()
    gambar_hal = sorted(
        (pos["objek-info-" + str(k)][1], k)
        for k in keputusan
        if ("objek-info-" + str(k)) in pos
        and body[slice(*blok_objek(body, k))].startswith("#gambar(")
        and "chart_render_" not in body[slice(*blok_objek(body, k))]
    )
    for h_b in sorted(buruk):
        sbl = [kg for hg, kg in gambar_hal if hg < h_b]
        for kg in sbl[-2:]:
            tambahan_k.add(kg)
    kandidat_objek = []
    for k, kp in sorted(keputusan.items()):
        blok = body[slice(*blok_objek(body, k))]
        if not blok.startswith(("#gambar(", "#tabel(")):
            continue
        info = pos.get("objek-info-" + str(k))
        if not info or (not any(abs(info[1] - h) <= 1 for h in buruk) and k not in tambahan_k):
            continue
        kandidat_objek.append((k, kp, blok, info))
    min_buruk = min(kol_buruk) if kol_buruk else (min(buruk) if buruk else 0)
    kandidat_objek.sort(key=lambda item: (0 if item[3][1] == min_buruk else (1 if abs(item[3][1] - min_buruk) <= 1 else (2 if item[3][1] in buruk else 3)), item[0]))
    skala_per_k = {}
    gambar_hal_k = {}
    for k, kp, blok, info in kandidat_objek:
        uk = ukuran_gambar(blok)
        akhir = pos.get("objek-akhir-" + str(k))
        is_tabel = blok.startswith("#tabel(")
        if is_tabel:
            p, q = blok_objek(body, k)
            tail = body[q:]
            batas = re.search(r"^= #pm", tail, re.M)
            if batas:
                tail = tail[:batas.start()]
            pm_list = [int(x) for x in re.findall(r"#pm\((\d+)\);", tail)]
            valid_pms = [n for n in pm_list[:5] if not _sebelumnya_judul(body, n)]
            tgt_now = kp.get("target")
            ordered_pms = (
                sorted(valid_pms, key=lambda n: (0 if n >= tgt_now else 1, abs(n - tgt_now)))
                if kp.get("jenis") in ("geser", "tunda") and tgt_now
                else valid_pms
            )
            lintas_tbl = _tabel_lintas_sejati(body, k, info, akhir)
            single_page_tbl = (not lintas_tbl) and tabel_baris_body(body, k) < 15
            geser_cands = []
            for nomor in ordered_pms:
                if kp.get("jenis") != "geser" or tgt_now != nomor:
                    if not (kp.get("jenis") == "tempat" and pm_list and nomor == pm_list[0]):
                        kp2 = copy.deepcopy(keputusan)
                        kp2[k] = dict(kp, jenis="geser", target=nomor)
                        for mk in ("mode", "n_pm", "teks_baris", "maju", "maju_hal", "lanjut", "letak"):
                            kp2[k].pop(mk, None)
                        geser_cands.append(kp2)
                if single_page_tbl and (kp.get("jenis") != "tunda" or tgt_now != nomor):
                    kp2 = copy.deepcopy(keputusan)
                    kp2[k] = dict(kp, jenis="tunda", target=nomor)
                    for mk in ("mode", "n_pm", "teks_baris", "maju", "maju_hal", "lanjut", "letak"):
                        kp2[k].pop(mk, None)
                    geser_cands.append(kp2)
            float_cands = []
            # FIX-TABEL-BUKAN-FLOAT: tabel selebar halaman tidak boleh menjadi float utuh
            # jika panjang/lintas halaman. Namun tabel satu halaman (atau ringkas < 15 baris)
            # boleh menjadi float "bawah" atau "atas".
            if not _tabel_lintas_sejati(body, k, info, akhir):
                for jns in ("bawah", "atas"):
                    if kp.get("jenis") != jns:
                        kp2 = copy.deepcopy(keputusan)
                        kp2[k] = dict(kp, jenis=jns)
                        for mk in ("target", "mode", "n_pm", "teks_baris", "maju", "maju_hal", "lanjut", "letak"):
                            kp2[k].pop(mk, None)
                        float_cands.append(kp2)
            for kp2 in (geser_cands + float_cands if kp.get("jenis") == "geser" else float_cands + geser_cands):
                yield kp2
            if kp.get("jenis") != "tempat":
                kp2 = copy.deepcopy(keputusan)
                kp2[k] = dict(kp, jenis="tempat")
                for mk in ("target", "mode", "n_pm", "teks_baris", "maju", "maju_hal", "lanjut", "letak"):
                    kp2[k].pop(mk, None)
                yield kp2
            continue
        skala = kp.get("skala", 1.0)
        if uk:
            gambar_hal_k[k] = info[1]
            slot = 442.2 if objek_penuh(blok) else LEBAR_KOLOM_PT
            tinggi = float(info[0][1])
            extra = 8.0 if kp.get("jenis") in ("tunda", "atas", "bawah") else 22.0
            tinggi_nyata = tinggi + (
                4.0 if (kp.get("jenis") == "bawah" or kp.get("letak") == "bawah" or (kp.get("jenis") == "tunda" and not objek_penuh(blok)))
                else 0.0
            )
            h_gambar = uk[1] * skala
            tetap = tinggi_nyata - h_gambar
            slot_asal = math.ceil((tinggi_nyata + extra) / 11.0 - 0.001)
            # Prioritaskan ambang slot grid eksak dulu (utamakan defisit halaman ini), lalu persentase;
            # deduplikasi per slot 11 pt.
            defisit_hal = sorted({
                int(round(abs(x["kurang"]) / 11.0))
                for x in u.get("kolom", [])
                if x.get("hal") == info[1] and not kolom_sah(x, u["halaman"])
                and 11.0 - ALIGN_EPS <= abs(x.get("kurang", 0.0)) <= 77.0 + ALIGN_EPS
            })
            urutan_delta = []
            for d_h in defisit_hal:
                if -d_h not in urutan_delta:
                    urutan_delta.append(-d_h)
            pita_need = pita_hal.get(info[1], 0)
            if pita_need > 0:
                for d_pt in (-pita_need, -(pita_need + 2), -(pita_need + 4), -(pita_need + 1)):
                    if d_pt not in urutan_delta:
                        urutan_delta.append(d_pt)
            defisit_next = sorted({
                int(round(abs(x["kurang"]) / 11.0))
                for x in u.get("kolom", [])
                if x.get("hal") == info[1] + 1 and not kolom_sah(x, u["halaman"])
                and 11.0 - ALIGN_EPS <= abs(x.get("kurang", 0.0)) <= 77.0 + ALIGN_EPS
            })
            for d_n in defisit_next:
                if -d_n not in urutan_delta:
                    urutan_delta.append(-d_n)
            for d_std in (-1, 1, -2, 2, -3, 3, -4, 4, -5, 5, -6, 6, -8, -10, -12):
                if d_std not in urutan_delta:
                    urutan_delta.append(d_std)
            kandidat_skala = []
            for delta in urutan_delta:
                target = (slot_asal + delta) * 11.0
                kandidat_skala.append((delta, round((target - tetap - extra - 0.2) / uk[1], 3)))
            kandidat_skala.extend(
                (None, s_pct)
                for s_pct in sorted(
                    (round(skala * (1 + arah * persen / 100.0), 3)
                     for persen in (1, 2, 3, 5, 8, 12, 16, 20, 25) for arah in (-1, 1)),
                    key=lambda s: abs(s - skala),
                )
            )
            if skala > 0.705:
                kandidat_skala.append((None, 0.70))
            slot_terlihat = {slot_asal}
            for delta_s, s in kandidat_skala:
                if (not 0.70 <= s <= 1.20 or abs(s - skala) < 0.001
                        or uk[0] * s > slot + ALIGN_EPS
                        or (s > skala and uk[3] * 72 / (uk[0] * s) < 150)):
                    continue
                slot_baru = math.ceil((tetap + uk[1] * s + extra) / 11.0 - 0.001)
                if slot_baru in slot_terlihat:
                    continue
                slot_terlihat.add(slot_baru)
                if delta_s in (-1, 1, -2, 2):
                    skala_per_k.setdefault(k, {})[delta_s] = s
                kp2 = copy.deepcopy(keputusan)
                kp2[k] = dict(kp, skala=s)
                yield kp2
        if kp.get("jenis") == "tunda" and kp.get("maju") and kp.get("lanjut"):
            kp2 = copy.deepcopy(keputusan)
            kp2[k] = {k_: v_ for k_, v_ in kp.items() if k_ not in ("maju", "maju_hal", "lanjut")}
            kp2[k]["target"] = kp["lanjut"]
            yield kp2
        for jenis in ("tempat", "atas", "bawah"):
            if kp.get("jenis") == jenis:
                continue
            kp2 = copy.deepcopy(keputusan)
            kp2[k] = dict(kp, jenis=jenis)
            for mk in ("target", "maju", "maju_hal", "lanjut", "letak"):
                kp2[k].pop(mk, None)
            yield kp2
        target = next((int(label[3:]) for label, v in sorted(pos.items(),
                      key=lambda item: (item[1][1], item[1][3]))
                       if label.startswith("pm-") and v[1] > info[1]), None)
        if target is not None:
            _, q_blk = blok_objek(body, k)
            m_next_pm = re.search(r"#pm\((\d+)\);", body[q_blk:])
            next_pm = int(m_next_pm.group(1)) if m_next_pm else None
            h_jdl = judul_bagian_sesudah(body, next_pm)
            if h_jdl is None or target <= h_jdl:
                kp2 = copy.deepcopy(keputusan)
                kp2[k] = dict(kp, jenis="tunda", target=target)
                for mk in ("maju", "maju_hal", "lanjut", "letak"):
                    kp2[k].pop(mk, None)
                yield kp2
    # Kombinasi perubahan ukuran simultan untuk pasangan 2 gambar (termasuk zero-sum (-1,+1))
    k_multi = sorted(skala_per_k)
    if len(k_multi) >= 2:
        pasangan = []
        for idx_a in range(len(k_multi)):
            for idx_b in range(idx_a + 1, len(k_multi)):
                ka, kb = k_multi[idx_a], k_multi[idx_b]
                if abs(gambar_hal_k[ka] - gambar_hal_k[kb]) <= 1:
                    skor_p = (abs(gambar_hal_k[ka] - min_buruk) + abs(gambar_hal_k[kb] - min_buruk), ka, kb)
                    pasangan.append((skor_p, ka, kb))
        if not pasangan:
            for idx_a in range(len(k_multi) - 1):
                ka, kb = k_multi[idx_a], k_multi[idx_a + 1]
                pasangan.append(((abs(gambar_hal_k[ka] - min_buruk), ka, kb), ka, kb))
        pasangan.sort()
        for _, ka, kb in pasangan[:3]:
            dmap1, dmap2 = skala_per_k[ka], skala_per_k[kb]
            for d1, d2 in ((-1, 1), (1, -1), (-1, -1), (1, 1), (-2, 1), (2, -1), (-1, -2), (1, 2)):
                if d1 in dmap1 and d2 in dmap2:
                    kp2 = copy.deepcopy(keputusan)
                    kp2[ka] = dict(kp2[ka], skala=dmap1[d1])
                    kp2[kb] = dict(kp2[kb], skala=dmap2[d2])
                    yield kp2




def _lewati_literal_typst(teks, i, isi=False):
    """Lewati escape, komentar, string kode, raw, atau math; None bila tidak ditutup."""
    if teks[i] == "\\":
        return min(i + 2, len(teks))
    if teks.startswith("//", i) and (not isi or i == 0
            or teks[i - 1].isspace() or teks[i - 1] in "([{"):
        j = teks.find("\n", i + 2)
        return len(teks) if j < 0 else j + 1
    if teks.startswith("/*", i):
        depth, j = 1, i + 2
        while j < len(teks) and depth:
            if teks.startswith("/*", j):
                depth += 1
                j += 2
            elif teks.startswith("*/", j):
                depth -= 1
                j += 2
            else:
                j += 1
        return j if depth == 0 else None
    c = teks[i]
    if c == chr(96):
        n = len(re.match(r"\x60+", teks[i:])[0])
        j = teks.find(chr(96) * n, i + n)
        return j + n if j >= 0 else None
    if (c == '"' and not isi) or (c == "$" and isi):
        j = i + 1
        while j < len(teks):
            if teks[j] == "\\":
                j += 2
            elif teks[j] == c:
                return j + 1
            else:
                j += 1
        return None
    return i


def akhir_kurung_typst(teks, awal):
    """Cocokkan kurung kode, sambil memperlakukan (...) di [isi] sebagai teks."""
    pasangan = {"(": ")", "[": "]", "{": "}"}
    if not 0 <= awal < len(teks) or teks[awal] not in pasangan:
        return None
    stack = [(pasangan[teks[awal]], teks[awal] == "[")]
    i = awal + 1
    while i < len(teks):
        tutup, isi = stack[-1]
        j = _lewati_literal_typst(teks, i, isi)
        if j is None:
            return None
        if j != i:
            i = j
            continue
        c = teks[i]
        if isi:
            if c == "]":
                stack.pop()
            elif c == "[":
                stack.append(("]", True))
            elif c == "#":
                # #link(...), #table(...), #(expr), #{code}; #strong[isi] tetap markup.
                m = re.match(r"#(?:[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)*)?\s*([({])",
                             teks[i:])
                if m:
                    stack.append((pasangan[m[1]], False))
                    i += m.end()
                    continue
            # Tanda kutip, ) dan } dalam teks sel bukan penutup ekspresi kode.
        elif c in pasangan:
            stack.append((pasangan[c], c == "["))
        elif c in ")]}":
            if c != tutup:
                return None
            stack.pop()
        if not stack:
            return i
        i += 1
    return None


def argumen_typst(teks, buka, akhir):
    """Rentang argumen tingkat terluar; koma di sel, fungsi, dan string diabaikan."""
    hasil, start, i = [], buka + 1, buka + 1
    while i < akhir:
        j = _lewati_literal_typst(teks, i)
        if j is None:
            return None
        if j != i:
            i = j
            continue
        c = teks[i]
        if c in "([{":
            j = akhir_kurung_typst(teks, i)
            if j is None or j >= akhir:
                return None
            i = j + 1
            continue
        if c == ",":
            hasil.append((start, i + 1))
            start = i + 1
        i += 1
    hasil.append((start, akhir))
    return hasil


def buka_figure_tabel(teks):
    """Pandoc 3.1 juga menulis figure(table) tanpa kind: table."""
    edits = []
    jumlah = 0
    for m in re.finditer(r"#figure\s*\(", teks):
        buka = teks.index("(", m.start())
        akhir = akhir_kurung_typst(teks, buka)
        if akhir is None:
            continue
        isi = teks[buka + 1:akhir]
        awal_tb = re.match(r"\s*align\(center\)\s*\[\s*(#table\s*\()", isi)
        if not awal_tb:
            continue
        p = awal_tb.start(1)
        buka_tb = isi.index("(", p)
        q = akhir_kurung_typst(isi, buka_tb)
        if q is None or not re.fullmatch(r"\s*\]\s*,?\s*(?:kind:\s*table\s*,?\s*)?", isi[q + 1:]):
            continue
        # Hapus hanya pembungkusnya: edit tabel induk dan anak tidak bertumpuk.
        edits.extend([(m.start(), buka + 1 + p, ""),
                      (buka + 1 + q + 1, akhir + 1, "")])
        jumlah += 1
    for p, q, pengganti in sorted(edits, reverse=True):
        teks = teks[:p] + pengganti + teks[q:]
    return teks, jumlah


def gaya_tabel_typst(teks):
    """Hapus hanya argumen gaya table; struktur yang tidak dikenali dibiarkan utuh."""
    hapus = []
    for m in re.finditer(r"#table\s*\(", teks):
        buka = teks.index("(", m.start())
        akhir = akhir_kurung_typst(teks, buka)
        if akhir is None:
            continue
        args = argumen_typst(teks, buka, akhir)
        if args is None:
            continue
        for a, z in args:
            if re.match(r"\s*(?:align|inset)\s*:", teks[a:z]):
                hapus.append((a, z))
    # Penghapusan bersifat lokal. Gabungkan rentang bertumpuk agar nested table
    # tidak mengubah indeks sumber atau menimpa hasil perapian tabel induknya.
    gabung = []
    for a, z in sorted(set(hapus)):
        if gabung and a <= gabung[-1][1]:
            gabung[-1] = (gabung[-1][0], max(z, gabung[-1][1]))
        else:
            gabung.append((a, z))
    for a, z in reversed(gabung):
        teks = teks[:a] + teks[z:]
    return teks


def batas_tinggi(nama="BATAS-TINGGI"):
    """FIX-BATAS-TEMPLATE: BATAS-TINGGI (tinggi awal gambar tinggi) / BATAS-TINGGI-MAKS (tinggi
    maksimum yang boleh dicoba looping) dibaca dari template_jurnal.typ."""
    try:
        with open(os.path.join(BASE, "template_jurnal.typ"), encoding="utf-8") as f:
            isi = f.read()
        m = re.search(r"#let {} = ([\d.]+)pt".format(re.escape(nama)), isi)
        if m:
            return float(m.group(1))
        return batas_tinggi() if nama != "BATAS-TINGGI" else 480.0
    except OSError:
        return 480.0


def ukuran_gambar(panggil):
    """FIX-OPTIMASI-SKALA: (lebar, tinggi) tampil gambar raster pada skala 1 (pt), aturan sama
    dengan #gambar di template (lebar slot / lebar-tampil; bila lebih tinggi dari BATAS-TINGGI,
    tinggi = BATAS-TINGGI dan lebar menyesuaikan). None bila bukan gambar raster (tabel, chart)
    atau ukuran piksel tak terbaca."""
    if not panggil.startswith("#gambar(") or "chart_render_" in panggil:
        return None
    m = re.search(r'#gambar\("([^"]+)"', panggil)
    try:
        from PIL import Image
        with Image.open(os.path.join(BASE, m.group(1).lstrip("/"))) as im:
            wpx, hpx = im.size
    except Exception:
        return None
    lebar = 442.2 if objek_penuh(panggil) else LEBAR_KOLOM_PT
    mt = re.search(r"lebar-tampil: ([\d.]+)pt", panggil)
    if mt:
        lebar = min(lebar, float(mt.group(1)))
    tinggi = lebar * hpx / float(wpx)
    batas = batas_tinggi()
    if tinggi > batas:
        return batas * wpx / float(hpx), batas, tinggi, wpx
    return lebar, tinggi, tinggi, wpx








def objek_luber(pos, teks=""):
    """FIX-OBJEK-LUBER: objek (gambar/tabel utuh) yang ujung bawahnya melewati dasar area teks,
    mis. float satu kolom yang terlalu tinggi untuk sisa kolom di bawah float selebar halaman.
    Hasil: daftar (nomor objek, halaman, kelebihan pt)."""
    hasil = []
    for k, v in (pos or {}).items():
        if not k.startswith("objek-info-"):
            continue
        nomor_str = k[len("objek-info-"):]
        try:
            nomor_int = int(nomor_str)
        except ValueError:
            nomor_int = None
        if nomor_int is not None and teks and objek_frozen_teks(teks, nomor_int):
            continue
        nilai, hal, x, y = v
        try:
            tinggi = float(nilai[1])
        except (TypeError, ValueError, IndexError):
            continue
        if tinggi <= 0:
            continue                         # tabel terpotong (tinggi tak diukur)
        lebih = y + tinggi - (841.89 - 79.0)
        if lebih > 3:
            hasil.append((nomor_int if nomor_int is not None else int(nomor_str), hal, lebih))
    return hasil


def baris_luber(pdf):
    """Baseline terlihat dan bbox glyph nyata; teks di bawah footer tetap diperiksa."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    hasil = []
    with fitz.open(pdf) as doc:
        for h, page in enumerate(doc, 1):
            garis = [d["rect"].y0 for d in page.get_drawings()
                     if d["rect"].width > 400 and d["rect"].height < 2
                     and 700 < d["rect"].y0 < 780]
            # Garis tabel selebar halaman dapat berada di area ini juga.
            # Footer adalah garis penuh paling bawah, bukan garis kepala tabel.
            y_footer = max(garis) if garis else None
            n = 0
            for line in baris_narasi_terlihat(pdf, h):
                if any(s["origin"][1] > 760.2 + ALIGN_EPS or
                       (y_footer is not None and s["bbox"][3] > y_footer - 1.2)
                       for s in line["spans"]):
                    n += 1
            if n:
                hasil.append((h, n))
    return hasil


def teks_tumpuk_objek(pdf, pos=None, teks=""):
    """Deteksi teks narasi yang bertabrakan/tumpuk dengan gambar atau kotak objek non-beku."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    pm_beku = pm_beku_teks(teks) if teks else set()
    rentang_beku = []
    obj_beku = []
    obj_aktif = []
    if pos:
        rentang_beku = _rentang_pm_terkecuali(pos, pm_beku)
        for lbl, vo in pos.items():
            mo = re.fullmatch(r"objek-info-(\d+)", lbl)
            if not mo:
                continue
            no = int(mo[1])
            penuh = bool(teks) and objek_penuh_teks(teks, no)
            x0 = 76.535 if penuh else (76.535 if vo[2] < 300 else 305.135)
            x1 = 518.735 if penuh else (290.135 if vo[2] < 300 else 518.735)
            h_ob = vo[1]
            y0 = vo[3]
            ak = pos.get("objek-akhir-{}".format(no))
            if ak and ak[1] == h_ob:
                y1 = ak[3]
            elif isinstance(vo[0], (tuple, list)) and len(vo[0]) > 1 and float(vo[0][1]) > 0:
                y1 = y0 + float(vo[0][1])
            else:
                y1 = y0
            if teks and objek_frozen_teks(teks, no):
                obj_beku.append((h_ob, x0, y0, x1, y1))
            elif y1 - y0 >= 12.0:
                obj_aktif.append((no, h_ob, x0, y0, x1, y1))

    masalah = []
    with fitz.open(pdf) as doc:
        for h, page in enumerate(doc, 1):
            imgs = []
            for im in page.get_image_info():
                ix0, iy0, ix1, iy1 = im["bbox"]
                if (ix1 - ix0) < 30.0 or (iy1 - iy0) < 20.0:
                    continue
                if iy0 < 100.0 or iy1 > 765.0:
                    continue
                cx, cy = 0.5 * (ix0 + ix1), 0.5 * (iy0 + iy1)
                if any(bh == h and bx0 - 2.0 <= cx <= bx1 + 2.0 and by0 - 2.0 <= cy <= by1 + 2.0
                       for bh, bx0, by0, bx1, by1 in obj_beku):
                    continue
                imgs.append((ix0, iy0, ix1, iy1))
            if imgs:
                tabrak_img = False
                for blk in blok_teks(pdf, h):
                    for ln in blk.get("lines", []):
                        sp = [s for s in ln.get("spans", []) if s.get("text", "").strip() and s.get("size", 0) >= 8.0]
                        if not sp:
                            continue
                        lx0, ly0, lx1, ly1 = ln["bbox"]
                        if ly0 < 100.0 or ly1 > 765.0:
                            continue
                        kol_l = 0 if lx1 <= 300 else (1 if lx0 >= 290 else -1)
                        if any(rh == h and (rkol == kol_l or rkol == -1) and ya <= ly0 <= yb
                               for rh, rkol, ya, yb in rentang_beku):
                            continue
                        if any(min(lx1, ix1) - max(lx0, ix0) > 4.0 and min(ly1, iy1) - max(ly0, iy0) > 2.5
                               for ix0, iy0, ix1, iy1 in imgs):
                            tabrak_img = True
                            break
                    if tabrak_img:
                        break
                if tabrak_img:
                    masalah.append("Teks menabrak gambar di hlm fisik {}".format(h))
    if pos and obj_aktif:
        for lbl, vp in pos.items():
            mp = re.fullmatch(r"pm-(\d+)", lbl)
            if not mp or int(mp[1]) in pm_beku:
                continue
            ph, px, py = vp[1], vp[2], vp[3]
            for no, oh, ox0, oy0, ox1, oy1 in obj_aktif:
                if ph == oh and ox0 - 2.0 <= px <= ox1 - 2.0 and oy0 + 3.0 <= py <= oy1 - 3.0:
                    masalah.append("Teks menabrak objek {} di hlm fisik {}".format(no, ph))
    return list(dict.fromkeys(masalah))

def isi_bawah(pdf, h):
    """FIX-KAKI-AMAN: ujung bawah isi halaman h (teks bukan footer, gambar, garis/gambar vektor)."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    with fitz.open(pdf) as doc:              # FIX-MEMORI-FITZ
        pg = doc[h - 1]
        bawah = 0.0
        for b in pg.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                t = "".join(x["text"] for x in l["spans"]).strip()
                if t and l["bbox"][1] > 100 and not re.search(r"^\d+\s*\||\|\s*\d+$", t):
                    bawah = max(bawah, l["bbox"][3])
        for im in pg.get_image_info():
            bawah = max(bawah, im["bbox"][3])
        for d in pg.get_drawings():
            r = d["rect"]
            if r.y1 > 105 and not (r.height < 2 and 764 < r.y0 < 767):    # bukan garis footer
                bawah = max(bawah, r.y1)
        return bawah


def halaman_kosong_bawah(pdf, batas=33.0):
    """FIX-RUANG-KOSONG: halaman (selain yang terakhir) yang isinya (teks, gambar, garis tabel)
    berakhir > batas pt di atas dasar area teks -> ruang kosong yang seharusnya diisi teks.
    Hasil: daftar (halaman, kosong pt)."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    hasil = []
    flags_blk = fitz.TEXTFLAGS_BLOCKS & ~fitz.TEXT_PRESERVE_IMAGES
    with fitz.open(pdf) as doc:              # FIX-MEMORI-FITZ
        for i in range(doc.page_count - 1):
            pg = doc[i]
            bawah = 0.0
            for b in pg.get_text("blocks", flags=flags_blk):
                if 100 < b[1] < 762 and b[3] < 765:
                    bawah = max(bawah, b[3])
            for im in pg.get_image_info():
                if im["bbox"][3] < 765:
                    bawah = max(bawah, im["bbox"][3])
            for d in pg.get_drawings():
                r = d["rect"]
                if 105 < r.y1 < 764:
                    bawah = max(bawah, r.y1)
            kosong = 762.0 - bawah
            if bawah and kosong > batas:
                hasil.append((i + 1, kosong))
    return hasil


def halaman_akhir_tipis(pdf, min_baris=12):
    """FIX-HAL-AKHIR-TIPIS: bila PDF > 1 halaman dan halaman terakhir berisi < min_baris
    baris teks terlihat, kembalikan jumlah baris tersebut; jika cukup kembalikan None."""
    jml_hal = _jumlah_halaman(pdf)
    if jml_hal <= 1:
        return None
    ys = {
        round(l["spans"][0]["origin"][1]) + (1000 if l["bbox"][0] >= 290 else 0)
        for bl in blok_teks(pdf, jml_hal)
        for l in bl.get("lines", [])
        if l.get("spans") and 100 < l["bbox"][1] < 765
        and "".join(x["text"] for x in l["spans"]).strip()
    }
    return len(ys) if len(ys) < min_baris else None


def lubang_kolom(pdf, pos, penuh_obj, teks=""):
    """FIX-LUBANG-KOLOM: kolom yang berakhir > 2 baris (22 pt) di atas kolom lain pada halaman
    yang sama, mis. float di puncak kolom yang mendorong teks ke kolom sebelah sehingga kolom
    lain berlubang. Footer (y > 740) dan objek selebar halaman dikecualikan.
    Hasil: daftar dict(hal, kol, selisih); kol 0=kiri/1=kanan = kolom yang lebih pendek."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    hasil = []
    akhir_ref = halaman_akhir_referensi(pos, teks)
    rentang_beku = []
    if teks:
        rentang_beku = _rentang_pm_terkecuali(pos, pm_beku_bergeser_teks(teks))
        for lbl, v_ob in pos.items():
            mo = re.fullmatch(r"objek-info-(\d+)", lbl)
            if not mo or not objek_frozen_teks(teks, int(mo[1])) or penuh_obj.get(int(mo[1])):
                continue
            ak_ob = pos.get("objek-akhir-{}".format(mo[1]))
            tg_ob = float(v_ob[0][1]) if isinstance(v_ob[0], (tuple, list)) and len(v_ob[0]) > 1 else 0.0
            rentang_beku.append((v_ob[1], 0 if v_ob[2] < 300 else 1,
                                 v_ob[3] - 2.0, (ak_ob[3] + 2.0) if ak_ob else v_ob[3] + tg_ob + 2.0))
    with fitz.open(pdf) as doc:              # FIX-MEMORI-FITZ
        for i, pg in enumerate(doc, 1):
            if i == doc.page_count:                 # halaman terakhir: kolom kanan boleh pendek
                continue
            # rentang y objek selebar halaman: isi objek tidak dihitung per kolom
            larangan = []
            for k, isi_penuh in penuh_obj.items():
                if not isi_penuh:
                    continue
                info = pos.get("objek-info-{}".format(k))
                if not info:
                    continue
                akhir = pos.get("objek-akhir-{}".format(k))
                h0 = info[1]
                h1 = akhir[1] if akhir else h0
                if not (h0 <= i <= h1):
                    continue
                # FIX-LUBANG-LINTAS: halaman lanjutan objek selebar halaman juga dikecualikan;
                # sel tabel selebar halaman tidak boleh dihitung sebagai kolom kiri/kanan.
                # Namun objek apung satu halaman (atas/bawah/tunda, akhir=None) hanya memblokir
                # rentang tingginya sendiri, bukan sampai dasar halaman (762.0).
                tinggi_ob = float(info[0][1]) if isinstance(info[0], (list, tuple)) and len(info[0]) > 1 else 0.0
                y0 = info[3] if i == h0 else 0.0
                if akhir:
                    y1 = akhir[3] if i == h1 else 762.0
                else:
                    y1 = (y0 + tinggi_ob) if tinggi_ob > 0 else 762.0
                larangan.append((y0 - 1.0, y1 + 1.0))

            larangan_gabung = []
            for a, b in sorted(larangan):
                if larangan_gabung and a <= larangan_gabung[-1][1]:
                    larangan_gabung[-1] = (larangan_gabung[-1][0], max(b, larangan_gabung[-1][1]))
                else:
                    larangan_gabung.append((a, b))

            cur = 100.0
            if i == 1 and pos.get("pm-1") and pos["pm-1"][1] == 1:
                cur = max(cur, pos["pm-1"][3] - 2.0)
            segmen = []
            for a, b in larangan_gabung:
                if a > cur + 1.0:
                    segmen.append((cur, min(a, 740.0)))
                cur = max(cur, b)
                if cur >= 740.0:
                    break
            if cur < 740.0 - 1.0:
                segmen.append((cur, 740.0))

            def dibekukan(kol, y0):
                return any(rh == i and rkol == kol and ya <= y0 <= yb for rh, rkol, ya, yb in rentang_beku)

            item_kol = []
            for bl in blok_teks(pdf, i):
                for ln in bl.get("lines", []):
                    if not ln.get("spans") or not "".join(s["text"] for s in ln["spans"]).strip():
                        continue
                    x0, y0, x1, y1 = ln["bbox"]
                    if y0 < 100 or y0 > 740:
                        continue
                    kol_i = 0 if x1 <= 300 else (1 if x0 >= 290 else -1)
                    if kol_i >= 0 and not dibekukan(kol_i, y0):
                        item_kol.append((kol_i, y0, y1))
            for im in pg.get_image_info():
                x0, y0, x1, y1 = im["bbox"]
                if y0 < 100 or y0 > 740 or (x1 - x0) > 400:
                    continue
                kol_i = 0 if x1 <= 300 else (1 if x0 >= 290 else -1)
                if kol_i >= 0 and not dibekukan(kol_i, y0):
                    item_kol.append((kol_i, y0, y1))

            terparah = {}
            for seg_a, seg_b in segmen:
                bawah = {0: None, 1: None}
                atas_min = {0: None, 1: None}
                for kol_i, y0, y1 in item_kol:
                    if not (seg_a <= y0 <= seg_b):
                        continue
                    y1_seg = min(y1, seg_b) if seg_b < 740.0 else y1
                    bawah[kol_i] = max(bawah[kol_i] or 0.0, y1_seg)
                    atas_min[kol_i] = min(atas_min[kol_i], y0) if atas_min[kol_i] is not None else y0
                if bawah[0] is not None and bawah[1] is not None:
                    selisih = abs(bawah[0] - bawah[1])
                    kol_pendek = 0 if bawah[0] < bawah[1] else 1
                    if kol_pendek == 1 and i in akhir_ref:
                        continue
                    if selisih > TOLERANSI_OBJEK_PENUH_PT + ALIGN_EPS and selisih > terparah.get(kol_pendek, 0.0):
                        terparah[kol_pendek] = selisih
                elif larangan and (bawah[0] is not None) != (bawah[1] is not None):
                    ada = 0 if bawah[0] is not None else 1
                    kol_pendek = 1 - ada
                    if kol_pendek == 1 and i in akhir_ref:
                        continue
                    tinggi_isi = bawah[ada] - max(seg_a, 102.4)
                    if (bawah[ada] - max(seg_a, 102.4, atas_min[ada]) > TOLERANSI_OBJEK_PENUH_PT + ALIGN_EPS
                            and tinggi_isi > terparah.get(kol_pendek, 0.0)):
                        terparah[kol_pendek] = tinggi_isi
            for kol_p, sel in sorted(terparah.items()):
                hasil.append(dict(hal=i, kol=kol_p, selisih=sel))
    return hasil


def nilai_tata_letak(teks, body_path, workdir, penuh_obj, skala):
    """Penilaian pencarian; hanya lulus_ketat yang mengizinkan publikasi."""
    main = os.path.join(workdir, "main.typ")
    pdf = os.path.join(workdir, "_skala.pdf")
    with open(body_path, "w", encoding="utf-8") as f:
        f.write(teks)
    rc, _, err = jalankan([TYPST, "compile", "--root", BASE, "--font-path",
                            os.path.join(BASE, "fonts"), main, pdf])
    pos, _ = kueri_posisi(main) if rc == 0 else (None, "")
    if pos is None:
        return float("inf"), {}, None
    u = ukur_layout_ketat(pdf, pos, teks)
    if "did not converge" in err:
        u["masalah"].append("Kompilasi tidak konvergen")
        u["lulus"] = False
    kepala = '#import "/template_jurnal.typ": *\n'
    teks_pakai = teks
    butuh_pulihkan = False
    if kepala in teks_pakai:
        for h_kn, d_kn in _kandidat_kaki_naik(teks_pakai, u, pos=pos):
            pola_kn = r"^#kaki-naik\({},".format(h_kn)
            if re.search(pola_kn, teks_pakai, flags=re.M):
                continue
            calon = teks_pakai.replace(kepala, kepala + "#kaki-naik({}, {:.1f}pt)\n".format(h_kn, d_kn), 1)
            with open(body_path, "w", encoding="utf-8") as f:
                f.write(calon)
            rc2, _, err2 = jalankan([TYPST, "compile", "--root", BASE, "--font-path",
                                    os.path.join(BASE, "fonts"), main, pdf])
            if rc2 != 0 or "did not converge" in err2:
                butuh_pulihkan = True
                continue
            pos2, _ = kueri_posisi(main)
            if not pos2:
                butuh_pulihkan = True
                continue
            u2 = ukur_layout_ketat(pdf, pos2, calon)
            luber_kn = any("melewati dasar hlm fisik {}".format(h_kn) in m
                           or "Footer hlm fisik {}".format(h_kn) in m
                           for m in u2["masalah"])
            masalah_baru = set(u2["masalah"]) - set(u["masalah"])
            fatal_baru = any(
                "melewati dasar" in m or "meluber" in m or "menabrak" in m
                or "tidak konvergen" in m.lower() or "Footer hlm fisik" in m
                for m in masalah_baru
            )
            if (u2["halaman"] <= u["halaman"] and not luber_kn and not fatal_baru
                    and not baris_luber(pdf)
                    and kunci_layout_ketat(u2) < kunci_layout_ketat(u)
                    and len(u2["masalah"]) < len(u["masalah"])):
                teks_pakai, u, pos = calon, u2, pos2
                butuh_pulihkan = False
            else:
                butuh_pulihkan = True
    if butuh_pulihkan:
        with open(body_path, "w", encoding="utf-8") as f:
            f.write(teks_pakai)
        jalankan([TYPST, "compile", "--root", BASE, "--font-path",
                  os.path.join(BASE, "fonts"), main, pdf])
    r = dict(kiri=sum(max(0, x["kurang"]) / 11 for x in u["kolom"] if x["kol"] == 0),
             kanan_lebih=sum(max(0, x["kurang"]) / 11 for x in u["kolom"]
                             if x["kol"] == 1 and x["hal"] != u["halaman"]),
             tunggal=len(u["tunggal"]), grid=len(u["grid"]),
             halaman=u["halaman"], ketat=u,
             kanan=0, kanan_akhir=0, pita=0, lubang=0,
             teks=teks_pakai)
    nilai = kunci_layout_ketat(u)
    return nilai[0] * 1000000 + nilai[1] * 1000 + nilai[2], r, pos






def empat_nol(r):
    return bool(r) and bool(r.get("ketat", {}).get("lulus"))



def sidik_layout(docx, meta):
    """Resep adalah kandidat untuk input dan metadata yang sama, bukan cache hasil QA."""
    import hashlib
    import zipfile
    # FIX-SIDIK-ISI: hash isi XML, bukan byte zip. Timestamp entri zip berbeda antara
    # normalisasi di api.php dan build.py walau isi naskah sama; hash byte membuat resep
    # yang sudah LULUS tidak terpakai di produksi.
    try:
        with zipfile.ZipFile(docx) as z:
            isi = b"".join(z.read(nama) for nama in
                           ("word/document.xml", "word/styles.xml", "word/numbering.xml")
                           if nama in z.namelist())
        sumber = hashlib.sha256(isi).hexdigest()
    except (OSError, zipfile.BadZipFile):
        with open(docx, "rb") as f:
            sumber = hashlib.sha256(f.read()).hexdigest()
    # _halaman_akhir dihitung dari PDF final; bukan bagian identitas naskah/form.
    identitas = {k: v for k, v in meta.items() if k != "_halaman_akhir"}
    metadata = hashlib.sha256(json.dumps(identitas, ensure_ascii=False,
                              sort_keys=True).encode("utf-8")).hexdigest()
    return dict(docx_sha256=sumber, meta_sha256=metadata)


def muat_resep_layout(docx, meta, docx_sidik=None):
    path = os.path.splitext(os.path.abspath(docx))[0] + ".layout.json"
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("versi") != 1 or data.get("sidik") != sidik_layout(docx_sidik or docx, meta):
            return None
        if data.get("header_grid", 0) not in (-22, -11, 0, 11, 22):
            return None
        keputusan = {int(k): v for k, v in data["keputusan"].items()}
        if any(not isinstance(v, dict) or v.get("jenis") not in
               ("tempat", "atas", "bawah", "tunda", "kecil", "lanjut", "geser", "pindah_pita")
               for v in keputusan.values()):
            return None
        return dict(keputusan=keputusan, header=data.get("header_grid", 0),
                    potongan=[tuple(x) for x in data.get("potongan", [])],
                    akhir_seimbang=bool(data.get("akhir_seimbang", False)))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def simpan_resep_layout(docx, meta, keputusan, header, potongan, akhir_seimbang=False,
                        docx_sidik=None):
    path = os.path.splitext(os.path.abspath(docx))[0] + ".layout.json"
    data = dict(versi=1, sidik=sidik_layout(docx_sidik or docx, meta), keputusan=keputusan,
                header_grid=header, potongan=potongan,
                akhir_seimbang=bool(akhir_seimbang))
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(path + ".tmp", path)


def atur_header_grid(main, shift):
    if shift not in (-22, -11, 0, 11, 22):
        raise ValueError("Pergeseran header harus mengikuti grid 11 pt")
    with open(main, encoding="utf-8") as f:
        text = f.read()
    text, n = re.subn(r"^#show: artikel\.with\(cfg, meta(?:, header-grid: -?\d+pt)?\)$",
                     "#show: artikel.with(cfg, meta, header-grid: {}pt)".format(shift),
                     text, flags=re.M)
    if n != 1:
        raise ValueError("Pemanggilan template produksi tidak ditemukan")
    with open(main, "w", encoding="utf-8") as f:
        f.write(text)


def render_kandidat_layout(body, keputusan, potongan, akhir_seimbang=False):
    """Susun ulang posisi objek sambil mempertahankan semua titik putus terpilih."""
    text = susun_teks(body, keputusan, akhir_seimbang=akhir_seimbang)
    for spec in potongan:
        text = terapkan_potong(text, spec)
        if text is None:
            return None
    return text


def sela_kandidat(grup, batas):
    """Round-robin: setiap jenis operator mendapat kesempatan pada setiap generasi."""
    from itertools import zip_longest
    hasil = []
    for batch in zip_longest(*grup):
        for item in batch:
            if item is not None:
                hasil.append(item)
                if len(hasil) >= batas:
                    return hasil
    return hasil


def nilai_kandidat_layout(u, keputusan, header, cuts=()):
    buruk = [x for x in u["kolom"] if not kolom_sah(x, u["halaman"])]
    kiri_buruk = [x for x in buruk if x["kol"] == 0]
    kanan_11pt = sum(1 for x in u["kolom"]
                     if x["kol"] == 1 and x["hal"] != u["halaman"] and x["kurang"] > ALIGN_EPS)
    keras = len(u["grid"]) + len(u["tunggal"])
    keras += sum("meluber" in m or "melewati dasar" in m or "penanda" in m.lower()
                 or "menabrak" in m or "tidak konvergen" in m.lower()
                 or "Footer hlm fisik" in m
                 or "SESUDAH judul bagian" in m or "Pita teks" in m or "terjepit" in m
                 or "Lubang kolom" in m or "kosong" in m
                 or "Kolom kanan lebih panjang" in m or "hanya berisi" in m
                 for m in u["masalah"])
    # FIX-KIRI-FATAL: kolom kiri pendek tidak boleh ditukar dengan kolom kanan yang
    # menggantung (aturan 2 lebih keras daripada kelonggaran kanan maks. 1 baris).
    keras += 999 * len(kiri_buruk)
    prefix = min((x["hal"] for x in buruk), default=u["halaman"] + 1) - 1
    tarik_cnt = sum(1 for c in (cuts or ()) if c and c[0] == "tarik")
    # Pelanggaran wajib lebih penting daripada estetika; utamakan kolom kanan 0 pt (kanan_11pt == 0).
    return (keras, len(u["masalah"]), len(buruk),
            round(sum(abs(x["kurang"]) for x in buruk), 3),
            kanan_11pt, -prefix,
            u["halaman"], abs(header),
            round(sum(abs(v.get("skala", 1) - 1) for v in keputusan.values()), 4),
            tarik_cnt)


def spesifikasi_potong_layout(teks, pdf, pos, u, teks_dasar=None):
    tidak_sah_set = {x["hal"] for x in u["kolom"] if not kolom_sah(x, u["halaman"])}
    for m_str in u.get("masalah", []):
        if "Halaman terakhir" in m_str:
            tidak_sah_set.add(u["halaman"])
        for h_m in re.findall(r"hlm(?: fisik)? (\d+)|Halaman(?: fisik)? (\d+)", m_str):
            h_val = int(h_m[0] or h_m[1])
            awal_c = HALAMAN_AWAL_CETAK[0] or 1
            if awal_c > 1 and h_val >= awal_c:
                h_val = h_val - awal_c + 1
            if 1 <= h_val <= u["halaman"]:
                tidak_sah_set.add(h_val)
    kiri_set = {x["hal"] for x in u["kolom"] if x["kol"] == 0 and not kolom_sah(x, u["halaman"])}
    kol_set = {x["hal"] for x in u["kolom"] if not kolom_sah(x, u["halaman"])} | {t["hal"] for t in u["tunggal"]}
    wajib = (
        sorted(kiri_set)
        + [h for h in sorted(kol_set) if h not in kiri_set]
        + [h for h in sorted(tidak_sah_set) if h not in kol_set]
    )
    lunak = sorted({x["hal"] for x in u["kolom"]
                    if x["kol"] == 1 and x["hal"] != u["halaman"] and x["kurang"] > ALIGN_EPS})
    buruk = wajib if wajib else lunak
    halaman_urut = []
    for p in buruk[:4]:
        for h in (p - 1, p):
            if h >= 1 and h not in halaman_urut:
                halaman_urut.append(h)
    sudah_potong = set()
    for t_j in u["tunggal"]:
        if t_j.get("jenis") == "judul" and t_j.get("pm"):
            m_h = re.search(r"^=+\s+#pm\({}\);".format(t_j["pm"]), teks, re.M)
            if m_h:
                pos_j = _mundur_sebelum_judul(teks, m_h.start())
                m_awal = re.match(r"^=+\s+#pm\((\d+)\);", teks[pos_j:])
                n_awal = int(m_awal.group(1)) if m_awal else t_j["pm"]
                if n_awal not in sudah_potong:
                    sudah_potong.add(n_awal)
                    yield ("putus", n_awal)
    for m in (1, 2, 3, 4):
        for h in halaman_urut:
            for kol in (0, 1):
                spec = cari_potong(pdf, pos, h, kol, m, teks, teks_dasar=teks_dasar)
                if spec:
                    yield spec


def pilih_kandidat(body_dasar, body_path, workdir, keputusan, kandidat, laporan, log, stat):
    """Beam bertahap: resep terverifikasi ulang, header, ukuran, posisi, dan potongan."""
    import copy
    import hashlib
    import time
    mulai = time.monotonic()
    maks = max(1, int(os.environ.get("ALIGN_MAX_EVAL", "220")))
    lebar = max(1, int(os.environ.get("ALIGN_BEAM", "4")))
    kuota = max(4, int(os.environ.get("ALIGN_PER_PARENT", "12")))
    main = os.path.join(workdir, "main.typ")
    pdf = os.path.join(workdir, "_skala.pdf")
    resep = stat.get("resep_layout")
    frontier = []
    if resep and set(resep["keputusan"]) == set(keputusan):
        frontier.append(dict(kp=copy.deepcopy(resep["keputusan"]), header=resep["header"],
                             cuts=list(resep["potongan"]), asal="resep",
                             akhir_seimbang=bool(resep.get("akhir_seimbang", False))))
    frontier.append(dict(kp=copy.deepcopy(keputusan), header=0, cuts=[], asal="awal",
                         akhir_seimbang=False))
    # FIX-AKHIR-SEIMBANG-CANDIDATE: segmen terakhir dibiarkan seimbang (dua kolom) bila
    # sisa naskah tidak cukup untuk satu kolom penuh. Dicoba berdampingan dengan versi
    # kolom-lanjut; QA akhir-seimbang memutuskan mana yang sah.
    if "#kolom[" in body_dasar or "#kolom-lanjut[" in body_dasar:
        frontier.append(dict(kp=copy.deepcopy(keputusan), header=0, cuts=[],
                             asal="akhir-seimbang", akhir_seimbang=True))
    frontier += [dict(kp=copy.deepcopy(kp), header=0, cuts=[], asal="penempatan",
                      akhir_seimbang=False)
                 for _, kp in kandidat[:lebar]]
    dilihat, population, terbaik = set(), [], None
    evaluasi, hits, generasi = 0, 0, 0
    operators = {}

    def node(kp, header, cuts, asal, akhir_seimbang=False):
        return dict(kp=copy.deepcopy(kp), header=header, cuts=list(cuts), asal=asal,
                    akhir_seimbang=akhir_seimbang)

    def _isu_struktural(u_p):
        buruk_p = [x for x in u_p["kolom"] if not kolom_sah(x, u_p["halaman"])]
        non_kol = sum(
            1 for m in u_p["masalah"]
            if not m.startswith(("Kolom kiri ", "Kolom kanan "))
        )
        return len(buruk_p) + non_kol

    sesudah_map = {k: n_ssd for (k, _, n_ssd) in stat.get("peta_objek", [])}
    while frontier and evaluasi < maks and time.monotonic() - mulai < BATAS_WAKTU[0]:
        generasi += 1
        for state in frontier:
            if evaluasi >= maks or time.monotonic() - mulai >= BATAS_WAKTU[0]:
                break
            text = render_kandidat_layout(body_dasar, state["kp"], state["cuts"],
                                          state.get("akhir_seimbang", False))
            if text is None:
                continue
            key = (state["header"], hashlib.sha256(text.encode("utf-8")).hexdigest())
            if key in dilihat:
                hits += 1
                continue
            dilihat.add(key)
            atur_header_grid(main, state["header"])
            _, ri, pos = nilai_tata_letak(text, body_path, workdir, {}, {})
            evaluasi += 1
            operators[state["asal"]] = operators.get(state["asal"], 0) + 1
            if not ri:
                continue
            text = ri.get("teks", text)
            u = ri["ketat"]
            tambahan, _, _ = qa_tata_letak(
                dict(stat, body_dasar=body_dasar, keputusan=state["kp"],
                     kolom_kurang=u["kolom"], jumlah_halaman=u["halaman"], pdf_qa=pdf),
                pos, workdir, HALAMAN_AWAL_CETAK[0], "Times New Roman", cek_font=False)
            penuh = {k: objek_penuh_teks(text, k) for k in state["kp"]}
            pita_list = pita_kecil(pdf, pos, penuh)
            for p in pita_list:
                if p["letak"] == "tengah":
                    tambahan.append("Pita teks terjepit {} baris di antara objek hlm fisik {} (min. {})".format(
                        p["baris"], p["hal"], p.get("batas_min", PITA_TENGAH_MIN)))
                elif p["letak"] == "total":
                    tambahan.append("Halaman fisik {} hanya berisi {} baris teks di sekitar objek (min. {})".format(
                        p["hal"], p["baris"], PITA_TOTAL_MIN))
                else:
                    tambahan.append("Pita teks {} baris hlm fisik {}".format(p["baris"], p["hal"]))
            # FIX-RUANG-KOSONG-SEARCH: ruang kosong > 33 pt di bawah isi halaman juga
            # harus dinilai saat pencarian, bukan hanya pada QA akhir.
            try:
                for h_k, k_k in halaman_kosong_bawah(pdf):
                    tambahan.append("Halaman {} kosong {:.0f} pt di bagian bawah".format(h_k, k_k))
                n_tipis = halaman_akhir_tipis(pdf)
                if n_tipis is not None:
                    tambahan.append("Halaman terakhir hanya berisi {} baris".format(n_tipis))
            except Exception:       # PyMuPDF punya FileNotFoundError sendiri (bukan OSError)
                pass        # kandidat uji tanpa PDF (unit test dengan pengukuran tiruan)
            u["masalah"] = list(dict.fromkeys(u["masalah"] + tambahan))
            u["lulus"] = not u["masalah"]
            state.update(text=text, u=u, pos=pos, expanded=False,
                         score=nilai_kandidat_layout(u, state["kp"], state["header"], cuts=state["cuts"]))
            prev_min_isu = min((_isu_struktural(p["u"]) for p in population), default=999)
            population.append(state)
            prev_best_cnt = len(terbaik["u"]["masalah"]) if terbaik else 999
            prev_best_keras = terbaik["score"][0] if terbaik else 999
            if terbaik is None or state["score"] < terbaik["score"]:
                terbaik = state
                log.append("Pencarian: evaluasi {}, {} masalah, {} halaman; operator {}, header {} pt".format(
                    evaluasi, len(u["masalah"]), u["halaman"], state["asal"], state["header"]))
            kanan_11 = sum(1 for x in u["kolom"]
                           if x["kol"] == 1 and x["hal"] != u["halaman"]
                           and not x.get("pengecualian_target") and not x.get("penuh_objek")
                           and x["kurang"] > ALIGN_EPS)
            if u["lulus"] and kanan_11 == 0:
                break
            if u["lulus"] and "eval_lulus_pertama" not in stat:
                stat["eval_lulus_pertama"] = evaluasi
            # PDF ini masih milik kandidat ini: simpan spesifikasi potong & tarik kata sekarang.
            teks_tanpa_cut = (
                susun_teks(body_dasar, state["kp"], akhir_seimbang=state.get("akhir_seimbang", False))
                if state["cuts"] else None
            )
            state["cuts_next"] = list(spesifikasi_potong_layout(text, pdf, pos, u, teks_dasar=teks_tanpa_cut))
            try:
                state["tarik_next"] = list(cari_tarik_kata(pdf, pos, u, text))
            except Exception:
                state["tarik_next"] = []
            state["pita_moves"] = []

            def _append_pita(kp_cand):
                if kp_cand and kp_cand not in state["pita_moves"]:
                    state["pita_moves"].append(kp_cand)

            def _kp_ubah_jenis(obj_id, jenis_baru):
                kp_baru = copy.deepcopy(state["kp"])
                kp_baru[obj_id] = dict(kp_baru[obj_id], jenis=jenis_baru)
                for mk in ("target", "mode", "n_pm", "teks_baris", "maju", "maju_hal", "lanjut", "letak"):
                    kp_baru[obj_id].pop(mk, None)
                return kp_baru

            def _bisa_apung_objek(obj_id, jenis_baru):
                if obj_id not in state["kp"] or state["kp"][obj_id].get("jenis") == jenis_baru:
                    return False
                I_o = pos.get("objek-info-{}".format(obj_id))
                A_o = pos.get("objek-akhir-{}".format(obj_id))
                if _tabel_lintas_sejati(body_dasar, obj_id, I_o, A_o):
                    return False
                return (not body_dasar[slice(*blok_objek(body_dasar, obj_id))].startswith("#tabel(")
                        or tabel_baris_body(body_dasar, obj_id) < 15)

            def _tunda_pita(obj_id, hal_min):
                if obj_id not in state["kp"]:
                    return None
                I_o = pos.get("objek-info-{}".format(obj_id))
                A_o = pos.get("objek-akhir-{}".format(obj_id))
                if _tabel_lintas_sejati(body_dasar, obj_id, I_o, A_o):
                    return None
                if (body_dasar[slice(*blok_objek(body_dasar, obj_id))].startswith("#tabel(")
                        and tabel_baris_body(body_dasar, obj_id) >= 15):
                    return None
                target = next(
                    (int(lbl[3:]) for lbl, v in sorted(pos.items(), key=lambda item: (item[1][1], item[1][3]))
                     if lbl.startswith("pm-") and v[1] > hal_min),
                    None,
                )
                if target is None:
                    return None
                h_jdl = judul_bagian_sesudah(body_dasar, sesudah_map.get(obj_id))
                if h_jdl is not None and target > h_jdl:
                    return None
                kp_now = state["kp"][obj_id]
                if kp_now.get("jenis") == "tunda" and kp_now.get("target") == target:
                    return None
                kp_baru = _kp_ubah_jenis(obj_id, "tunda")
                kp_baru[obj_id]["target"] = target
                return kp_baru

            def _shrink_pita(obj_id, butuh_baris):
                if obj_id not in state["kp"]:
                    return []
                blk = body_dasar[slice(*blok_objek(body_dasar, obj_id))]
                if not blk.startswith("#gambar(") or "chart_render_" in blk:
                    return []
                uk = ukuran_gambar(blk)
                info_o = pos.get("objek-info-{}".format(obj_id))
                if not uk or not info_o:
                    return []
                kp_o = state["kp"][obj_id]
                sk_now = kp_o.get("skala", 1.0)
                slot = 442.2 if objek_penuh(blk) else LEBAR_KOLOM_PT
                tinggi = float(info_o[0][1])
                extra = 8.0 if kp_o.get("jenis") in ("tunda", "atas", "bawah") else 22.0
                tinggi_nyata = tinggi + (
                    4.0 if (kp_o.get("jenis") == "bawah" or kp_o.get("letak") == "bawah"
                            or (kp_o.get("jenis") == "tunda" and not objek_penuh(blk)))
                    else 0.0
                )
                tetap = tinggi_nyata - uk[1] * sk_now
                slot_asal = math.ceil((tinggi_nyata + extra) / 11.0 - 0.001)
                slot_terlihat = {slot_asal}
                cands = []
                deltas = [-butuh_baris, -(butuh_baris + 1), -(butuh_baris + 2), -(butuh_baris + 4)]
                skala_cands = [
                    round(((slot_asal + d) * 11.0 - tetap - extra - 0.2) / uk[1], 3)
                    for d in deltas
                ] + [0.70]
                for s in skala_cands:
                    if not (0.70 <= s < sk_now - 0.001) or uk[0] * s > slot + ALIGN_EPS:
                        continue
                    slot_baru = math.ceil((tetap + uk[1] * s + extra) / 11.0 - 0.001)
                    if slot_baru in slot_terlihat:
                        continue
                    slot_terlihat.add(slot_baru)
                    kp_baru = copy.deepcopy(state["kp"])
                    kp_baru[obj_id] = dict(kp_o, skala=s)
                    cands.append(kp_baru)
                    if len(cands) >= 4:
                        break
                return cands

            obj_penuh_per_hal = {}
            for k_p, is_p in penuh.items():
                if not is_p:
                    continue
                I_p = pos.get("objek-info-{}".format(k_p))
                A_p = pos.get("objek-akhir-{}".format(k_p))
                if I_p:
                    h_end_p = A_p[1] if A_p else I_p[1]
                    for h_o in range(I_p[1], h_end_p + 1):
                        obj_penuh_per_hal.setdefault(h_o, set()).add(k_p)

            for pt in pita_list:
                if pt["letak"] == "bawah":
                    k1 = pt.get("atas")
                    if _bisa_apung_objek(k1, "bawah"):
                        _append_pita(_kp_ubah_jenis(k1, "bawah"))
                    if k1 is not None and (
                            len(obj_penuh_per_hal.get(pt["hal"], ())) >= 2
                            or state["kp"].get(k1, {}).get("jenis") == "bawah"):
                        for kp_s in _shrink_pita(k1, max(PITA_TEPI_MIN - pt["baris"], PITA_TOTAL_MIN - pt["baris"])):
                            _append_pita(kp_s)
                        _append_pita(_tunda_pita(k1, pt["hal"]))
                elif pt["letak"] == "total":
                    butuh = max(1, PITA_TOTAL_MIN - pt["baris"])
                    for obj_id in reversed(pt.get("objek") or []):
                        for kp_s in _shrink_pita(obj_id, butuh):
                            _append_pita(kp_s)
                        _append_pita(_tunda_pita(obj_id, pt["hal"]))
                elif pt["letak"] in ("atas", "tengah"):
                    k2 = pt.get("bawah")
                    target_jenis = "atas" if pt["letak"] == "atas" else "bawah"
                    if _bisa_apung_objek(k2, target_jenis):
                        _append_pita(_kp_ubah_jenis(k2, target_jenis))
                    if pt["letak"] == "tengah":
                        k1 = pt.get("atas")
                        butuh_t = max(1, pt.get("batas_min", PITA_TENGAH_MIN) - pt["baris"])
                        for kp_s in _shrink_pita(k1, butuh_t):
                            _append_pita(kp_s)
                        _append_pita(_tunda_pita(k2, pt["hal"]))
                    if (k2 in state["kp"] and state["kp"][k2].get("jenis") in ("tempat", "geser")
                            and body_dasar[slice(*blok_objek(body_dasar, k2))].startswith("#tabel(")):
                        y_mulai_pt = 100.0
                        if pt["letak"] == "tengah" and pt.get("atas"):
                            I_atas = pos.get("objek-info-{}".format(pt["atas"]))
                            A_atas = pos.get("objek-akhir-{}".format(pt["atas"]))
                            if A_atas and A_atas[1] == pt["hal"]:
                                y_mulai_pt = A_atas[3]
                            elif I_atas and I_atas[1] == pt["hal"]:
                                tg_atas = float(I_atas[0][1]) if isinstance(I_atas[0], (list, tuple)) and len(I_atas[0]) > 1 else 0.0
                                y_mulai_pt = I_atas[3] + tg_atas
                        info_pita = cari_pita_atas_tabel(pdf, pos, pt["hal"], k2, text, y_mulai=y_mulai_pt)
                        if info_pita:
                            kp_pita = copy.deepcopy(state["kp"])
                            kp_pita[k2] = dict(kp_pita[k2], jenis="pindah_pita",
                                               mode=info_pita[0], n_pm=info_pita[1],
                                               teks_baris=info_pita[2])
                            _append_pita(kp_pita)
            isu_now = _isu_struktural(u)
            if not u["lulus"] and (
                    (terbaik is state and len(u["masalah"]) <= 3
                     and (len(u["masalah"]) < prev_best_cnt or state["score"][0] < prev_best_keras))
                    or (isu_now <= 2 and isu_now < prev_min_isu)):
                break
        if terbaik and terbaik["u"]["lulus"]:
            kanan_terbaik = sum(1 for x in terbaik["u"]["kolom"]
                                if x["kol"] == 1 and x["hal"] != terbaik["u"]["halaman"]
                                and not x.get("pengecualian_target") and not x.get("penuh_objek")
                                and x["kurang"] > ALIGN_EPS)
            if kanan_terbaik == 0 or (evaluasi - stat.get("eval_lulus_pertama", evaluasi)) >= 28:
                break
        unexp = sorted((p for p in population if not p["expanded"]), key=lambda p: (p["score"], p.get("op_offset", 0)))
        parents = unexp[:lebar]
        if lebar >= 3 and len(parents) == lebar:
            near_1 = sorted(
                (p for p in unexp if len(p["u"]["masalah"]) == 1 and (p.get("cuts_next") or p.get("tarik_next"))
                 and p["u"]["masalah"] != (terbaik["u"]["masalah"] if terbaik else None)),
                key=lambda p: (p["score"][3], p["score"][0]),
            )
            if near_1 and (len(parents[0]["u"]["masalah"]) > 1
                           or (terbaik and parents[0]["u"]["masalah"] == terbaik["u"]["masalah"])):
                rest = [p for p in parents if p is not near_1[0]]
                parents = [near_1[0]] + rest[:lebar - 1]
            elif near_1:
                parents[-1] = near_1[0]
            elif _isu_struktural(parents[0]["u"]) > 1 or len(parents[0]["u"]["masalah"]) > 1:
                p0_isu = _isu_struktural(parents[0]["u"])
                p0_hal = parents[0]["u"]["halaman"]
                parent_ids = {id(p) for p in parents}
                fewest_cand = [
                    p for p in unexp
                    if id(p) not in parent_ids and (
                        _isu_struktural(p["u"]) < p0_isu
                        or (p["u"]["halaman"] < p0_hal and _isu_struktural(p["u"]) <= p0_isu)
                    )
                ]
                if fewest_cand:
                    fewest_cand.sort(key=lambda p: (_isu_struktural(p["u"]), p["u"]["halaman"], p["score"]))
                    if _isu_struktural(fewest_cand[0]["u"]) <= 2 and _isu_struktural(fewest_cand[0]["u"]) < p0_isu:
                        rest = [p for p in parents if p is not fewest_cand[0]]
                        parents = [fewest_cand[0]] + rest[:lebar - 1]
                    else:
                        parents[-1] = fewest_cand[0]
                else:
                    akhs = {bool(p.get("akhir_seimbang", False)) for p in parents}
                    h_end = parents[0]["u"]["halaman"]
                    end_bad = any(x["hal"] == h_end and not kolom_sah(x, h_end) for x in parents[0]["u"]["kolom"])
                    alt = None
                    if len(akhs) == 1 and end_bad:
                        alt = next((p for p in unexp[lebar:] if bool(p.get("akhir_seimbang", False)) not in akhs), None)
                    if alt is None:
                        hdrs = {p["header"] for p in parents}
                        if len(hdrs) == 1:
                            alt = next((p for p in unexp[lebar:] if p["header"] not in hdrs), None)
                    if alt is not None:
                        parents[-1] = alt

        def _pita_cnt(u_p):
            return sum(1 for m in u_p.get("masalah", [])
                       if "Pita teks" in m or "di sekitar objek" in m)

        if lebar >= 3 and len(parents) == lebar and _pita_cnt(parents[0]["u"]) > 0:
            p0_pita = _pita_cnt(parents[0]["u"])
            if not any(_pita_cnt(p["u"]) < p0_pita for p in parents):
                parent_ids = {id(p) for p in parents}
                pita_clean = [
                    p for p in unexp
                    if id(p) not in parent_ids and _pita_cnt(p["u"]) < p0_pita
                ]
                if pita_clean:
                    pita_clean.sort(key=lambda p: (_pita_cnt(p["u"]), _isu_struktural(p["u"]), p["score"]))
                    parents[-1] = pita_clean[0]
        parent_batches = []
        for parent in parents:
            kp, cuts, header = parent["kp"], parent["cuts"], parent["header"]
            akhir = parent.get("akhir_seimbang", False)
            p_isu = _isu_struktural(parent["u"])
            kuota_p = kuota + 6 if p_isu <= 2 else kuota
            if "op_queue" not in parent:
                def _cuts_sebelum_objek(kp_baru):
                    if not cuts:
                        return cuts
                    h_ubah = [
                        parent["pos"]["objek-info-{}".format(k)][1]
                        for k in kp
                        if kp_baru.get(k) != kp.get(k) and "objek-info-{}".format(k) in parent["pos"]
                    ]
                    if not h_ubah:
                        return cuts
                    h_min = min(h_ubah)
                    return [
                        c for c in cuts
                        if (parent["pos"].get("pm-{}".format(c[1])) or (0, 999))[1] < h_min
                    ]

                cut_moves, tarik_moves, size_by_k, place_by_k = [], [], {}, {}
                for spec in parent.get("cuts_next", []):
                    if not any(old[1] == spec[1] for old in cuts):
                        cut_moves.append(node(kp, header, cuts + [spec], "potong", akhir))
                    elif spec[0] == "belah":
                        cuts_ganti = [spec if old[1] == spec[1] else old for old in cuts]
                        if cuts_ganti != cuts:
                            cut_moves.append(node(kp, header, cuts_ganti, "potong", akhir))
                tarik_used = {n_t for c in cuts if c and c[0] == "tarik" for n_t in c[1:3]}
                for spec in parent.get("tarik_next", []):
                    if spec[1] not in tarik_used and spec[2] not in tarik_used:
                        tarik_moves.append(node(kp, header, cuts + [spec], "tarik", akhir))
                # Mencabut satu potongan/tarik-kata adalah operator sah; QA mengecek paragraf lagi.
                for i in range(len(cuts)):
                    cut_moves.append(node(kp, header, cuts[:i] + cuts[i + 1:], "gabung", akhir))
                for kp2 in calon_objek_ketat(body_dasar, kp, parent["pos"], parent["u"]):
                    k_ubah = tuple(k for k in kp if kp2[k] != kp[k])
                    ukuran = any(kp2[k].get("skala") != kp[k].get("skala") for k in kp)
                    by_k = size_by_k if ukuran else place_by_k
                    c_pre = _cuts_sebelum_objek(kp2)
                    if c_pre != cuts:
                        by_k.setdefault(k_ubah, []).append(
                            node(kp2, header, c_pre, "ukuran" if ukuran else "posisi", akhir))
                    by_k.setdefault(k_ubah, []).append(
                        node(kp2, header, cuts, "ukuran" if ukuran else "posisi", akhir))
                cap_list = max(kuota * 3, 24)
                size_lists = list(size_by_k.values())
                if len(size_lists) > 1:
                    size_moves = sela_kandidat([size_lists[0], sela_kandidat(size_lists[1:], cap_list)], cap_list)
                else:
                    size_moves = sela_kandidat(size_lists, cap_list)
                pita_nodes = []
                for kp_p in parent.get("pita_moves", []):
                    c_pre = _cuts_sebelum_objek(kp_p)
                    if c_pre != cuts:
                        pita_nodes.append(node(kp_p, header, c_pre, "posisi", akhir))
                    pita_nodes.append(node(kp_p, header, cuts, "posisi", akhir))
                place_lists = list(place_by_k.values())
                if len(place_lists) > 1:
                    place_cand = sela_kandidat([place_lists[0], sela_kandidat(place_lists[1:], cap_list)], cap_list)
                else:
                    place_cand = sela_kandidat(place_lists, cap_list)
                place_moves = pita_nodes + place_cand
                header_moves = [node(kp, h, cuts, "header", akhir) for h in (11, -11, 22, -22, 0) if h != header]
                h_akhir = parent["u"]["halaman"]
                if (("#kolom[" in body_dasar or "#kolom-lanjut[" in body_dasar)
                        and (any(x["hal"] == h_akhir and not kolom_sah(x, h_akhir) for x in parent["u"]["kolom"])
                             or any(t["hal"] == h_akhir for t in parent["u"]["tunggal"]))):
                    header_moves.insert(0, node(kp, header, cuts, "akhir-seimbang", not akhir))
                if p_isu == 1 and (cut_moves or tarik_moves or size_moves):
                    op_lists = [cut_moves, tarik_moves, size_moves, place_moves, header_moves]
                elif pita_nodes:
                    op_lists = [place_moves, size_moves, cut_moves, tarik_moves, header_moves]
                else:
                    op_lists = [header_moves, size_moves, place_moves, cut_moves, tarik_moves]
                parent["op_queue"] = sela_kandidat(op_lists, max(kuota_p * 3, 36))
                parent["op_offset"] = 0
                parent["exp_rounds"] = 0
            off = parent.get("op_offset", 0)
            batch = [(len(parent_batches), nd) for nd in parent["op_queue"][off:off + kuota_p]]
            if batch:
                parent_batches.append((parent, batch))
            else:
                parent["expanded"] = True
        batches = [b for _, b in parent_batches]
        parents_aktif = [p for p, _ in parent_batches]
        if len(batches) > 1 and (
                parents_aktif[0]["score"] < parents_aktif[1]["score"]
                or len(parents_aktif[0]["u"]["masalah"]) < len(parents_aktif[1]["u"]["masalah"])
                or (terbaik and parents_aktif[0]["u"]["masalah"] != terbaik["u"]["masalah"]
                    and parents_aktif[1]["u"]["masalah"] == terbaik["u"]["masalah"])):
            prio_n = len(batches[0]) if _isu_struktural(parents_aktif[0]["u"]) <= 2 else 10
            prio = batches[0][:min(prio_n, kuota * lebar)]
            sisa = kuota * lebar - len(prio)
            chosen_pairs = prio + (sela_kandidat([batches[0][prio_n:]] + batches[1:], sisa) if sisa > 0 else [])
        else:
            chosen_pairs = sela_kandidat(batches, kuota * lebar)
        used_counts = [0] * len(parent_batches)
        for p_idx, _ in chosen_pairs:
            used_counts[p_idx] += 1
        for p_idx, (parent, _) in enumerate(parent_batches):
            cnt = used_counts[p_idx]
            parent["op_offset"] = parent.get("op_offset", 0) + cnt
            parent["exp_rounds"] = parent.get("exp_rounds", 0) + 1
            if parent["op_offset"] >= len(parent["op_queue"]) or parent["exp_rounds"] >= 3 or cnt == 0:
                parent["expanded"] = True
        frontier = [nd for _, nd in chosen_pairs]
    if terbaik is None:
        raise RuntimeError("Tidak ada kandidat yang berhasil dikompilasi dan diukur")
    atur_header_grid(main, terbaik["header"])
    with open(body_path, "w", encoding="utf-8") as f:
        f.write(terbaik["text"])
    stat["kolom_kurang"] = terbaik["u"]["kolom"]
    stat["layout_terpilih"] = dict(header_grid=terbaik["header"], potongan=terbaik["cuts"],
                                   akhir_seimbang=bool(terbaik.get("akhir_seimbang", False)))
    stat["alignment_pencarian"] = dict(
        evaluasi=evaluasi, generasi=generasi, cache_hits=hits, operator=operators,
        lulus=terbaik["u"]["lulus"], batas_evaluasi=maks, batas_detik=BATAS_WAKTU[0],
        header_grid=terbaik["header"],
        alasan="lulus" if terbaik["u"]["lulus"] else "belum ditemukan dalam batas pencarian")
    log.append("Pencarian selesai: {} evaluasi, {} generasi; {}".format(
        evaluasi, generasi, stat["alignment_pencarian"]["alasan"]))
    return terbaik["kp"]


def potong_target_terverifikasi(teks, pdf, pos, ukuran, hal, kol, delta, kompilasi):
    """Colbreak sah hanya jika PDF baru membuktikan baseline berkurang dan teks pindah."""
    xs = [x for x in ukuran["kolom"] if x["hal"] == hal and x["kol"] == kol]
    if len(xs) != 1 or xs[0]["kosong"]:
        return None
    before = xs[0]
    m = int(round((delta - before["kurang"]) / 11.0))
    if m <= 0 or abs(before["kurang"] + m * 11.0 - delta) > ALIGN_EPS:
        return None
    spec = cari_potong(pdf, pos, hal, kol, m, teks)
    if not spec:
        return None
    calon = terapkan_potong(teks, spec)
    if not calon or calon.count("#colbreak()") != teks.count("#colbreak()") + 1:
        return None
    u, p = kompilasi(calon)
    if not u or not p:
        return None
    after = next((x for x in u["kolom"] if x["hal"] == hal and x["kol"] == kol), None)
    label = "pm-{}".format(spec[1]) if spec[0] == "putus" else "frag-awal-{}-1".format(spec[1])
    moved = p.get(label)
    if (after is None or after["kosong"]
            or abs(after["akhir_baseline"] - (before["akhir_baseline"] - m * 11.0)) > ALIGN_EPS
            or abs(after["kurang"] - delta) > ALIGN_EPS
            or moved is None or (moved[1], 0 if moved[2] < 300 else 1) <= (hal, kol)):
        return None
    bukti = dict(kolom=kol, baris_dipindah=m, paragraf=spec[1],
                 baseline_sebelum=before["akhir_baseline"],
                 baseline_sesudah=after["akhir_baseline"], halaman_tujuan=moved[1])
    return calon, u, p, bukti


def perbaiki_halaman_target(body_path, workdir, laporan, keputusan):
    """Pengecualian eksplisit pengguna: hanya naskah 549, halaman cetak 581/595."""
    with open(os.path.join(workdir, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    if meta.get("_artikel_id") != TARGET_ARTIKEL:
        return
    awal = int(meta["terbitan"]["halaman_awal"])
    main, pdf = os.path.join(workdir, "main.typ"), os.path.join(workdir, "_target.pdf")
    with open(body_path, encoding="utf-8") as f:
        teks = f.read()
    log = laporan.setdefault("log_objek", [])

    def ukur(t):
        with open(body_path, "w", encoding="utf-8") as f:
            f.write(t)
        rc, _, err = jalankan([TYPST, "compile", "--root", BASE, "--font-path",
                                os.path.join(BASE, "fonts"), main, pdf])
        if rc or "did not converge" in err:
            return None, None
        p, _ = kueri_posisi(main)
        return (ukur_layout_ketat(pdf, p, t), p) if p else (None, None)

    def sisi(u, h):
        return sorted((x for x in u["kolom"] if x["hal"] == h), key=lambda x: x["kol"])

    def beres(u, h):
        xs = sisi(u, h)
        return len(xs) == 2 and all(not x["kosong"] and (
            abs(x["kurang"]) <= ALIGN_EPS or x.get("pengecualian_target")) for x in xs)

    def aman(u, sebelum, terselesaikan):
        if not u or u["halaman"] > sebelum["halaman"] or u["tunggal"] or u["grid"]:
            return False
        if any("meluber" in m or "melewati dasar" in m for m in u["masalah"]):
            return False
        return all(beres(u, h) for h in terselesaikan)

    selesai = set()
    ringkas = []
    for nomor in TARGET_HALAMAN:
        h = nomor - awal + 1
        baseline, pos = ukur(teks)
        if not baseline or not 1 <= h <= baseline["halaman"]:
            laporan.setdefault("masalah", []).append("Target hlm {} tidak dapat diukur".format(nomor))
            continue
        if beres(baseline, h):
            selesai.add(h)
            naik = sisi(baseline, h)[0].get("footer_naik", 0)
            ringkas.append(dict(halaman=nomor, cara="kolom_sejajar_footer" if naik else "penuh", footer_naik=naik))
            continue

        # A: perubahan 1% pada gambar halaman ini/sebelumnya. Semua halaman diukur ulang.
        variasi = []
        for label, v in pos.items():
            if not label.startswith("objek-info-") or v[1] not in (h - 1, h):
                continue
            k = int(label.rsplit("-", 1)[1])
            match = re.search(r'^#gambar\([^\n]*\bnomor: {}\b[^\n]*$'.format(k), teks, re.M)
            if not match or "chart_render_" in match[0]:
                continue
            sk = re.search(r"\bskala: ([\d.]+)", match[0])
            asal = float(sk[1]) if sk else 1.0
            for faktor in (0.99, 1.01):
                skala = round(asal * faktor, 3)
                if not 0.7 <= skala <= 1.2:
                    continue
                panggil = re.sub(r",\s*skala: [\d.]+", "", match[0])
                panggil = panggil.replace("nomor:", "skala: {:.3f}, nomor:".format(skala), 1)
                variasi.append((teks[:match.start()] + panggil + teks[match.end():], k, skala))
        diperbaiki = False
        for calon, k, skala in variasi:
            u, _ = ukur(calon)
            if aman(u, baseline, selesai) and beres(u, h) and len(u["masalah"]) <= len(baseline["masalah"]):
                teks = calon
                keputusan[k]["skala"] = skala
                selesai.add(h)
                ringkas.append(dict(halaman=nomor, cara="gambar_1_persen", footer_naik=0))
                log.append("Target hlm {}: penuh dengan gambar {} skala {:.3f}".format(nomor, k, skala))
                diperbaiki = True
                break
        if diperbaiki:
            continue

        # B: potong sisi yang lebih panjang, min. dua baris tiap fragmen, maksimum dua slot.
        current, pos = ukur(teks)
        pasangan = sisi(current, h) if current else []
        if len(pasangan) != 2 or any(x["kosong"] for x in pasangan):
            laporan.setdefault("masalah", []).append("Target hlm {} tidak memiliki dua baseline teks".format(nomor))
            continue
        delta = max(x["kurang"] for x in pasangan)
        delta = round(delta / 11.0) * 11.0
        calon = teks
        bukti_potong = []
        if delta in (11.0, 22.0):
            for _ in range(4):
                u, p = ukur(calon)
                if not u:
                    break
                xs = sisi(u, h)
                if baseline_target_sama(xs, delta):
                    break
                if len(xs) != 2 or any(x["kosong"] for x in xs):
                    break
                x = min(xs, key=lambda x: x["kurang"])
                hasil = potong_target_terverifikasi(calon, pdf, p, u, h, x["kol"], delta, ukur)
                if hasil is None:
                    log.append("Target hlm {}: colbreak tidak terbukti memindahkan teks; footer ditolak".format(nomor))
                    break
                calon, _, _, bukti = hasil
                bukti_potong.append(bukti)
            u, _ = ukur(calon)
            if u and baseline_target_sama(sisi(u, h), delta):
                kepala = '#import "/template_jurnal.typ": *\n'
                calon = re.sub(r"^#kaki-naik\({}, [\d.]+pt\)\n".format(h), "", calon, flags=re.M)
                calon = calon.replace(kepala, kepala + "#kaki-naik({}, {:.1f}pt)\n".format(h, delta), 1)
                u, p_akhir = ukur(calon)
                # Potongan dapat menambah dua baris ke halaman berikut. Serap aliran
                # itu dengan gambar terdekat, dicoba per 1%, tanpa mengubah tipografi.
                if not (aman(u, baseline, selesai) and beres(u, h)):
                    terserap = False
                    for label, v in (p_akhir or {}).items():
                        if not label.startswith("objek-info-") or v[1] not in (h, h + 1):
                            continue
                        k = int(label.rsplit("-", 1)[1])
                        match = re.search(r'^#gambar\([^\n]*\bnomor: {}\b[^\n]*$'.format(k), calon, re.M)
                        if not match or "chart_render_" in match[0]:
                            continue
                        sk = re.search(r"\bskala: ([\d.]+)", match[0])
                        asal = float(sk[1]) if sk else 1.0
                        ukuran = ukuran_gambar(match[0])
                        slot = 442.2 if objek_penuh(match[0]) else LEBAR_KOLOM_PT
                        for langkah in range(1, 13):
                            skala = round(asal * (1 - langkah * 0.01), 3)
                            if (not ukuran or skala < 0.6 or ukuran[0] * skala < 0.6 * slot
                                    or ukuran[3] * 72 / (ukuran[0] * skala) < 150):
                                continue
                            panggil = re.sub(r",\s*skala: [\d.]+", "", match[0])
                            panggil = panggil.replace("nomor:", "skala: {:.3f}, nomor:".format(skala), 1)
                            t2 = calon[:match.start()] + panggil + calon[match.end():]
                            u2, _ = ukur(t2)
                            if (aman(u2, baseline, selesai) and beres(u2, h)
                                    and len(u2["masalah"]) <= len(baseline["masalah"])):
                                calon, u = t2, u2
                                keputusan[k]["skala"] = skala
                                log.append("Target hlm {}: aliran diserap gambar {} skala {:.3f}".format(nomor, k, skala))
                                terserap = True
                                break
                        if terserap:
                            break
                if (aman(u, baseline, selesai) and beres(u, h)
                        and baseline_target_sama(sisi(u, h), delta)):
                    teks = calon
                    selesai.add(h)
                    ys = [x["akhir_baseline"] for x in sisi(u, h)]
                    ringkas.append(dict(halaman=nomor, cara="kolom_sejajar_footer", footer_naik=delta,
                                        baseline_kiri=ys[0], baseline_kanan=ys[1], potongan=bukti_potong))
                    log.append("Target hlm {}: baseline terlihat kiri {:.2f} = kanan {:.2f} pt; footer naik {:.0f} pt".format(nomor, *ys, delta))
                    continue
        laporan.setdefault("masalah", []).append("Target hlm {} belum berhasil diperbaiki".format(nomor))
        log.append("Target hlm {}: variasi gambar dan titik potong belum sah".format(nomor))
    with open(body_path, "w", encoding="utf-8") as f:
        f.write(teks)
    laporan["perbaikan_target"] = ringkas



def perbaiki_akhir_referensi(body_path, workdir, laporan, keputusan, stat):
    """Geser fase aliran References lewat ukuran gambar; tidak melonggarkan halaman tengah."""
    main, pdf = os.path.join(workdir, "main.typ"), os.path.join(workdir, "_referensi.pdf")
    with open(body_path, encoding="utf-8") as f:
        sumber = kolom_akhir_tidak_seimbang(f.read())

    def ukur(teks):
        with open(body_path, "w", encoding="utf-8") as f:
            f.write(teks)
        rc, _, err = jalankan([TYPST, "compile", "--root", BASE, "--font-path",
                                os.path.join(BASE, "fonts"), main, pdf])
        if rc or "did not converge" in err:
            return None, None
        pos, _ = kueri_posisi(main)
        return (ukur_layout_ketat(pdf, pos, teks), pos) if pos else (None, None)

    awal, pos = ukur(sumber)
    if not awal or awal["lulus"]:
        return
    refs = [int(m[1]) for m in re.finditer(r"#referensi\[#pm\((\d+)\)", sumber)]
    if not refs:
        return
    pertama = pos.get("pm-" + str(refs[0]))
    if not pertama:
        return
    # Fokus pada kasus kanan pendek di References, bukan menutupi masalah bagian lain.
    buruk = [x for x in awal["kolom"] if not kolom_sah(x, awal["halaman"])]
    if not buruk or any(x["kol"] != 1 or x["hal"] < pertama[1] for x in buruk):
        return
    gambar = sorted(((v[1], int(label.rsplit("-", 1)[1])) for label, v in pos.items()
                     if label.startswith("objek-info-") and v[1] <= pertama[1]), reverse=True)
    dicoba = 0
    for halaman_gambar, k in gambar:
        match = re.search(r'^#gambar\([^\n]*\bnomor: {}\b[^\n]*$'.format(k), sumber, re.M)
        if not match or "chart_render_" in match[0]:
            continue
        dicoba += 1
        ukuran = ukuran_gambar(match[0])
        if not ukuran:
            continue
        sk = re.search(r"\bskala: ([\d.]+)", match[0])
        asal = float(sk[1]) if sk else 1.0
        slot = 442.2 if objek_penuh(match[0]) else LEBAR_KOLOM_PT
        for langkah in range(1, 9):
            for arah in (-1, 1):
                skala = round(asal * (1 + arah * langkah / 100.0), 3)
                if (not 0.7 <= skala <= 1.2 or ukuran[0] * skala > slot + ALIGN_EPS
                        or ukuran[3] * 72 / (ukuran[0] * skala) < 150):
                    continue
                panggil = re.sub(r",\s*skala: [\d.]+", "", match[0])
                panggil = panggil.replace("nomor:", "skala: {:.3f}, nomor:".format(skala), 1)
                calon = sumber[:match.start()] + panggil + sumber[match.end():]
                u, pp = ukur(calon)
                if not u or not u["lulus"] or u["halaman"] > awal["halaman"]:
                    continue
                kp = {n: dict(v) for n, v in keputusan.items()}
                kp[k]["skala"] = skala
                extra, _, _ = qa_tata_letak(
                    dict(stat, keputusan=kp, kolom_kurang=u["kolom"],
                         jumlah_halaman=u["halaman"], pdf_qa=pdf),
                    pp, workdir, 1, "Times New Roman", cek_font=False)
                if extra:
                    continue
                keputusan[k]["skala"] = skala
                laporan["perbaikan_referensi"] = dict(objek=k, skala=skala, langkah_persen=arah * langkah)
                laporan.setdefault("log_objek", []).append(
                    "References dirapikan dengan gambar {} skala {:.3f}; semua kolom memenuhi batas".format(k, skala))
                return
        # Hanya dua gambar terakhir sebelum References; kompilasi dibatasi.
        if dicoba >= 2:
            break
    with open(body_path, "w", encoding="utf-8") as f:
        f.write(sumber)


def qa_tata_letak(stat, pos, workdir, halaman_awal, font_cfg, cek_font=True):
    """FIX-QA-TATA-LETAK: (1) urutan objek vs docx lewat penanda; (2) kolom kiri menggantung;
    (3) font chart = font narasi 11 pt; (4) ringkasan per objek."""
    masalah, peringatan, ringkas = [], [], []
    body = stat.get("body_dasar", "")
    kp = stat.get("keputusan", {})
    label = stat.get("label", [])
    for k, hal, lebih in objek_luber(pos):           # FIX-OBJEK-LUBER
        nama = ((label[k - 1] if k - 1 < len(label) else "") or "Objek {}".format(k)).rstrip(".")
        masalah.append("{} melewati dasar halaman {} ({:.0f} pt)".format(nama, hal, lebih))
    def titik(lbl):
        v = pos.get(lbl)
        return (v[1], v[2], v[3]) if v else None
    # pita objek selebar halaman per halaman (untuk urutan baca objek satu kolom)
    penuh = {}
    for (k, _, _) in stat.get("peta_objek", []):
        blk = body[slice(*blok_objek(body, k))] if '"@K{}@"'.format(k) in body else ""
        penuh[k] = objek_penuh(blk)
    pita = {}
    for k, pn in penuh.items():
        t = titik("objek-info-{}".format(k))
        if pn and t:
            pita.setdefault(t[0], []).append(t[2])
    def kunci(t, kolom_obj):
        hal, x, y = t
        if not kolom_obj:
            return (hal, y)
        band = sum(1 for yy in pita.get(hal, []) if yy < y - 1)
        return (hal, band, 0 if x < 300 else 1, y)
    # FIX-URUTAN-ANTAROBJEK: gambar/tabel bernomor harus tampil berurutan (Figure 2 sebelum
    # Figure 3) menurut urutan baca (halaman, pita objek lebar, kolom, y)
    urut_o = []
    for (k, _, _) in stat.get("peta_objek", []):
        o = titik("objek-info-{}".format(k))
        lbl_k = (label[k - 1] if k - 1 < len(label) else "") or ""
        m_k = re.match(r"(Figure|Gambar|Table|Tabel)\s+(\d+)", lbl_k)
        if o and m_k:
            kol_k = not penuh.get(k, True)
            urut_o.append((m_k.group(1).lower()[:3], int(m_k.group(2)), kunci(o, kol_k),
                           lbl_k.rstrip("."), kol_k, o[0]))
    for jenis_o in {u[0] for u in urut_o}:
        seri = sorted((u for u in urut_o if u[0] == jenis_o), key=lambda u: u[1])
        for a, b in zip(seri, seri[1:]):
            # objek sejenis (sama-sama kolom / sama-sama lebar): urutan baca lengkap;
            # campuran: cukup tidak di halaman yang lebih awal
            salah = (b[2] < a[2]) if a[4] == b[4] else (b[5] < a[5])
            if salah:
                masalah.append("{} muncul sebelum {}".format(b[3], a[3]))
    for (k, n_sebelum, n_sesudah) in stat.get("peta_objek", []):
        nama = ((label[k - 1] if k - 1 < len(label) else "") or "Objek {}".format(k)).rstrip(".")   # FIX-QA-PESAN
        o = titik("objek-info-{}".format(k))
        jenis = kp.get(k, {}).get("jenis", "tempat")
        info = {"objek": nama.rstrip("."), "keputusan": jenis,
                "halaman": (halaman_awal + o[0] - 1) if o else None}
        if jenis == "kecil":
            info["skala"] = round(kp[k].get("skala", 1), 3)
        blk = body[slice(*blok_objek(body, k))] if '"@K{}@"'.format(k) in body else ""
        if blk.startswith("#gambar(") and "chart_render_" not in blk:
            info["catatan"] = "gambar raster: teks di dalamnya tidak diseragamkan otomatis"
        ringkas.append(info)
        if not o:
            masalah.append("{}: posisi tidak terbaca".format(nama))
            continue
        if jenis == "pindah_pita":
            # FIX-PITA-TABEL-ATAS: tabel tetap di tempat; teks pita di atasnya dipindah ke bawah tabel
            peringatan.append("{} dinaikkan ke puncak hlm {}: pita teks di atasnya dipindahkan "
                              "ke bawah tabel".format(nama, halaman_awal + o[0] - 1))
        kol = not penuh.get(k, True)
        ko = kunci(o, kol)
        if n_sebelum:
            t = titik("pm-{}".format(n_sebelum))
            if t and not kunci(t, kol) < ko:
                # FIX-PITA-QA: sengaja dinaikkan ke atas halaman yang sama; FIX-TUNDA-ATAS: float tunda
                # yang mendarat di puncak halaman paragraf sebelumnya = aturan "atas halaman yang sama"
                if kp.get(k, {}).get("maju_hal"):  # FIX-ATAS-SAMA: atas halaman penandanya (urutan aturan ke-2)
                    peringatan.append("{} di atas hlm {} (halaman tempat ia disebut): tidak muat di posisinya".format(
                        nama, halaman_awal + o[0] - 1))
                elif kp.get(k, {}).get("maju"):   # FIX-OBJEK-JUDUL: sengaja naik agar tak melewati judul
                    peringatan.append("{} dinaikkan ke atas hlm {} agar tidak tampil sesudah judul bagian "
                                      "berikutnya".format(nama, halaman_awal + o[0] - 1))
                elif jenis == "atas" or (jenis == "tunda" and t[0] == o[0] and o[2] < 102.4 + 30):
                    peringatan.append("{} dinaikkan ke atas hlm {}: pita teks di atasnya kurang dari "
                                      "5 baris".format(nama, halaman_awal + o[0] - 1))
                elif jenis == "pindah_pita":
                    pass
                else:
                    masalah.append("{} muncul SEBELUM paragraf yang mendahuluinya di naskah (hlm {})".format(
                        nama, halaman_awal + o[0] - 1))
        if n_sesudah:
            t = titik("pm-{}".format(n_sesudah))
            if t and not kunci(t, kol) > ko:
                if jenis == "bawah":      # FIX-PITA-QA: sengaja diturunkan ke dasar halaman yang sama
                    peringatan.append("{} diturunkan ke dasar hlm {}: pita teks di bawahnya kurang dari "
                                      "5 baris".format(nama, halaman_awal + o[0] - 1))
                elif jenis == "geser" or (jenis == "pindah_pita" and kp.get(k, {}).get("target")):            # FIX-TABEL-GESER
                    peringatan.append("{} dimulai di hlm {} (tabel tinggi; paragraf sesudahnya mengisi ruang "
                                      "di halaman sebelumnya)".format(nama, halaman_awal + o[0] - 1))
                elif jenis == "atas":       # FIX-ATAS-SAMA: sengaja dinaikkan ke puncak halaman
                    peringatan.append("{} dinaikkan ke atas hlm {}: paragraf sesudahnya mengisi "
                                      "halaman sebelumnya".format(nama, halaman_awal + o[0] - 1))
                elif jenis == "tunda":
                    peringatan.append("{} ditunda ke atas hlm {}: tidak muat di posisinya dan perkecilan "
                                      "di bawah 70%; paragraf sesudahnya mengisi halaman sebelumnya".format(
                                          nama, halaman_awal + o[0] - 1))
                else:
                    masalah.append("{} muncul SESUDAH paragraf yang mengikutinya di naskah (hlm {})".format(
                        nama, halaman_awal + o[0] - 1))
        # FIX-OBJEK-JUDUL: objek tidak boleh tampil sebelum judul bagiannya sendiri
        h_sbl = judul_bagian_sebelum(body, n_sesudah or (n_sebelum + 1 if n_sebelum else None))
        if h_sbl is not None:
            t = titik("pm-{}".format(h_sbl))
            if t and not kunci(t, kol) < ko:
                m_j = re.search(r"^= #pm\({}\);(.*)$".format(h_sbl), body, flags=re.M)
                nm_j = m_j.group(1).strip() if m_j else ""
                if jenis in ("atas", "tunda") and t[0] == o[0]:
                    # di atas halaman tempat bagiannya dimulai: lazim di jurnal -> peringatan
                    peringatan.append("{} di atas hlm {}, sebelum judul bagiannya {} di halaman yang sama".format(
                        nama, halaman_awal + o[0] - 1, nm_j))
                else:
                    masalah.append("{} muncul SEBELUM judul bagiannya {} (hlm {})".format(
                        nama, nm_j, halaman_awal + o[0] - 1))
        # FIX-OBJEK-JUDUL: objek tidak boleh tampil sesudah judul bagian utama yang mengikutinya
        h_jdl = judul_bagian_sesudah(body, n_sesudah)
        if h_jdl is not None:
            t = titik("pm-{}".format(h_jdl))
            if t and not kunci(t, kol) > ko:
                m_j = re.search(r"^= #pm\({}\);(.*)$".format(h_jdl), body, flags=re.M)
                nm_j = m_j.group(1).strip() if m_j else "berikutnya"
                masalah.append("{} muncul SESUDAH judul bagian {} (hlm {})".format(
                    nama, nm_j, halaman_awal + o[0] - 1))
        if jenis == "kecil":
            peringatan.append("{} diperkecil ke {:.0%} agar tetap di posisi naskah".format(
                nama, kp[k].get("skala", 1)))
    for s in stat.get("kolom_kurang", []):
        gap = s["kurang"]
        if not kolom_sah(s, stat.get("jumlah_halaman")):
            masalah.append(pesan_kolom(s, stat.get("jumlah_halaman"), halaman_awal))
    # FIX-LUBANG-KOLOM: kolom yang berakhir > 2 baris di atas kolom lain (mis. float di puncak
    # kolom yang mendorong teks ke kolom sebelah)
    for lb in lubang_kolom(stat.get("pdf_qa", os.path.join(workdir, "_skala.pdf")), pos, penuh, body):
        sisi = "kiri" if lb["kol"] == 0 else "kanan"
        masalah.append("Lubang kolom {} hlm {} ({:.0f} pt lebih pendek dari kolom lain)".format(
            sisi, halaman_awal + lb["hal"] - 1, lb["selisih"]))
    if not cek_font:
        return masalah, peringatan, ringkas
    # font chart
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    rc, out, err = jalankan(["fc-match", "-f", "%{family}", font_cfg])
    harap = re.sub(r"[^a-z]", "", (out.split(",")[0] if rc == 0 and out else font_cfg).lower())
    for pdfc in sorted(glob.glob(os.path.join(workdir, "_chart", "chart*.pdf"))):
        salah = set()
        m_pdf = re.search(r"chart(\d+)\.pdf$", os.path.basename(pdfc))
        # FIX-QA-CHART-ASLI: PDF chart kini dirender pada ukuran font asli (mis. 9 pt),
        # lalu diperbesar saat ditampilkan. Ukuran tampil efektif diawasi CHART_EFEKTIF;
        # di sini cukup periksa jenis huruf dan jangan menuntut 11 pt di PDF mentah.
        ada_efektif = bool(m_pdf and ("chart_render_{}.png".format(m_pdf.group(1)) in CHART_EFEKTIF))
        with fitz.open(pdfc) as doc_chart:   # FIX-MEMORI-FITZ
            for blk in doc_chart[0].get_text("dict")["blocks"]:
                for l in blk.get("lines", []):
                    for sp in l["spans"]:
                        if not sp["text"].strip():
                            continue
                        nm = re.sub(r"[^a-z]", "", sp["font"].split("-")[0].lower())
                        if not nm.startswith(harap[:10]) or \
                                (not ada_efektif and abs(sp["size"] - 11) > 0.3):
                            salah.add("{} {:.1f}pt".format(sp["font"], sp["size"]))
        if salah:
            masalah.append("Teks chart {} tidak memakai {} 11 pt: {}".format(
                os.path.basename(pdfc), font_cfg, ", ".join(sorted(salah))))
    return masalah, peringatan, ringkas


VERBOSE = [False]          # FIX-VERBOSE: --verbose menampilkan setiap tahap & panggilan program
_HITUNG = {"typst": 0}


def cetak(pesan):
    """FIX-VERBOSE: tampilkan pesan proses (stderr) bila --verbose."""
    if VERBOSE[0]:
        import time
        sys.stderr.write("[{}] {}\n".format(time.strftime("%H:%M:%S"), pesan))
        sys.stderr.flush()


class LogCetak(list):
    """Daftar log yang sekaligus dicetak saat --verbose."""
    def append(self, x):
        cetak("   " + str(x))
        super().append(x)


def jalankan(cmd, **kw):
    # FIX-PROGRAM-HILANG: program tidak ada (mis. fc-match di Windows) -> kode 127, bukan crash
    import time
    t0 = time.time()
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    except OSError as e:
        return 127, "", "program tidak dapat dijalankan: {} ({})".format(cmd[0], e)
    if VERBOSE[0]:
        nama = os.path.basename(cmd[0])
        if "typst" in nama.lower():
            _HITUNG["typst"] += 1
            sasaran = os.path.basename(cmd[-1]) if cmd[1] == "compile" else "kueri posisi"
            cetak("   typst #{} {} -> {} ({:.1f} s){}".format(
                _HITUNG["typst"], cmd[1], sasaran, time.time() - t0,
                "" if r.returncode == 0 else "  GAGAL"))
        else:
            cetak("   {} ({:.1f} s)".format(nama, time.time() - t0))
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("docx")
    ap.add_argument("--jurnal", required=True)
    ap.add_argument("--volume", type=int, required=True)
    ap.add_argument("--nomor", type=int, required=True, choices=[1, 2, 3, 4])
    ap.add_argument("--tahun", type=int, required=True)
    ap.add_argument("--halaman-awal", type=int, required=True)
    ap.add_argument("--meta", help="JSON metadata dari OJS (menimpa hasil urai docx)")
    ap.add_argument("--keluar", help="folder hasil (default: kerja/<nama>)")
    ap.add_argument("--batas-waktu", type=int, default=WAKTU_KANDIDAT_DETIK,
                    help="batas waktu (detik) pemilihan kandidat tata letak; makin besar makin teliti "
                         "tetapi makin lama (bawaan {})".format(WAKTU_KANDIDAT_DETIK))
    ap.add_argument("--tanpa-normalisasi", action="store_true",
                    help="jangan rapikan struktur naskah dengan normalisasi.php")
    ap.add_argument("--verbose", action="store_true",
                    help="tampilkan setiap tahap, setiap panggilan Typst, dan keputusan tata letak")
    a = ap.parse_args()
    VERBOSE[0] = a.verbose
    BATAS_WAKTU[0] = max(30, a.batas_waktu)

    docx_layout = os.path.abspath(a.docx)
    nama = os.path.splitext(os.path.basename(a.docx))[0]
    nama_aman = re.sub(r"[^A-Za-z0-9_\-]+", "_", nama)
    HALAMAN_AWAL_CETAK[0] = a.halaman_awal
    POTONG_KHUSUS.clear()   # Titik putus dicari oleh pencarian ketat
    workdir = os.path.join(BASE, "kerja", nama_aman)
    if os.path.isdir(workdir):
        shutil.rmtree(workdir, ignore_errors=True)
    os.makedirs(workdir, exist_ok=True)
    # FIX-SKALA-SIDECAR: skala objek per naskah dari berkas <docx>.skala (mis. "1:0.72,7:0.90").
    # Dipakai bila SKALA_PAKSA tidak diberikan lewat lingkungan; berguna untuk naskah yang
    # kombinasi ukuran gambar terbaiknya tidak ditemukan pencarian otomatis.
    if not os.environ.get("SKALA_PAKSA"):
        _skala_sidecar = os.path.splitext(os.path.abspath(a.docx))[0] + ".skala"
        if os.path.isfile(_skala_sidecar):
            try:
                with open(_skala_sidecar, encoding="utf-8") as _f:
                    os.environ["SKALA_PAKSA"] = _f.read().strip()
            except OSError:
                pass
    cfg_path = os.path.join(BASE, "jurnal", a.jurnal, "config.json")
    if not os.path.isfile(cfg_path):
        sys.exit("Config jurnal tidak ditemukan: " + cfg_path)

    laporan = {"masalah": [], "peringatan": []}

    if not a.tanpa_normalisasi:                                     # FIX-NORMALISASI
        cetak("0. Normalisasi struktur naskah Word (normalisasi.php)")
        a.docx = normalisasi_naskah(os.path.abspath(a.docx), workdir, laporan)
    # FIX-SIDIK-ISI: resep diidentifikasi dari naskah yang benar-benar ditata (hasil
    # normalisasi), sedangkan lokasi berkas resep tetap di samping unggahan asli.
    docx_sidik = os.path.abspath(a.docx)
    cetak("1. Word -> pandoc (AST), konversi chart & gambar EMF")
    # 1. docx → AST
    with open(cfg_path, encoding="utf-8") as f:                     # FIX-CHART-TNR
        font_cfg = (json.load(f).get("font") or ["Times New Roman"])[0]
    docx_crop = potong_gambar_word(os.path.abspath(a.docx), workdir, laporan)    # FIX-CROP-WORD
    docx_crop, _ = render_bentuk_docx(docx_crop, workdir, laporan)               # FIX-BENTUK-WORD
    GARIS_TABEL[:] = baca_garis_tabel(os.path.abspath(a.docx))                  # FIX-GARIS-TABEL
    docx_sumber, n_chart = render_chart_docx(docx_crop, workdir, laporan,
                                             font_chart=font_cfg)  # FIX-CHART
    rc, out, err = jalankan([PANDOC, docx_sumber, "-t", "json",
                             "--extract-media=media"], cwd=workdir)
    if rc != 0:
        sys.exit("pandoc gagal: " + err)
    ast = json.loads(out)
    ast = normalkan_tabel_html(ast)
    ast["blocks"] = buka_blok_pandoc(ast["blocks"])
    if err.strip():
        laporan["peringatan"].append("pandoc: " + err.strip()[:300])

    cetak("2. Metadata & klasifikasi isi (judul, gambar, tabel, referensi)")
    # 2. metadata + isi
    meta, awal = urai_depan(ast["blocks"])
    if a.meta:
        with open(a.meta, encoding="utf-8") as f:
            meta.update({k: v for k, v in json.load(f).items() if v})
    meta["_artikel_id"] = nama
    nama_penulis = [p["nama"] for p in meta["penulis"]]
    judul_kata = meta["judul"].split()
    meta.update({
        "judul_kalimat": sentence_case(meta["judul"]),
        "kata_kunci": format_kata_kunci(meta.get("kata_kunci", [])),
        "sitasi_penulis": apa_penulis(nama_penulis),
        "header_ganjil": header_penulis(nama_penulis) + ", " + " ".join(judul_kata[:7])
                         + ("..." if len(judul_kata) > 7 else ""),
        # FIX-EDISI-CFG: bulan terbit per jurnal (config "edisi", mis. {"1": "June", "2": "December"})
        "terbitan": {"volume": a.volume, "nomor": a.nomor, "edisi": edisi_jurnal(cfg_path, a.nomor),
                     "tahun": a.tahun, "halaman_awal": a.halaman_awal},
    })
    LEBAR_TEKS_WORD[0] = lebar_teks_word(os.path.abspath(a.docx))   # FIX-LEBAR-TABEL
    with open(cfg_path, encoding="utf-8") as f:
        di_tempat = json.load(f).get("penempatan_lebar", "mengambang") == "di-tempat"
    ubah_emf(workdir, laporan)                                       # FIX-EMF
    TANPA_INDENT.update(baca_indent_word(os.path.abspath(a.docx)))  # FIX-INDENT-LANJUTAN
    blok_isi, stat = ubah_isi(ast["blocks"][awal:], workdir, laporan, di_tempat)
    # FIX-QA-GAMBAR: setiap gambar di naskah (di luar tabel) harus menjadi satu #gambar
    n_gambar_naskah = sum(json.dumps(x).count('"t": "Image"')
                          for x in ast["blocks"][awal:] if x.get("t") != "Table")
    if n_gambar_naskah != stat.get("gambar_sumber", stat["gambar"]):
        laporan["masalah"].append("Jumlah gambar tidak cocok: {} di naskah, {} ditata".format(
            n_gambar_naskah, stat.get("gambar_sumber", stat["gambar"])))
    # FIX-QA-RUMUS: isi rumus (Math, sumber TeX seperti \\frac, \\nabla) tidak muncul sebagai kata
    # di PDF -> tidak ikut diperiksa cakupan teks
    def tanpa_rumus(x):
        if isinstance(x, list):
            return [tanpa_rumus(y) for y in x if not (isinstance(y, dict) and y.get("t") == "Math")]
        if isinstance(x, dict):
            return {k: tanpa_rumus(v) for k, v in x.items()}
        return x
    blok_qa = tanpa_rumus(ast["blocks"][awal:])
    teks_sumber = " ".join(stringify(inlines_of(b) or []) for b in blok_qa)  # FIX-NOMOR
    for b in blok_qa:
        if b.get("t") == "Table":
            teks_sumber += " " + json.dumps(b)    # kata dalam tabel ikut diperiksa
    teks_sumber = re.sub(r'"t":\s*"\w+"|"c":|\b(?:null|true|false)\b', " ", teks_sumber)   # FIX-QA-JSON
    # FIX-QA-JSON-UNICODE: escape “/” di JSON tabel membuat "cArtificial" (huruf c
    # dari escape menempel ke kata berikutnya). Buang semua escape unicode sebelum ekstraksi kata.
    teks_sumber = re.sub(r"\\u[0-9a-fA-F]{4}", " ", teks_sumber)
    # FIX-QA-SOFT-HYPHEN: samakan dengan teks PDF (soft hyphen literal maupun escape JSON).
    teks_sumber = teks_sumber.replace("\xad", "").replace("\\u00ad", "")

    with open(os.path.join(workdir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    stat["resep_layout"] = muat_resep_layout(docx_layout, meta, docx_sidik)
    cetak("3. AST -> body.typ")
    # 3. AST → body.typ
    ast["blocks"] = blok_isi
    ast = tabel_ast_typst(ast, workdir)
    rc, out, err = jalankan([PANDOC, "-f", "json", "-t", "typst", "--wrap=none",
                             "-o", "body.typ"], input=json.dumps(ast).encode("utf-8"), cwd=workdir)
    if rc != 0:
        sys.exit("pandoc (typst) gagal: " + err)
    body_path = os.path.join(workdir, "body.typ")
    with open(body_path, encoding="utf-8") as f:
        body = f.read()
    # FIX-URL-SPASI: spasi rusak di dalam URL ("https://www. evangelizatio.va") dibuang
    # berulang sampai stabil; hanya setelah titik/garis miring di dalam URL.
    for _ in range(4):
        baru = re.sub(r'(https?://[^\s")\]]*[./])[ \t]+(?=[A-Za-z0-9])', r'\1', body)
        if baru == body:
            break
        body = baru
    # FIX-RUJUKAN-WORD: rujukan silang Word (#link(<_Ref...>)[Table 2]) menunjuk bookmark yang
    # tidak ada di Typst -> teksnya dipertahankan, tautannya dibuang
    body = re.sub(r"#link\(<_[A-Za-z]+\d+>\)\[([^\[\]]*)\]", r"\1", body)
    # FIX-TAUTAN-DOI: hyperlink rusak dari penulis ("http://doi:10.xxx") -> https://doi.org/10.xxx
    body = re.sub(r'#link\("https?://(?:dx\.)?doi:\s*(10\.[^"]+)"\)', r'#link("https://doi.org/\1")', body)
    body = re.sub(r'(media/[^"\n]+)\.(?:emf|wmf)"', r'\1.png"', body, flags=re.I)
    body = _validasi_math_typst(body, workdir, laporan)
    # Buang pembungkus #figure bawaan pandoc di sekitar tabel (keterangan diurus template)
    # FIX-TABEL-CAPTION: pandoc dapat menyertakan "caption: [...]" (keterangan Word yang dikenali
    # sebagai keterangan tabel); keterangan sudah diurus build.py, jadi ikut dibuang.
    pola_fig = re.compile(r"#figure\(\s*align\(center\)\[(#table\(.*?\n  \))\]\s*"
                          r"(?:,\s*caption: \[(.*?)\n\s*\]\s*)?,\s*kind: table\s*\)", flags=re.S)
    potong, n, akhir = [], 0, 0
    for m in pola_fig.finditer(body):
        depan = "".join(potong) + body[akhir:m.start()]
        ket = re.sub(r"^\s*(?:#strong\[)?(?:Table|Tabel)\s+\d+\]?[.:]?\s*", "", m.group(2) or "").strip()
        i = depan.rfind("#tabel(")
        if ket and i >= 0 and depan.find("isi: [])[", i) > 0:   # keterangan Word ditangkap pandoc
            j = depan.find("isi: [])[", i)
            depan = depan[:j] + "isi: [" + ket + "])[" + depan[j + len("isi: [])["):]
        potong, akhir, n = [depan + m.group(1)], m.end(), n + 1
    body = "".join(potong) + body[akhir:]
    body, tambahan_tabel = buka_figure_tabel(body)
    n += tambahan_tabel
    body = gaya_tabel_typst(body)
    # FIX-TABEL-PT: lebar kolom tabel (pt) menurut isinya, urut sesuai kemunculan tabel tingkat atas
    lebar_tb = list(stat.get("lebar_tabel", []))
    bag_tb, pos_tb = [], 0
    pola_tb = re.compile(r"#table\(\n\s*columns: (\([^)\n]*\)|\d+)")
    while True:
        m_tb = pola_tb.search(body, pos_tb)
        if not m_tb:
            break
        buka_tb = body.index("(", m_tb.start())
        akhir_tb = akhir_kurung_typst(body, buka_tb)
        bag_tb.append(body[pos_tb:m_tb.start(1)])
        lb = lebar_tb.pop(0) if lebar_tb else None
        kol_str = m_tb.group(1)
        n_kol_tb = int(kol_str) if kol_str.isdigit() else len([x for x in kol_str.strip("()").split(",") if x.strip()])
        if lb and len(lb) == n_kol_tb:
            bag_tb.append("(" + ", ".join("{:.1f}pt".format(w) for w in lb) + ")")
        else:
            bag_tb.append(kol_str)
        if akhir_tb is not None:
            pos_tb = akhir_tb + 1
            bag_tb.append(body[m_tb.end(1):pos_tb])
        else:
            pos_tb = m_tb.end(1)
    bag_tb.append(body[pos_tb:])
    body = "".join(bag_tb)
    if n != stat.get("tabel_pandoc", stat["tabel"]):
        laporan["masalah"].append("Pembungkus tabel pandoc: {} dari {} tertangani".format(
            n, stat.get("tabel_pandoc", stat["tabel"])))
    # FIX-ROWSPAN-PISAH: (di-tempat) sel gabungan (rowspan) boleh terpotong ANTAR baris di batas
    # halaman; tiap baris tetap utuh (FIX-BARIS-UTUH). Tanpa ini satu kelompok rowspan dianggap
    # satu blok sehingga tabel tidak dapat mulai di sisa halaman.
    if di_tempat:
        body = re.sub(r"(table\.cell\([^)]*?\browspan: \d+)", r"\1, breakable: true", body)
        # Perataan sel dan padding ditentukan template, bukan override Word/Pandoc.
        body = re.sub(r"^    align: \([^)\n]*\),\n", "", body, flags=re.M)
        body = re.sub(r"table\.cell\(([^)]*)\)", lambda m: "table.cell(" + ", ".join(
            a.strip() for a in m.group(1).split(",") if a.strip() and not a.strip().startswith("align:")) + ")", body)
    # FIX-KEPUTUSAN-LUAR: placeholder keputusan untuk tiap objek di-tempat (#gambar/#tabel)
    n_objek = [0]
    def _beri_nomor(m):
        n_objek[0] += 1
        return m.group(1) + 'keputusan: "@K{}@", '.format(n_objek[0])
    body = re.sub(r'(#(?:gambar|tabel)\([^\n]*?di-tempat: true, )', _beri_nomor, body)
    body_dasar = '#import "/template_jurnal.typ": *\n\n' + body
    # FIX-CELAH-GAMBAR-DAFTAR: celah sebelum float selebar halaman yang langsung diikuti daftar
    # dipindah ke sesudah float (bukan dihapus) agar jarak paragraf->daftar tetap ada.
    body_dasar = re.sub(
        r'#celah\(\)\n(#gambar\([^\n]*keputusan: (?:"@K\d+@"|"[^"]+")[^\n]*\))\n\n(#butir\()',
        r'\1\n\n#celah()\n\2', body_dasar)
    m_ref = re.search(r"#referensi\[#pm\((\d+)\);", body)      # FIX-REF-TUNGGAL3
    REF_PM_AWAL[0] = int(m_ref.group(1)) if m_ref else None
    with open(body_path, "w", encoding="utf-8") as f:
        f.write(body_dasar)

    rel = os.path.relpath(workdir, BASE).replace(os.sep, "/")
    with open(os.path.join(workdir, "main.typ"), "w", encoding="utf-8") as f:
        f.write('#import "/template_jurnal.typ": *\n'
                '#let cfg = json("/jurnal/{j}/config.json")\n'
                '#let meta = json("/{r}/meta.json")\n'
                '#show: artikel.with(cfg, meta)\n'
                '#include "body.typ"\n'.format(j=a.jurnal, r=rel))

    cetak("4. Tata letak: posisi objek, looping ukuran gambar, perataan kolom")
    # 4. Typst → PDF (Loop Adaptif Gambar vs Kolom)
    keluar = a.keluar or workdir
    os.makedirs(keluar, exist_ok=True)
    pdf = os.path.join(keluar, nama_aman + ".pdf")
    keputusan = {k: {"jenis": "tempat"} for k in range(1, n_objek[0] + 1)}

    # FIX-OPTIMASI-SKALA: (1) tempatkan objek, (2) looping ukuran gambar untuk seluruh dokumen,
    # (3) periksa ulang penempatan (perkecilan dapat menggeser objek lain), (4) geser titik bagi
    # kolom per baris. Tidak ada peregangan spasi kata/antarparagraf: baris kiri-kanan sejajar.
    log_k, kandidat = LogCetak(), []
    if keputusan:
        keputusan, log_p = putuskan_objek(body_dasar, body_path, workdir, pdf, keputusan,
                                          stat.get("peta_objek", []))
        log_k += log_p
    if di_tempat:
        # FIX-SKALA-PAKSA: override skala objek dari lingkungan (mis. "1:0.72") untuk
        # menguji kombinasi ukuran yang tidak dihasilkan pencarian otomatis.
        paksa = os.environ.get("SKALA_PAKSA", "")
        for bag in paksa.split(","):
            if ":" in bag:
                kk, ss = bag.split(":", 1)
                try:
                    keputusan[int(kk)]["skala"] = float(ss)
                except (KeyError, ValueError):
                    pass
        keputusan = pilih_kandidat(body_dasar, body_path, workdir, keputusan, kandidat, laporan, log_k, stat)
    stat["body_dasar"] = body_dasar
    # Semua halaman memakai gerbang yang sama; hasil terpilih tidak diubah pass hardcode.
    laporan["log_objek"] = log_k + laporan.get("log_objek", [])
    stat["keputusan"] = keputusan
    cetak("5. Kompilasi akhir & pemeriksaan QA")
    # FIX-KONVERGENSI-HALAMAN-AKHIR: rentang halaman di kepala halaman 1 tidak lagi memakai
    # counter(page).final() (introspection final yang berayun saat float mengubah pagination).
    # Kompilasi sekali, baca jumlah halaman, tulis ke meta, lalu kompilasi ulang. Perubahan
    # teks kepala halaman bersifat place() sehingga tidak mengubah tata letak.
    def _tulis_meta():
        with open(os.path.join(workdir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

    for _ in range(2):
        rc, out, err = jalankan([TYPST, "compile", "--root", BASE,
                                 "--font-path", os.path.join(BASE, "fonts"),
                                 os.path.join(workdir, "main.typ"), pdf])
        if rc != 0:
            break
        akhir = a.halaman_awal + _jumlah_halaman(pdf) - 1
        if meta.get("_halaman_akhir") == akhir:
            break
        meta["_halaman_akhir"] = akhir
        _tulis_meta()
    peringatan_typst = [l for l in err.splitlines() if l.startswith(("warning", "error"))]
    if rc != 0:
        hasil = {"status": "GAGAL", "masalah": ["Typst gagal mengompilasi"], "log": err[-3000:]}
    else:
        sesuaikan_chart_skala(os.path.join(workdir, "body.typ"))
        hasil = qa(pdf, meta, stat, laporan, teks_sumber, peringatan_typst)
        hasil["pdf"] = pdf
        hasil["keputusan"] = keputusan
        hasil["layout_terpilih"] = stat.get("layout_terpilih", {})
        hasil["perbaikan_target"] = laporan.get("perbaikan_target", [])
        hasil["perbaikan_referensi"] = laporan.get("perbaikan_referensi", {})
        if di_tempat:   # FIX-QA-TATA-LETAK
            pos_akhir, _ = kueri_posisi(os.path.join(workdir, "main.typ"))
            stat["body_dasar"] = body_dasar
            stat["jumlah_halaman"] = _jumlah_halaman(pdf)
            # FIX-QA-KOLOM-FINAL: kolom_kurang dari pemilihan kandidat bisa basi karena pass
            # grid/urutan/widow mengubah body sesudahnya; ukur ulang dari PDF final.
            try:
                with open(os.path.join(workdir, "body.typ"), encoding="utf-8") as f:
                    stat["kolom_kurang"] = ukur_kolom(pdf, pos_akhir or {}, f.read())
            except (OSError, ValueError) as e:
                hasil["masalah"].append("Pengukuran kolom gagal: " + str(e))
            stat["pdf_qa"] = pdf
            m2, p2, r2 = qa_tata_letak(stat, pos_akhir or {}, workdir, a.halaman_awal, font_cfg)
            # FIX-PITA-QA: pita teks 1-4 baris di atas/bawah/di antara objek -> ditahan
            penuh_akhir = {k: objek_penuh(body_dasar[slice(*blok_objek(body_dasar, k))])
                           for (k, _, _) in stat.get("peta_objek", [])}
            for pt in pita_kecil(pdf, pos_akhir or {}, penuh_akhir):
                if pt["letak"] == "total":
                    m2.append("Halaman {} hanya berisi {} baris teks per kolom di sekitar objek "
                              "(min. {})".format(a.halaman_awal + pt["hal"] - 1, pt["baris"], PITA_TOTAL_MIN))
                    continue
                batas_pita = pt.get("batas_min", PITA_TENGAH_MIN) if pt["letak"] == "tengah" else PITA_TEPI_MIN
                m2.append("Pita teks hanya {} baris ({} objek, min. {}) di hlm {}".format(
                    pt["baris"], {"atas": "di atas", "bawah": "di bawah", "tengah": "di antara"}[pt["letak"]],
                    batas_pita, a.halaman_awal + pt["hal"] - 1))
            with open(body_path, encoding="utf-8") as f:
                teks_final = f.read()
            try:
                alignment = ukur_layout_ketat(pdf, pos_akhir or {}, teks_final)
            except (ValueError, KeyError) as e:
                alignment = dict(lulus=False, masalah=["Pengukuran final gagal: " + str(e)],
                                 kolom=[])
            m2 += alignment["masalah"]
            hasil["alignment"] = alignment
            hasil["alignment_pencarian"] = stat.get("alignment_pencarian", {})
            hasil["masalah"] = list(dict.fromkeys(hasil["masalah"]))
            hasil["masalah"] = list(dict.fromkeys(hasil["masalah"] + m2))
            hasil["peringatan"] += p2
            hasil["objek"] = r2
            hasil["log_objek"] = laporan.get("log_objek", [])   # FIX-LOG-KEPUTUSAN
            hasil["status"] = "DITAHAN" if hasil["masalah"] else hasil["status"]
    if hasil["status"] == "LULUS" and di_tempat:
        layout = stat["layout_terpilih"]
        try:
            simpan_resep_layout(docx_layout, meta, keputusan,
                                layout["header_grid"], layout["potongan"],
                                layout.get("akhir_seimbang", False), docx_sidik)
            hasil["resep_layout_disimpan"] = True
        except OSError as e:
            hasil["peringatan"].append("Resep layout tidak dapat disimpan: " + str(e))
    with open(os.path.join(keluar, nama_aman + ".qa.json"), "w", encoding="utf-8") as f:
        json.dump(hasil, f, ensure_ascii=False, indent=2)
    # FIX-KONSOL-UNICODE: stdout Windows sering cp1252; teks naskah dapat memuat karakter
    # non-cp1252 (mis. bullet ▪ pada catatan normalisasi). Jangan gagalkan QA hanya karena
    # pencetakan konsol -- escape karakter yang tidak terwakili.
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    print(json.dumps(hasil, ensure_ascii=False, indent=2))
    sys.exit(0 if hasil["status"] == "LULUS" else 2)


if __name__ == "__main__":
    main()
