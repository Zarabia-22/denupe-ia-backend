"""Endpoint mínimo para comprobar conectividad real con Gemini."""
import logging
import os
import re
import time

from fastapi import APIRouter, HTTPException, Query
from google import genai
from google.genai import types

router = APIRouter(tags=["Salud de Gemini"])
logger = logging.getLogger(__name__)

MODELO_ALTERNATIVO = "gemini-3.5-flash-lite"


def _mensaje_tecnico_seguro(exc: Exception, api_key: str) -> str:
    """Conserva el diagnóstico del proveedor, ocultando posibles secretos."""
    mensaje = str(exc).replace(api_key, "[REDACTED]") if api_key else str(exc)
    mensaje = re.sub(
        r"(?i)(api[_ -]?key|key|authorization|bearer)(\s*[:=]\s*|\s+)[^\s,;]+",
        r"\1\2[REDACTED]",
        mensaje,
    )
    return mensaje[:1000]


@router.get("/api/ia/health")
def verificar_gemini(
    modelo: str | None = Query(
        default=None,
        description="Modelo opcional para la prueba. Admite el configurado en GEMINI_MODEL o gemini-3.5-flash-lite.",
    ),
):
    """Envía una pregunta fija a Gemini y registra diagnóstico seguro del proveedor."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    modelo_principal = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail={"status": "error", "categoria": "not_configured",
                    "mensaje": "GEMINI_API_KEY no está configurada."},
        )
    if not modelo_principal:
        raise HTTPException(
            status_code=503,
            detail={"status": "error", "categoria": "not_configured",
                    "mensaje": "GEMINI_MODEL no está configurado."},
        )

    modelo_solicitado = (modelo or modelo_principal).strip()
    modelos_permitidos = {modelo_principal, MODELO_ALTERNATIVO}
    if modelo_solicitado not in modelos_permitidos:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "error",
                "categoria": "unsupported_model",
                "mensaje": "Solo se permite probar el modelo configurado o gemini-3.5-flash-lite.",
                "modelos_permitidos": sorted(modelos_permitidos),
            },
        )

    pregunta = "¿Cuánto es 1 + 1? Responde únicamente con el número."
    inicio = time.perf_counter()
    client = None
    try:
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=15_000),
        )
        # No se fija thinking_level: así la prueba es compatible con las
        # familias Gemini 2.5 y Gemini 3, y mide solo una generación sencilla.
        response = client.models.generate_content(
            model=modelo_solicitado,
            contents=pregunta,
            config=types.GenerateContentConfig(
                temperature=0,
                max_output_tokens=16,
            ),
        )
        respuesta = (response.text or "").strip()
        duracion_ms = round((time.perf_counter() - inicio) * 1000)
        if respuesta not in {"2", "2."}:
            logger.warning(
                "Gemini health devolvió una respuesta inesperada: modelo=%s duracion_ms=%s",
                modelo_solicitado, duracion_ms,
            )
            raise HTTPException(
                status_code=502,
                detail={"status": "unexpected_response", "modelo": modelo_solicitado,
                        "duracion_ms": duracion_ms},
            )
        logger.info(
            "Gemini health OK: modelo=%s duracion_ms=%s",
            modelo_solicitado, duracion_ms,
        )
        return {
            "status": "ok",
            "proveedor": "Google Gemini",
            "modelo": modelo_solicitado,
            "pregunta": pregunta,
            "respuesta": respuesta,
            "duracion_ms": duracion_ms,
        }
    except HTTPException:
        raise
    except Exception as exc:
        code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
        try:
            code = int(code)
        except (TypeError, ValueError):
            code = None
        categoria = {
            400: "invalid_request",
            401: "authentication_error",
            403: "permission_denied",
            404: "model_not_found",
            429: "quota_or_rate_limit",
            500: "provider_internal_error",
            502: "provider_bad_gateway",
            503: "provider_unavailable",
            504: "provider_timeout",
        }.get(code, "connection_error")
        duracion_ms = round((time.perf_counter() - inicio) * 1000)
        mensaje_tecnico = _mensaje_tecnico_seguro(exc, api_key)
        # El detalle técnico queda solo en los logs de Render; nunca se devuelve
        # al cliente para evitar filtrar credenciales o datos internos.
        logger.error(
            "Gemini health falló: modelo=%s codigo_proveedor=%s categoria=%s "
            "duracion_ms=%s error_tecnico=%s",
            modelo_solicitado, code, categoria, duracion_ms, mensaje_tecnico,
        )
        raise HTTPException(
            status_code=503,
            detail={
                "status": "error",
                "categoria": categoria,
                "codigo_proveedor": code,
                "modelo": modelo_solicitado,
                "duracion_ms": duracion_ms,
                "mensaje": "Gemini no respondió correctamente. Consulta los registros del servicio para el diagnóstico técnico.",
            },
        ) from exc
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                logger.warning("No se pudo cerrar el cliente de Gemini tras la prueba de salud.")
