"""Protect the scoped preview workshop UI and honest integration copy."""
from fastapi.testclient import TestClient

from src.main import app




def test_public_details_match_glass_but_do_not_restyle_legal(monkeypatch):
    monkeypatch.setenv("DISABLE_LEGACY_REDIRECT", "1")
    with TestClient(app, base_url="https://narjis-workshop-preview.onrender.com") as client:
        for lang in ("ar", "en"):
            for subpath in ("services/chatbots", "ai-agent/social_media"):
                response = client.get(f"/{lang}/{subpath}")
                assert response.status_code == 200
                assert "narjis-workshop-detail-page.css" in response.text
            response = client.get(f"/{lang}/terms")
            assert response.status_code == 200
            assert "narjis-workshop-detail-page.css" not in response.text


