from __future__ import annotations
"""Собирает docs/Документация.docx из Markdown-документации, диаграмм Mermaid и графиков.

Запуск: .venv\\Scripts\\python.exe scripts\\build_docx.py
"""
import base64
import io
import json
import os
import re
import sys
import urllib.request

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
OUT = os.path.join(DOCS, "Документация.docx")
CACHE = os.path.join(os.environ.get("TEMP", "/tmp"), "festival_mermaid_cache")
os.makedirs(CACHE, exist_ok=True)

ACCENT = RGBColor(0x1F, 0x4E, 0x79)
BODY = RGBColor(0x22, 0x22, 0x22)
MUTED = RGBColor(0x55, 0x55, 0x55)
MAX_WIDTH_CM = 16.0


def _fetch_mermaid(code: str) -> bytes | None:
    payload = json.dumps({
        "code": code,
        "mermaid": {"theme": "default", "flowchart": {"nodeSpacing": 30, "rankSpacing": 40}},
    }).encode("utf-8")
    token = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    url = f"https://mermaid.ink/img/{token}?type=png"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return resp.read()
    except Exception as exc:
        print(f"  Mermaid не отрисован: {exc}", file=sys.stderr)
        return None


def render_mermaid(code: str, name: str) -> str | None:
    """Рендерит блок Mermaid в PNG; высокие flowchart автоматически разворачивает LR."""
    import hashlib
    from PIL import Image
    key = hashlib.md5(code.encode("utf-8")).hexdigest()[:12]
    path = os.path.join(CACHE, f"{name}_{key}.png")
    if os.path.exists(path):
        return path
    data = _fetch_mermaid(code)
    if data is None:
        return None
    im = Image.open(io.BytesIO(data))
    # На странице A4 вертикальная схема с большим числом шагов получается
    # узкой и высотой в несколько страниц — разворачиваем слева направо.
    if im.height / im.width > 1.2 and code.lstrip().startswith("flowchart TD"):
        lr_code = re.sub(r"^flowchart TD", "flowchart LR", code.lstrip(), count=1)
        lr_data = _fetch_mermaid(lr_code)
        if lr_data:
            lr_im = Image.open(io.BytesIO(lr_data))
            if lr_im.height / lr_im.width < im.height / im.width:
                data, im = lr_data, lr_im
    im.save(path, format="PNG")
    return path


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def set_cell_margins(cell, top=60, start=90, bottom=60, end=90) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = OxmlElement("w:tcMar")
    for tag, val in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        el = OxmlElement(f"w:{tag}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        tc_mar.append(el)
    tc_pr.append(tc_mar)


def add_page_number(paragraph) -> None:
    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_end)


def add_hyperlink(paragraph, text: str, url: str) -> None:
    part = paragraph.part
    r_id = part.relate_to(
        url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    r_pr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1F4E79")
    r_pr.append(color)
    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    r_pr.append(u)
    run.append(r_pr)
    t = OxmlElement("w:t")
    t.text = text
    run.append(t)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))")


def add_inline(paragraph, text: str) -> None:
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            r = paragraph.add_run(part[2:-2])
            r.bold = True
        elif part.startswith("`") and part.endswith("`"):
            r = paragraph.add_run(part[1:-1])
            r.font.name = "Consolas"
            r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor(0x8B, 0x2E, 0x2E)
        elif part.startswith("[") and "](" in part:
            m = re.match(r"\[([^\]]+)\]\(([^)]+)\)", part)
            if m:
                label, target = m.group(1), m.group(2)
                if target.startswith("http"):
                    add_hyperlink(paragraph, label, target)
                elif target.lower().endswith((".png", ".jpg")):
                    pass  # ссылки на картинки обрабатываются отдельно
                else:
                    r = paragraph.add_run(label)
                    r.font.color.rgb = ACCENT
                    r.font.italic = True
                continue
        else:
            paragraph.add_run(part)


