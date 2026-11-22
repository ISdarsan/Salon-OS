"""CSV and PDF exports of a report (Stage 10.7).

An export is produced from the SAME ReportResult the screen shows, so it can never contain more columns, rows or
branches than the screen. CSV: UTF-8 with a byte-order mark (opens correctly in Excel), a commented header block (report,
period, branches, basis, definitions), numeric cells written as typed numbers, text cells passed through `csv_safe`
against spreadsheet formula injection. PDF: ReportLab tables with a definitions footer (no raster charts). No customer
name or phone, no salary and no review or complaint text can appear because the report data holds none.
"""

import csv
import io
from datetime import UTC, datetime
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, TableStyle
from reportlab.platypus import Table as PdfTable

from app.schemas.reports import ReportResult
from app.services.csv_safety import csv_safe
from app.services.invoice_pdf import FONT, FONT_BOLD, _register_fonts
from app.services.reporting.common import csv_cell


def row_count(result: ReportResult) -> int:
    return len(result.metrics) + sum(len(t.rows) for t in result.tables)


def _header_lines(result: ReportResult) -> list[str]:
    period = f"{result.period.start.isoformat()} to {result.period.end.isoformat()}"
    return [
        f"# {result.title}",
        f"# Report: {result.report}",
        f"# Period: {period}",
        f"# Branches: {', '.join(b.name for b in result.branches) or 'none'}",
        *[f"# Excluded branch: {b.name} ({b.reason})" for b in result.excluded_branches],
        f"# Basis: {result.basis}",
        f"# Generated (UTC): {datetime.now(UTC).strftime('%Y-%m-%d %H:%M')}",
        *[f"# Note: {c.message}" for c in result.completeness],
    ]


def to_csv(result: ReportResult) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    for line in _header_lines(result):
        writer.writerow([line])
    writer.writerow([])
    if result.metrics:
        writer.writerow(["Metric", "Value", "Basis", "Estimate", "Note"])
        for m in result.metrics:
            writer.writerow(
                [
                    csv_safe(m.label),
                    csv_cell(m.value, m.kind),
                    csv_safe(m.basis or ""),
                    "yes" if m.estimate else "",
                    csv_safe(m.note or ""),
                ]
            )
        writer.writerow([])
    for t in result.tables:
        writer.writerow([csv_safe(t.title)])
        writer.writerow([csv_safe(c.label) for c in t.columns])
        for row in t.rows:
            writer.writerow([csv_cell(row.get(c.key), c.kind) for c in t.columns])
        writer.writerow([])
    writer.writerow(["# Definitions"])
    for d in result.definitions:
        writer.writerow(
            [
                f"# {d.label}: {d.formula}. Source: {d.source}. Date: {d.date_rule}. Limits: {d.limitations}"
            ]
        )
    return b"\xef\xbb\xbf" + buffer.getvalue().encode("utf-8")


def to_pdf(result: ReportResult) -> bytes:
    _register_fonts()
    out = io.BytesIO()
    doc = SimpleDocTemplate(
        out,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=result.title,
    )
    base = ParagraphStyle(
        "base", parent=getSampleStyleSheet()["Normal"], fontName=FONT, fontSize=8, leading=10
    )
    small = ParagraphStyle("small", parent=base, fontSize=6.5, leading=8)
    cell = ParagraphStyle("cell", parent=base, fontSize=7, leading=8.5)
    head = ParagraphStyle("head", parent=cell, fontName=FONT_BOLD)
    h1 = ParagraphStyle("h1", parent=base, fontName=FONT_BOLD, fontSize=15, leading=19)
    h2 = ParagraphStyle("h2", parent=base, fontName=FONT_BOLD, fontSize=10, leading=13)

    def p(text: object, style: ParagraphStyle = base) -> Paragraph:
        return Paragraph(escape(str(text)), style)

    story: list[object] = [p(result.title, h1)]
    for line in _header_lines(result)[1:]:
        story.append(p(line.lstrip("# "), small))
    story.append(Spacer(1, 4 * mm))
    width = landscape(A4)[0] - 24 * mm
    if result.metrics:
        data = [[p("Metric", head), p("Value", head), p("Basis", head), p("Note", head)]]
        for m in result.metrics:
            label = m.label + (" (estimate)" if m.estimate else "")
            data.append(
                [
                    p(label, cell),
                    p(m.value if m.value is not None else "-", cell),
                    p(m.basis or "", cell),
                    p(m.note or "", cell),
                ]
            )
        story.append(_pdf_table(data, [width * f for f in (0.32, 0.14, 0.24, 0.30)]))
        story.append(Spacer(1, 4 * mm))
    for t in result.tables:
        story.append(p(t.title, h2))
        data = [[p(c.label, head) for c in t.columns]]
        for row in t.rows:
            data.append(
                [p(row.get(c.key) if row.get(c.key) is not None else "", cell) for c in t.columns]
            )
        if len(data) == 1:
            data.append([p("No data", cell)] + [p("", cell)] * (len(t.columns) - 1))
        story.append(_pdf_table(data, [width / len(t.columns)] * len(t.columns)))
        story.append(Spacer(1, 4 * mm))
    if result.completeness:
        story.append(p("Notes on completeness", h2))
        for c in result.completeness:
            story.append(p(("Warning: " if c.severity == "warning" else "") + c.message, cell))
        story.append(Spacer(1, 3 * mm))
    story.append(p("Definitions", h2))
    for d in result.definitions:
        story.append(
            p(
                f"{d.label}: {d.formula}. Source: {d.source}. Date: {d.date_rule}. Limits: {d.limitations}",
                small,
            )
        )
    doc.build(story)
    return out.getvalue()


def _pdf_table(data: list[list[Paragraph]], widths: list[float]) -> PdfTable:
    table = PdfTable(data, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e8e8")),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#999999")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table
