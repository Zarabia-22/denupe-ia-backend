# HU-IA03 — Revisión inteligente de denuncias con Gemini

## Objetivo

Revisar título, descripción, categoría, ubicación indicada y hasta cuatro fotografías antes del envío. La revisión devuelve recomendaciones opcionales; no registra, rechaza ni modifica la denuncia.

## Configuración

Configura estas variables en el entorno del servicio de Render:

- `GEMINI_API_KEY`: clave privada de Google AI Studio / Gemini API.
- `GEMINI_MODEL`: modelo multimodal habilitado para el proyecto. Si se omite, se utiliza `gemini-2.5-flash`.
- `MAX_AI_REVIEW_BODY_BYTES`: límite total del multipart; predeterminado 12 MiB.

No agregues la clave al repositorio ni a Flutter. El endpoint solo podrá completar el análisis cuando `GEMINI_API_KEY` esté configurada. Sin ella responde HTTP 503 y la aplicación debe permitir continuar con el flujo normal de denuncia.

## Endpoint

`POST /api/ia/revisar-denuncia` — `multipart/form-data`

Campos:

| Campo | Requerido | Restricción |
|---|---|---|
| `titulo` | Sí | 5–100 caracteres |
| `descripcion` | Sí | 10–500 caracteres |
| `categoria` | No | Hasta 80 caracteres |
| `ubicacion` | No | Hasta 200 caracteres |
| `imagenes` | No | Hasta 4 imágenes JPEG, PNG o WebP; máximo 3 MiB por imagen |

El límite de cuerpo de 12 MiB se aplica exclusivamente a este endpoint. Los demás endpoints conservan el límite de 16 KiB.

### Ejemplo

```bash
curl -X POST "$DENUPE_IA_URL/api/ia/revisar-denuncia" \
  -F "titulo=Basura acumulada en la avenida" \
  -F "descripcion=Hay bolsas de residuos acumuladas desde hace varios días." \
  -F "categoria=Limpieza y residuos" \
  -F "ubicacion=Miraflores, Lima" \
  -F "imagenes=@evidencia.jpg;type=image/jpeg"
```

## Respuesta

La respuesta JSON incluye:

- `estado_revision`: `correcta`, `requiere_mejoras` o `informacion_insuficiente`.
- `resumen`: síntesis breve.
- `calidad_descripcion`: `buena`, `regular` o `insuficiente`.
- `observaciones`: lista de observaciones con tipo, campo, mensaje, recomendación y severidad.
- `aspectos_correctos`: aspectos que sí están suficientemente descritos.
- `puede_continuar`: siempre `true` cuando Gemini devuelve una revisión válida.

Los errores de configuración o disponibilidad del proveedor se responden con HTTP 503. Flutter debe tratarlos como una revisión no disponible, nunca como un impedimento para registrar la denuncia.

## Seguridad y privacidad

- La clave Gemini permanece exclusivamente en el servidor.
- No se registran deliberadamente el texto ni el contenido de las fotografías.
- Se validan MIME type, firma de archivo, cantidad y tamaño de imágenes.
- Las imágenes se envían a Gemini solo durante la solicitud; este endpoint no las almacena.
- El prompt indica no inferir culpabilidad, identidad ni veracidad de los hechos.
- Antes de producción debe revisarse la política de tratamiento y retención de datos del proveedor y comunicarse al ciudadano el uso de IA para analizar sus evidencias.
