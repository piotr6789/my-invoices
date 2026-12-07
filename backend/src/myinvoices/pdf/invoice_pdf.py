"""Invoice PDF in a clean layout carrying the same information as the inFakt e-invoice.

Content (in order): header with number and dates, seller and buyer, payment details, the lines
table, totals overall and per VAT rate, amount due and in words, signature boxes. If the invoice
has a KSeF number it is printed; a QR code is drawn only when the caller passes the verification
payload (built in the KSeF phase, never invented here).
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import font_roboto
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from myinvoices.domain.invoice import Invoice
from myinvoices.web.formatting import format_date, format_money, format_number

FONT = "Roboto"
FONT_BOLD = "Roboto-Bold"
INK = colors.HexColor("#12253B")
MUTED = colors.HexColor("#5B6F88")
ACCENT = colors.HexColor("#2563A8")
SOFT = colors.HexColor("#E9F2FC")
RULE = colors.HexColor("#C9D8EA")

_fonts_ready = False


def _register_fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    files = Path(font_roboto.__file__).parent / "files"
    pdfmetrics.registerFont(TTFont(FONT, str(files / "Roboto-Regular.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_BOLD, str(files / "Roboto-Bold.ttf")))
    pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=FONT_BOLD)
    _fonts_ready = True


def _style(name: str, size: float = 9, bold: bool = False, **kwargs: object) -> ParagraphStyle:
    return ParagraphStyle(
        name,
        fontName=FONT_BOLD if bold else FONT,
        fontSize=size,
        leading=size * 1.35,
        textColor=kwargs.pop("color", INK),
        **kwargs,
    )


def _money(value: object) -> str:
    return format_money(value)  # type: ignore[arg-type]


def _text(value: str) -> str:
    """Escape text for ReportLab's mini-markup."""
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class _Qr(Flowable):
    """A square QR code of the given payload."""

    def __init__(self, payload: str, size: float) -> None:
        super().__init__()
        self.payload, self.size = payload, size
        self.width = self.height = size

    def draw(self) -> None:
        widget = QrCodeWidget(self.payload)
        x0, y0, x1, y1 = widget.getBounds()
        drawing = Drawing(self.size, self.size)
        drawing.transform = (self.size / (x1 - x0), 0, 0, self.size / (y1 - y0), 0, 0)
        drawing.add(widget)
        renderPDF.draw(drawing, self.canv, 0, 0)


def _party(title: str, name: str, address: str, tax_line: str) -> list[Paragraph]:
    return [
        Paragraph(title.upper(), _style("pl", 7, True, color=MUTED)),
        Paragraph(_text(name), _style("pn", 10, True)),
        Paragraph(_text(address), _style("pa", 9)),
        Paragraph(_text(tax_line), _style("pt", 9, color=MUTED)),
    ]


def _footer(canvas: Any, doc: Any) -> None:
    canvas.saveState()
    canvas.setFont(FONT, 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 10 * mm, "Wygenerowano w MyInvoices")
    canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Strona {doc.page}")
    canvas.restoreState()


