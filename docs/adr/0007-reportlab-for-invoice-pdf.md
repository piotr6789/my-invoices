# ADR-0007: ReportLab for invoice PDFs

- Status: accepted (2026-12-01)

## Context
Issued invoices must be downloadable as PDF with the same information as inFakt's e-invoice, in a
cleaner own design. The app runs on a Windows dev machine and in a slim Linux container.

## Decision
Render PDFs with **ReportLab** (pure Python, platypus layout) and embed **Roboto** (Apache 2.0, from
the `font-roboto` package) for Polish letters. `render_invoice_pdf(invoice, qr_payload=None)` is a
pure function of an issued invoice; a draft cannot be rendered. The KSeF number is printed when
present; the QR code is drawn only when the caller supplies the verification payload (built in the
KSeF phase, never invented).

## Alternatives considered
- WeasyPrint (HTML/CSS to PDF): nicer layout authoring but needs Pango/GTK system libraries, painful
  on Windows and a heavier Docker image.
- Headless browser printing: heavy and fragile for a background service.

## Consequences
The layout is code, not CSS; tests extract the PDF text with `pypdf` and assert every element and
amount. ReportLab ships no type hints, so `mypy` ignores its stubs for the `pdf` package only.
