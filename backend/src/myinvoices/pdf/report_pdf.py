"""Yearly summary as a PDF: the same figures as the reports screen, one page, print-friendly."""

from __future__ import annotations

from io import BytesIO

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from myinvoices.domain.period import MONTH_NAMES_PL
from myinvoices.pdf.invoice_pdf import (
    ACCENT,
    FONT,
    FONT_BOLD,
    MUTED,
    RULE,
    SOFT,
    _footer,
    _money,
    _register_fonts,
    _style,
    _text,
)
from myinvoices.services.reports import YearReport

HEADERS = ("Miesiąc", "Przychód", "Koszty", "Ryczałt", "ZUS", "VAT-7", "Na rękę", "Stan")
NOTE = (
    "Zestawienie szacunkowe do własnej kontroli, nie deklaracja podatkowa. Wiersze ze stanem "
    "„szacunek” pochodzą z niezaksięgowanych miesięcy. VAT-7 jest tylko przechodni "
    "i nie wchodzi do kwoty „na rękę”."
)


def render_year_report_pdf(report: YearReport) -> bytes:
    _register_fonts()
    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=18 * mm,
        title=f"Raport roczny {report.year}",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="body", leftPadding=0,
                  rightPadding=0, topPadding=0, bottomPadding=0)  # fmt: skip
    doc.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=_footer)])

    rows: list[list[str]] = [list(HEADERS)]
    for m in report.months:
        rows.append(
            [
                MONTH_NAMES_PL[m.period.month - 1].capitalize(),
                _money(m.revenue),
                _money(m.costs_total),
                _money(m.income_tax),
                _money(m.zus),
                _money(m.vat7),
                _money(m.profit),
                "szacunek"
                if m.estimated and m.has_data
                else (m.status.value if m.has_data else "-"),
            ]
        )
    t = report.totals
    rows.append(
        [
            "Razem",
            _money(t.revenue),
            _money(t.costs_total),
            _money(t.income_tax),
            _money(t.zus),
            _money(t.vat7),
            _money(t.profit),
            "",
        ]
    )
    table = Table(
        rows, colWidths=[doc.width * w for w in (0.16, 0.13, 0.13, 0.12, 0.12, 0.12, 0.13, 0.09)]
    )
    table.setStyle(
        TableStyle(
            [
                ("FONT", (0, 0), (-1, -1), FONT, 9),
                ("FONT", (0, 0), (-1, 0), FONT_BOLD, 8.5),
                ("FONT", (0, -1), (-1, -1), FONT_BOLD, 9),
                ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                ("TEXTCOLOR", (0, 0), (-1, 0), ACCENT),
                ("TEXTCOLOR", (-1, 1), (-1, -1), MUTED),
                ("ALIGN", (1, 0), (-2, -1), "RIGHT"),
                ("LINEBELOW", (0, 0), (-1, -2), 0.4, RULE),
                ("LINEABOVE", (0, -1), (-1, -1), 0.8, ACCENT),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story: list[Flowable] = [
        Paragraph(f"Raport roczny {report.year}", _style("t", 16, True)),
        Paragraph("Przychody, koszty, podatki i składki", _style("s", 9, color=MUTED)),
        Spacer(1, 6 * mm),
        table,
        Spacer(1, 5 * mm),
        Paragraph(_text(NOTE), _style("n", 8, color=MUTED)),
    ]
    doc.build(story)
    return buffer.getvalue()
