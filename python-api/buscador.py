"""
buscador.py
===========
Módulo responsable de generar embeddings con la API de OpenAI (o cualquier
proveedor compatible como OpenRouter), construir y persistir un índice FAISS
local, y realizar búsquedas semánticas por similitud coseno.

Archivos generados en disco:
  - faiss_indice.bin  → índice binario de FAISS
  - metadatos.json    → lista de textos en el mismo orden que el índice

Compatibilidad con OpenRouter:
  Configurar OPENAI_BASE_URL=https://openrouter.ai/api/v1 en el .env
  y usar nombres de modelo con prefijo de proveedor, ej: openai/text-embedding-3-small
"""

import os
import json
import logging
import numpy as np

from openai import OpenAI
import openai
import faiss

# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# Rutas de persistencia del índice (relativas al directorio de ejecución)
RUTA_INDICE    = os.getenv("RUTA_INDICE",    "faiss_indice.bin")
RUTA_METADATOS = os.getenv("RUTA_METADATOS", "metadatos.json")

# Modelo de embedding configurable vía variable de entorno
# Con OpenRouter usar formato: openai/text-embedding-3-small
MODELO_EMBEDDING = os.getenv("MODELO_EMBEDDING", "openai/text-embedding-3-small")

# Dimensión del vector para text-embedding-3-small (OpenAI / OpenRouter)
DIMENSION_EMBEDDING = 1536

# URL base de la API — permite apuntar a OpenRouter u otro proveedor compatible
# OpenAI directo:  https://api.openai.com/v1  (default del cliente openai)
# OpenRouter:      https://openrouter.ai/api/v1
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1")
OPENAI_API_KEY  = os.getenv("OPENAI_API_KEY", "")

# Cliente OpenAI instanciado con base_url configurable
# Al pasar base_url, el cliente apunta a ese proveedor en lugar de api.openai.com
cliente_openai = OpenAI(
    api_key=OPENAI_API_KEY,
    base_url=OPENAI_BASE_URL,
)


# ---------------------------------------------------------------------------
# Función: generar_embedding
# ---------------------------------------------------------------------------

def generar_embedding(texto: str) -> list[float]:
    """
    Genera el vector de embedding para un texto usando la API de OpenAI.

    El texto se limpia mínimamente (reemplaza saltos de línea por espacio)
    tal como recomienda la documentación oficial de OpenAI para embeddings.

    Parámetros
    ----------
    texto : str
        Texto a embeddingizar. No puede estar vacío.

    Retorna
    -------
    list[float]
        Vector de floats de dimensión 1536 (text-embedding-3-small).

    Excepciones
    -----------
    ValueError
        Si el texto está vacío.
    openai.OpenAIError
        Si la API de OpenAI falla (red, cuota, clave inválida, etc.).
    """
    if not texto or not texto.strip():
        raise ValueError("El texto para generar embedding no puede estar vacío.")

    # OpenAI recomienda reemplazar saltos de línea para mejorar la calidad
    texto_normalizado = texto.replace("\n", " ").strip()

    # Usar el cliente instanciado con base_url para soportar OpenRouter
    respuesta = cliente_openai.embeddings.create(
        input=texto_normalizado,
        model=MODELO_EMBEDDING,
    )

    vector = respuesta.data[0].embedding
    logger.debug(
        "Embedding generado para texto de %d caracteres (modelo: %s, url: %s).",
        len(texto_normalizado), MODELO_EMBEDDING, OPENAI_BASE_URL,
    )
    return vector


# ---------------------------------------------------------------------------
# Función: indexar_fragmentos
# ---------------------------------------------------------------------------

def indexar_fragmentos(fragmentos: list[str]) -> int:
    """
    Genera embeddings para todos los fragmentos provistos, construye un índice
    FAISS con similitud coseno (IndexFlatIP sobre vectores L2-normalizados) y
    persiste en disco tanto el índice como los metadatos.

    La similitud coseno se implementa como producto interno (Inner Product) sobre
    vectores normalizados a L2: cos(a, b) = (a/||a||) · (b/||b||).

    Parámetros
    ----------
    fragmentos : list[str]
        Lista de strings a indexar. Se ignorarán los elementos vacíos.

    Retorna
    -------
    int
        Cantidad de fragmentos efectivamente indexados.

    Excepciones
    -----------
    ValueError
        Si la lista de fragmentos está vacía.
    openai.OpenAIError
        Si falla la generación de algún embedding.
    """
    fragmentos_validos = [f.strip() for f in fragmentos if f and f.strip()]

    if not fragmentos_validos:
        raise ValueError("La lista de fragmentos está vacía o todos son inválidos.")

    logger.info("Generando embeddings para %d fragmentos...", len(fragmentos_validos))

    vectores = []
    for indice, fragmento in enumerate(fragmentos_validos):
        try:
            vector = generar_embedding(fragmento)
            vectores.append(vector)
            if (indice + 1) % 10 == 0:
                logger.info("  Procesados %d / %d fragmentos...", indice + 1, len(fragmentos_validos))
        except openai.OpenAIError as error:
            logger.error("Error al generar embedding para fragmento %d: %s", indice, error)
            raise

    # Convertir a matriz numpy float32 (requerido por FAISS)
    matriz = np.array(vectores, dtype=np.float32)

    # Normalización L2 para habilitar similitud coseno con IndexFlatIP
    faiss.normalize_L2(matriz)

    # Crear índice FAISS de producto interno (equivale a coseno tras normalización)
    indice_faiss = faiss.IndexFlatIP(DIMENSION_EMBEDDING)
    indice_faiss.add(matriz)

    # Persistir índice en disco
    faiss.write_index(indice_faiss, RUTA_INDICE)
    logger.info("Índice FAISS guardado en: %s", RUTA_INDICE)

    # Persistir metadatos (textos en el mismo orden que los vectores)
    with open(RUTA_METADATOS, "w", encoding="utf-8") as archivo:
        json.dump(fragmentos_validos, archivo, ensure_ascii=False, indent=2)
    logger.info("Metadatos guardados en: %s", RUTA_METADATOS)

    logger.info("Indexación completada: %d fragmentos.", len(fragmentos_validos))
    return len(fragmentos_validos)


