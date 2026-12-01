import itertools
import math
import re
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from myinvoices.web.charts import area_chart, area_series, bar_chart, donut, monotone_segments

D = Decimal
NUMBER = r"-?\d+(?:\.\d+)?"


def arc_points(path: str) -> tuple[float, float, float, float]:
    """Start and end coordinates of a ``M x y A r r 0 f 1 x y`` arc."""
    m = re.fullmatch(
        rf"M({NUMBER}) ({NUMBER})A{NUMBER} {NUMBER} 0 [01] 1 ({NUMBER}) ({NUMBER})", path
    )
    assert m, path
    return tuple(float(g) for g in m.groups())  # type: ignore[return-value]


def angle_of(geometry_size: float, x: float, y: float) -> float:
    c = geometry_size / 2
    return math.degrees(math.atan2(y - c, x - c))


class TestDonut:
    def test_shares_sum_to_one_hundred_percent(self) -> None:
        geo = donut([D(25), D(23), D(15), D(37)])
        assert sum(s.share for s in geo.segments) == 100
        assert [s.share for s in geo.segments] == [D(25), D(23), D(15), D(37)]

    def test_zero_values_are_skipped_but_indices_are_kept(self) -> None:
        geo = donut([D(1), D(0), D(1)])
        assert [s.index for s in geo.segments] == [0, 2]

    def test_empty_or_all_zero_has_no_segments(self) -> None:
        assert donut([]).segments == ()
        assert donut([D(0), D(0)]).segments == ()

    def test_negative_values_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            donut([D(1), D(-1)])

    def test_first_segment_starts_at_the_top(self) -> None:
        geo = donut([D(1), D(1)])
        x1, y1, _, _ = arc_points(geo.segments[0].path)
        start = angle_of(geo.size, x1, y1)
        assert -90 < start < -85  # just after 12 o'clock (half the gap)

    def test_angular_span_is_proportional_to_the_value(self) -> None:
        geo = donut([D(1), D(1), D(2)], gap=0.0, thickness=0.0001)
        spans = []
        for segment in geo.segments:
            x1, y1, x2, y2 = arc_points(segment.path)
            spans.append((angle_of(geo.size, x2, y2) - angle_of(geo.size, x1, y1)) % 360)
        assert spans[0] == pytest.approx(90, abs=0.5)
        assert spans[1] == pytest.approx(90, abs=0.5)
        assert spans[2] == pytest.approx(180, abs=0.5)

    def test_gap_leaves_room_between_neighbours(self) -> None:
        wide = donut([D(1), D(1)], gap=10.0)
        _, _, x_end, y_end = arc_points(wide.segments[0].path)
        x_start, y_start, _, _ = arc_points(wide.segments[1].path)
        assert math.dist((x_end, y_end), (x_start, y_start)) == pytest.approx(10.0, rel=0.01)

    def test_a_single_segment_is_a_full_ring(self) -> None:
        geo = donut([D(5)])
        assert geo.segments[0].path.count("A") == 2
        assert geo.segments[0].share == 100

    def test_tiny_slice_still_produces_a_valid_dot(self) -> None:
        geo = donut([D(1000), D("0.01")])
        tiny = geo.segments[1]
        x1, y1, x2, y2 = arc_points(tiny.path)  # parses: the dot is a valid, near-zero arc
        assert math.dist((x1, y1), (x2, y2)) < 1.0
        assert 0 < tiny.share < 1

    def test_chip_positions_are_inside_the_container(self) -> None:
        geo = donut([D(30), D(20), D(10), D(40)])
        for segment in geo.segments:
            assert 0 < segment.chip_left < 100
            assert 0 < segment.chip_top < 100

    def test_tones_cycle_or_follow_the_given_list(self) -> None:
        assert [s.tone for s in donut([D(1)] * 7).segments] == [1, 2, 3, 4, 5, 6, 1]
        assert [s.tone for s in donut([D(1), D(1)], tones=[3, 6]).segments] == [3, 6]

    @given(st.lists(st.integers(min_value=1, max_value=10_000), min_size=2, max_size=12))
    def test_total_arc_never_exceeds_a_full_circle(self, raw: list[int]) -> None:
        geo = donut([D(v) for v in raw])
        total = 0.0
        for segment in geo.segments:
            x1, y1, x2, y2 = arc_points(segment.path)
            total += (angle_of(geo.size, x2, y2) - angle_of(geo.size, x1, y1)) % 360
        assert total <= 360.5


class TestDonutChips:
    @staticmethod
    def chip_angles(geo: object) -> list[float]:
        size = 100.0
        return [
            math.degrees(math.atan2(s.chip_top - size / 2, s.chip_left - size / 2))  # type: ignore[attr-defined]
            for s in geo.segments  # type: ignore[attr-defined]
        ]

    def test_chips_of_tiny_neighbours_are_pushed_apart(self) -> None:
        geo = donut([D(50), D(3), D(5), D(42)], chip_min_separation=30.0)
        angles = self.chip_angles(geo)
        for first, second in itertools.pairwise(angles):
            assert (second - first) % 360 >= 28  # allow for the aspect of the percent math

    def test_well_separated_chips_stay_where_the_slice_is(self) -> None:
        spread = donut([D(1), D(1), D(1), D(1)], chip_min_separation=30.0)
        untouched = donut([D(1), D(1), D(1), D(1)], chip_min_separation=0.0)
        assert [s.chip_left for s in spread.segments] == pytest.approx(
            [s.chip_left for s in untouched.segments]
        )

    def test_a_lone_chip_is_never_moved(self) -> None:
        assert donut([D(1)], chip_min_separation=90.0).segments[0].chip_left == pytest.approx(
            donut([D(1)], chip_min_separation=0.0).segments[0].chip_left
        )


