import gzip
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PAGES = {
    "/": "Pulpit",
    "/invoices": "Faktury",
    "/invoices/new": "Nowa faktura",
    "/costs": "Koszty",
    "/month": "Miesiąc",
    "/reports": "Raporty",
    "/settings": "Ustawienia",
    "/design": "Biblioteka komponentów",
}
NAV_HREFS = ("/", "/invoices", "/costs", "/month", "/reports", "/settings")
STATIC_ROOT = Path(__file__).resolve().parents[3] / "frontend" / "static"


@pytest.mark.parametrize(("path", "title"), PAGES.items())
def test_pages_render_with_shell(client: TestClient, path: str, title: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    assert '<html lang="pl"' in html
    assert f"<title>{title} · MyInvoices</title>" in html
    assert "Przejdź do treści" in html


@pytest.mark.parametrize("path", ["/", "/invoices", "/costs", "/month", "/reports", "/settings"])
def test_nav_marks_exactly_the_active_screen(client: TestClient, path: str) -> None:
    html = client.get(path).text
    assert html.count('aria-current="page"') == 2  # sidebar + mobile tab bar


def test_navigation_links_to_all_screens(client: TestClient) -> None:
    html = client.get("/").text
    for href in NAV_HREFS:
        assert f'href="{href}"' in html


def test_banner_states_that_nothing_is_sent_to_ksef(client: TestClient) -> None:
    html = client.get("/").text
    assert "KSeF: tryb fake" in html
    assert "nic nie jest wysyłane" in html


@pytest.mark.parametrize("path", PAGES)
def test_pages_do_not_load_anything_from_external_hosts(client: TestClient, path: str) -> None:
    urls = re.findall(r'(?:href|src)="(https?://[^"]+)"', client.get(path).text)
    assert urls == []


def test_every_referenced_asset_exists_and_is_served(client: TestClient) -> None:
    html = client.get("/").text
    assets = set(re.findall(r'(?:href|src)="(/static/[^"?]+)', html))
    assert len(assets) >= 7
    for asset in assets:
        assert (STATIC_ROOT / asset.removeprefix("/static/")).is_file(), asset
        assert client.get(asset).status_code == 200, asset


def test_versioned_assets_are_cached_for_a_year_and_unversioned_revalidate(
    client: TestClient,
) -> None:
    versioned = client.get("/static/css/tokens.css?v=abc")
    plain = client.get("/static/css/tokens.css")
    assert "immutable" in versioned.headers["cache-control"]
    assert plain.headers["cache-control"] == "no-cache"


def test_page_html_uses_the_build_version_as_cache_buster(client: TestClient) -> None:
    assert "/static/css/tokens.css?v=test" in client.get("/").text


def test_missing_static_file_is_404_without_cache_header(client: TestClient) -> None:
    response = client.get("/static/nope.css?v=test")
    assert response.status_code == 404
    assert "cache-control" not in response.headers


def test_text_assets_are_gzipped_and_fonts_have_the_right_type(client: TestClient) -> None:
    css = client.get("/static/css/base.css", headers={"Accept-Encoding": "gzip"})
    assert css.headers.get("content-encoding") == "gzip"
    font = client.get("/static/fonts/inter-latin-wght-normal.woff2")
    assert font.headers["content-type"] == "font/woff2"
    assert gzip.compress(b"x")


def test_theme_script_runs_before_styles_to_avoid_a_flash(client: TestClient) -> None:
    html = client.get("/").text
    assert html.index("js/theme-init.js") < html.index("tokens.css")
    assert "defer" not in html[html.index("theme-init.js") - 60 : html.index("theme-init.js") + 60]
    script = client.get("/static/js/theme-init.js").text
    assert "localStorage" in script
    assert 'get("theme")' in script
    assert 'get("motion") === "off"' in script


def test_static_requests_are_not_logged_at_info(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    client.get("/static/css/base.css?v=test")
    assert "/static/css/base.css" not in capsys.readouterr().out


def test_invalid_query_values_are_rejected(client: TestClient) -> None:
    assert client.get("/?period=99X").status_code == 422
    assert client.get("/month?period=nope").status_code == 422
    assert client.get("/invoices?status=nope").status_code == 422
    assert client.get("/reports?view=nope").status_code == 422


def test_icon_set_stays_small_and_all_used_icons_exist(client: TestClient) -> None:
    html = client.get("/design").text
    symbols = set(re.findall(r'<symbol id="([\w-]+)"', html))
    used = set(re.findall(r'<use href="#([\w-]+)"', html))
    assert used <= symbols
    assert len(symbols) <= 12  # icon policy: very few icons (docs/design/README.md)


def test_dark_is_the_default_theme_regardless_of_the_os_preference(client: TestClient) -> None:
    html = client.get("/").text
    assert '<html lang="pl" data-theme="dark">' in html
    assert "prefers-color-scheme" not in html


def test_brand_icon_is_dedicated_and_favicon_is_served(client: TestClient) -> None:
    html = client.get("/").text
    assert html.count('class="brand-mark"') == 2  # sidebar + mobile top bar
    assert 'rel="icon" href="/static/favicon.svg"' in html
    favicon = client.get("/static/favicon.svg")
    assert favicon.status_code == 200
    assert "svg" in favicon.headers["content-type"]


def test_invoice_totals_use_a_two_column_grid_so_amounts_align(client: TestClient) -> None:
    css = (STATIC_ROOT / "css" / "screens.css").read_text(encoding="utf-8")
    assert "grid-template-columns: max-content max-content" in css
    assert ".totals-row { display: contents; }" in css


def test_the_settings_page_states_what_ksef_really_does(client: TestClient) -> None:
    env = client.app.state.templates.env  # type: ignore[attr-defined]
    assert "Nic nie jest wysyłane do prawdziwego KSeF" in client.get("/settings").text
    env.globals.update(ksef_env="prod", ksef_sends=True)
    assert "Wysyłka jest włączona" in client.get("/settings").text
    env.globals["ksef_sends"] = False
    assert "Wysyłka jest wyłączona" in client.get("/settings").text
