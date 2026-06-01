# Asistente de Soporte Técnico — Prueba Técnica Unilink

Sistema de soporte automatizado que responde preguntas usando documentación técnica interna. El usuario envía una pregunta en lenguaje natural; el sistema busca los fragmentos más relevantes de la documentación y genera una respuesta precisa usando IA, **sin inventar información que no esté en los documentos**.

---

## Arquitectura del sistema

```
Usuario / Cliente HTTP
        │
        │  POST {"pregunta": "..."}
        ▼
┌───────────────────────┐
│        n8n            │  :5678
│   (Orquestador)       │
│                       │
│  [1] Webhook          │  ← Recibe la solicitud en /webhook/soporte
│         │             │
│         ▼             │
│  [2] Buscar Contexto  │  → POST http://python-api:5000/preguntar
│         │             │
│         ▼             │
│  [3] Generar Respuesta│  → gpt-4o-mini (OpenRouter) con contexto
│         │             │
│         ▼             │
│  [4] Responder        │  ← Devuelve respuesta al usuario
└───────────────────────┘
        │  red_soporte (Docker bridge)
        ▼
┌───────────────────────┐
│     python-api        │  :5000
│   (Flask + FAISS)     │
│                       │
│  POST /ingestar       │  Lee docs/ → fragmenta → embeddings → FAISS
│  POST /preguntar      │  embedding(pregunta) → top-3 fragmentos
│  GET  /salud          │  Health check
└───────────────────────┘
        │
        ▼
┌───────────────────────┐
│   OpenRouter API      │  (externo)
│  text-embedding-3-    │  Modelo de embeddings y de chat (gpt-4o-mini)
│  small / gpt-4o-mini  │
└───────────────────────┘
        │
        ▼
┌───────────────────────┐
│  FAISS (local)        │
│  faiss_indice.bin     │  Índice vectorial persistido en disco
│  metadatos.json       │  Textos de los fragmentos indexados
└───────────────────────┘
```

---

## Requisitos previos