def render_invoice_pdf(invoice: Invoice, *, qr_payload: str | None = None) -> bytes:
    """Render an issued invoice; raises ``ValueError`` for drafts (they have no number yet)."""
    if not invoice.is_issued or invoice.number is None:
        raise ValueError("only an issued invoice can be rendered to PDF")
    _register_fonts()
    totals = invoice.totals
    seller = invoice.seller
    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=18 * mm,
        title=f"Faktura {invoice.number}",
        author=seller.name if seller else "",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="body", leftPadding=0,
                  rightPadding=0, topPadding=0, bottomPadding=0)  # fmt: skip
    doc.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=_footer)])
    width = doc.width
    story: list[Flowable] = []

    # -- header ----------------------------------------------------------------------------------
    title = [
        Paragraph(
            "FAKTURA KORYGUJĄCA" if invoice.correction else "FAKTURA",
            _style("t1", 9, True, color=ACCENT),
        ),
        Paragraph(f"Nr {_text(str(invoice.number))}", _style("t2", 20, True)),
    ]
    if invoice.correction:
        fix = invoice.correction
        title.append(
            Paragraph(
                f"Do faktury {_text(fix.original_number)} z {format_date(fix.original_issue_date)}"
                + (f" (KSeF {_text(fix.original_ksef_number)})" if fix.original_ksef_number else "")
                + f"<br/>Przyczyna: {_text(fix.reason)}",
                _style("t4", 8, color=MUTED),
            )
        )
    if invoice.ksef_number:
        title.append(
            Paragraph(f"Nr KSeF: {_text(invoice.ksef_number)}", _style("t3", 8, color=MUTED))
        )
    dates = [
        Paragraph("Data wystawienia", _style("d1", 7, True, color=MUTED)),
        Paragraph(format_date(invoice.issue_date), _style("d2", 10, True)),
        Paragraph("Data sprzedaży", _style("d3", 7, True, color=MUTED)),
        Paragraph(format_date(invoice.sale_date), _style("d4", 10, True)),
    ]
    header_cells: list[list[object]] = [[title, dates]]
    col_widths = [width * 0.62, width * 0.38]
    if qr_payload:
        header_cells = [[title, dates, _Qr(qr_payload, 26 * mm)]]
        col_widths = [width * 0.5, width * 0.28, width * 0.22]
    header = Table(header_cells, colWidths=col_widths)
    header.setStyle(
        TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)])
    )
    story += [header, Spacer(1, 6 * mm)]

    # -- parties and payment ---------------------------------------------------------------------
    seller_cell = (
        _party(
            "Sprzedawca",
            seller.name,
            seller.address,
            f"NIP {seller.nip}" + (f" · tel. {seller.phone}" if seller.phone else ""),
        )
        if seller
        else [Paragraph("SPRZEDAWCA: brak danych", _style("ps", 9, color=MUTED))]
    )
    buyer = invoice.contractor
    buyer_cell = _party("Nabywca", buyer.name, buyer.address, f"NIP {buyer.nip}")
    parties = Table([[seller_cell, buyer_cell]], colWidths=[width / 2, width / 2])
    parties.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOX", (0, 0), (0, 0), 0.6, RULE),
                ("BOX", (1, 0), (1, 0), 0.6, RULE),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story += [parties, Spacer(1, 4 * mm)]

    payment_lines = [
        "<b>Sposób płatności:</b> Przelew · "
        f"<b>Termin płatności:</b> {format_date(invoice.due_date)}"
    ]
    if seller:
        bank = _text(seller.bank_name) + (f" · SWIFT {_text(seller.swift)}" if seller.swift else "")
        payment_lines.append(f"<b>Bank:</b> {bank}")
        payment_lines.append(f"<b>Numer konta:</b> {_text(seller.bank_account)}")
    payment = Table([[Paragraph("<br/>".join(payment_lines), _style("pay", 9))]], colWidths=[width])
    payment.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SOFT),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story += [payment, Spacer(1, 6 * mm)]

    # -- lines -----------------------------------------------------------------------------------
    head = [
        "Lp.",
        "Nazwa",
        "Ilość",
        "Jm",
        "Cena netto",
        "Wartość netto",
        "VAT",
        "Kwota VAT",
        "Brutto",
    ]
    head_style = _style("th", 7.5, True, color=MUTED)
    right = _style("tr", 8.5, alignment=2)
    head_right = _style("thr", 7.5, True, color=MUTED, alignment=2)
    numeric = {2, 4, 5, 7, 8}
    rows: list[list[object]] = [
        [Paragraph(h, head_right if i in numeric else head_style) for i, h in enumerate(head)]
    ]
    listed = [(i, ln, "") for i, ln in enumerate(invoice.lines, start=1)]
    if invoice.correction:
        listed = [
            (i, ln, "Przed korektą: ") for i, ln in enumerate(invoice.correction.before, start=1)
        ] + [(i, ln, "Po korekcie: ") for i, ln in enumerate(invoice.lines, start=1)]
    for index, line, state in listed:
        quantity = line.quantity
        rows.append(
            [
                Paragraph(str(index), _style("tl", 8.5)),
                Paragraph(state + _text(line.name), _style("tn", 8.5)),
                Paragraph(
                    format_number(quantity, 0 if quantity == quantity.to_integral_value() else 2),
                    right,
                ),
                Paragraph(_text(line.unit), _style("tu", 8.5)),
                Paragraph(format_number(line.unit_net.amount), right),
                Paragraph(format_number(line.net.amount), right),
                Paragraph(_text(line.vat_rate.label), _style("tv", 8.5, alignment=1)),
                Paragraph(format_number(line.vat.amount), right),
                Paragraph(format_number(line.gross.amount), right),
            ]
        )
    fixed = [8 * mm, 12 * mm, 10 * mm, 20 * mm, 22 * mm, 12 * mm, 17 * mm, 22 * mm]
    name_width = width - sum(fixed)
    table_widths = [fixed[0], name_width, *fixed[1:]]
    lines_table = Table(rows, colWidths=table_widths, repeatRows=1)
    lines_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, ACCENT),
                ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story += [lines_table, Spacer(1, 4 * mm)]

    # -- totals ----------------------------------------------------------------------------------
    label = _style("sl", 8.5, color=MUTED)
    amount = _style("sa", 8.5, alignment=2)
    summary_rows: list[list[object]] = [
        [
            Paragraph("", label),
            Paragraph("Netto", label),
            Paragraph("VAT", label),
            Paragraph("Brutto", label),
        ]
    ]
    for item in totals.by_rate:
        summary_rows.append(
            [
                Paragraph(f"W tym {_text(item.vat_rate.label)}", label),
                Paragraph(format_number(item.net.amount), amount),
                Paragraph(format_number(item.vat.amount), amount),
                Paragraph(format_number(item.gross.amount), amount),
            ]
        )
    summary_rows.append(
        [
            Paragraph("Razem", _style("sr", 9, True)),
            Paragraph(format_number(totals.net.amount), _style("sn", 9, True, alignment=2)),
            Paragraph(format_number(totals.vat.amount), _style("sv", 9, True, alignment=2)),
            Paragraph(format_number(totals.gross.amount), _style("sg", 9, True, alignment=2)),
        ]
    )
    summary = Table(summary_rows, colWidths=[28 * mm, 28 * mm, 24 * mm, 28 * mm], hAlign="RIGHT")
    summary.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, -1), (-1, -1), 0.8, ACCENT),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    due = Table(
        [
            [
                Paragraph(
                    "Różnica do zapłaty" if invoice.correction else "Razem do zapłaty",
                    _style("du1", 9, color=MUTED),
                ),
                Paragraph(_money(totals.gross), _style("du2", 15, True, alignment=2)),
            ]
        ],
        colWidths=[width * 0.4, width * 0.6],
    )
    due.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SOFT),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    zero = format_money(totals.gross - totals.gross)
    paid = Paragraph(
        f"Zapłacono: {zero} · Pozostało do zapłaty: {_money(totals.gross)}",
        _style("paid", 8.5, color=MUTED),
    )
    words = Paragraph(f"Słownie: {_text(invoice.total_in_words)}", _style("words", 9))
    story.append(
        KeepTogether(
            [summary, Spacer(1, 3 * mm), due, Spacer(1, 2 * mm), paid, Spacer(1, 3 * mm), words]
        )
    )

    # -- signatures ------------------------------------------------------------------------------
    sign_style = _style("sig", 7.5, color=MUTED, alignment=1)
    signatures = Table(
        [
            ["", ""],
            [
                Paragraph(
                    "imię, nazwisko i podpis osoby upoważnionej do odbioru dokumentu", sign_style
                ),
                Paragraph(
                    "imię, nazwisko i podpis osoby upoważnionej do wystawienia dokumentu",
                    sign_style,
                ),
            ],
        ],
        colWidths=[width / 2 - 6 * mm, width / 2 - 6 * mm],
        rowHeights=[18 * mm, None],
        hAlign="CENTER",
    )
    signatures.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 0.5, RULE),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story += [Spacer(1, 14 * mm), KeepTogether([signatures])]

    doc.build(story)
    return buffer.getvalue()
