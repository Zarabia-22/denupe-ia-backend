"""API HTTP para recomendaciones de categoría, entidad pública y revisión de denuncias DenuPe."""
from contextlib import asynccontextmanager
import os
from io import BytesIO

from PIL import Image, UnidentifiedImageError

from .middleware import RequestProtectionMiddleware

from fastapi import FastAPI, Query, HTTPException, Request
from starlette.datastructures import UploadFile as StarletteUploadFile
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from .predictor import cargar_modelo, sugerir_categoria
from .entidades import sugerir_entidad, cargar_directorio, listar_entidades_disponibles, resolver_distrito_por_punto, catalogo_distrital_por_categoria
from .schemas import DenunciaEntrada, SugerenciaSalida, EntidadEntrada, EntidadSalida, EntidadesDisponiblesSalida
from .backend_catalog import BackendCatalogError, consultar_matriz_distrital, consultar_resolutor_categoria
from .gemini_health import router as gemini_health_router

from .ai_review import (
    GeminiReviewError,
    RevisionDenunciaSalida,
    analizar_denuncia,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Fallar en el arranque si faltan los artefactos del clasificador actual.
    cargar_modelo()
    cargar_directorio()
    yield


app = FastAPI(
    title="DenuPe · Servicio de IA",
    description="Sugiere categorías y entidades públicas y revisa denuncias ciudadanas.",
    version="2.2.0",
    lifespan=lifespan,
)

app.add_middleware(RequestProtectionMiddleware)
app.include_router(gemini_health_router)

# CORS no autentica una API. En Flutter nativo no hace falta CORS.
origins = [s.strip() for s in os.getenv("CORS_ORIGINS", "").split(",") if s.strip()]
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )


@app.get("/health", tags=["Salud"])
def health():
    # Contrato existente conservado para Render y clientes de monitorización.
    return {"status": "ok", "modelo": "tfidf_logistic_regression_8"}


@app.get("/health/ready", tags=["Salud"])
def readiness():
    """Comprueba que el artefacto del modelo y el directorio local son utilizables."""
    modelo, vectorizador, metricas = cargar_modelo()
    entidades = cargar_directorio()
    return {
        "status": "ready",
        "modelo_version": metricas["version"],
        "categorias": len(modelo.classes_),
        "vocabulario": len(vectorizador.transformer_list[0][1].vocabulary_),
        "entidades_catalogo": len(entidades),
    }


@app.post(
    "/api/ia/sugerir-categoria",
    response_model=SugerenciaSalida,
    tags=["Predicción"],
)
def predecir(denuncia: DenunciaEntrada) -> SugerenciaSalida:
    return sugerir_categoria(denuncia.titulo, denuncia.descripcion)


