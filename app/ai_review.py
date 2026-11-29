"""Servicio de revisión multimodal de denuncias mediante Gemini."""
import logging
import os
import re
from typing import Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field


logger = logging.getLogger(__name__)


def _detalle_error_seguro(
    exc: Exception,
    *,
    api_key: str,
    datos_denuncia: tuple[str, ...],
) -> str:
    """Sanea el mensaje del SDK antes de escribirlo en los logs."""
    detalle = str(getattr(exc, "message", None) or str(exc))
    for valor in (api_key, *datos_denuncia):
        if valor:
            detalle = detalle.replace(valor, "[REDACTADO]")
    detalle = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[API_KEY_REDACTADA]", detalle)
    detalle = re.sub(r"(?i)(bearer\\s+)[^\\s,;]+", r"\\1[REDACTADO]", detalle)
    detalle = re.sub(r"(?i)(key=)[^&\\s]+", r"\\1[REDACTADO]", detalle)
    return detalle[:600] if detalle else "Sin detalle proporcionado por el SDK."


PROMPT_REVISION_DENUNCIA = """
Eres un asistente especializado en revisar denuncias ciudadanas para DenuPe.
Analiza únicamente la información textual y las fotografías proporcionadas.
Evalúa claridad y coherencia de la descripción, datos importantes que podrían
faltar, correspondencia con la categoría, coherencia con la ubicación indicada
y pertinencia/legibilidad de las fotografías.

Reglas obligatorias:
- No inventes hechos, fechas, ubicaciones, personas ni circunstancias.
- No afirmes que un hecho es verdadero por aparecer en una fotografía.
- No identifiques personas ni atribuyas culpabilidad o responsabilidad legal.
- No solicites DNI, teléfonos, nombres ni otros datos personales.
- Si una fotografía no permite apreciar el incidente, explica esa limitación.
- No exijas fotografías: pueden no ser necesarias para todos los incidentes.
- Si la información es suficiente, devuelve observaciones vacías.
- Formula recomendaciones concretas, breves, respetuosas y opcionales.
- Distingue hechos observables de inferencias y expresa incertidumbre.
- El ciudadano conserva siempre la decisión final. Nunca rechaces una denuncia.
- La revisión nunca debe impedir que el ciudadano continúe con el envío.

Devuelve exclusivamente el objeto que cumpla el esquema JSON indicado.
"""


class ObservacionRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tipo: Literal["informacion_faltante", "claridad", "categoria", "ubicacion", "evidencia"]
    campo: Literal["descripcion", "categoria", "ubicacion", "fotografias"]
    mensaje: str = Field(min_length=3, max_length=300)
    recomendacion: str = Field(min_length=3, max_length=300)
    severidad: Literal["baja", "media", "alta"]


class RevisionDenunciaSalida(BaseModel):
    model_config = ConfigDict(extra="forbid")
    estado_revision: Literal["correcta", "requiere_mejoras", "informacion_insuficiente"]
    resumen: str = Field(min_length=3, max_length=500)
    calidad_descripcion: Literal["buena", "regular", "insuficiente"]
    observaciones: list[ObservacionRevision] = Field(default_factory=list, max_length=12)
    aspectos_correctos: list[str] = Field(default_factory=list, max_length=8)
    puede_continuar: bool


class GeminiReviewError(Exception):
    """Error controlado al solicitar o validar una revisión con Gemini."""


def analizar_denuncia(
    *,
    titulo: str,
    descripcion: str,
    categoria: str,
    ubicacion: str | None,
    imagenes: list[tuple[bytes, str]],
) -> RevisionDenunciaSalida:
    """Analiza texto e imágenes; requiere GEMINI_API_KEY configurada en el servidor."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiReviewError("El servicio de revisión con IA no está configurado.")

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    client = genai.Client(api_key=api_key)
    contexto = (
        "Revisa esta denuncia ciudadana. No la reescribas ni la envíes. "
        "Devuelve observaciones accionables y opcionales.\n"
        f"Título: {titulo}\n"
        f"Descripción: {descripcion}\n"
        f"Categoría seleccionada: {categoria or 'No especificada'}\n"
        f"Ubicación indicada: {ubicacion or 'No especificada'}\n"
        f"Número de fotografías adjuntas: {len(imagenes)}"
    )
    partes: list[types.Part] = [types.Part.from_text(text=contexto)]
    for contenido, mime_type in imagenes:
        partes.append(types.Part.from_bytes(data=contenido, mime_type=mime_type))

    try:
        response = client.models.generate_content(
            model=model,
            contents=partes,
            config=types.GenerateContentConfig(
                system_instruction=PROMPT_REVISION_DENUNCIA,
                response_mime_type="application/json",
                response_schema=RevisionDenunciaSalida,
                temperature=0.2,
            ),
        )
        if not response.text:
            raise GeminiReviewError("Gemini no devolvió una respuesta utilizable.")
        salida = RevisionDenunciaSalida.model_validate_json(response.text)
        # HU-IA03 nunca bloquea el envío, aunque el modelo intente indicar lo contrario.
        return salida.model_copy(update={"puede_continuar": True})
    except GeminiReviewError:
        raise
    except Exception as exc:
        # No registrar prompt, imágenes, credenciales ni traceback con datos potencialmente sensibles.
        detalle_seguro = _detalle_error_seguro(
            exc,
            api_key=api_key,
            datos_denuncia=(titulo, descripcion, categoria, ubicacion or ""),
        )
        logger.error(
            "Fallo en revisión Gemini: tipo=%s status_code=%s code=%s detalle=%s",
            type(exc).__name__,
            getattr(exc, "status_code", None),
            getattr(exc, "code", None),
            detalle_seguro,
        )
        raise GeminiReviewError("No fue posible completar la revisión con IA.") from exc
