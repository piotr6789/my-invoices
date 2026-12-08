"""Jinja2 environment shared by all HTML routes."""

from pathlib import Path

from fastapi.templating import Jinja2Templates

from myinvoices.web import formatting

TEMPLATES_DIR = Path(__file__).parent / "templates"

NAV_ITEMS = (
    {"key": "dashboard", "label": "Pulpit", "href": "/", "icon": "i-grid"},
    {"key": "invoices", "label": "Faktury", "href": "/invoices", "icon": "i-file"},
    {"key": "contractors", "label": "Kontrahenci", "href": "/contractors", "icon": "i-users"},
    {"key": "costs", "label": "Koszty", "href": "/costs", "icon": "i-inbox"},
    {"key": "month", "label": "Miesiąc", "href": "/month", "icon": "i-calendar"},
    {"key": "reports", "label": "Raporty", "href": "/reports", "icon": "i-chart"},
    {"key": "settings", "label": "Ustawienia", "href": "/settings", "icon": "i-sliders"},
)


def build_templates(
    version: str, ksef_env: str = "fake", *, demo_mode: bool = False
) -> Jinja2Templates:
    templates = Jinja2Templates(directory=TEMPLATES_DIR)
    env = templates.env
    env.filters.update(
        num=formatting.format_number,
        money=formatting.format_money,
        smoney=formatting.format_signed_money,
        pct=formatting.format_percent,
        date=formatting.format_date,
        datetime=formatting.format_datetime,
        signclass=formatting.sign_class,
        tone=formatting.badge_tone,
    )
    env.globals["asset"] = lambda path: f"/static/{path}?v={version}"
    env.globals["nav_items"] = NAV_ITEMS
    env.globals["app_version"] = version
    env.globals["ksef_env"] = ksef_env
    env.globals["ksef_sends"] = ksef_env == "fake"
    env.globals["demo_mode"] = demo_mode
    env.globals["zip"] = zip
    return templates
