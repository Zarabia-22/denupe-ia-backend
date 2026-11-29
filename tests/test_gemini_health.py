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
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(gemini_health.genai, "Client", Client)

    with TestClient(app) as cliente:
        response = cliente.get("/api/ia/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["respuesta"] == "2"
    assert response.json()["modelo"] == "gemini-3.8-flash"
    assert recibido["model"] == "gemini-3.8-flash"
    assert recibido["timeout"] == 15_000
    assert recibido["cerrado"] is True
    assert getattr(recibido["config"], "thinking_config", None) is None


def test_gemini_health_permite_probar_modelo_alternativo_sin_cambiar_env(monkeypatch):
    from app import gemini_health

    recibido = {}

    class Models:
        def generate_content(self, **kwargs):
            recibido.update(kwargs)
            return SimpleNamespace(text="2")

    class Client:
        def __init__(self, **kwargs):
            self.models = Models()

        def close(self):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(gemini_health.genai, "Client", Client)

    with TestClient(app) as cliente:
        response = cliente.get("/api/ia/health?modelo=gemini-3.5-flash-lite")

    assert response.status_code == 200
    assert response.json()["modelo"] == "gemini-3.5-flash-lite"
    assert recibido["model"] == "gemini-3.5-flash-lite"
    assert __import__("os").environ["GEMINI_MODEL"] == "gemini-3.8-flash"


def test_gemini_health_rechaza_modelo_no_autorizado(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")

    with TestClient(app) as cliente:
        response = cliente.get("/api/ia/health?modelo=otro-modelo")

    assert response.status_code == 400
    assert response.json()["detail"]["categoria"] == "unsupported_model"


def test_gemini_health_registra_error_tecnico_sin_exponer_api_key(monkeypatch, caplog):
    from app import gemini_health

    secret = "fake-test-key"

    class Error504(Exception):
        status_code = 504

    class Models:
        def generate_content(self, **kwargs):
            raise Error504(f"Gateway timeout. api_key={secret}")

    class Client:
        def __init__(self, **kwargs):
            self.models = Models()

        def close(self):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", secret)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(gemini_health.genai, "Client", Client)

    with TestClient(app) as cliente:
        response = cliente.get("/api/ia/health")

    assert response.status_code == 503
    assert response.json()["detail"]["categoria"] == "provider_timeout"
    assert secret not in response.text
    assert secret not in caplog.text
    assert "Gateway timeout" in caplog.text
    assert "codigo_proveedor=504" in caplog.text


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
