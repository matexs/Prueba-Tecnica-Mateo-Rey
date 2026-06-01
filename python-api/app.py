"""
app.py
======
Aplicación Flask que expone dos endpoints REST:
  - POST /ingestar  → lee, fragmenta e indexa los documentos de /docs
  - POST /preguntar → busca fragmentos relevantes para una pregunta

Compatibilidad con OpenRouter:
  Configurar OPENAI_BASE_URL=https://openrouter.ai/api/v1 en el .env.
  La clave OPENAI_API_KEY puede ser una clave de OpenRouter (sk-or-v1-...).

Toda la lógica de negocio está delegada a ingestador.py y buscador.py.
"""

import os
import logging

from flask import Flask, request, jsonify
from openai import OpenAI
import openai

from ingestador import leer_documentos, dividir_en_fragmentos
from buscador import indexar_fragmentos, buscar_similares, indice_existe

# ---------------------------------------------------------------------------
# Configuración de la aplicación
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

aplicacion = Flask(__name__)

# Ruta a la carpeta de documentos (configurable vía variable de entorno)
RUTA_DOCS = os.getenv("RUTA_DOCS", os.path.join(os.path.dirname(__file__), "docs"))

# Tamaño de fragmento y solapamiento configurables
TAMANO_FRAGMENTO       = int(os.getenv("TAMANO_FRAGMENTO",       "500"))
SOLAPAMIENTO_FRAGMENTO = int(os.getenv("SOLAPAMIENTO_FRAGMENTO", "50"))

# Configuración de la API (OpenAI directo o cualquier proveedor compatible)
# OPENAI_BASE_URL permite apuntar a OpenRouter u otro endpoint compatible
_OPENAI_API_KEY  = os.getenv("OPENAI_API_KEY", "")
_OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1")

logger.info("API configurada con base_url: %s", _OPENAI_BASE_URL)


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------

def _validar_clave_openai() -> bool:
    """Verifica que la clave de la API esté configurada."""
    return bool(_OPENAI_API_KEY and _OPENAI_API_KEY.strip())


def _respuesta_error(mensaje: str, codigo: int):
    """Construye una respuesta JSON de error estandarizada."""
    logger.error("HTTP %d — %s", codigo, mensaje)
    return jsonify({"error": mensaje}), codigo


# ---------------------------------------------------------------------------
# Endpoint: POST /ingestar
# ---------------------------------------------------------------------------

@aplicacion.route("/ingestar", methods=["POST"])
def ingestar():
    """
    Lee todos los documentos de la carpeta /docs, los divide en fragmentos
    y los indexa en FAISS mediante embeddings de OpenAI.

    Respuesta exitosa (200):
        {"estado": "ok", "fragmentos_indexados": N}

    Errores posibles:
        400 — La carpeta de documentos no existe o está vacía.
        503 — La API de OpenAI no está disponible o la clave es inválida.
        500 — Error interno inesperado.
    """
    logger.info("POST /ingestar — inicio del proceso de ingesta.")

    # Verificar clave de OpenAI antes de hacer trabajo pesado
    if not _validar_clave_openai():
        return _respuesta_error(
            "La clave OPENAI_API_KEY no está configurada. "
            "Agregala en el archivo .env antes de continuar.",
            503,
        )

    try:
        # 1. Leer documentos desde la carpeta /docs
        logger.info("Leyendo documentos desde: %s", RUTA_DOCS)
        documentos = leer_documentos(RUTA_DOCS)

        if not documentos:
            return _respuesta_error(
                f"No se encontraron documentos válidos en '{RUTA_DOCS}'. "
                "Asegurate de que la carpeta exista y contenga archivos .txt, .md, .pdf o .json.",
                400,
            )

        # 2. Dividir cada documento en fragmentos
        todos_los_fragmentos = []
        for documento in documentos:
            fragmentos = dividir_en_fragmentos(
                documento["texto"],
                tamano=TAMANO_FRAGMENTO,
                solapamiento=SOLAPAMIENTO_FRAGMENTO,
            )
            # Agregar origen al inicio de cada fragmento para trazabilidad
            fragmentos_con_origen = [
                f"[Fuente: {documento['origen']}]\n{fragmento}"
                for fragmento in fragmentos
            ]
            todos_los_fragmentos.extend(fragmentos_con_origen)
            logger.info(
                "Documento '%s' → %d fragmentos generados.",
                documento["origen"],
                len(fragmentos),
            )

        if not todos_los_fragmentos:
            return _respuesta_error(
                "Los documentos existen pero no se pudo extraer texto de ellos. "
                "Verificá que los archivos no estén vacíos o corruptos.",
                400,
            )

        # 3. Indexar fragmentos (genera embeddings y guarda en FAISS)
        logger.info("Indexando %d fragmentos en FAISS...", len(todos_los_fragmentos))
        cantidad_indexada = indexar_fragmentos(todos_los_fragmentos)

        logger.info("Ingesta completada exitosamente. Fragmentos indexados: %d", cantidad_indexada)
        return jsonify({
            "estado": "ok",
            "fragmentos_indexados": cantidad_indexada,
        }), 200

    except FileNotFoundError as error:
        return _respuesta_error(str(error), 400)

    except openai.AuthenticationError:
        return _respuesta_error(
            "La clave de la API de OpenAI es inválida o expiró. "
            "Verificá el valor de OPENAI_API_KEY en tu archivo .env.",
            503,
        )

    except openai.RateLimitError:
        return _respuesta_error(
            "Se superó el límite de solicitudes de la API de OpenAI. "
            "Esperá unos segundos e intentá nuevamente.",
            503,
        )

    except openai.APIConnectionError:
        return _respuesta_error(
            "No se pudo conectar con la API de OpenAI. "
            "Verificá tu conexión a internet y volvé a intentarlo.",
            503,
        )

    except openai.OpenAIError as error:
        return _respuesta_error(
            f"La API de OpenAI devolvió un error inesperado: {str(error)}",
            503,
        )

    except Exception as error:
        logger.exception("Error inesperado en /ingestar")
        return _respuesta_error(
            f"Error interno del servidor: {str(error)}",
            500,
        )


