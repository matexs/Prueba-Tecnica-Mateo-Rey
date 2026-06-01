# ============================================================
# Dockerfile — python-api
# Prueba Técnica Machine Learning Unilink
# ============================================================

# Imagen base oficial de Python 3.11 en variante slim (menor tamaño)
FROM python:3.11-slim

# Metadatos de la imagen
LABEL maintainer="Prueba Técnica Unilink"
LABEL description="API Flask de soporte técnico con búsqueda semántica por embeddings"

# ── Variables de entorno del sistema ──────────────────────────────────────────
# Evita que Python genere archivos .pyc (bytecode cacheado innecesario en contenedores)
ENV PYTHONDONTWRITEBYTECODE=1

# Deshabilita el buffer de stdout/stderr para que los logs aparezcan en tiempo real
ENV PYTHONUNBUFFERED=1

# Directorio de trabajo dentro del contenedor
WORKDIR /app

# ── Instalación de dependencias del sistema ───────────────────────────────────
# build-essential: compilador C necesario para faiss-cpu
# libgomp1:        librería OpenMP requerida por faiss-cpu en runtime
# poppler-utils:   utilidades de PDF requeridas por pdfplumber
# && rm -rf limpia la caché de apt para reducir el tamaño de la imagen
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libgomp1 \
        poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# ── Instalación de dependencias Python ───────────────────────────────────────
# Copiar solo el requirements.txt primero para aprovechar la caché de capas de Docker:
# Si el código fuente cambia pero no las dependencias, esta capa no se reconstruye.
COPY requirements.txt .

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# ── Copia del código fuente ───────────────────────────────────────────────────
COPY . .

# Crear la carpeta /docs si no existe (evita error en tiempo de ejecución)
RUN mkdir -p /app/docs

# ── Exposición del puerto ─────────────────────────────────────────────────────
EXPOSE 5000

# ── Health check interno de Docker ───────────────────────────────────────────
# Docker verifica cada 30s que el endpoint /salud responda correctamente.
# Si falla 3 veces consecutivas, el contenedor se marca como "unhealthy".
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:5000/salud')" \
    || exit 1

# ── Comando de inicio ─────────────────────────────────────────────────────────
# Gunicorn con 2 workers síncronos y timeout generoso para la ingesta inicial
# (que puede tardar si hay muchos documentos y llamadas a OpenAI)
CMD ["gunicorn", \
     "--bind", "0.0.0.0:5000", \
     "--workers", "2", \
     "--timeout", "120", \
     "--log-level", "info", \
     "app:aplicacion"]
