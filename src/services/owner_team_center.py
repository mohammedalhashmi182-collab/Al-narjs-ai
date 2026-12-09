"""Operator definitions for the owner studio. Activity is read from the environment ledger."""
import base64
import json
from functools import lru_cache
from pathlib import Path

from src.services.team_specialists import DEPS, authoring


@lru_cache(maxsize=1)
def preview_logo_url():
    logo = Path(__file__).resolve().parents[1] / "web" / "static" / "logo.svg"
    return "data:image/svg+xml;base64," + base64.b64encode(logo.read_bytes()).decode("ascii")


@lru_cache(maxsize=1)
def role_cards():
    directory = Path(__file__).resolve().parents[1] / "web"
    additions = json.loads((directory / "owner_team_roles.json").read_text(encoding="utf-8"))
    definitions = [{"id": DEPS[key], **record} for key, record in authoring().items()]
    return definitions + additions
