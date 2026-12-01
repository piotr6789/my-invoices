"""Data for the /design component gallery: sample content and the live list of color tokens."""

import math
import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from myinvoices.domain.money import Currency, Money
from myinvoices.web.formatting import format_date, format_money

COLOR_TOKEN = re.compile(r"--([\w-]+):\s*light-dark\(\s*#[0-9A-Fa-f]{6}")

PERIODS = (("3M", "3M"), ("6M", "6M"), ("12M", "Rok"))

# Generic sample invoices (not real data).
SAMPLE_INVOICES = (
    {
        "number": "1/10/2026",
        "buyer": "Acme Sp. z o.o.",
        "gross": Money.of("30897.60", Currency.PLN),
        "change": Decimal("9.10"),
    },
    {
        "number": "1/09/2026",
        "buyer": "Acme Sp. z o.o.",
        "gross": Money.of("27240.00", Currency.PLN),
        "change": Decimal("-4.44"),
    },
    {
        "number": "2/09/2026",
        "buyer": "Globex S.A.",
        "gross": Money.of("3936.00", Currency.PLN),
        "change": Decimal("0"),
    },
)


def color_token_names(tokens_css: Path) -> list[str]:
    """All color tokens defined with light-dark(), in file order (so the gallery never drifts)."""
    return COLOR_TOKEN.findall(tokens_css.read_text(encoding="utf-8"))


DONUT_LABELS = ("Na rękę", "Ryczałt", "ZUS", "VAT-7", "Koszty")
DONUT_VALUES = (Decimal("46.2"), Decimal("12.0"), Decimal("9.5"), Decimal("20.3"), Decimal("12.0"))
DONUT_TONES = (1, 2, 3, 4, 6)
MONTHS = ("sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru")
BARS = tuple(Decimal(v) for v in (21, 24, 27, 22, 26, 25, 23, 0, 27, 31, 26, 0))


def sample_value_series(
    points: int = 60, start: date = date(2026, 10, 1)
) -> tuple[list[str], list[Decimal], list[str]]:
    """Deterministic, gently rising series with a wave: (date labels, values, formatted values)."""
    labels, values, texts = [], [], []
    for i in range(points):
        value = Decimal(20_000 + i * 150) + Decimal(round(1_800 * math.sin(i / 5)))
        labels.append(format_date(start + timedelta(days=i)))
        values.append(value)
        texts.append(format_money(Money(value, Currency.PLN)))
    return labels, values, texts
