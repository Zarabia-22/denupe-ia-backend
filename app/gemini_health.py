"""Endpoint mínimo para comprobar conectividad real con Gemini."""
import os
import time

from fastapi import APIRouter, HTTPException
from google import genai
from google.genai import types

router = APIRouter(tags=["Salud de Gemini"])


@router.get("/api/ia/health")
def verificar_gemini():
    """Envía una pregunta fija a Gemini y confirma si devuelve la respuesta esperada."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail={"status": "error", "categoria": "not_configured",
                    "mensaje": "GEMINI_API_KEY no está configurada."},
        )
    if not model:
        raise HTTPException(
            status_code=503,
            detail={"status": "error", "categoria": "not_configured",
                    "mensaje": "GEMINI_MODEL no está configurado."},
        )

    pregunta = "¿Cuánto es 1 + 1? Responde únicamente con el número."
    inicio = time.perf_counter()
    client = None
    try:
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=10_000),
        )
        response = client.models.generate_content(
            model=model,
            contents=pregunta,
            config=types.GenerateContentConfig(
                temperature=0,
                max_output_tokens=16,
                thinking_config=types.ThinkingConfig(thinking_level="LOW"),
            ),
        )
        respuesta = (response.text or "").strip()
        duracion_ms = round((time.perf_counter() - inicio) * 1000)
        if respuesta not in {"2", "2.", "2\n"}:
            raise HTTPException(
                status_code=502,
                detail={"status": "unexpected_response", "modelo": model,
                        "respuesta": respuesta[:80], "duracion_ms": duracion_ms},
            )
        return {
            "status": "ok",
            "proveedor": "Google Gemini",
            "modelo": model,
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
            404: "model_not_found",
            429: "quota_or_rate_limit",
            503: "provider_unavailable",
            504: "provider_timeout",
        }.get(code, "connection_error")
        raise HTTPException(
            status_code=503,
            detail={
                "status": "error",
                "categoria": categoria,
                "codigo_proveedor": code,
                "modelo": model,
                "duracion_ms": round((time.perf_counter() - inicio) * 1000),
                "mensaje": "Gemini no respondió correctamente. Revisa la cuota y los registros del servicio.",
            },
        ) from exc
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
