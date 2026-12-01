"""Chart geometry for server-rendered SVG: donut, area and bar charts.

Pure functions, no I/O. Geometry is computed with ``float`` because it is *presentation only*
(pixels and angles); monetary values stay ``Decimal`` everywhere else (ADR-0002) and are
converted here at the edge.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

Number = Decimal | int | float


def _f(value: Number) -> float:
    return float(value)


def _n(value: float) -> str:
    """Compact SVG number: at most 2 decimals, no trailing zeros, no negative zero."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


# ---- Donut -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DonutSegment:
    index: int  # position in the input values (to look up labels)
    path: str  # SVG arc, stroked with round caps
    tone: int  # chart series 1-6
    share: Decimal  # percent of the total
    chip_left: float  # percent of the container width
    chip_top: float  # percent of the container height


@dataclass(frozen=True)
class DonutGeometry:
    size: float  # viewBox side
    radius: float  # center line of the ring
    thickness: float
    segments: tuple[DonutSegment, ...]


def _polar(center: float, radius: float, degrees: float) -> tuple[float, float]:
    radians = math.radians(degrees)
    return center + radius * math.cos(radians), center + radius * math.sin(radians)


def _arc(center: float, radius: float, start: float, end: float) -> str:
    x1, y1 = _polar(center, radius, start)
    x2, y2 = _polar(center, radius, end)
    large = 1 if end - start > 180 else 0
    return f"M{_n(x1)} {_n(y1)}A{_n(radius)} {_n(radius)} 0 {large} 1 {_n(x2)} {_n(y2)}"


def _spread(angles: Sequence[float], min_separation: float) -> list[float]:
    """Push circularly adjacent angles (degrees, ascending) apart until they are at least
    ``min_separation`` apart, when there is room for that. Used to keep weight chips readable."""
    result = list(angles)
    count = len(result)
    if count < 2:
        return result
    for _ in range(60):
        moved = False
        for i in range(count):
            j = (i + 1) % count
            distance = result[j] - result[i] + (360 if j == 0 else 0)
            deficit = min_separation - distance
            if deficit > 1e-9:
                result[i] -= deficit / 2
                result[j] += deficit / 2
                moved = True
        if not moved:
            break
    return result


def _full_ring(center: float, radius: float, start: float) -> str:
    x1, y1 = _polar(center, radius, start)
    x2, y2 = _polar(center, radius, start + 180)
    r = _n(radius)
    return f"M{_n(x1)} {_n(y1)}A{r} {r} 0 0 1 {_n(x2)} {_n(y2)}A{r} {r} 0 0 1 {_n(x1)} {_n(y1)}"


def donut(
    values: Sequence[Decimal],
    *,
    radius: float = 84.0,
    thickness: float = 26.0,
    gap: float = 4.0,
    chip_margin: float = 22.0,
    chip_min_separation: float = 34.0,
    tones: Sequence[int] | None = None,
) -> DonutGeometry:
    """Ring segments proportional to ``values``, starting at 12 o'clock, clockwise.

    Segments are stroked arcs with flat ends; each arc is shortened at both ends so the visible gap
    between neighbours is ``gap`` px. Zero values are skipped. Weight chips sit just outside the
    ring and are spread apart (``chip_min_separation`` degrees) so small neighbours never overlap.
    """
    if any(v < 0 for v in values):
        raise ValueError("donut values must be non-negative")
    total = sum(values, Decimal(0))
    size = 2 * (radius + thickness / 2 + chip_margin)
    center = size / 2
    if total == 0:
        return DonutGeometry(size, radius, thickness, ())

    nonzero = [i for i, v in enumerate(values) if v > 0]
    inset = math.degrees((gap / 2) / radius)  # half the gap, as an angle
    chip_radius = radius + thickness / 2 + 6
    mids: list[float] = []
    spans: dict[int, float] = {}
    angle = -90.0
    for i in nonzero:
        spans[i] = _f(values[i] / total) * 360
        mids.append(angle + spans[i] / 2)
        angle += spans[i]
    chip_angles = _spread(mids, chip_min_separation)

    segments: list[DonutSegment] = []
    angle = -90.0
    for position, i in enumerate(nonzero):
        share = values[i] / total
        span = spans[i]
        mid = mids[position]
        if len(nonzero) == 1:  # a lone segment is a full ring without a gap
            path = _full_ring(center, radius, angle)
        else:
            start, end = angle + inset, angle + span - inset
            if end <= start:  # a sliver too thin for the gap: keep it visible
                start, end = mid - 0.2, mid + 0.2
            path = _arc(center, radius, start, end)
        cx, cy = _polar(center, chip_radius, chip_angles[position])
        tone = tones[i] if tones is not None else (len(segments) % 6) + 1
        segments.append(DonutSegment(i, path, tone, share * 100, cx / size * 100, cy / size * 100))
        angle += span
    return DonutGeometry(size, radius, thickness, tuple(segments))


