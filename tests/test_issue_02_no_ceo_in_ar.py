import re
from http import HTTPStatus
from pathlib import Path

from fastapi.testclient import TestClient
from src.main import app

LANDING = Path(__file__).resolve().parents[1] / "src/web/templates/landing.html"
LINES = LANDING.read_text(encoding="utf-8").split("\n")


def _find(needle):
    hits = [l for l in LINES if needle in l]
    assert hits, needle
    return hits








