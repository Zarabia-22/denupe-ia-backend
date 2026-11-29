"""Pruebas de la revisión inteligente HU-IA03 sin llamadas reales a Gemini."""
from fastapi.testclient import TestClient

from app.ai_review import RevisionDenunciaSalida
from app.main import app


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


def test_revision_ignora_campo_imagenes_vacio_de_swagger(monkeypatch):
    from app import main

    monkeypatch.setattr(main, "analizar_denuncia", lambda **kwargs: SALIDA)
    with TestClient(app) as cliente:
        response = cliente.post(
            "/api/ia/revisar-denuncia",
            data={
                "titulo": "Basura acumulada en la avenida",
                "descripcion": "Hay bolsas de residuos acumuladas desde hace varios días.",
                "categoria": "Limpieza y residuos",
            },
            files=[("imagenes", (None, ""))],
        )
    assert response.status_code == 200
    assert response.json()["puede_continuar"] is True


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
            files=[("imagenes", ("bache.jpg", b"\xff\xd8\xff\xe0jpeg-data", "image/jpeg"))],
        )
    assert response.status_code == 200
    assert len(recibidos["imagenes"]) == 1
    assert recibidos["imagenes"][0][1] == "image/jpeg"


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
