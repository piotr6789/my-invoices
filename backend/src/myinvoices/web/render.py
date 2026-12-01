"""Shared template rendering for all HTML routes."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import HTMLResponse

from myinvoices.web.deps import FLASH_MESSAGES


def render(
    request: Request, template: str, *, status_code: int = 200, **context: object
) -> HTMLResponse:
    """Render ``template``; a ``?flash=key`` query parameter becomes a one-off toast message."""
    context.setdefault("flash", FLASH_MESSAGES.get(request.query_params.get("flash", ""), ""))
    response: HTMLResponse = request.app.state.templates.TemplateResponse(
        request, template, context, status_code=status_code
    )
    return response
