import json
import re
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from myinvoices.web.design_gallery import color_token_names
from myinvoices.web.formatting import badge_tone

ROOT = Path(__file__).resolve().parents[3]
STATIC = ROOT / "frontend" / "static"
TEMPLATES = ROOT / "backend" / "src" / "myinvoices" / "web" / "templates"


def render(client: TestClient, source: str, **context: object) -> str:
    env = client.app.state.templates.env  # type: ignore[attr-defined]
    return str(env.from_string(source).render(**context))


def test_gallery_renders_every_section(client: TestClient) -> None:
    html = client.get("/design").text
    for section in (
        "colors", "typography", "pills", "status", "stat", "kpi", "segmented", "progress",
        "forms", "donut", "bars", "area", "table", "stepper", "obligation", "loading",
        "states", "icons",
    ):  # fmt: skip
        assert f'id="{section}"' in html, section


def test_gallery_shows_every_color_token_from_tokens_css(client: TestClient) -> None:
    html = client.get("/design").text
    names = color_token_names(STATIC / "css" / "tokens.css")
    assert len(names) >= 20
    for name in names:
        assert f"background: var(--{name})" in html


def test_pill_classes_and_signs(client: TestClient) -> None:
    source = '{% from "components/ui.html" import pill %}{{ pill(v) }}'
    gain = render(client, source, v=Decimal("10.05"))
    loss = render(client, source, v=Decimal("-4.44"))
    flat = render(client, source, v=Decimal("0"))
    assert "pill--gain" in gain
    assert "+10,05%" in gain
    assert "pill--loss" in loss
    assert "\N{MINUS SIGN}4,44%" in loss
    assert "pill--flat" in flat
    assert "0,00%" in flat


@pytest.mark.parametrize(
    ("status", "text"), [("draft", "Szkic"), ("sent", "Wysłana do KSeF"), ("paid", "Opłacona")]
)
def test_status_pills(client: TestClient, status: str, text: str) -> None:
    source = '{% from "components/ui.html" import status_pill %}{{ status_pill(s) }}'
    assert text in render(client, source, s=status)


def test_segmented_marks_the_selected_option_and_wires_htmx(client: TestClient) -> None:
    source = (
        '{% from "components/ui.html" import segmented %}'
        '{{ segmented("Okres", opts, "6M", "/partials/dashboard", "#x", hx_indicator="#y") }}'
    )
    html = render(client, source, opts=(("3M", "3M"), ("6M", "6M")))
    assert html.count('aria-pressed="true"') == 1
    assert 'hx-get="/partials/dashboard?period=3M"' in html
    assert 'hx-indicator="#y"' in html


def test_progress_is_accessible(client: TestClient) -> None:
    source = '{% from "components/ui.html" import progress %}{{ progress(62.4, 2) }}'
    html = render(client, source)
    assert 'role="progressbar"' in html
    assert 'aria-valuenow="62"' in html


@pytest.mark.parametrize("ticker", ["A", "WRLD", "abcdef", "ZZZZZZ"])
def test_badge_tone_is_in_range_and_case_insensitive(ticker: str) -> None:
    assert 1 <= badge_tone(ticker) <= 6
    assert badge_tone(ticker) == badge_tone(ticker.lower())


def test_every_css_class_used_in_templates_is_defined() -> None:
    defined: set[str] = set()
    for css in (STATIC / "css").glob("*.css"):
        defined |= set(re.findall(r"\.([a-zA-Z][\w-]*)", css.read_text(encoding="utf-8")))
    used: set[str] = set()
    for template in TEMPLATES.rglob("*.html"):
        for attribute in re.findall(r'class="([^"]*)"', template.read_text(encoding="utf-8")):
            static_part = re.sub(r"\{%.*?%\}", " ", attribute)  # drop Jinja statements
            static_part = re.sub(r"\S*\{\{.*?\}\}\S*", " ", static_part)  # drop dynamic classes
            used |= set(static_part.split())
    assert used - defined == set()


def test_toast_region_exists_in_the_shell(client: TestClient) -> None:
    assert 'class="toast-region"' in client.get("/design").text


def test_charts_are_accessible_and_self_contained(client: TestClient) -> None:
    html = client.get("/design").text
    assert 'aria-label="Podział wpłat' in html
    assert 'aria-label="Wartość w ciągu ostatnich 60 dni"' in html
    assert 'id="area-gallery"' in html
    assert 'fill="url(#area-gallery)"' in html


def test_area_chart_embeds_a_valid_series_for_the_tooltip(client: TestClient) -> None:
    html = client.get("/design").text
    raw = re.search(r"data-series='([^']+)'", html)
    assert raw is not None
    series = json.loads(raw.group(1).replace("&#34;", '"'))
    assert len(series) == 60
    assert {"x", "y", "label", "value"} <= set(series[0])
    assert series[0]["label"] == "01.10.2026"


def test_donut_renders_one_segment_and_chip_per_nonzero_value(client: TestClient) -> None:
    html = client.get("/design").text
    assert html.count('class="donut-seg"') == 5
    assert html.count('class="donut-chip"') == 5


def test_bars_skip_zero_months(client: TestClient) -> None:
    html = client.get("/design").text
    assert html.count('class="bar"') + html.count("bar bar--current") == 10  # 12 months, 2 zero