# ---- Area / line -------------------------------------------------------------------------------


@dataclass(frozen=True)
class AreaGeometry:
    width: float
    height: float
    line: str  # SVG path of the smooth line
    area: str  # closed path for the gradient fill under the line
    xs: tuple[float, ...]
    ys: tuple[float, ...]


def monotone_segments(
    xs: Sequence[float], ys: Sequence[float]
) -> list[tuple[float, float, float, float]]:
    """Cubic Bezier control points (c1x, c1y, c2x, c2y) per segment (monotone cubic).

    The curve never overshoots the data: control y values stay between the neighbouring points.
    """
    n = len(xs)
    h = [xs[i + 1] - xs[i] for i in range(n - 1)]
    d = [(ys[i + 1] - ys[i]) / h[i] for i in range(n - 1)]
    m = [0.0] * n
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, n - 1):
        m[i] = 0.0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2
    for i in range(n - 1):
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        # Sufficient monotonicity condition |m| <= 3|d|: no division, so no overflow on tiny slopes.
        limit = 3 * abs(d[i])
        m[i] = math.copysign(min(abs(m[i]), limit), d[i])
        m[i + 1] = math.copysign(min(abs(m[i + 1]), limit), d[i])
    return [
        (
            xs[i] + h[i] / 3,
            ys[i] + m[i] * h[i] / 3,
            xs[i + 1] - h[i] / 3,
            ys[i + 1] - m[i + 1] * h[i] / 3,
        )
        for i in range(n - 1)
    ]


def area_chart(
    values: Sequence[Number],
    *,
    width: float = 640.0,
    height: float = 220.0,
    pad_top: float = 12.0,
    pad_bottom: float = 12.0,
) -> AreaGeometry:
    if len(values) < 2:
        raise ValueError("an area chart needs at least two points")
    data = [_f(v) for v in values]
    lo, hi = min(data), max(data)
    plot_height = height - pad_top - pad_bottom
    xs = [i * width / (len(data) - 1) for i in range(len(data))]
    if hi == lo:
        ys = [height / 2] * len(data)
    else:
        ys = [pad_top + (1 - (v - lo) / (hi - lo)) * plot_height for v in data]

    parts = [f"M{_n(xs[0])} {_n(ys[0])}"]
    for i, (c1x, c1y, c2x, c2y) in enumerate(monotone_segments(xs, ys)):
        parts.append(f"C{_n(c1x)} {_n(c1y)} {_n(c2x)} {_n(c2y)} {_n(xs[i + 1])} {_n(ys[i + 1])}")
    line = "".join(parts)
    area = f"{line}L{_n(xs[-1])} {_n(height)}L{_n(xs[0])} {_n(height)}Z"
    return AreaGeometry(width, height, line, area, tuple(xs), tuple(ys))


def area_series(
    geometry: AreaGeometry, labels: Sequence[str], values: Sequence[str]
) -> list[dict[str, str | float]]:
    """Per-point readout data for the hover tooltip (position + preformatted label and value)."""
    if not (len(labels) == len(values) == len(geometry.xs)):
        raise ValueError("labels and values must match the number of chart points")
    return [
        {"x": round(x, 2), "y": round(y, 2), "label": label, "value": value}
        for x, y, label, value in zip(geometry.xs, geometry.ys, labels, values, strict=True)
    ]


# ---- Bars --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Bar:
    index: int
    x: float
    y: float
    width: float
    height: float
    path: str  # rounded-top bar; empty for a zero value


def bar_chart(
    values: Sequence[Number],
    *,
    width: float = 480.0,
    height: float = 160.0,
    gap: float = 8.0,
    radius: float = 6.0,
    pad_top: float = 6.0,
) -> tuple[Bar, ...]:
    data = [_f(v) for v in values]
    if any(v < 0 for v in data):
        raise ValueError("bar values must be non-negative")
    if not data:
        return ()
    bar_width = (width - gap * (len(data) - 1)) / len(data)
    peak = max(data) or 1.0
    plot_height = height - pad_top
    bars: list[Bar] = []
    for i, v in enumerate(data):
        bar_height = v / peak * plot_height
        x = i * (bar_width + gap)
        y = height - bar_height
        if bar_height <= 0:
            bars.append(Bar(i, x, y, bar_width, 0.0, ""))
            continue
        r = min(radius, bar_width / 2, bar_height)
        path = (
            f"M{_n(x)} {_n(height)}V{_n(y + r)}"
            f"A{_n(r)} {_n(r)} 0 0 1 {_n(x + r)} {_n(y)}"
            f"H{_n(x + bar_width - r)}"
            f"A{_n(r)} {_n(r)} 0 0 1 {_n(x + bar_width)} {_n(y + r)}"
            f"V{_n(height)}Z"
        )
        bars.append(Bar(i, x, y, bar_width, bar_height, path))
    return tuple(bars)
