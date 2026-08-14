"""Helper functions for generating the trilingual buyer package DOCX."""

from docx import Document
from docx.shared import Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH


def set_run_font(run, name="Calibri", size=11, bold=False, color=None):
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)


def add_title(doc, text, size=28):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    set_run_font(run, size=size, bold=True, color=(0, 51, 102))
    p.space_after = Pt(4)


def add_subtitle(doc, text, size=14):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    set_run_font(run, size=size, color=(80, 80, 80))
    p.space_after = Pt(2)


def add_stats_line(doc, stats):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for i, (num, label) in enumerate(stats):
        if i > 0:
            run = p.add_run("    ")
            set_run_font(run, size=11)
        run = p.add_run(num)
        set_run_font(run, size=16, bold=True, color=(0, 51, 102))
        run = p.add_run(f" {label}")
        set_run_font(run, size=11, color=(80, 80, 80))
    p.space_after = Pt(6)


def add_tagline(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    set_run_font(run, size=10, color=(100, 100, 100))
    p.space_after = Pt(12)


def add_para(doc, text, bold=False):
    p = doc.add_paragraph()
    run = p.add_run(text)
    set_run_font(run, size=11, bold=bold)


def add_bullet(doc, text):
    doc.add_paragraph(text, style="List Bullet")


def add_table(doc, headers, rows):
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Light Grid Accent 1"
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = h
        for paragraph in cell.paragraphs:
            for run in paragraph.runs:
                run.bold = True
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            table.rows[r_idx + 1].cells[c_idx].text = val
    doc.add_paragraph()


def add_dev_stats(doc, stats):
    for num, label in stats:
        p = doc.add_paragraph()
        run = p.add_run(num)
        set_run_font(run, size=14, bold=True, color=(0, 51, 102))
        run = p.add_run(f"  {label}")
        set_run_font(run, size=11)
    doc.add_paragraph()


def add_language_header(doc, lang_name):
    doc.add_page_break()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(f"\u2014 {lang_name} \u2014")
    set_run_font(run, size=22, bold=True, color=(0, 51, 102))
    p.space_before = Pt(40)
    p.space_after = Pt(20)


def build_section(doc, d):
    """Build one full language section from a content dictionary."""
    add_title(doc, d["title"])
    add_subtitle(doc, d["subtitle1"])
    add_subtitle(doc, d["subtitle2"], size=12)
    doc.add_paragraph()
    add_stats_line(doc, d["stats"])
    add_tagline(doc, d["tagline"])

    doc.add_heading(d["exec_summary_title"], level=1)
    add_para(doc, d["exec_summary"])
    add_para(doc, d["exec_summary2"])

    doc.add_heading(d["what_buying_title"], level=1)
    doc.add_heading(d["what_buying_subtitle1"], level=2)
    add_para(doc, d["what_buying_text1"])
    doc.add_heading(d["what_buying_subtitle2"], level=2)
    add_para(doc, d["what_buying_text2"])
    for b in d["what_buying_bullets2"]:
        add_bullet(doc, b)
    doc.add_heading(d["what_buying_subtitle3"], level=2)
    add_para(doc, d["what_buying_text3"])

    doc.add_heading(d["features_title"], level=1)
    add_table(doc, d["features_headers"], d["features_rows"])

    doc.add_heading(d["tech_title"], level=1)
    doc.add_heading(d["tech_core_title"], level=2)
    for b in d["tech_core_bullets"]:
        add_bullet(doc, b)

    doc.add_heading(d["ai_arch_title"], level=2)
    add_para(doc, d["ai_arch_text"])
    for b in d["ai_arch_bullets"]:
        add_bullet(doc, b)

    doc.add_heading(d["security_title"], level=2)
    for b in d["security_bullets"]:
        add_bullet(doc, b)

    doc.add_heading(d["test_title"], level=2)
    for b in d["test_bullets"]:
        add_bullet(doc, b)

    doc.add_heading(d["commercial_title"], level=1)
    for sub_title, sub_text in d["commercial_sections"]:
        doc.add_heading(sub_title, level=2)
        add_para(doc, sub_text)

    doc.add_heading(d["included_title"], level=1)
    for b in d["included_bullets"]:
        add_bullet(doc, b)
    add_para(doc, d["included_note"])

    doc.add_heading(d["android_title"], level=1)
    add_para(doc, d["android_intro"])
    doc.add_heading(d["android_what_title"], level=2)
    for b in d["android_what_bullets"]:
        add_bullet(doc, b)
    doc.add_heading(d["android_tech_title"], level=2)
    for b in d["android_tech_bullets"]:
        add_bullet(doc, b)
    doc.add_heading(d["android_install_title"], level=2)
    add_para(doc, d["android_install_text"])

    doc.add_heading(d["gaps_title"], level=1)
    add_para(doc, d["gaps_intro"])
    for b in d["gaps_bullets"]:
        add_bullet(doc, b)

    doc.add_heading(d["dev_effort_title"], level=1)
    add_dev_stats(doc, d["dev_stats"])
    add_para(doc, d["dev_effort_text"])

    doc.add_heading(d["contact_title"], level=1)
    add_para(doc, d["contact_text1"])
    add_para(doc, d["contact_text2"])

    doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(d["footer"])
    set_run_font(run, size=9, color=(120, 120, 120))
