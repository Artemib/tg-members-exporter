import csv, os, re
from reportlab.lib.pagesizes import A4, LETTER, landscape, portrait
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FIELD_LABELS = {
    "name":        "Имя и фамилия",
    "username":    "@username",
    "phone":       "Телефон",
    "user_id":     "ID",
    "is_bot":      "Бот",
    "is_verified": "Верифицирован",
    "is_premium":  "Premium",
    "is_scam":     "Скам/Фейк",
    "role":        "Роль",
    "lang_code":   "Язык",
    "last_seen":   "Последний онлайн (мест. вр.)",
    "date_joined": "Дата вступления",
    "msg_count":   "Сообщений",
}

def register_font() -> str:
    for path in [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        os.path.expanduser("~/Library/Fonts/Arial.ttf"),
    ]:
        if os.path.exists(path):
            pdfmetrics.registerFont(TTFont("UniFont", path))
            return "UniFont"
    return "Helvetica"

def sanitize(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "_", name)

def _cell_value(m: dict, f: str) -> str:
    if f == "name":
        return ((m.get("first_name", "")) + " " + (m.get("last_name", ""))).strip() or "—"
    if f == "username":
        return ("@" + m["username"]) if m.get("username") else "—"
    return str(m.get(f) or "—")

def export_pdf(members: list, group_title: str, output_path: str,
               fields: list, font_size: int = 8,
               page_format: str = "A4", orientation: str = "portrait",
               avatar_dir: str = None):
    fn = register_font()
    size_map = {"A4": A4, "Letter": LETTER}
    base_size = size_map.get(page_format, A4)
    page_size = landscape(base_size) if orientation == "landscape" else portrait(base_size)

    doc = SimpleDocTemplate(output_path, pagesize=page_size,
        leftMargin=1.5*cm, rightMargin=1.5*cm,
        topMargin=2*cm, bottomMargin=2*cm)

    def sty(sz, color="#1a1a1a"):
        return ParagraphStyle(f"s{sz}_{color.replace('#', '')}",
            fontName=fn, fontSize=sz, leading=sz+3,
            textColor=colors.HexColor(color))

    story = [
        Paragraph(f"Участники группы: {group_title}", sty(14, "#1a1a2e")),
        Paragraph(f"Всего: {len(members)}", sty(9, "#555555")),
        Spacer(1, 0.4*cm),
    ]

    col_w = {
        "name": 4.5*cm, "username": 3.5*cm, "phone": 3*cm, "user_id": 2.3*cm,
        "is_bot": 1.4*cm, "is_verified": 2*cm, "is_premium": 1.7*cm, "is_scam": 1.7*cm,
        "role": 2.5*cm, "lang_code": 1.7*cm, "last_seen": 3.5*cm,
        "date_joined": 2.8*cm, "msg_count": 2*cm,
    }

    use_avatars = bool(avatar_dir and os.path.isdir(avatar_dir))
    hs = sty(font_size, "#ffffff")
    cs = sty(font_size, "#1a1a1a")

    header = [Paragraph("#", hs)]
    widths = [0.8*cm]
    if use_avatars:
        header.append(Paragraph("", hs))
        widths.append(1.2*cm)
    header += [Paragraph(FIELD_LABELS.get(f, f), hs) for f in fields]
    widths  += [col_w.get(f, 3*cm) for f in fields]

    rows = [header]
    for i, m in enumerate(members, 1):
        row = [Paragraph(str(i), cs)]
        if use_avatars:
            avatar_path = os.path.join(avatar_dir, f"{m.get('user_id', '')}.jpg")
            if os.path.exists(avatar_path):
                try:
                    row.append(Image(avatar_path, width=1*cm, height=1*cm))
                except Exception:
                    row.append(Paragraph("", cs))
            else:
                row.append(Paragraph("", cs))
        for f in fields:
            row.append(Paragraph(_cell_value(m, f), cs))
        rows.append(row)

    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1a1a2e")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f5f5f5"), colors.white]),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cccccc")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    story.append(t)
    doc.build(story)

def export_csv(members: list, output_path: str, fields: list):
    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["#"] + [FIELD_LABELS.get(fld, fld) for fld in fields])
        for i, m in enumerate(members, 1):
            w.writerow([i] + [_cell_value(m, fld) for fld in fields])

def export_excel(members: list, output_path: str, fields: list):
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Участники"

    header_fill = PatternFill("solid", fgColor="1a1a2e")
    header_font = Font(color="FFFFFF", bold=True)

    headers = ["#"] + [FIELD_LABELS.get(f, f) for f in fields]
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for i, m in enumerate(members, 1):
        ws.cell(row=i + 1, column=1, value=i)
        for col, f in enumerate(fields, 2):
            ws.cell(row=i + 1, column=col, value=_cell_value(m, f))

    for col in ws.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)

    wb.save(output_path)
