from __future__ import annotations

from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.web.safe_display import display_error_code, display_reference

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_DIR = ROOT / "templates"


def create_templates() -> Jinja2Templates:
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    templates.env.autoescape = True
    templates.env.filters["safe_error_code"] = display_error_code
    templates.env.filters["safe_reference"] = display_reference
    return templates
