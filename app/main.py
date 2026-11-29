"""API HTTP para recomendaciones de categoría, entidad pública y revisión de denuncias DenuPe."""
from contextlib import asynccontextmanager
import os

from .middleware import RequestProtectionMiddleware

from fastapi import FastAPI, Query, HTTPException, Form, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from .predictor import cargar_modelo, sugerir_categoria
from .entidades import sugerir_entidad, cargar_directorio, listar_entidades_disponibles, resolver_distrito_por_punto, catalogo_distrital_por_categoria
from .schemas import DenunciaEntrada, SugerenciaSalida, EntidadEntrada, EntidadSalida, EntidadesDisponiblesSalida
from .backend_catalog import BackendCatalogError, consultar_matriz_distrital, consultar_resolutor_categoria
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
)
async def revisar_denuncia(
    titulo: str = Form(min_length=5, max_length=100),
    descripcion: str = Form(min_length=10, max_length=500),
    categoria: str = Form(default="", max_length=80),
    ubicacion: str | None = Form(default=None, max_length=200),
    imagenes: list[UploadFile | str] | None = File(default=None),
) -> RevisionDenunciaSalida:
    """Revisa texto y hasta cuatro fotografías. La respuesta nunca bloquea el envío."""
    # Swagger UI puede enviar el campo vacío como texto en vez de omitirlo.
    # Se ignoran únicamente esos valores vacíos; cualquier texto no vacío se rechaza.
    archivos = []
    for item in (imagenes or []):
        if isinstance(item, str):
            if item.strip():
                raise HTTPException(status_code=422, detail="El campo imagenes debe contener archivos, no texto.")
            continue
        archivos.append(item)
    imagenes = archivos

    if len(imagenes) > 4:
        raise HTTPException(status_code=413, detail="Se permite adjuntar como máximo cuatro fotografías.")

    imagenes_validas: list[tuple[bytes, str]] = []
    formatos = {"image/jpeg", "image/png", "image/webp"}
    max_imagen_bytes = 3 * 1024 * 1024
    firmas = {
        "image/jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
        "image/png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/webp": lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    }

    for imagen in imagenes:
        if imagen.content_type not in formatos:
            raise HTTPException(status_code=415, detail="Formato de imagen no permitido. Usa JPEG, PNG o WebP.")
        contenido = await imagen.read(max_imagen_bytes + 1)
        if len(contenido) > max_imagen_bytes:
            raise HTTPException(status_code=413, detail="Cada fotografía debe pesar como máximo 3 MB.")
        if not firmas[imagen.content_type](contenido):
            raise HTTPException(status_code=415, detail="El contenido de una fotografía no coincide con su formato.")
        imagenes_validas.append((contenido, imagen.content_type))

    try:
        return await run_in_threadpool(
            analizar_denuncia,
            titulo=titulo.strip(),
            descripcion=descripcion.strip(),
            categoria=categoria.strip(),
            ubicacion=ubicacion.strip() if ubicacion else None,
            imagenes=imagenes_validas,
        )
    except GeminiReviewError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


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
