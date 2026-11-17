"""Invoice / job card PDF, laid out after the salon's own job card (the owner confirmed the photograph as the reference).

Layout, top to bottom: serial number and date; client information (full name, customer status, contact details,
service requested, technician assigned); one table (Sl. No, Service, Provider, ST, ET, Amount, Cash, GPay, Card,
Sale) whose footer carries the totals and what was received per method; Service Total, Sales Total and the GST
that is already inside the prices; Client Feedback, Client Source, Product Purchased; seller block with the
branch's own GST registration (or "not configured").

Deliberately NOT here: the third-party logo/branding (no permission yet) and the two health questions
(skin sensitivity, surgeries/medical conditions), which are sensitive data needing their own approved feature.
Nothing is invented: a missing GST number is stated, never filled in.
"""

from datetime import datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.schemas.billing import InvoiceRead

# The standard PDF fonts have no rupee sign, so the invoice embeds DejaVu Sans (Bitstream Vera licence,
# redistributable; see app/assets/fonts/LICENSE_DEJAVU.txt). It is bundled so output never depends on the host.
CURRENCY = "₹"
FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
FONT = "DejaVuSans"
FONT_BOLD = "DejaVuSans-Bold"
METHOD_LABEL = {"cash": "Cash", "upi": "GPay", "card": "Card"}  # the form's "GPay" column is UPI