def add_picture(doc: Document, path: str, caption: str | None = None) -> None:
    from PIL import Image
    with Image.open(path) as im:
        w_px, h_px = im.size
    # Вписываем в один лист A4: не шире 16 см и не выше 20 см.
    scale = min(MAX_WIDTH_CM / w_px, 20.0 / h_px)
    width_cm, height_cm = w_px * scale, h_px * scale
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = bool(caption)
    p.add_run().add_picture(path, width=Cm(width_cm), height=Cm(height_cm))
    if caption:
        c = doc.add_paragraph()
        c.alignment = WD_ALIGN_PARAGRAPH.CENTER
        c.paragraph_format.space_after = Pt(10)
        r = c.add_run(caption)
        r.font.size = Pt(8.5)
        r.font.color.rgb = MUTED
        r.italic = True


def add_code_block(doc: Document, lines: list[str], lang: str = "") -> None:
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = table.cell(0, 0)
    set_cell_shading(cell, "F3F5F8")
    set_cell_margins(cell, 100, 140, 100, 140)
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    r = p.add_run("\n".join(lines))
    r.font.name = "Consolas"
    r.font.size = Pt(8.5)
    r.font.color.rgb = BODY
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def add_table(doc: Document, rows: list[list[str]]) -> None:
    width = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=width)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, row in enumerate(rows):
        for j in range(width):
            cell = table.cell(i, j)
            set_cell_margins(cell)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            text = row[j] if j < len(row) else ""
            add_inline(p, text)
            for run in p.runs:
                run.font.size = Pt(8.5)
                if i == 0:
                    run.bold = True
                    run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            if i == 0:
                set_cell_shading(cell, "1F4E79")
            elif i % 2 == 0:
                set_cell_shading(cell, "F4F7FA")
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def render_markdown(doc: Document, text: str, source_dir: str = DOCS) -> None:
    lines = text.splitlines()
    i = 0
    mermaid_idx = 0
    current_heading = ""
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        if line.strip() == "---":
            i += 1
            continue
        # Код / Mermaid
        if line.startswith("```"):
            lang = line[3:].strip()
            i += 1
            block = []
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            if lang.lower() == "mermaid":
                mermaid_idx += 1
                img = render_mermaid("\n".join(block), f"mermaid_{mermaid_idx}")
                if img:
                    add_picture(doc, img, current_heading or "Диаграмма")
                else:
                    add_code_block(doc, block, lang)
            else:
                add_code_block(doc, block, lang)
            continue
        # Заголовки
        m = re.match(r"^(#{1,6})\s+(.+)$", line)
        if m:
            level = len(m.group(1))
            p = doc.add_heading(level=min(level, 4))
            p.paragraph_format.space_before = Pt(12 if level <= 2 else 8)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.keep_with_next = True
            r = p.add_run(m.group(2))
            r.font.color.rgb = ACCENT if level <= 2 else BODY
            i += 1
            continue
        # Таблица
        if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|\-]+\|$", lines[i + 1].strip()):
            rows = []
            header = [c.strip() for c in line.strip().strip("|").split("|")]
            rows.append(header)
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            add_table(doc, rows)
            continue
        # Отдельная картинка
        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", line.strip())
        if img_m:
            path = os.path.join(source_dir, img_m.group(2))
            if os.path.exists(path):
                add_picture(doc, path, img_m.group(1) or None)
            i += 1
            continue
        # Списки
        list_m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.+)$", line)
        if list_m:
            indent, marker, body = list_m.groups()
            style = "List Number" if marker[0].isdigit() else "List Bullet"
            p = doc.add_paragraph(style=style)
            p.paragraph_format.left_indent = Cm(0.6 + len(indent) // 2 * 0.5)
            p.paragraph_format.space_after = Pt(2)
            add_inline(p, body)
            i += 1
            continue
        # Цитата
        if line.startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.7)
            p.paragraph_format.space_after = Pt(4)
            r = add_inline(p, line.lstrip("> ").strip())
            for run in p.runs:
                run.font.color.rgb = MUTED
                run.italic = True
            i += 1
            continue
        # Обычный абзац (собираем до пустой строки / спец-блока)
        chunk = [line]
        i += 1
        while i < len(lines):
            nxt = lines[i].rstrip()
            if (not nxt.strip() or nxt.startswith(("#", "|", "```", ">", "---"))
                    or re.match(r"^\s*([-*]|\d+\.)\s+", nxt)
                    or re.match(r"^!\[[^\]]*\]\([^)]+\)$", nxt.strip())):
                break
            chunk.append(nxt)
            i += 1
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(5)
        add_inline(p, " ".join(s.strip() for s in chunk))


