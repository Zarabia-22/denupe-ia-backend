"""Pruebas del endpoint de conectividad de Gemini sin consumir cuota real."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app


def test_gemini_health_responde_ok_si_devuelve_dos(monkeypatch):
    from app import gemini_health

    recibido = {}

    class Models:
        def generate_content(self, **kwargs):
            recibido.update(kwargs)
            return SimpleNamespace(text="2")

    class Client:
        def __init__(self, **kwargs):
            recibido["timeout"] = kwargs["http_options"].timeout
            self.models = Models()

        def close(self):
            recibido["cerrado"] = True

    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test")
    monkeypatch.setattr(gemini_health.genai, "Client", Client)

    with TestClient(app) as cliente:
        response = cliente.get("/api/ia/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["respuesta"] == "2"
    assert response.json()["modelo"] == "gemini-test"
    assert recibido["timeout"] == 10_000
    assert recibido["cerrado"] is True


def test_gemini_health_identifica_cuota_o_rate_limit(monkeypatch):
    from app import gemini_health

    class Error429(Exception):
        status_code = 429

    class Models:
        def generate_content(self, **kwargs):
            raise Error429("quota exceeded")

    class Client:
        def __init__(self, **kwargs):
            self.models = Models()

        def close(self):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setattr(gemini_health.genai, "Client", Client)

    with TestClient(app) as cliente:
        response = cliente.get("/api/ia/health")

    assert response.status_code == 503
    assert response.json()["detail"]["categoria"] == "quota_or_rate_limit"
    assert "fake-test-key" not in response.text


def test_gemini_health_indica_si_falta_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with TestClient(app) as cliente:
        response = cliente.get("/api/ia/health")

    assert response.status_code == 503
    assert response.json()["detail"]["categoria"] == "not_configured"