def _register_fonts() -> None:
    registered = pdfmetrics.getRegisteredFontNames()
    if FONT not in registered:
        pdfmetrics.registerFont(TTFont(FONT, str(FONT_DIR / "DejaVuSans.ttf")))
    if FONT_BOLD not in registered:
        pdfmetrics.registerFont(TTFont(FONT_BOLD, str(FONT_DIR / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFontFamily(
        FONT, normal=FONT, bold=FONT_BOLD, italic=FONT, boldItalic=FONT_BOLD
    )


def _m(value: Decimal | None) -> str:
    return f"{Decimal(value or 0):,.2f}"


def _when(value: datetime | None, tz: ZoneInfo | None) -> str:
    if value is None:
        return ""
    local = value.astimezone(tz) if tz else value
    return local.strftime("%d-%m-%Y %H:%M")


def _time(value: datetime | None, tz: ZoneInfo | None) -> str:
    if value is None:
        return ""
    return (value.astimezone(tz) if tz else value).strftime("%H:%M")


def _p(text: Any, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(str(text or "")), style)


def render_invoice_pdf(invoice: InvoiceRead) -> bytes:
    seller: dict[str, Any] = invoice.seller
    buyer: dict[str, Any] = invoice.customer
    tz = ZoneInfo(seller["timezone"]) if seller.get("timezone") else None
    _register_fonts()
    base = ParagraphStyle("base", parent=getSampleStyleSheet()["Normal"], fontName=FONT)
    small = ParagraphStyle("small", parent=base, fontSize=7, leading=9)
    body = ParagraphStyle("body", parent=base, fontSize=8, leading=10)
    bold = ParagraphStyle("bold", parent=body, fontName=FONT_BOLD)
    title = ParagraphStyle("title", parent=base, fontName=FONT_BOLD, fontSize=15, leading=19)
    right = ParagraphStyle("right", parent=body, alignment=2)
    right_bold = ParagraphStyle("rightbold", parent=right, fontName=FONT_BOLD)
    num = ParagraphStyle("num", parent=right, fontSize=7)  # table money cells: room for 200,000.00
    num_bold = ParagraphStyle("numbold", parent=num, fontName=FONT_BOLD)

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=f"Invoice {invoice.invoice_number}",
        author="SalonOS",
        pageCompression=0,
    )
    story: list[Any] = []

    # ---- header: seller (only what is configured) + serial number and date
    name = seller.get("legal_name") or seller.get("branch_name") or ""
    seller_lines = [name]
    if seller.get("legal_name") and seller.get("branch_name"):
        seller_lines.append(f"Branch: {seller['branch_name']}")
    address = ", ".join(
        x for x in (seller.get("address"), seller.get("city"), seller.get("state")) if x
    )
    if address:
        seller_lines.append(address)
    seller_lines.append(
        f"GST registration: {seller['gst_registration_number']}"
        if seller.get("gst_registration_number")
        else "GST registration: not configured"
    )
    head = Table(
        [
            [
                [_p(seller_lines[0], title)] + [_p(line, body) for line in seller_lines[1:]],
                [
                    _p(
                        "JOB CARD / INVOICE",
                        ParagraphStyle("h", parent=title, fontSize=12, alignment=2),
                    ),
                    _p(f"Date: {_when(invoice.issued_at, tz)}", right),
                    _p("CANCELLED" if invoice.status == "cancelled" else "", right_bold),
                ],
            ]
        ],
        colWidths=[120 * mm, 70 * mm],
    )
    head.setStyle(
        TableStyle(
            [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black)]
        )
    )
    story += [head, Spacer(1, 3 * mm)]

    # ---- client information (the form's block, in the form's order)
    providers = sorted({ln.staff_name for ln in invoice.lines if ln.staff_name})
    service_names = [ln.description for ln in invoice.lines if ln.line_type != "product"]
    if invoice.kind == "membership":
        requested = "Membership card"
    else:
        requested = ", ".join(service_names[:3]) + (
            f" and {len(service_names) - 3} more (see table)" if len(service_names) > 3 else ""
        )
    info = [
        ("Full Name", buyer.get("full_name")),
        ("Customer Status", "Member" if invoice.member_pricing_applied else "Regular"),
        ("Contact Details", buyer.get("phone")),
        ("Service Requested", requested),
        ("Technician Assigned", ", ".join(providers)),
    ]
    info_table = Table(
        [[_p(k, bold), _p(f": {v or ''}", body)] for k, v in info], colWidths=[38 * mm, 152 * mm]
    )
    info_table.setStyle(
        TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)])
    )
    # On the paper card "Serial No." is the first line of the left-hand label column, above "Client Information".
    serial = Table(
        [[_p("Serial No.", bold), _p(f": {invoice.invoice_number}", bold)]],
        colWidths=[38 * mm, 152 * mm],
    )
    story += [serial, _p("Client Information", bold), info_table, Spacer(1, 3 * mm)]

    # ---- the table: Sl. No, Service, Provider, ST, ET (+ Amount) | Cash, GPay, Card | Sale
    cols = ("Sl. No", "Service", "Provider", "ST", "ET", "Amount", "Cash", "GPay", "Card", "Sale")
    rows: list[list[Any]] = [[_p(h, bold if i < 5 else right_bold) for i, h in enumerate(cols)]]
    for number, ln in enumerate(invoice.lines, start=1):
        is_product = ln.line_type == "product"
        detail = ""
        if ln.quantity > 1 or ln.discount_amount:
            detail = f"{ln.quantity} x {CURRENCY} {_m(ln.unit_price)}"
            if ln.discount_amount:
                detail += f", discount {CURRENCY} {_m(ln.discount_amount)}"
        label = f"Product: {ln.description}" if is_product else ln.description
        rows.append(
            [
                _p(number, body),
                [_p(label, body)] + ([_p(detail, small)] if detail else []),
                _p(ln.staff_name or "", body),
                _p(_time(ln.service_started_at, tz), body),
                _p(_time(ln.service_ended_at, tz), body),
                _p("" if is_product else _m(ln.net_amount), num),
                "",
                "",
                "",
                _p(_m(ln.net_amount) if is_product else "", num),
            ]
        )
        if ln.discount_amount:
            reason = f"Discount reason: {ln.discount_reason} ({ln.discount_by_name or 'staff'})"
            rows.append(["", _p(reason, small), *[""] * 8])
        if ln.pricing_note:
            rows.append(["", _p(f"Note: {ln.pricing_note}", small), *[""] * 8])
    received = {m: Decimal(0) for m in METHOD_LABEL}
    refunded = {m: Decimal(0) for m in METHOD_LABEL}
    for pay in invoice.payments:
        (received if pay.kind == "payment" else refunded)[pay.method] += pay.amount
    service_total = Decimal(invoice.service_total)
    sales_total = Decimal(invoice.sales_total)
    footer_start = len(rows)
    rows.append(
        [
            "",
            _p("Total", bold),
            "",
            "",
            "",
            _p(_m(service_total), num_bold),
            "",
            "",
            "",
            _p(_m(sales_total), num_bold),
        ]
    )

    def by_method(label: str, amounts: dict[str, Decimal]) -> list[Any]:
        cells = [_p(_m(amounts[m]) if amounts[m] else "", num) for m in ("cash", "upi", "card")]
        return ["", _p(label, bold), "", "", "", "", *cells, ""]

    rows.append(by_method("Received", received))
    if any(refunded.values()):
        rows.append(by_method("Refunded", refunded))
    table = Table(
        rows,
        colWidths=[
            11 * mm,
            31 * mm,
            20 * mm,
            13 * mm,
            13 * mm,
            22 * mm,
            20 * mm,
            20 * mm,
            20 * mm,
            20 * mm,
        ],
        repeatRows=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                ("BACKGROUND", (0, footer_start), (-1, -1), colors.whitesmoke),
                ("LINEABOVE", (0, footer_start), (-1, footer_start), 0.9, colors.black),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story += [table, Spacer(1, 3 * mm)]

    # ---- totals: Service Total + Sales Total = Total; GST is already inside the prices
    no_gst = invoice.tax_treatment == "not_applied"
    totals: list[list[str]] = [
        ["Service Total", f"{CURRENCY} {_m(service_total)}"],
        ["Sales Total", f"{CURRENCY} {_m(sales_total)}"],
        ["Total (final amount payable)", f"{CURRENCY} {_m(invoice.total)}"],
    ]
    if no_gst:
        totals.append(["GST", "Not applied to this item"])
    else:
        totals.append(
            [
                f"of which taxable value (GST {invoice.tax_rate_percent}% is included in the prices)",
                f"{CURRENCY} {_m(invoice.taxable_total)}",
            ]
        )
        totals.append(["of which GST included", f"{CURRENCY} {_m(invoice.tax_total)}"])
    if invoice.discount_total:
        totals.append(
            ["Discount already deducted above", f"{CURRENCY} {_m(invoice.discount_total)}"]
        )
    totals.append(["Balance due", f"{CURRENCY} {_m(invoice.balance_due)}"])

    def strong(label: str) -> bool:
        return label.startswith(("Total", "Balance"))

    t2 = Table(
        [
            [_p(a, bold if strong(a) else body), _p(b, right_bold if strong(a) else right)]
            for a, b in totals
        ],
        colWidths=[140 * mm, 50 * mm],
    )
    t2.setStyle(TableStyle([("LINEABOVE", (0, 2), (-1, 2), 0.8, colors.black)]))
    story += [t2, Spacer(1, 3 * mm)]

    # ---- the form's remaining fields
    purchased = ", ".join(
        f"{ln.description} x {ln.quantity}" for ln in invoice.lines if ln.line_type == "product"
    )
    extra = Table(
        [
            [_p("Client Feedback", bold), _p(f": {invoice.client_feedback or ''}", body)],
            [_p("Client Source", bold), _p(f": {invoice.client_source or ''}", body)],
            [_p("Product Purchased", bold), _p(f": {purchased}", body)],
        ],
        colWidths=[38 * mm, 152 * mm],
    )
    extra.setStyle(
        TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)])
    )
    story += [extra]

    story.append(Spacer(1, 2 * mm))
    if invoice.status == "cancelled":
        story.append(
            _p(
                f"Cancelled {_when(invoice.cancelled_at, tz)}. Reason: {invoice.cancel_reason}",
                bold,
            )
        )
    if invoice.note:
        story.append(_p(f"Note: {invoice.note}", body))
    story += [
        Spacer(1, 3 * mm),
        _p(
            f"Issued by {invoice.issued_by_name or 'staff'}. Amounts are in Indian rupees; GPay means UPI"
            + ("." if no_gst else "; prices include GST (GST is not added on top)."),
            small,
        ),
    ]
    doc.build(story)
    return buffer.getvalue()
