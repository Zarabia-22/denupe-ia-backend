# DenuPe — Backend de inteligencia artificial

Microservicio REST que complementa la plataforma [DenuPe](https://github.com/Zarabia-22/denupe). Ofrece clasificación asistida de denuncias y funciones de resolución territorial para apoyar la identificación de opciones de atención.

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white" alt="Python 3.11" />
  <img src="https://img.shields.io/badge/FastAPI-REST%20API-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Modelo-TF--IDF%20%2B%20Logistic%20Regression-6A5ACD" alt="Modelo de clasificación" />
  <img src="https://img.shields.io/badge/Deploy-Render-46E3B7?logo=render&logoColor=black" alt="Render" />
</p>

## 1. Propósito y límites

Este repositorio contiene el microservicio de IA; no es el backend principal ni una aplicación móvil. Genera recomendaciones a partir del texto y la ubicación recibidos.

- Recomienda una categoría de denuncia a partir del título y la descripción.
- Resuelve distrito y UBIGEO a partir de coordenadas GPS y límites geográficos.
- Consulta la matriz territorial centralizada en el backend principal DenuPe.
- Apoya la identificación de una posible entidad receptora usando reglas y fuentes geográficas.
- Devuelve abstención cuando no existe evidencia suficiente.

**La recomendación no constituye una derivación administrativa ni una confirmación legal de competencia.** La decisión final corresponde a la persona usuaria y a los procesos responsables de DenuPe.

## 2. Relación con los otros repositorios

| Componente | Responsabilidad |
|---|---|
| [denupe](https://github.com/Zarabia-22/denupe) | Cliente Flutter. |
| [denupe-backend](https://github.com/Zarabia-22/denupe-backend) | Backend principal, PostgreSQL, autenticación, permisos y proxy de IA. |
| **denupe-ia-backend** | Clasificación de categorías y resolución territorial/recomendación asistida. |

En el flujo de la aplicación, Flutter se comunica con denupe-backend. El backend principal reenvía las solicitudes autorizadas a este microservicio mediante HTTP. El microservicio consulta el catálogo territorial del backend principal por HTTPS; no administra la base PostgreSQL principal.

    Flutter
       |
       v
    DenuPe Backend (API principal)
       |
       | proxy HTTP
       v
    DenuPe IA Backend
       |-- Clasificación de categoría
       |-- Resolución GPS -> distrito / UBIGEO
       |-- Reglas y fuentes geográficas
       |
       +----> DenuPe Backend: matriz territorial por UBIGEO

## 3. Servicio desplegado y documentación

- **Servicio Render:** https://denupe-ia-backend.onrender.com
- **Swagger UI:** https://denupe-ia-backend.onrender.com/docs
- **OpenAPI:** https://denupe-ia-backend.onrender.com/openapi.json
- **Health:** https://denupe-ia-backend.onrender.com/health
- **Readiness:** https://denupe-ia-backend.onrender.com/health/ready

Estos enlaces identifican el servicio configurado para el proyecto. Su presencia aquí no garantiza disponibilidad continua; consulta los endpoints de salud y el panel de Render para conocer el estado operativo.

## 4. Funcionalidades

### Clasificación de categoría

- Recibe título y descripción.
- Normaliza el texto y aplica representación TF-IDF de palabras y caracteres.
- Utiliza un clasificador de regresión logística multiclase.
- Evalúa confianza, separación entre clases y cobertura de vocabulario antes de recomendar.
- Puede abstenerse si la entrada es ambigua o no alcanza los controles establecidos.

### Resolución territorial

- Recibe latitud y longitud.
- Identifica el polígono distrital correspondiente y obtiene el UBIGEO.
- Consulta la matriz de ocho categorías del backend principal.
- Devuelve datos territoriales y opciones asociadas al distrito.

### Recomendación de entidad

- Considera categoría, ubicación GPS, reglas territoriales y fuentes geográficas disponibles.
- Puede verificar jurisdicciones o coberturas sectoriales cuando existe una fuente apropiada.
- Recomienda una entidad concreta solo si la evidencia disponible permite sostener la identificación.
- Si la información es insuficiente o ambigua, responde con abstención para mantener la selección manual o revisión correspondiente.

### Categorías soportadas

| Código | Categoría |
|---|---|
| alumbrado | Alumbrado público |
| seguridad | Seguridad ciudadana |
| limpieza | Limpieza y residuos |
| agua | Agua y saneamiento |
| transito | Tránsito y transporte |
| areas_verdes | Parques y áreas verdes |
| infraestructura | Vialidad e infraestructura |
| otros | Otros |

Los códigos deben coincidir con el catálogo central y los contratos del cliente. Que una categoría exista en la matriz no demuestra que una institución concreta sea competente en todos los casos.

## 5. Tecnologías

- Python 3.11.
- FastAPI y Uvicorn.
- Pydantic para contratos de entrada y salida.
- scikit-learn para TF-IDF y regresión logística.
- NumPy y SciPy para operaciones numéricas.
- Joblib para cargar artefactos del modelo.
- HTTPX para consultar el backend principal.
- Pytest para pruebas.
- Docker y Render para empaquetado y despliegue.

Las dependencias de ejecución están declaradas en requirements.txt; las herramientas de desarrollo y pruebas, en requirements-dev.txt.

## 6. Requisitos e instalación

Requisitos: Python 3.11, Git y pip. Docker es necesario solo si deseas construir la imagen.

Clonar:

    git clone https://github.com/Zarabia-22/denupe-ia-backend.git
    cd denupe-ia-backend

Crear un entorno virtual.

Windows PowerShell:

    py -3.11 -m venv .venv
    .\.venv\Scripts\Activate.ps1

Linux / macOS:

    python3.11 -m venv .venv
    source .venv/bin/activate

Instalar dependencias:

    python -m pip install --upgrade pip
    pip install -r requirements-dev.txt

Para instalar solo dependencias de ejecución:

    pip install -r requirements.txt

### Variables de entorno

Copia .env.example a .env si necesitas personalizar la configuración. No subas el archivo local ni credenciales.

| Variable | Propósito |
|---|---|
| DENUPE_BACKEND_BASE_URL | URL del backend principal que expone la matriz territorial. |
| DENUPE_BACKEND_TIMEOUT_SECONDS | Timeout para la consulta al backend principal. |
| DISTRITOS_MAPSERVER_URL | Servicio geográfico de límites distritales, si se sobrescribe. |
| DISTRITOS_TIMEOUT_SECONDS | Timeout de la consulta distrital. |
| PNP_MAPSERVER_URL | Servicio geográfico PNP, si está configurado. |
| PNP_TIMEOUT_SECONDS | Timeout de consulta PNP. |
| OSINERGMIN_MAPSERVER_URL | Servicio geográfico de concesiones eléctricas, si está configurado. |
| OSINERGMIN_TIMEOUT_SECONDS | Timeout de consulta OSINERGMIN. |
| MAX_REQUEST_BODY_BYTES | Límite del cuerpo HTTP; valor predeterminado documentado: 16.384 bytes. |
| RATE_LIMIT_PER_MINUTE | Cuota por IP y minuto; valor predeterminado documentado: 120 por proceso. |
| CORS_ORIGINS | Orígenes web permitidos separados por coma, si se consume desde navegador. |

La plantilla .env.example contiene la configuración de la versión actual. Este microservicio no necesita credenciales administrativas de PostgreSQL para consultar la matriz: utiliza el endpoint de lectura del backend principal.

## 7. Ejecución local

    uvicorn app.main:app --reload

La API estará disponible en http://127.0.0.1:8000.

- Swagger: http://127.0.0.1:8000/docs
- OpenAPI: http://127.0.0.1:8000/openapi.json
- Health: http://127.0.0.1:8000/health
- Readiness: http://127.0.0.1:8000/health/ready

/health informa que el servicio responde. /health/ready comprueba la carga del modelo y del directorio local.

## 8. Endpoints

| Método | Ruta | Función |
|---|---|---|
| GET | /health | Estado básico del servicio. |
| GET | /health/ready | Disponibilidad de modelo y directorio. |
| POST | /api/ia/sugerir-categoria | Recomienda categoría a partir del texto. |
| GET | /api/territorio/resolver-distrito | Resuelve distrito desde coordenadas. |
| GET | /api/territorio/catalogo-distrital | Devuelve la matriz territorial del distrito. |
| POST | /api/ia/sugerir-entidad | Recomienda entidad con ubicación GPS. |
| GET | /api/entidades/disponibles | Lista opciones para categoría y ubicación. |

### Ejemplo: sugerencia de categoría

    curl -X POST "http://127.0.0.1:8000/api/ia/sugerir-categoria" \
      -H "Content-Type: application/json" \
      -d '{
        "titulo": "Baches en la pista principal",
        "descripcion": "El pavimento está dañado y hay varios huecos en la calzada."
      }'

La respuesta sigue el esquema SugerenciaSalida e informa si se pudo sugerir una categoría, además de los indicadores disponibles del modelo. Los resultados dependen de la entrada y de los umbrales configurados; no son una garantía.

### Ejemplo: resolver distrito y consultar catálogo

    curl "http://127.0.0.1:8000/api/territorio/catalogo-distrital?latitud=-12.12&longitud=-77.03"

### Ejemplo: sugerir entidad

    curl -X POST "http://127.0.0.1:8000/api/ia/sugerir-entidad" \
      -H "Content-Type: application/json" \
      -d '{
        "categoria": "Limpieza y residuos",
        "titulo": "Residuos acumulados en la vía",
        "descripcion": "Se observan bolsas y desperdicios sin recoger.",
        "latitud": -12.12,
        "longitud": -77.03
      }'

La ubicación GPS es necesaria para recomendar una entidad. Si no puede resolverse el distrito, no está disponible la matriz territorial o la evidencia no basta para identificar una institución, el servicio puede devolver un error controlado o una abstención.

## 9. Modelo y evaluación

El clasificador utiliza TF-IDF de palabras y caracteres con regresión logística para las ocho categorías. El repositorio incluye artefactos serializados del modelo y recursos de entrenamiento bajo sus directorios correspondientes.

La documentación histórica del proyecto registra un conjunto de 2.400 ejemplos sintéticos (300 por categoría) y métricas de evaluación sobre una partición sintética. Esas métricas describen únicamente ese conjunto artificial: **no representan una medición de precisión sobre denuncias reales ni garantizan el rendimiento en producción**. Para evaluar el comportamiento real se requiere un conjunto independiente, representativo y correctamente etiquetado.

Los umbrales de confianza, margen y cobertura controlan cuándo emitir una sugerencia. La abstención es un comportamiento intencional, no un error que deba eliminarse indiscriminadamente.

## 10. Pruebas

    python -m pytest -q

Añade casos para entradas ambiguas, falta de coordenadas, fallos de servicios geográficos, catálogo incompleto y abstenciones.

## 11. Seguridad, privacidad y limitaciones

- La API aplica validaciones de entrada, límite de tamaño de cuerpo, cuota por IP, identificador de solicitud y cabeceras de seguridad mediante middleware.
- CORS restringe orígenes de navegador cuando se configura; CORS no es autenticación.
- La aplicación móvil debe consumir el servicio a través del backend principal y no exponer secretos en el cliente.
- La disponibilidad de servicios geográficos externos puede afectar la resolución territorial.
- La matriz por UBIGEO y categoría representa reglas de apoyo, no prueba por sí sola la competencia legal de una entidad.
- Los contadores de rate limit documentados son por proceso; no equivalen a un limitador distribuido compartido entre instancias.
- Los archivos Joblib deben proceder de fuentes confiables, ya que deserializar objetos no confiables puede ejecutar código.
- No registres descripciones, coordenadas ni datos personales de denuncias.

## 12. Despliegue

El repositorio incluye Dockerfile y render.yaml para desplegar el Web Service denupe-ia-backend en Render, con /health como health check. Las variables privadas y la URL del backend principal se configuran en el entorno del servicio. La existencia de esta configuración no garantiza que el despliegue esté activo: verifica el estado en Render y consulta /health y /health/ready.

## 13. Contribución y ramas

Las ramas permanentes son main (estable) y develop (integración). Crea ramas de trabajo desde develop, por ejemplo feat/nueva-regla-territorial, fix/resolucion-gps o docs/actualizar-readme. Abre Pull Requests hacia develop y adjunta pruebas.

Los cambios en reglas de competencia, fuentes geográficas o directorios deben incluir fuente verificable, ámbito territorial y condiciones de abstención.

- [Issues](https://github.com/Zarabia-22/denupe-ia-backend/issues)
- [Pull Requests](https://github.com/Zarabia-22/denupe-ia-backend/pulls)
- [Aplicación DenuPe](https://github.com/Zarabia-22/denupe)
- [Backend principal](https://github.com/Zarabia-22/denupe-backend)

## Licencia

Consulta el archivo LICENSE de la raíz. Si no existe, el repositorio no declara una licencia de código abierto y no debe asumirse permiso de reutilización o redistribución.

---
<p align="center"><strong>DenuPe</strong> · Microservicio de IA y resolución territorial</p>
