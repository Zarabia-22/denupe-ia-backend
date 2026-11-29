"""Pruebas de la revisión inteligente HU-IA03 sin llamadas reales a Gemini."""
from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.ai_review import RevisionDenunciaSalida
from app.main import app


def imagen_png():
    buffer = BytesIO()
    Image.new("RGB", (16, 16), "white").save(buffer, format="PNG")
    return buffer.getvalue()


SALIDA = RevisionDenunciaSalida(
    estado_revision="requiere_mejoras",
    resumen="La denuncia puede aportar más detalles temporales.",
    calidad_descripcion="regular",
    observaciones=[{
        "tipo": "informacion_faltante",
        "campo": "descripcion",
        "mensaje": "No se indica desde cuándo ocurre el problema.",
        "recomendacion": "Podrías indicar desde cuándo ocurre el problema.",
        "severidad": "media",
    }],
    aspectos_correctos=["La categoría está especificada."],
    puede_continuar=True,
)


def test_revision_devuelve_recomendaciones_y_no_bloquea(monkeypatch):
    from app import main

    monkeypatch.setattr(main, "analizar_denuncia", lambda **kwargs: SALIDA)
    with TestClient(app) as cliente:
        response = cliente.post(
            "/api/ia/revisar-denuncia",
            data={
                "titulo": "Basura acumulada en la avenida",
                "descripcion": "Hay bolsas de residuos acumuladas desde hace varios días.",
                "categoria": "Limpieza y residuos",
                "ubicacion": "Miraflores, Lima",
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["estado_revision"] == "requiere_mejoras"
    assert body["observaciones"][0]["campo"] == "descripcion"
    assert body["puede_continuar"] is True


def test_openapi_declara_imagenes_como_archivos_para_swagger():
    schema = app.openapi()
    operation = schema["paths"]["/api/ia/revisar-denuncia"]["post"]
    request_schema = operation["requestBody"]["content"]["multipart/form-data"]["schema"]
    if "$ref" in request_schema:
        schema_name = request_schema["$ref"].rsplit("/", 1)[-1]
        request_schema = schema["components"]["schemas"][schema_name]

    imagenes_schema = request_schema["properties"]["imagenes"]
    # FastAPI puede representar un campo opcional como anyOf [array, null].
    # Buscamos la variante de array sin exigir que "type" esté en el nivel raíz.
    variantes = imagenes_schema.get("anyOf", [imagenes_schema])
    esquema_archivos = next(
        variante for variante in variantes if variante.get("type") == "array"
    )
    assert esquema_archivos["items"]["type"] == "string"
    assert esquema_archivos["items"]["format"] == "binary"


def test_revision_admite_fotografia(monkeypatch):
    from app import main

    recibidos = {}

    def fake_review(**kwargs):
        recibidos.update(kwargs)
        return SALIDA

    monkeypatch.setattr(main, "analizar_denuncia", fake_review)
    with TestClient(app) as cliente:
        response = cliente.post(
            "/api/ia/revisar-denuncia",
            data={
                "titulo": "Bache peligroso en la avenida",
                "descripcion": "Existe un hueco profundo en medio de la calzada.",
                "categoria": "Vialidad e infraestructura",
            },
            files=[("imagenes", ("bache.png", imagen_png(), "image/png"))],
        )
    assert response.status_code == 200
    assert len(recibidos["imagenes"]) == 1
    assert recibidos["imagenes"][0][1] == "image/png"


def test_revision_rechaza_tipo_de_archivo_no_permitido(monkeypatch):
    from app import main

    monkeypatch.setattr(main, "analizar_denuncia", lambda **kwargs: SALIDA)
    with TestClient(app) as cliente:
        response = cliente.post(
            "/api/ia/revisar-denuncia",
            data={
                "titulo": "Bache peligroso en la avenida",
                "descripcion": "Existe un hueco profundo en medio de la calzada.",
                "categoria": "Vialidad e infraestructura",
            },
            files=[("imagenes", ("archivo.svg", b"<svg/>", "image/svg+xml"))],
        )
    assert response.status_code == 415


def test_revision_sin_api_key_responde_servicio_no_disponible(monkeypatch):
    from app import main
    from app.ai_review import GeminiReviewError

    def no_configurado(**kwargs):
        raise GeminiReviewError("El servicio de revisión con IA no está configurado.")

    monkeypatch.setattr(main, "analizar_denuncia", no_configurado)
    with TestClient(app) as cliente:
        response = cliente.post(
            "/api/ia/revisar-denuncia",
            data={
                "titulo": "Bache peligroso en la avenida",
                "descripcion": "Existe un hueco profundo en medio de la calzada.",
                "categoria": "Vialidad e infraestructura",
            },
        )
    assert response.status_code == 503



def test_detalle_error_seguro_redacta_credenciales_y_datos_personales():
    from app.ai_review import _detalle_error_seguro

    api_key = "AIzaSySecretKeyForUnitTest123456789"
    titulo = "Título privado de prueba"
    descripcion = "Descripción privada de prueba"
    error = RuntimeError(
        f"API key {api_key}; título {titulo}; descripción {descripcion}; "
        "Gemini returned 429 RESOURCE_EXHAUSTED"
    )

    detalle = _detalle_error_seguro(
        error,
        api_key=api_key,
        datos_denuncia=(titulo, descripcion, "Categoría privada", "Ubicación privada"),
    )

    assert api_key not in detalle
    assert titulo not in detalle
    assert descripcion not in detalle
    assert "429 RESOURCE_EXHAUSTED" in detalle


def test_swagger_declara_selector_de_archivos_y_campo_opcional():
    schema = app.openapi()
    operation = schema["paths"]["/api/ia/revisar-denuncia"]["post"]
    request_schema = operation["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert "imagenes" not in request_schema.get("required", [])
    assert request_schema["properties"]["imagenes"]["items"] == {
        "type": "string", "format": "binary"
    }


def test_multipart_imagenes_vacio_se_interpreta_como_sin_fotos(monkeypatch):
    from app import main

    recibidos = {}
    monkeypatch.setattr(main, "analizar_denuncia", lambda **kwargs: recibidos.update(kwargs) or SALIDA)
    with TestClient(app) as cliente:
        response = cliente.post(
            "/api/ia/revisar-denuncia",
            data={
                "titulo": "Bache peligroso en la avenida",
                "descripcion": "Existe un hueco profundo en medio de la calzada.",
            },
            files=[("imagenes", (None, "", "text/plain"))],
        )
    assert response.status_code == 200
    assert recibidos["imagenes"] == []


def test_revision_rechaza_imagen_corrupta(monkeypatch):
    from app import main

    monkeypatch.setattr(main, "analizar_denuncia", lambda **kwargs: SALIDA)
    with TestClient(app) as cliente:
        response = cliente.post(
            "/api/ia/revisar-denuncia",
            data={
                "titulo": "Bache peligroso en la avenida",
                "descripcion": "Existe un hueco profundo en medio de la calzada.",
            },
            files=[("imagenes", ("bache.png", b"\\x89PNG\\r\\n\\x1a\\ncontenido-falso", "image/png"))],
        )
    assert response.status_code == 415


def test_revision_rechaza_texto_solo_espacios(monkeypatch):
    from app import main

    monkeypatch.setattr(main, "analizar_denuncia", lambda **kwargs: SALIDA)
    with TestClient(app) as cliente:
        response = cliente.post(
            "/api/ia/revisar-denuncia",
            data={"titulo": "     ", "descripcion": "          "},
        )
    assert response.status_code == 422


def test_gemini_reintenta_503_y_finaliza_correctamente(monkeypatch):
    from types import SimpleNamespace
    from app import ai_review

    llamadas = {"total": 0, "cerrado": False}

    class Error503(Exception):
        status_code = 503

    class Models:
        def generate_content(self, **kwargs):
            llamadas["total"] += 1
            if llamadas["total"] == 1:
                raise Error503("temporal")
            return SimpleNamespace(text=SALIDA.model_dump_json())

    class Client:
        def __init__(self, **kwargs):
            self.models = Models()
        def close(self):
            llamadas["cerrado"] = True

    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setattr(ai_review.genai, "Client", Client)
    monkeypatch.setattr(ai_review.time, "sleep", lambda _: None)
    resultado = ai_review.analizar_denuncia(
        titulo="Bache peligroso", descripcion="Existe un hueco profundo en la calzada.",
        categoria="", ubicacion=None, imagenes=[],
    )
    assert resultado.puede_continuar is True
    assert llamadas == {"total": 2, "cerrado": True}


def test_gemini_no_reintenta_credenciales_invalidas(monkeypatch):
    from app import ai_review

    llamadas = {"total": 0}

    class Error401(Exception):
        status_code = 401

    class Models:
        def generate_content(self, **kwargs):
            llamadas["total"] += 1
            raise Error401("invalid credentials")

    class Client:
        def __init__(self, **kwargs):
            self.models = Models()
        def close(self):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setattr(ai_review.genai, "Client", Client)
    monkeypatch.setattr(ai_review.time, "sleep", lambda _: None)
    with pytest.raises(ai_review.GeminiReviewError):
        ai_review.analizar_denuncia(
            titulo="Bache peligroso", descripcion="Existe un hueco profundo en la calzada.",
            categoria="", ubicacion=None, imagenes=[],
        )
    assert llamadas["total"] == 1


def test_gemini_no_reintenta_respuesta_json_invalida(monkeypatch):
    from types import SimpleNamespace
    from app import ai_review

    llamadas = {"total": 0}

    class Models:
        def generate_content(self, **kwargs):
            llamadas["total"] += 1
            return SimpleNamespace(text="{json-invalido")

    class Client:
        def __init__(self, **kwargs):
            self.models = Models()
        def close(self):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setattr(ai_review.genai, "Client", Client)
    with pytest.raises(ai_review.GeminiReviewError):
        ai_review.analizar_denuncia(
            titulo="Bache peligroso", descripcion="Existe un hueco profundo en la calzada.",
            categoria="", ubicacion=None, imagenes=[],
        )
    assert llamadas["total"] == 1


def test_gemini_configura_thinking_low_y_timeout_por_intento(monkeypatch):
    from types import SimpleNamespace
    from app import ai_review

    recibido = {}
    class Models:
        def generate_content(self, **kwargs):
            recibido["config"] = kwargs["config"]
            return SimpleNamespace(text=SALIDA.model_dump_json())
    class Client:
        def __init__(self, **kwargs):
            recibido["http_options"] = kwargs["http_options"]
            self.models = Models()
        def close(self):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setattr(ai_review.genai, "Client", Client)
    resultado = ai_review.analizar_denuncia(
        titulo="Bache peligroso", descripcion="Existe un hueco profundo en la calzada.",
        categoria="", ubicacion=None, imagenes=[],
    )
    assert resultado.puede_continuar is True
    assert recibido["http_options"].timeout == ai_review.TIMEOUT_INTENTO_GEMINI_MS
    assert ai_review.TIEMPO_TOTAL_GEMINI_SEGUNDOS == 45.0
    assert recibido["config"].thinking_config.thinking_level == "LOW"


def test_gemini_usa_backoff_exponencial_con_jitter_y_maximo_tres_intentos(monkeypatch):
    from types import SimpleNamespace
    from app import ai_review

    llamadas = {"total": 0}
    esperas = []
    class Error503(Exception):
        status_code = 503
    class Models:
        def generate_content(self, **kwargs):
            llamadas["total"] += 1
            if llamadas["total"] < 3:
                raise Error503("temporal")
            return SimpleNamespace(text=SALIDA.model_dump_json())
    class Client:
        def __init__(self, **kwargs):
            self.models = Models()
        def close(self):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setattr(ai_review.genai, "Client", Client)
    monkeypatch.setattr(ai_review.random, "uniform", lambda low, high: high / 2)
    monkeypatch.setattr(ai_review.time, "sleep", esperas.append)
    salida = ai_review.analizar_denuncia(
        titulo="Bache peligroso", descripcion="Existe un hueco profundo en la calzada.",
        categoria="", ubicacion=None, imagenes=[],
    )
    assert salida.puede_continuar is True
    assert llamadas["total"] == 3
    assert esperas == [0.5, 1.0]


def test_gemini_404_se_clasifica_y_no_se_reintenta(monkeypatch, caplog):
    from app import ai_review

    llamadas = {"total": 0}
    class Error404(Exception):
        status_code = 404
    class Models:
        def generate_content(self, **kwargs):
            llamadas["total"] += 1
            raise Error404("model not found")
    class Client:
        def __init__(self, **kwargs):
            self.models = Models()
        def close(self):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setattr(ai_review.genai, "Client", Client)
    with pytest.raises(ai_review.GeminiReviewError):
        ai_review.analizar_denuncia(
            titulo="Bache peligroso", descripcion="Existe un hueco profundo en la calzada.",
            categoria="", ubicacion=None, imagenes=[],
        )
    assert llamadas["total"] == 1
    assert "categoria=not_found" in caplog.text
    assert "model not found" in caplog.text


@pytest.mark.parametrize("status_code, categoria", [
    (429, "rate_limited"),
    (503, "service_unavailable"),
    (504, "gateway_timeout"),
])
def test_clasifica_codigos_transitorios_gemini(status_code, categoria):
    from app.ai_review import _categoria_error

    error = type("GeminiError", (Exception,), {"status_code": status_code})("temporal")
    assert _categoria_error(error) == categoria



def test_normaliza_tipos_semanticos_de_gemini():
    from app.ai_review import ObservacionRevision

    ubicacion = ObservacionRevision(
        tipo="ubicacion_imprecisa",
        campo="ubicacion",
        mensaje="La ubicación no precisa la avenida.",
        recomendacion="Puedes añadir una referencia cercana.",
        severidad="media",
    )
    evidencia = ObservacionRevision(
        tipo="evidencia_ausente",
        campo="fotografias",
        mensaje="No se adjuntaron fotografías.",
        recomendacion="Si tienes imágenes útiles, puedes adjuntarlas.",
        severidad="baja",
    )

    assert ubicacion.tipo == "ubicacion"
    assert evidencia.tipo == "evidencia"


def test_gemini_no_reintenta_cuota_diaria_agotada(monkeypatch, caplog):
    from app import ai_review

    llamadas = {"total": 0}

    class Error429Cuota(Exception):
        status_code = 429

    class Models:
        def generate_content(self, **kwargs):
            llamadas["total"] += 1
            raise Error429Cuota(
                "Quota exceeded for metric generate_content_free_tier_requests; "
                "Generate content requests per day limit exceeded on Free Tier."
            )

    class Client:
        def __init__(self, **kwargs):
            self.models = Models()
        def close(self):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    monkeypatch.setattr(ai_review.genai, "Client", Client)
    monkeypatch.setattr(ai_review.time, "sleep", lambda _: None)

    with pytest.raises(ai_review.GeminiReviewError):
        ai_review.analizar_denuncia(
            titulo="Bache peligroso",
            descripcion="Existe un hueco profundo en la calzada.",
            categoria="",
            ubicacion=None,
            imagenes=[],
        )

    assert llamadas["total"] == 1
    assert "categoria=rate_limited" in caplog.text
