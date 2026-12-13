"""
PROJE_RAPORU.md icerigini temiz bicimlendirilmis Word (.docx) belgesine
donusturur ve cikti/erd.png diyagramini belgeye ekler.
"""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


def _set_cell_bg(cell, hex_color: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tcPr.append(shd)


def _add_formatted_runs(p, text: str) -> None:
    """**kalin** ve `kod` parcalarini bicimlendirir."""
    tokens = re.split(r"(\*\*.*?\*\*|`.*?`)", text)
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**"):
            r = p.add_run(tok[2:-2])
            r.bold = True
        elif tok.startswith("`") and tok.endswith("`"):
            r = p.add_run(tok[1:-1])
            r.font.name = "Consolas"
            r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor(0x1E, 0x3A, 0x5F)
        else:
            p.add_run(tok)


def _add_table(doc: Document, rows: list[list[str]]) -> None:
    if not rows:
        return
    tbl = doc.add_table(rows=len(rows), cols=len(rows[0]))
    tbl.style = "Table Grid"
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            cell = tbl.cell(i, j)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            _add_formatted_runs(p, val.strip())
            if i == 0:
                _set_cell_bg(cell, "1E3A5F")
                for run in p.runs:
                    run.bold = True
                    run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                    run.font.size = Pt(9.5)
            else:
                if i % 2 == 0:
                    _set_cell_bg(cell, "F1F5F9")
                for run in p.runs:
                    run.font.size = Pt(9.0)
    doc.add_paragraph("")


def build_docx(md_path: Path, erd_png: Path, out_docx: Path) -> Path:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    for sec in doc.sections:
        sec.top_margin = Inches(0.8)
        sec.bottom_margin = Inches(0.8)
        sec.left_margin = Inches(0.85)
        sec.right_margin = Inches(0.85)

    lines = md_path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line or line.strip() == "---":
            i += 1
            continue

        # Tablo blogu
        if line.lstrip().startswith("|"):
            table_lines = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                table_lines.append(lines[i])
                i += 1
            parsed = []
            for idx, tl in enumerate(table_lines):
                cells = [c.strip() for c in tl.strip().strip("|").split("|")]
                if idx == 1 and all(set(c) <= set("-: ") for c in cells):
                    continue
                parsed.append(cells)
            _add_table(doc, parsed)
            continue

        if line.startswith("# "):
            p = doc.add_heading(line[2:].strip(), level=0)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif line.startswith("## "):
            h = doc.add_heading(line[3:].strip(), level=1)
            for r in h.runs:
                r.font.color.rgb = RGBColor(0x1E, 0x3A, 0x5F)
        elif line.startswith("### "):
            h = doc.add_heading(line[4:].strip(), level=2)
            for r in h.runs:
                r.font.color.rgb = RGBColor(0x0F, 0x76, 0x6E)
        elif line.startswith("* "):
            p = doc.add_paragraph(style="List Bullet")
            _add_formatted_runs(p, line[2:].strip())
        elif re.match(r"^\d+\.\s+", line):
            txt = re.sub(r"^\d+\.\s+", "", line)
            p = doc.add_paragraph(style="List Number")
            _add_formatted_runs(p, txt)
        else:
            p = doc.add_paragraph()
            _add_formatted_runs(p, line)
        i += 1

    # Ek: Otomatik Uretilen ERD Gorseli
    if erd_png.exists():
        doc.add_page_break()
        h = doc.add_heading("Ek: Otomatik Üretilen İlişki Diyagramı (ERD)", level=1)
        for r in h.runs:
            r.font.color.rgb = RGBColor(0x1E, 0x3A, 0x5F)
        p = doc.add_paragraph(
            "Aşağıdaki diyagram uygulama tarafından test_veritabani.db üzerinden otomatik olarak "
            "üretilmiştir. Düz mavi çizgiler veritabanında tanımlı Foreign Key ilişkilerini, "
            "kesikli yeşil çizgiler ise veri analizi ile keşfedilen olası ilişkileri gösterir."
        )
        img_p = doc.add_paragraph()
        img_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        img_p.add_run().add_picture(str(erd_png), width=Inches(6.7))

    doc.save(out_docx)
    return out_docx


if __name__ == "__main__":
    base = Path(__file__).parent
    out = build_docx(base / "PROJE_RAPORU.md", base / "cikti" / "erd.png", base / "PROJE_RAPORU.docx")
    print(f"Word raporu olusturuldu: {out}")