class TestArea:
    def test_needs_two_points(self) -> None:
        with pytest.raises(ValueError, match="two points"):
            area_chart([D(1)])

    def test_endpoints_span_the_full_width(self) -> None:
        geo = area_chart([D(1), D(3), D(2), D(5)], width=300)
        assert geo.xs[0] == 0
        assert geo.xs[-1] == 300
        assert len(geo.xs) == len(geo.ys) == 4

    def test_highest_value_is_at_the_top_and_lowest_at_the_bottom(self) -> None:
        geo = area_chart([D(10), D(20), D(15)], height=200, pad_top=10, pad_bottom=20)
        assert min(geo.ys) == pytest.approx(10)
        assert max(geo.ys) == pytest.approx(180)

    def test_flat_series_is_drawn_in_the_middle(self) -> None:
        geo = area_chart([D(5), D(5), D(5)], height=100)
        assert set(geo.ys) == {50}

    def test_paths_are_well_formed(self) -> None:
        geo = area_chart([D(1), D(2), D(3)], width=200, height=100)
        assert geo.line.startswith("M0 ")
        assert geo.line.count("C") == 2
        assert geo.area.startswith(geo.line)
        assert geo.area.endswith("Z")
        assert "L200 100" in geo.area

    def test_accepts_int_float_and_decimal(self) -> None:
        assert area_chart([1, 2.5, D("3")]).line.count("C") == 2

    @given(
        st.lists(
            st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False),
            min_size=2,
            max_size=40,
        )
    )
    def test_curve_never_overshoots_the_data(self, ys: list[float]) -> None:
        xs = [float(i) for i in range(len(ys))]
        for i, (_, c1y, _, c2y) in enumerate(monotone_segments(xs, ys)):
            lo, hi = sorted((ys[i], ys[i + 1]))
            tolerance = 1e-6 * (1 + abs(lo) + abs(hi))
            assert lo - tolerance <= c1y <= hi + tolerance
            assert lo - tolerance <= c2y <= hi + tolerance

    def test_extreme_and_subnormal_slopes_do_not_produce_nan(self) -> None:
        # Regression: a subnormal step used to overflow the slope limiter and yield nan.
        for c1x, c1y, c2x, c2y in monotone_segments([0.0, 1.0, 2.0], [-1.0, 0.0, 2.2e-309]):
            assert all(math.isfinite(v) for v in (c1x, c1y, c2x, c2y))

    def test_monotone_data_gives_monotone_controls(self) -> None:
        xs = [0.0, 1.0, 2.0, 3.0]
        ys = [0.0, 1.0, 4.0, 5.0]
        controls = monotone_segments(xs, ys)
        heights = [y for seg in controls for y in (seg[1], seg[3])]
        assert heights == sorted(heights)


class TestBars:
    def test_empty_gives_no_bars(self) -> None:
        assert bar_chart([]) == ()

    def test_negative_values_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            bar_chart([D(1), D(-2)])

    def test_tallest_bar_fills_the_plot_height(self) -> None:
        bars = bar_chart([D(2), D(10), D(5)], height=100, pad_top=10)
        assert bars[1].height == pytest.approx(90)
        assert bars[1].y == pytest.approx(10)
        assert bars[0].height == pytest.approx(18)

    def test_bars_fit_the_width_with_gaps(self) -> None:
        bars = bar_chart([D(1)] * 12, width=480, gap=8)
        assert bars[0].x == 0
        assert bars[-1].x + bars[-1].width == pytest.approx(480)
        assert bars[1].x - (bars[0].x + bars[0].width) == pytest.approx(8)

    def test_zero_values_have_no_path(self) -> None:
        bars = bar_chart([D(0), D(3)])
        assert bars[0].path == ""
        assert bars[0].height == 0
        assert bars[1].path.endswith("Z")

    def test_all_zero_does_not_divide_by_zero(self) -> None:
        assert all(bar.path == "" for bar in bar_chart([D(0), D(0)]))

    def test_corner_radius_never_exceeds_the_bar(self) -> None:
        bars = bar_chart([D(100), D("0.1")], radius=50, width=40, gap=0)
        assert bars[1].path.endswith("Z")


class TestAreaSeries:
    def test_series_aligns_labels_and_values_with_points(self) -> None:
        geo = area_chart([D(1), D(2), D(3)], width=200, height=100)
        series = area_series(geo, ["a", "b", "c"], ["1 zł", "2 zł", "3 zł"])
        assert [p["label"] for p in series] == ["a", "b", "c"]
        assert [p["x"] for p in series] == [0, 100, 200]
        assert series[2]["value"] == "3 zł"

    def test_mismatched_lengths_are_rejected(self) -> None:
        geo = area_chart([D(1), D(2)])
        with pytest.raises(ValueError, match="match"):
            area_series(geo, ["a"], ["1", "2"])