@app.post(
    "/api/ia/revisar-denuncia",
    response_model=RevisionDenunciaSalida,
    tags=["Revisión inteligente"],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["titulo", "descripcion"],
                        "properties": {
                            "titulo": {"type": "string", "minLength": 5, "maxLength": 100},
                            "descripcion": {"type": "string", "minLength": 10, "maxLength": 500},
                            "categoria": {"type": "string", "maxLength": 80},
                            "ubicacion": {"type": "string", "maxLength": 200},
                            "imagenes": {
                                "type": "array",
                                "items": {"type": "string", "format": "binary"},
                                "description": "Hasta cuatro fotografías JPEG, PNG o WebP; campo opcional.",
                            },
                        },
                    },
                },
            },
        },
    },
)
async def revisar_denuncia(request: Request) -> RevisionDenunciaSalida:
    """Revisa texto y hasta cuatro fotografías. La respuesta nunca bloquea el envío."""
    try:
        async with request.form(max_files=5, max_fields=10) as form:
            titulo = form.get("titulo")
            descripcion = form.get("descripcion")
            categoria = form.get("categoria", "")
            ubicacion = form.get("ubicacion")
            if not isinstance(titulo, str) or not isinstance(descripcion, str):
                raise HTTPException(status_code=422, detail="Título y descripción son obligatorios.")
            titulo = titulo.strip()
            descripcion = descripcion.strip()
            categoria = categoria.strip() if isinstance(categoria, str) else ""
            ubicacion = ubicacion.strip() if isinstance(ubicacion, str) else None
            if not 5 <= len(titulo) <= 100:
                raise HTTPException(status_code=422, detail="El título debe tener entre 5 y 100 caracteres.")
            if not 10 <= len(descripcion) <= 500:
                raise HTTPException(status_code=422, detail="La descripción debe tener entre 10 y 500 caracteres.")
            if len(categoria) > 80 or (ubicacion is not None and len(ubicacion) > 200):
                raise HTTPException(status_code=422, detail="La categoría o ubicación supera la longitud permitida.")

            # Swagger puede enviar imagenes="" cuando el selector está vacío.
            imagenes = [
                value for value in form.getlist("imagenes")
                if isinstance(value, StarletteUploadFile) and value.filename
            ]
            if len(imagenes) > 4:
                raise HTTPException(status_code=413, detail="Se permite adjuntar como máximo cuatro fotografías.")

            imagenes_validas: list[tuple[bytes, str]] = []
            formatos = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
            max_imagen_bytes = 3 * 1024 * 1024
            max_pixeles = 20_000_000
            max_dimension = 12_000
            for imagen in imagenes:
                mime_type = imagen.content_type or ""
                if mime_type not in formatos:
                    raise HTTPException(status_code=415, detail="Formato de imagen no permitido. Usa JPEG, PNG o WebP.")
                contenido = await imagen.read(max_imagen_bytes + 1)
                if not contenido:
                    raise HTTPException(status_code=415, detail="Una fotografía está vacía o dañada.")
                if len(contenido) > max_imagen_bytes:
                    raise HTTPException(status_code=413, detail="Cada fotografía debe pesar como máximo 3 MB.")
                try:
                    with Image.open(BytesIO(contenido)) as foto:
                        ancho, alto = foto.size
                        if foto.format != formatos[mime_type]:
                            raise HTTPException(status_code=415, detail="El contenido de una fotografía no coincide con su formato.")
                        if ancho < 1 or alto < 1 or ancho > max_dimension or alto > max_dimension or ancho * alto > max_pixeles:
                            raise HTTPException(status_code=413, detail="Las dimensiones de una fotografía superan el límite permitido.")
                        foto.verify()
                except HTTPException:
                    raise
                except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
                    raise HTTPException(status_code=415, detail="Una fotografía está dañada o no es una imagen válida.")
                imagenes_validas.append((contenido, mime_type))

            try:
                return await run_in_threadpool(
                    analizar_denuncia,
                    titulo=titulo,
                    descripcion=descripcion,
                    categoria=categoria,
                    ubicacion=ubicacion or None,
                    imagenes=imagenes_validas,
                )
            except GeminiReviewError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="No se pudo interpretar el formulario multipart.") from exc


@app.get("/api/territorio/catalogo-distrital", tags=["Catálogo territorial"])
def catalogo_territorial(
    latitud: float = Query(ge=-90, le=90),
    longitud: float = Query(ge=-180, le=180),
):
    """Devuelve la matriz nacional solo después de resolver el punto GPS."""
    try:
        territorio = resolver_distrito_por_punto(latitud, longitud)
        matriz = consultar_matriz_distrital(territorio["ubigeo"])
    except BackendCatalogError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        **territorio,
        "categorias": matriz,
        "total_categorias": len(matriz),
        "categorias_con_entidad_relacionada": len(matriz),
        "fuente_catalogo": "PostgreSQL del backend principal DenuPe",
    }


@app.get("/api/territorio/resolver-distrito", tags=["Catálogo territorial"])
def resolver_territorio(
    latitud: float = Query(ge=-90, le=90),
    longitud: float = Query(ge=-180, le=180),
):
    """Resuelve distrito por polígono y comprueba la matriz nacional."""
    try:
        territorio = resolver_distrito_por_punto(latitud, longitud)
        matriz = consultar_matriz_distrital(territorio["ubigeo"])
    except BackendCatalogError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**territorio, "catalogo_completo": len(matriz) == 8}