# ---------------------------------------------------------------------------
# Endpoint: POST /preguntar
# ---------------------------------------------------------------------------

@aplicacion.route("/preguntar", methods=["POST"])
def preguntar():
    """
    Recibe una pregunta en el body JSON y retorna los fragmentos más
    relevantes encontrados en el índice FAISS.

    Body esperado:
        {"pregunta": "¿Cómo se configura el módulo X?"}

    Respuesta exitosa (200):
        {"contexto": ["fragmento1", "fragmento2", ...], "fragmentos": N}

    Errores posibles:
        400 — Body inválido, campo 'pregunta' ausente o vacío.
        503 — API de OpenAI no disponible o índice no encontrado.
        500 — Error interno inesperado.
    """
    logger.info("POST /preguntar — procesando consulta.")

    # Verificar clave de OpenAI
    if not _validar_clave_openai():
        return _respuesta_error(
            "La clave OPENAI_API_KEY no está configurada. "
            "Agregala en el archivo .env antes de continuar.",
            503,
        )

    # Validar que el body sea JSON válido
    datos = request.get_json(silent=True)
    if datos is None:
        return _respuesta_error(
            "El cuerpo de la solicitud debe ser JSON válido con Content-Type: application/json.",
            400,
        )

    # Validar campo 'pregunta'
    pregunta = datos.get("pregunta", "")
    if not isinstance(pregunta, str) or not pregunta.strip():
        return _respuesta_error(
            "El campo 'pregunta' es obligatorio y no puede estar vacío.",
            400,
        )

    pregunta = pregunta.strip()

    # Verificar que el índice exista antes de intentar buscar
    if not indice_existe():
        return _respuesta_error(
            "El índice de documentos no existe. "
            "Ejecutá primero POST /ingestar para indexar la documentación.",
            503,
        )

    try:
        logger.info("Buscando fragmentos relevantes para: '%s'", pregunta[:80])
        fragmentos_relevantes = buscar_similares(pregunta, top_k=3)

        logger.info(
            "Consulta respondida. Fragmentos encontrados: %d",
            len(fragmentos_relevantes),
        )
        return jsonify({
            "contexto":   fragmentos_relevantes,
            "fragmentos": len(fragmentos_relevantes),
        }), 200

    except openai.AuthenticationError:
        return _respuesta_error(
            "La clave de la API de OpenAI es inválida o expiró. "
            "Verificá el valor de OPENAI_API_KEY en tu archivo .env.",
            503,
        )

    except openai.RateLimitError:
        return _respuesta_error(
            "Se superó el límite de solicitudes de la API de OpenAI. "
            "Esperá unos segundos e intentá nuevamente.",
            503,
        )

    except openai.APIConnectionError:
        return _respuesta_error(
            "No se pudo conectar con la API de OpenAI. "
            "Verificá tu conexión a internet y volvé a intentarlo.",
            503,
        )

    except openai.OpenAIError as error:
        return _respuesta_error(
            f"La API de OpenAI devolvió un error inesperado: {str(error)}",
            503,
        )

    except Exception as error:
        logger.exception("Error inesperado en /preguntar")
        return _respuesta_error(
            f"Error interno del servidor: {str(error)}",
            500,
        )


# ---------------------------------------------------------------------------
# Endpoint: GET /salud (health check)
# ---------------------------------------------------------------------------

@aplicacion.route("/salud", methods=["GET"])
def salud():
    """
    Health check básico para Docker y n8n.
    Retorna el estado del servicio e informa si el índice ya fue generado.

    Respuesta (200):
        {"estado": "activo", "indice_listo": true/false}
    """
    return jsonify({
        "estado":       "activo",
        "indice_listo": indice_existe(),
    }), 200


# ---------------------------------------------------------------------------
# Punto de entrada
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    puerto = int(os.getenv("PUERTO_API", "5000"))
    logger.info("Iniciando API Flask en el puerto %d...", puerto)
    aplicacion.run(host="0.0.0.0", port=puerto, debug=False)
