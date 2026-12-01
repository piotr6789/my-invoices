"""The design tokens are code: verify that every theme pair stays readable (WCAG AA)."""

import re
from pathlib import Path

import pytest

TOKENS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "css" / "tokens.css"
LIGHT_DARK = re.compile(
    r"--([\w-]+):\s*light-dark\(\s*(#[0-9A-Fa-f]{6})\s*,\s*(#[0-9A-Fa-f]{6})\s*\)"
)

AA_TEXT = 4.5

# (foreground token, background token): the combinations actually used in the UI.
TEXT_PAIRS = [
    ("text", "bg"),
    ("text", "surface"),
    ("text", "surface-2"),
    ("text-muted", "bg"),
    ("text-muted", "surface"),
    ("text-muted", "surface-2"),
    ("on-primary", "primary"),
    ("on-primary-soft", "primary-soft"),
    ("link", "surface"),
    ("link", "bg"),
    ("link", "surface-2"),
    ("warn", "warn-soft"),
    ("gain", "gain-soft"),
    ("gain", "surface"),
    ("loss", "loss-soft"),
    ("loss", "surface"),
]


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.fixture(scope="module")
def themes() -> dict[str, dict[str, str]]:
    css = TOKENS.read_text(encoding="utf-8")
    light: dict[str, str] = {}
    dark: dict[str, str] = {}
    for name, light_value, dark_value in LIGHT_DARK.findall(css):
        light[name], dark[name] = light_value, dark_value
    return {"light": light, "dark": dark}


def test_contrast_helper_matches_known_values() -> None:
    assert contrast("#000000", "#FFFFFF") == pytest.approx(21.0)
    assert contrast("#777777", "#FFFFFF") == pytest.approx(4.48, abs=0.01)


def test_tokens_file_defines_the_expected_color_tokens(themes: dict[str, dict[str, str]]) -> None:
    required = {name for pair in TEXT_PAIRS for name in pair} | {f"s{i}" for i in range(1, 7)}
    assert required <= set(themes["light"])
    assert set(themes["light"]) == set(themes["dark"])


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize(("foreground", "background"), TEXT_PAIRS)
def test_text_pairs_meet_wcag_aa(
    themes: dict[str, dict[str, str]], theme: str, foreground: str, background: str
) -> None:
    ratio = contrast(themes[theme][foreground], themes[theme][background])
    assert ratio >= AA_TEXT, f"{theme}: {foreground} on {background} is {ratio:.2f}"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_chart_series_are_distinguishable_from_each_other(
    themes: dict[str, dict[str, str]], theme: str
) -> None:
    series = [themes[theme][f"s{i}"] for i in range(1, 7)]
    assert len(set(series)) == 6


def test_every_css_variable_used_without_a_fallback_is_defined() -> None:
    """A variable may only be used if some stylesheet declares it, or it carries a fallback."""
    css_dir = TOKENS.parent
    defined: set[str] = set()
    used: set[str] = set()
    for path in css_dir.glob("*.css"):
        css = path.read_text(encoding="utf-8")
        defined |= set(re.findall(r"(--[\w-]+)\s*:", css))
        used |= set(re.findall(r"var\((--[\w-]+)\s*\)", css))
    assert used - defined == set()


def test_chart_animations_start_hidden_but_rest_in_the_finished_state() -> None:
    """Progressive enhancement: with animations disabled every chart must still be fully visible."""
    css = (TOKENS.parent / "charts.css").read_text(encoding="utf-8")
    for name in ("ring-sweep", "chip-in", "bar-grow", "area-reveal"):
        assert re.search(rf"@keyframes {name} \{{\s*from\b", css), name
        assert re.search(rf"animation: {name}[^;]*(backwards|both)", css), name
    assert "forwards" not in css  # a "forwards" animation would hide content when it is disabled
