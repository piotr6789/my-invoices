# Design direction

Source of truth for the look and feel. The system is derived from the owner's other project
(`my-portfolio`): same structure of tokens, components, charts and motion, recolored from violet to
a **light pastel blue**. Tokens live in `frontend/static/css/tokens.css` and are contrast-tested
(`backend/tests/unit/test_design_tokens.py`); the live component gallery is the `/design` page.

## Principles
- Tidy and airy: white cards on a blue-tinted background, large radii, soft shadows, no clutter.
- Very few icons (9 line icons: navigation, theme, check). Everything else is text, pills and color.
- Smooth above all: skeleton loaders shaped like the final content, no layout shift, no blocking
  spinners, transitions on state changes. `prefers-reduced-motion` and `?motion=off` disable motion.
- Numbers are tabular, Polish formatted (`1 234,50 zł`), results always carry a sign, never color alone.
- Dark is the default theme (saved choice wins; the OS preference is ignored); light is one toggle away. Both come from `light-dark()` tokens; `?theme=light|dark` previews either.

## Palette (light / dark)
| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#F3F8FE` | `#1D2C40` | App background |
| `--surface` | `#FFFFFF` | `#263A54` | Cards |
| `--primary` | `#8EC5F7` | `#7DB8F0` | Pastel fills (buttons, active segment) with dark navy text |
| `--link` | `#2563A8` | `#8EC5F7` | Text-weight blue (links, focus) |
| `--gain` / `--loss` / `--warn` | green / red / amber | tinted | Results and notices, each with a soft background |
| `--s1`..`--s6` | blue, mint, peach, light blue, periwinkle, grey | | Chart series, in order |

Typography: system font stack with **Inter** (variable, OFL, self-hosted) as the portable stand-in for Apple's San Francisco: macOS/iOS use the system font itself, other platforms get Inter. Scale 11.5/13/15/18/24/34 px.
Spacing: 4px grid. Radius: 10 / 16 / 24 / pill.

## Motion
Ring sweep, bar growth, area reveal, count-up of headline values, htmx content swaps with a
skeleton in the same grid cell (CLS ≈ 0), button progress spinner, row highlight for new items,
stepper color transitions, cross-document view transitions. Animate only `transform`/`opacity`.

## Screens (prototype, synthetic data)
Pulpit (KPIs, revenue bars, split donut, deadlines, recent invoices), Faktury (filterable list,
new-invoice editor with live totals), Koszty (KSeF fetch button with loader and toast, "included in
booking" markers), Miesiąc (stepper open → complete → booked → needs re-booking, obligations with
copyable accounts, revision diff), Raporty (year / month), Ustawienia, `/design` gallery.

## Form widgets

- Every `<select class="input">` is replaced by a styled list (rounded, tokens, keyboard: arrows, Home/End, Enter, Escape, type-ahead).
- Dates are never typed: `<input data-picker="date">` (value `YYYY-MM-DD`) and `data-picker="month"` (`YYYY-MM`) open a Polish calendar (Monday first, "Dziś", month and year navigation).
- Both are progressive enhancement in `frontend/static/js/widgets.js`: the native control stays in the DOM (hidden), so forms, htmx and validation work unchanged. The button's accessible name is the label plus the visible value.
- Cards that hold forms use `card--form` for consistent spacing; numeric inputs are left aligned unless they sit in a table or line grid (`input--num`).