| Herramienta | Versión mínima | Verificar con |
|---|---|---|
| Docker | 24.x | `docker --version` |
| Docker Compose | 2.x (plugin) | `docker compose version` |
| Cuenta OpenAI | — | [platform.openai.com](https://platform.openai.com/api-keys) |

> **Python no necesita estar instalado localmente.** Todo corre dentro de los contenedores Docker.

---

## Instalación y puesta en marcha

### 1. Clonar el repositorio

```bash
git clone https://github.com/matexs/Prueba-Tecnica-Mateo-Rey.git
cd Prueba-Tecnica-Mateo-Rey
```

### 2. Configurar variables de entorno

```bash
cp .env.example .env
```

Abrí el archivo `.env` y configurá las variables de entorno de tu proveedor. Si usás **OpenRouter** (el default configurado), completá las siguientes variables en el archivo `.env`:

```env
# ── Proveedor de API ─────────────────────────────────────────────────────────
# URL base del proveedor.
OPENAI_BASE_URL=https://openrouter.ai/api/v1

# Clave de API de OpenRouter (las claves empiezan con sk-or-v1-)
OPENAI_API_KEY=sk-or-v1-cosasiguientetutoken...

# ── Modelos ───────────────────────────────────────────────────────────────────
# Modelo de lenguaje para generación de respuestas (usado por n8n)
MODELO_OPENAI=openai/gpt-4o-mini

# Modelo de embeddings para búsqueda semántica (usado por python-api)
MODELO_EMBEDDING=openai/text-embedding-3-small
```

Si preferís usar **OpenAI directo**, podés cambiar la URL base a `https://api.openai.com/v1`, colocar tu clave `sk-...` en `OPENAI_API_KEY`, y cambiar los nombres de los modelos correspondientes (ej. `gpt-4o-mini` y `text-embedding-3-small`).

### 3. Agregar documentación (Por defecto ya trae)

Copiá los archivos de documentación a la carpeta `python-api/docs/`:

```bash
cp /ruta/a/tus/docs/* python-api/docs/
```

Formatos soportados: `.txt`, `.md`, `.pdf`, `.json`

### 4. Levantar los servicios

```bash
docker compose up --build
```

> La primera vez tarda unos minutos mientras Docker descarga las imágenes y compila las dependencias (especialmente `faiss-cpu`).

Cuando veas este mensaje, todo está listo:

```
python-api  | [INFO] Listening at: http://0.0.0.0:5000
n8n         | Editor is now accessible via: http://localhost:5678
```

## 5. Importar el workflow en n8n

1. Abrí el editor de n8n en [http://localhost:5678](http://localhost:5678)
2. En el menú lateral izquierdo, hacé clic en **Workflows**
3. Hacé clic en el botón **Import** (ícono de flecha hacia arriba)
4. Seleccioná el archivo `n8n/workflow_soporte.json`
5. **¡Listo!** No es necesario configurar credenciales dentro de la interfaz de n8n. El workflow está 100% automatizado mediante nodos HTTP Request que leen de manera segura las variables de entorno de tu archivo `.env` (`OPENAI_API_KEY` y `OPENAI_BASE_URL`) que definiste en el `docker-compose.yml`.
6. Activá el workflow usando el toggle **Publish** (arriba a la derecha).

> ⚠️ El workflow solo acepta solicitudes cuando está **activo**. Caso contrario, el webhook no responde.

---

## Cómo usar el sistema

### Paso 1 — Indexar los documentos

Llamá al endpoint `/ingestar` **una sola vez** (o cada vez que actualices los documentos):

```bash
curl -X POST http://localhost:5000/ingestar \
     -H "Content-Type: application/json"
```

Respuesta esperada:

```json
{
  "estado": "ok",
  "fragmentos_indexados": 19
}
```

### Paso 2 — Hacer una pregunta (vía python-api directamente)

```bash
curl -X POST http://localhost:5000/preguntar \
     -H "Content-Type: application/json" \
     -d '{"pregunta": "¿Cómo se configura el módulo de autenticación?"}'
```

Respuesta esperada:

```json
{
  "contexto": [
    "[Fuente: Documentación 1.pdf]\nEl módulo de autenticación se configura...",
    "[Fuente: Documentación 2.txt]\nPara habilitar el token JWT...",
    "[Fuente: Documentación 3.md]\nLos parámetros disponibles son..."
  ],
  "fragmentos": 3
}
```

### Paso 3 — Hacer una pregunta completa (vía n8n con respuesta de IA)

```bash
curl -X POST http://localhost:5678/webhook/soporte \
     -H "Content-Type: application/json" \
     -d '{"pregunta": "¿Cómo se configura el módulo de autenticación?"}'
```

Respuesta esperada:

```json
{
  "respuesta": "El módulo de autenticación se configura mediante...",
  "pregunta": "¿Cómo se configura el módulo de autenticación?",
  "fragmentos_usados": 3
}
```

### Verificar el estado de la API

```bash
curl http://localhost:5000/salud
```

```json
{
  "estado": "activo",
  "indice_listo": true
}
```


---

## Estructura de carpetas

```
prueba-tecnica-unilink/
│
├── python-api/                  ← Servicio principal de la API
│   ├── app.py                   ← Flask: endpoints /ingestar, /preguntar, /salud
│   ├── ingestador.py            ← Lectura, limpieza y fragmentación de documentos
│   ├── buscador.py              ← Embeddings + índice FAISS + búsqueda semántica
│   ├── requirements.txt         ← Dependencias Python con versiones fijadas
│   ├── Dockerfile               ← Imagen del servicio python-api
│   └── docs/                   ← Carpeta donde van los documentos a indexar
│       ├── Documentación 1.pdf
│       ├── Documentación 2.txt
│       ├── Documentación 3.md
│       └── Documentación 4.json
│
├── n8n/
│   ├── workflow_soporte.json    ← Workflow exportado listo para importar
│   └── datos/                  ← Volumen donde n8n persiste sus datos (auto-creado)
│
├── docker-compose.yml           ← Orquestación de servicios
├── .env.example                 ← Plantilla de variables de entorno
├── .env                         ← Variables reales (NO subir a git)
└── README.md                    ← Este archivo
```

---

## Decisiones técnicas

### ¿Por qué FAISS y no ChromaDB?

FAISS es una librería de C++ con bindings Python, desarrollada por Meta AI, optimizada específicamente para búsqueda por similitud en vectores de alta dimensión. Se eligió sobre ChromaDB por:

- **Menor overhead**: no levanta un servidor separado ni requiere SQLite embebido.
- **Persistencia simple**: dos archivos en disco (`faiss_indice.bin` + `metadatos.json`).
- **Velocidad**: búsqueda O(n) con operaciones BLAS optimizadas, suficiente para cientos de fragmentos.
- **Sin dependencias de red**: todo corre en memoria dentro del mismo proceso Flask.

### ¿Por qué similitud coseno y no distancia euclidiana?

Los embeddings de OpenAI están optimizados para similitud coseno. La distancia euclidiana penaliza la magnitud de los vectores, mientras que coseno solo considera la dirección (el "significado"). Se implementó como producto interno sobre vectores L2-normalizados (`IndexFlatIP` + `faiss.normalize_L2`), que es matemáticamente equivalente y más eficiente que calcularla con numpy.

### ¿Por qué `text-embedding-3-small` y no `text-embedding-ada-002`?

`text-embedding-3-small` es más nuevo, más barato y mejor en benchmarks de recuperación semántica que `ada-002`. Sus vectores tienen 1536 dimensiones, mismo que `ada-002`, por lo que la compatibilidad con FAISS es idéntica.

### ¿Por qué gunicorn y no el servidor de desarrollo de Flask?

El servidor built-in de Flask (`flask run`) es de un solo hilo y no es thread-safe. Gunicorn maneja múltiples workers en paralelo, es estable bajo carga concurrente y es el estándar de la industria para Flask en producción. Se configuró con `--workers 2` y `--timeout 120` (generoso para la ingesta inicial).

### ¿Por qué temperature=0 en la llamada a OpenRouter?

El sistema está diseñado para responder **únicamente** con información de la documentación, sin creatividad ni variación. Temperature=0 garantiza respuestas deterministas y consistentes dado el mismo contexto, lo que es exactamente lo que se quiere en un asistente de soporte técnico.

### ¿Por qué solapamiento (overlap) en los fragmentos?

Al dividir un documento en chunks de 500 caracteres, el contexto en los bordes de cada fragmento se pierde. El solapamiento de 50 caracteres garantiza que una oración que cae en el límite entre dos chunks esté completa en al menos uno de ellos, mejorando la calidad de la búsqueda semántica.

---

## Solución de problemas frecuentes

| Síntoma | Causa probable | Solución |
|---|---|---|
| `503 La clave OPENAI_API_KEY no está configurada` | Falta el `.env` o está vacío | `cp .env.example .env` y completar la clave |
| `503 El índice de documentos no existe` | No se ejecutó `/ingestar` | `curl -X POST http://localhost:5000/ingestar` |
| `400 No se encontraron documentos válidos` | La carpeta `docs/` está vacía | Copiar archivos a `python-api/docs/` |
| n8n no conecta con python-api | Servicios en redes distintas | Verificar que ambos estén en `red_soporte` con `docker compose ps` |
| `error al instalar faiss-cpu` | Falta `build-essential` en Docker | Reconstruir imagen con `docker compose build --no-cache` |
