"""Synthetic data for the clickable prototype (roadmap Phase 1).

Everything here is invented: generic company names, round figures, sample tax conditions. It
exists so the UI can be judged with realistic numbers before the real domain model (Phase 2) and
persistence (Phase 3) replace it. All arithmetic is ``Decimal`` and internally consistent
(gross = net + VAT, splits add up to the total), which the tests verify.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from myinvoices.domain.invoice import InvoiceLine, compute_totals
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.vat import VAT_0, VAT_5, VAT_8, VAT_23, VatRate

TODAY = date(2026, 12, 1)  # the prototype's "now": November 2026 is the month being closed
YEAR = 2026
CURRENT_MONTH = 11

# Sample conditions, NOT the owner's real ones (see docs/03-calculations.md once it exists).
RYCZALT_RATE = Decimal("12")
ZUS_MONTHLY = Decimal("2400.00")

MONTH_NAMES = (
    "styczeń",
    "luty",
    "marzec",
    "kwiecień",
    "maj",
    "czerwiec",
    "lipiec",
    "sierpień",
    "wrzesień",
    "październik",
    "listopad",
    "grudzień",
)
MONTH_SHORT = ("sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru")

BUYERS = ("Acme Sp. z o.o.", "Globex S.A.")

DASHBOARD_PERIODS = (("3M", "3M"), ("6M", "6M"), ("12M", "Rok"))
DEFAULT_PERIOD = "6M"
PERIOD_MONTHS = {"3M": 3, "6M": 6, "12M": 11}  # the year has 11 closed months at TODAY

INVOICE_FILTERS = (
    ("all", "Wszystkie"),
    ("draft", "Szkice"),
    ("sent", "Wysłane"),
    ("paid", "Opłacone"),
)
COST_FILTERS = (("all", "Wszystkie"), ("open", "Nieuwzględnione"))
REPORT_VIEWS = (("year", "Rok"), ("month", "Miesiąc"))

MONTH_STATES = ("open", "complete", "booked", "stale")
DEFAULT_MONTH_STATE = "complete"

VAT_OPTIONS: dict[str, VatRate] = {
    "23%": VAT_23,
    "8%": VAT_8,
    "5%": VAT_5,
    "0%": VAT_0,
    "zw": VatRate("zw", Decimal(0)),
}


def pln(value: Decimal | int | str) -> Money:
    return Money.of(value, Currency.PLN)


# ---- Data classes ------------------------------------------------------------------------------


@dataclass(frozen=True)
class InvoiceRow:
    number: str
    buyer: str
    issued: date
    due: date
    net: Money
    vat: Money
    status: str  # draft | sent | paid
    ksef_ref: str | None

    @property
    def gross(self) -> Money:
        return self.net + self.vat


@dataclass(frozen=True)
class CostRow:
    seller: str
    number: str
    issued: date
    net: Money
    vat: Money
    included: bool
    fetched_late: bool = False

    @property
    def gross(self) -> Money:
        return self.net + self.vat


@dataclass(frozen=True)
class Obligation:
    key: str
    title: str
    kind: str
    amount: Money
    due: date
    account: str

    @property
    def days_left(self) -> int:
        return (self.due - TODAY).days


@dataclass
class MonthData:
    month: int
    invoices: list[InvoiceRow] = field(default_factory=list)
    costs: list[CostRow] = field(default_factory=list)

    @property
    def label(self) -> str:
        return MONTH_NAMES[self.month - 1]

    @property
    def title(self) -> str:
        return f"{self.label.capitalize()} {YEAR}"

    def _sum(self, items: list[Money]) -> Money:
        return Money.sum(items, Currency.PLN)

    @property
    def revenue(self) -> Money:
        return self._sum([i.net for i in self.invoices if i.status != "draft"])

    @property
    def vat_out(self) -> Money:
        return self._sum([i.vat for i in self.invoices if i.status != "draft"])

    @property
    def costs_net(self) -> Money:
        return self._sum([c.net for c in self.costs])

    @property
    def vat_in(self) -> Money:
        return self._sum([c.vat for c in self.costs])

    @property
    def ryczalt(self) -> Money:
        return (self.revenue * RYCZALT_RATE / Decimal(100)).rounded(2)

    @property
    def zus(self) -> Money:
        return pln(ZUS_MONTHLY)

    @property
    def vat7(self) -> Money:
        return self.vat_out - self.vat_in

    @property
    def profit(self) -> Money:
        """Informational profit: revenue minus costs minus income tax and ZUS (not VAT)."""
        return self.revenue - self.costs_net - self.ryczalt - self.zus

    @property
    def gross_receipts(self) -> Money:
        return self.revenue + self.vat_out


# ---- Generation --------------------------------------------------------------------------------


def _account(seed: int) -> str:
    """A clearly fake 26-digit account number, built at runtime (never stored as a literal)."""
    digits = f"{seed:026d}"
    return f"{digits[:2]} " + " ".join(digits[i : i + 4] for i in range(2, 26, 4))


def _ksef_ref(day: date, seq: int) -> str:
    return f"{'0' * 10}-{day:%Y%m%d}-{seq:012X}-00"


def _last_day(month: int) -> date:
    return date(YEAR, month, calendar.monthrange(YEAR, month)[1])


def _vat(net: Money) -> Money:
    return VAT_23.on(net)


def _build_month(month: int) -> MonthData:
    data = MonthData(month)
    issued = _last_day(month)
    hours = 152 + (month * 13) % 28
    net = pln(hours * 130)
    if month % 2 == 1:
        net = net + pln("3500")
    status = "paid" if month <= 9 else "sent"
    data.invoices.append(
        InvoiceRow(
            f"1/{month:02d}/{YEAR}",
            BUYERS[0],
            issued,
            issued + timedelta(days=14),
            net,
            _vat(net),
            status,
            _ksef_ref(issued, month * 2),
        )
    )
    if month % 3 == 0 and month < CURRENT_MONTH:
        second = pln(20 * 160)
        data.invoices.append(
            InvoiceRow(
                f"2/{month:02d}/{YEAR}",
                BUYERS[1],
                issued,
                issued + timedelta(days=14),
                second,
                _vat(second),
                "paid" if month <= 9 else "sent",
                _ksef_ref(issued, month * 2 + 1),
            )
        )
    costs = [
        ("Telekom Demo S.A.", pln("89.00"), 3),
        ("Cloud Demo Sp. z o.o.", pln(180 + month * 7), 9),
    ]
    if month in (4, 9):
        costs.append(("Sprzęt Demo Sp. z o.o.", pln("4200.00"), 15))
    for index, (seller, cost_net, day) in enumerate(costs, start=1):
        issued_on = date(YEAR, month, day)
        data.costs.append(
            CostRow(
                seller, f"FV/{month:02d}/{index:03d}", issued_on, cost_net, _vat(cost_net), True
            )
        )
    return data


def build_year() -> list[MonthData]:
    """Closed months January to November (the prototype's 'today' is 1 December)."""
    return [_build_month(m) for m in range(1, CURRENT_MONTH + 1)]


def late_cost_invoice() -> CostRow:
    """The invoice that arrives from KSeF after November was booked (re-booking demo)."""
    net = pln("400.00")
    return CostRow(
        "Szkolenia Demo Sp. z o.o.", "FV/11/900", date(YEAR, 11, 27), net, _vat(net), False, True
    )


def obligations_for(data: MonthData, extra_cost: CostRow | None = None) -> list[Obligation]:
    """ZUS, lump-sum income tax and VAT-7 for a month, due in the following month (sample rules)."""
    vat7 = data.vat7 - (extra_cost.vat if extra_cost else Money.zero(Currency.PLN))
    nxt_month, nxt_year = (data.month + 1, YEAR) if data.month < 12 else (1, YEAR + 1)
    return [
        Obligation(
            "zus", "ZUS", "Składki ZUS", data.zus, date(nxt_year, nxt_month, 20), _account(11)
        ),
        Obligation(
            "ryczalt",
            "Ryczałt",
            "Zaliczka na podatek dochodowy",
            data.ryczalt,
            date(nxt_year, nxt_month, 20),
            _account(22),
        ),
        Obligation(
            "vat7", "VAT-7", "Podatek VAT", vat7, date(nxt_year, nxt_month, 25), _account(33)
        ),
    ]


# ---- Views -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SplitPart:
    label: str
    value: Money
    tone: int


@dataclass(frozen=True)
class DashboardView:
    period: str
    months: list[MonthData]
    revenue: Money
    costs: Money
    taxes: Money
    profit: Money
    revenue_delta: Decimal | None
    split: list[SplitPart]
    month_labels: list[str]
    revenue_series: list[Decimal]
    deadlines: list[Obligation]
    recent: list[InvoiceRow]


def _total(items: list[Money]) -> Money:
    return Money.sum(items, Currency.PLN)


def _percent_change(current: Money, previous: Money) -> Decimal | None:
    if previous.amount == 0:
        return None
    return ((current.amount - previous.amount) / previous.amount * 100).quantize(Decimal("0.01"))


def build_dashboard(period: str) -> DashboardView:
    year = build_year()
    size = PERIOD_MONTHS[period]
    window = year[-size:]
    before = year[-2 * size : -size] if len(year) >= 2 * size else []
    revenue = _total([m.revenue for m in window])
    costs = _total([m.costs_net for m in window])
    taxes = _total([m.ryczalt + m.zus + m.vat7 for m in window])
    profit = _total([m.profit for m in window])
    delta = _percent_change(revenue, _total([m.revenue for m in before])) if before else None
    split = [
        SplitPart("Na rękę", profit, 1),
        SplitPart("Ryczałt", _total([m.ryczalt for m in window]), 2),
        SplitPart("ZUS", _total([m.zus for m in window]), 3),
        SplitPart("VAT-7", _total([m.vat7 for m in window]), 4),
        SplitPart("Koszty", _total([m.costs_net + m.vat_in for m in window]), 6),
    ]
    recent = [i for m in reversed(year) for i in reversed(m.invoices)][:6]
    return DashboardView(
        period=period,
        months=window,
        revenue=revenue,
        costs=costs,
        taxes=taxes,
        profit=profit,
        revenue_delta=delta,
        split=split,
        month_labels=[MONTH_SHORT[m.month - 1] for m in window],
        revenue_series=[m.revenue.amount for m in window],
        deadlines=obligations_for(year[-1]),
        recent=recent,
    )


def all_invoices() -> list[InvoiceRow]:
    return [i for m in reversed(build_year()) for i in reversed(m.invoices)]


def filter_invoices(status: str) -> list[InvoiceRow]:
    items = all_invoices()
    return items if status == "all" else [i for i in items if i.status == status]


def all_costs(*, with_late: bool) -> list[CostRow]:
    items = [c for m in build_year() for c in m.costs]
    if with_late:
        items.append(late_cost_invoice())
    return sorted(items, key=lambda c: c.issued, reverse=True)


def filter_costs(kind: str, *, with_late: bool) -> list[CostRow]:
    items = all_costs(with_late=with_late)
    return items if kind == "all" else [c for c in items if not c.included]


@dataclass(frozen=True)
class MonthView:
    state: str
    data: MonthData
    obligations: list[Obligation]
    previous: list[Obligation] | None
    late_cost: CostRow | None
    steps: list[tuple[str, str, str]]  # (title, hint, state)


def build_month(state: str) -> MonthView:
    data = build_year()[CURRENT_MONTH - 1]
    stale = state == "stale"
    late = late_cost_invoice() if stale else None
    booked = state in ("booked", "stale")
    obligations = obligations_for(data, extra_cost=late) if booked else []
    previous = obligations_for(data) if stale else None
    if late is not None:
        data = MonthData(data.month, data.invoices, [*data.costs, late])
    steps = {
        "open": [
            ("Wystaw faktury", "Brakuje faktur z tego miesiąca", "current"),
            ("Zamknij miesiąc", "Odblokuje się po wystawieniu faktur", "idle"),
            ("Zaksięguj", "Policzy podatki", "idle"),
        ],
        "complete": [
            ("Wystaw faktury", "Wszystkie wystawione", "done"),
            ("Zamknij miesiąc", "Oznaczony jako kompletny", "done"),
            ("Zaksięguj", "Gotowe do księgowania", "current"),
        ],
        "booked": [
            ("Wystaw faktury", "Wszystkie wystawione", "done"),
            ("Zamknij miesiąc", "Oznaczony jako kompletny", "done"),
            ("Zaksięguj", "Zaksięgowano (rewizja 1)", "done"),
        ],
        "stale": [
            ("Wystaw faktury", "Wszystkie wystawione", "done"),
            ("Zamknij miesiąc", "Oznaczony jako kompletny", "done"),
            ("Zaksięguj", "Nowa faktura kosztowa: księguj ponownie", "warn"),
        ],
    }[state]
    return MonthView(state, data, obligations, previous, late, steps)


@dataclass(frozen=True)
class ReportView:
    view: str
    months: list[MonthData]
    totals: dict[str, Money]
    month_labels: list[str]
    revenue_series: list[Decimal]
    split: list[SplitPart]
    selected: MonthData


def build_report(view: str) -> ReportView:
    year = build_year()
    window = year if view == "year" else year[-1:]
    keys = ("revenue", "costs_net", "ryczalt", "zus", "vat7", "profit")
    totals = {k: _total([getattr(m, k) for m in window]) for k in keys}
    split = [
        SplitPart("Na rękę", totals["profit"], 1),
        SplitPart("Ryczałt", totals["ryczalt"], 2),
        SplitPart("ZUS", totals["zus"], 3),
        SplitPart("VAT-7", totals["vat7"], 4),
        SplitPart("Koszty", _total([m.costs_net + m.vat_in for m in window]), 6),
    ]
    return ReportView(
        view=view,
        months=window,
        totals=totals,
        month_labels=[MONTH_SHORT[m.month - 1] for m in year],
        revenue_series=[m.revenue.amount for m in year],
        split=split,
        selected=year[-1],
    )


# ---- Invoice editor ----------------------------------------------------------------------------

_NUMBER = re.compile(r"[^\d,.\-]")


def parse_decimal(text: str) -> Decimal:
    """Lenient parser for typed numbers: ``1 234,5`` and ``1234.5`` both work; garbage is 0."""
    cleaned = _NUMBER.sub("", "".join(text.split())).replace(",", ".")
    try:
        return Decimal(cleaned)
    except ArithmeticError:
        return Decimal(0)


@dataclass(frozen=True)
class LineInput:
    name: str
    quantity: Decimal
    unit_net: Decimal
    vat_label: str
    unit: str = ""

    @property
    def vat_rate(self) -> VatRate:
        return VAT_OPTIONS.get(self.vat_label, VAT_23)

    @property
    def net(self) -> Money:
        return (pln(self.quantity) * self.unit_net).rounded(2)

    @property
    def vat(self) -> Money:
        return self.vat_rate.on(self.net)


@dataclass(frozen=True)
class Totals:
    net: Money
    vat: Money
    gross: Money
    by_rate: list[tuple[str, Money, Money]]


def calculate_totals(lines: list[LineInput]) -> Totals:
    """Totals through the real domain math; lines that are not valid yet (qty 0) are skipped."""
    valid = [
        InvoiceLine(line.name or "-", line.quantity, line.unit, pln(line.unit_net), line.vat_rate)
        for line in lines
        if line.quantity > 0 and line.unit_net >= 0
    ]
    totals = compute_totals(valid)
    by_rate = [(s.vat_rate.label, s.net, s.vat) for s in totals.by_rate]
    return Totals(totals.net, totals.vat, totals.gross, by_rate)


DEFAULT_LINES = (
    LineInput("Rozwój oprogramowania", Decimal(168), Decimal(130), "23%", "godz."),
    LineInput("Dyżury programistyczne", Decimal(1), Decimal(3500), "23%", "szt."),
)