def main() -> None:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(2.0)
    sec.left_margin = Cm(2.2)
    sec.right_margin = Cm(2.2)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = BODY
    normal.paragraph_format.line_spacing = 1.15

    # Колонтитулы
    header = sec.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hr = header.add_run("Система управления фестивалем «Набережная» · проектная документация")
    hr.font.size = Pt(8)
    hr.font.color.rgb = MUTED
    footer = sec.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_page_number(footer)

    # Титульный лист
    for _ in range(3):
        doc.add_paragraph()
    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = t.add_run("Проектная документация")
    r.bold = True
    r.font.size = Pt(28)
    r.font.color.rgb = ACCENT
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = sub.add_run("Система управления фестивалем «Набережная»")
    r.font.size = Pt(16)
    r.font.color.rgb = BODY
    sub2 = doc.add_paragraph()
    sub2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = sub2.add_run("Московская предпрофессиональная олимпиада школьников\nпрактика «Информационные технологии», командный кейс, 2026/2027 уч. г.")
    r.font.size = Pt(10)
    r.font.color.rgb = MUTED
    doc.add_paragraph()
    meta = [
        ["Команда", "_______________________"],
        ["Состав команды", "_______________________"],
        ["Школа, номер", "_______________________"],
        ["Руководитель", "_______________________"],
        ["Репозиторий", "https://github.com/NotName465/festival-app"],
        ["Видео (ВК / Rutube)", "_______________________"],
    ]
    tb = doc.add_table(rows=len(meta), cols=2)
    tb.style = "Table Grid"
    tb.alignment = WD_TABLE_ALIGNMENT.CENTER
    for idx, (k, v) in enumerate(meta):
        c0, c1 = tb.cell(idx, 0), tb.cell(idx, 1)
        set_cell_margins(c0, 100, 140, 100, 140)
        set_cell_margins(c1, 100, 140, 100, 140)
        set_cell_shading(c0, "EEF3F8")
        p0 = c0.paragraphs[0]
        r0 = p0.add_run(k)
        r0.bold = True
        r0.font.size = Pt(10)
        p1 = c1.paragraphs[0]
        add_inline(p1, v)
    doc.add_page_break()

    # Содержание (краткое)
    toc = doc.add_paragraph()
    r = toc.add_run("Содержание")
    r.bold = True
    r.font.size = Pt(16)
    r.font.color.rgb = ACCENT
    for line in [
        "1. Тематика, роли, сущности и бизнес-правила",
        "2. Обоснование архитектуры и технологий",
        "3. Ключевой бизнес-процесс (BPMN)",
        "4. UML-диаграмма классов и компонентов",
        "5. ER-диаграмма (фактическая структура хранения)",
        "6. Схема алгоритма расписания",
        "7. Описание алгоритма",
        "8. Исследование эффективности (4 метрики и графики)",
        "9. Результаты проверки сценариев",
        "10. Откуда в диаграммах что взято",
        "Приложение А. Замеры алгоритма расписания",
        "Приложение Б. Результаты 35 проверок по регламенту",
        "Приложение В. Заметки команды",
        "Приложение Г. Запуск, логины и автономная установка",
    ]:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        p.add_run(line)
    doc.add_page_break()

    parts = [
        ("docs/Документация.md", None),
        ("docs/metrics_report.md", "Приложение А. Замеры алгоритма расписания"),
        ("docs/scenarios_results.md", "Приложение Б. Результаты 35 проверок по регламенту"),
        ("docs/Заметки_команды.md", "Приложение В. Заметки команды"),
        ("README.md", "Приложение Г. Запуск, логины и автономная установка"),
    ]
    for rel, appendix in parts:
        if appendix:
            doc.add_page_break()
            h = doc.add_heading(level=1)
            h.paragraph_format.keep_with_next = True
            r = h.add_run(appendix)
            r.font.color.rgb = ACCENT
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            render_markdown(doc, f.read())
    doc.save(OUT)
    print("Готово:", OUT, os.path.getsize(OUT), "байт")


if __name__ == "__main__":
    main()