# ---------------------------------------------------------------------------
# Función: buscar_similares
# ---------------------------------------------------------------------------

def buscar_similares(pregunta: str, top_k: int = 3) -> list[str]:
    """
    Realiza una búsqueda semántica en el índice FAISS para encontrar los
    fragmentos más similares a la pregunta recibida.

    Flujo:
      1. Carga el índice FAISS y los metadatos desde disco.
      2. Genera el embedding de la pregunta.
      3. Normaliza el vector (L2) para usar similitud coseno.
      4. Consulta el índice con faiss.search() y retorna los top_k resultados.

    Parámetros
    ----------
    pregunta : str
        Texto de la consulta del usuario.
    top_k : int
        Cantidad máxima de fragmentos a retornar. Default: 3.

    Retorna
    -------
    list[str]
        Lista de hasta top_k fragmentos ordenados de mayor a menor similitud.

    Excepciones
    -----------
    FileNotFoundError
        Si el índice o los metadatos no existen (no se ha ejecutado /ingestar).
    ValueError
        Si la pregunta está vacía.
    openai.OpenAIError
        Si falla la generación del embedding de la pregunta.
    """
    if not pregunta or not pregunta.strip():
        raise ValueError("La pregunta no puede estar vacía.")

    # Verificar que el índice exista
    if not os.path.exists(RUTA_INDICE):
        raise FileNotFoundError(
            f"El índice FAISS no existe en '{RUTA_INDICE}'. "
            "Ejecutá primero POST /ingestar para indexar los documentos."
        )
    if not os.path.exists(RUTA_METADATOS):
        raise FileNotFoundError(
            f"Los metadatos no existen en '{RUTA_METADATOS}'. "
            "Ejecutá primero POST /ingestar para indexar los documentos."
        )

    # Cargar índice FAISS
    indice_faiss = faiss.read_index(RUTA_INDICE)
    logger.info("Índice FAISS cargado. Total de vectores: %d", indice_faiss.ntotal)

    # Cargar metadatos (textos)
    with open(RUTA_METADATOS, "r", encoding="utf-8") as archivo:
        textos = json.load(archivo)

    # Ajustar top_k si hay menos fragmentos que los solicitados
    top_k_real = min(top_k, indice_faiss.ntotal)

    # Generar embedding de la pregunta
    vector_pregunta = generar_embedding(pregunta)
    matriz_consulta = np.array([vector_pregunta], dtype=np.float32)

    # Normalización L2 (igual que al indexar)
    faiss.normalize_L2(matriz_consulta)

    # Búsqueda en el índice
    puntuaciones, indices = indice_faiss.search(matriz_consulta, top_k_real)

    fragmentos_relevantes = []
    for posicion, idx in enumerate(indices[0]):
        if idx == -1:
            # FAISS devuelve -1 cuando no hay suficientes resultados
            continue
        puntuacion = float(puntuaciones[0][posicion])
        logger.debug(
            "Fragmento #%d (idx=%d) | similitud coseno: %.4f",
            posicion + 1, idx, puntuacion
        )
        fragmentos_relevantes.append(textos[idx])

    logger.info(
        "Búsqueda completada: %d fragmentos encontrados para la pregunta.",
        len(fragmentos_relevantes)
    )
    return fragmentos_relevantes


# ---------------------------------------------------------------------------
# Función: indice_existe
# ---------------------------------------------------------------------------

def indice_existe() -> bool:
    """
    Comprueba si el índice FAISS y sus metadatos ya están persistidos en disco.
    Útil para dar feedback claro al usuario antes de intentar una búsqueda.

    Retorna
    -------
    bool
        True si ambos archivos existen, False en caso contrario.
    """
    return os.path.exists(RUTA_INDICE) and os.path.exists(RUTA_METADATOS)
