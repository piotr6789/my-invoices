"""Shared template rendering for all HTML routes."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import HTMLResponse

from myinvoices.web.deps import FLASH_LEVELS, FLASH_MESSAGES


def render(
    request: Request, template: str, *, status_code: int = 200, **context: object
) -> HTMLResponse:
    """Render ``template`` with the outcome to announce.

    A ``?flash=key`` query parameter becomes a one-off snackbar; a page returned with errors
    announces the first of them. ``typed()`` gives a form field what the owner had typed.
    """
    key = request.query_params.get("flash", "")
    errors = context.get("errors")
    if status_code >= 400 and isinstance(errors, list) and errors:
        context.setdefault("flash", f"Nie udało się: {errors[0]}")
        context.setdefault("flash_level", "error")
    context.setdefault("flash", FLASH_MESSAGES.get(key, ""))
    context.setdefault("flash_level", FLASH_LEVELS.get(key, "success"))

    def typed(action: str, name: str, saved: object = "") -> object:
        form: dict[str, str] | None = getattr(request.state, "form", None)
        if status_code < 400 or form is None or request.url.path != action:
            return saved
        return form.get(name, saved)

    context["typed"] = typed
    response: HTMLResponse = request.app.state.templates.TemplateResponse(
        request, template, context, status_code=status_code
    )
    return response
