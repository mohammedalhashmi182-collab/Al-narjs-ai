from fastapi.testclient import TestClient


def test_public_whatsapp_contact():
    from src.main import app
    with TestClient(app) as client:
        for path in ("/ar/home", "/en/home", "/ar/contact", "/en/contact", "/ar/voice", "/en/voice", "/ar/consult", "/en/consult"):
            response = client.get(path, follow_redirects=True)
            assert response.status_code == 200, path
            assert "https://wa.me/966540799266" in response.text, path
            assert "0540799266" not in response.text, path
            if path in ("/ar/home", "/en/home"):
                # Structured data may publish the official E.164 number.
                # Visible copy and tel: links stay off the homepage.
                assert response.text.count("+966540799266") == 2, path
                assert '"telephone": "+966540799266"' in response.text, path
                assert "tel:+966540799266" not in response.text, path
            else:
                assert "+966540799266" not in response.text, path