@app.post(
    "/api/ia/sugerir-entidad",
    response_model=EntidadSalida,
    tags=["Derivación inteligente"],
)
def predecir_entidad(denuncia: EntidadEntrada) -> EntidadSalida:
    """GPS y matriz territorial del backend principal son requisitos previos a cualquier sugerencia."""
    if denuncia.latitud is None or denuncia.longitud is None:
        return EntidadSalida(sugerida=False, entidad=None,
            motivo="Primero registra la ubicación GPS. Sin coordenadas no se consulta ni asigna una entidad.")
    try:
        territorio = resolver_distrito_por_punto(denuncia.latitud, denuncia.longitud)
        consultar_matriz_distrital(territorio["ubigeo"])
        codigos = {
            "alumbrado público": "alumbrado", "seguridad ciudadana": "seguridad",
            "limpieza y residuos": "limpieza", "agua y saneamiento": "agua",
            "tránsito y transporte": "transito", "parques y áreas verdes": "areas_verdes",
            "vialidad e infraestructura": "infraestructura", "otros": "otros",
        }
        codigo = codigos.get(denuncia.categoria.casefold().strip())
        if not codigo:
            return EntidadSalida(sugerida=False, entidad=None, motivo="Categoría no reconocida por el catálogo territorial.")
        regla = consultar_resolutor_categoria(territorio["ubigeo"], codigo)
    except BackendCatalogError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        return EntidadSalida(sugerida=False, entidad=None, motivo=f"No se pudo validar el punto GPS: {exc}")
    if regla.get("requiere_gps") is not True or regla.get("asignar_solo_tras_gps") is not True:
        return EntidadSalida(sugerida=False, entidad=None, motivo="La regla territorial no permite una resolución sin GPS.")
    denuncia = denuncia.model_copy(update={
        "departamento": territorio["departamento"],
        "provincia": territorio["provincia"],
        "distrito": territorio["distrito"],
    })
    salida = sugerir_entidad(denuncia)
    if salida.entidad and salida.entidad.tipo == "revision_competencia":
        return EntidadSalida(sugerida=False, entidad=None,
            motivo=f"Se identificó el resolutor sectorial «{regla.get('entidad_nombre')}», pero falta verificar una entidad concreta para este punto. Mantén la selección manual.")
    return salida


@app.get(
    "/api/entidades/disponibles",
    response_model=EntidadesDisponiblesSalida,
    tags=["Catálogo de instituciones"],
)
def entidades_disponibles(
    latitud: float | None = Query(default=None, ge=-90, le=90),
    longitud: float | None = Query(default=None, ge=-180, le=180),
    # Parámetros antiguos aceptados temporalmente, pero no se usan para filtrar.
    categoria: str | None = Query(default=None, min_length=2, max_length=80),
    departamento: str | None = Query(default=None, min_length=2, max_length=80),
    provincia: str | None = Query(default=None, min_length=2, max_length=80),
    distrito: str | None = Query(default=None, min_length=2, max_length=80),
) -> EntidadesDisponiblesSalida:
    """Lista todas las entidades registradas en el distrito resuelto desde GPS."""
    if (latitud is None) != (longitud is None):
        raise HTTPException(status_code=422, detail="latitud y longitud deben enviarse juntas")
    if latitud is None or longitud is None:
        raise HTTPException(status_code=422, detail="La ubicación GPS es obligatoria para consultar entidades.")
    try:
        territorio = resolver_distrito_por_punto(latitud, longitud)
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=f"No se pudo resolver el distrito por GPS: {exc}") from exc

    items = listar_entidades_disponibles(
        categoria,
        territorio["departamento"],
        territorio["provincia"],
        territorio["distrito"],
        latitud,
        longitud,
    )
    tiene_revision = any(item.get("tipo") == "revision_competencia" for item in items)
    motivo = (
        "No hay instituciones públicas concretas registradas para este distrito. Se conserva la bandeja interna de revisión de competencia."
        if tiene_revision else
        "Se muestran todas las entidades registradas para el distrito, sin filtrar por la categoría de la denuncia."
    )
    return EntidadesDisponiblesSalida(entidades=items, motivo=motivo)
