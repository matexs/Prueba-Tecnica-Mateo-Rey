"""
ingestador.py
=============
Módulo responsable de leer, limpiar, normalizar y dividir en fragmentos
los documentos de la carpeta /docs. Soporta formatos: .txt, .md, .pdf, .json
"""

import os
import re
import json
import logging
from typing import Any

# Configuración del logger en español
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Función auxiliar: limpiar_texto
# ---------------------------------------------------------------------------

def limpiar_texto(texto: str) -> str:
    """
    Limpia un texto crudo eliminando:
      - Saltos de línea múltiples consecutivos (los colapsa en uno solo).
      - Caracteres de control no imprimibles (tabulaciones, retornos de carro, etc.).
      - Espacios en blanco al inicio y al final.

    Parámetros
    ----------
    texto : str
        Texto crudo a limpiar.

    Retorna
    -------
    str
        Texto limpio y normalizado.
    """
    if not isinstance(texto, str):
        texto = str(texto)

    # Reemplazar tabulaciones y retornos de carro por espacio
    texto = re.sub(r"[\t\r]", " ", texto)

    # Colapsar múltiples espacios consecutivos en uno solo
    texto = re.sub(r" {2,}", " ", texto)

    # Colapsar múltiples saltos de línea consecutivos en uno solo
    texto = re.sub(r"\n{2,}", "\n", texto)

    # Eliminar caracteres de control no imprimibles (excepto \n)
    texto = re.sub(r"[^\S\n]+", " ", texto)

    return texto.strip()


# ---------------------------------------------------------------------------
# Función auxiliar: normalizar_json
# ---------------------------------------------------------------------------

def normalizar_json(datos: Any, nivel: int = 0) -> str:
    """
    Recorre recursivamente una estructura JSON (dicts, listas, valores primitivos)
    y concatena todos los campos de texto en una cadena legible con indentación
    proporcional al nivel de profundidad.

    Parámetros
    ----------
    datos : Any
        Estructura de datos Python proveniente de json.load().
    nivel : int
        Nivel de profundidad actual (para indentación; uso interno).

    Retorna
    -------
    str
        Representación textual plana de toda la estructura JSON.
    """
    sangria = "  " * nivel
    partes = []

    if isinstance(datos, dict):
        for clave, valor in datos.items():
            contenido = normalizar_json(valor, nivel + 1)
            partes.append(f"{sangria}{clave}: {contenido}")

    elif isinstance(datos, list):
        for indice, elemento in enumerate(datos):
            contenido = normalizar_json(elemento, nivel + 1)
            partes.append(f"{sangria}[{indice}] {contenido}")

    elif isinstance(datos, bool):
        # bool debe ir antes de int porque bool es subclase de int en Python
        partes.append(f"{sangria}{'sí' if datos else 'no'}")

    elif isinstance(datos, (int, float)):
        partes.append(f"{sangria}{datos}")

    elif datos is None:
        partes.append(f"{sangria}(sin valor)")

    else:
        # Cadena de texto u otro tipo serializable
        partes.append(f"{sangria}{str(datos)}")

    return "\n".join(partes)


# ---------------------------------------------------------------------------
# Funciones de lectura por tipo de archivo
# ---------------------------------------------------------------------------

def _leer_txt(ruta_archivo: str) -> str:
    """Lee un archivo .txt y retorna su contenido como string."""
    with open(ruta_archivo, "r", encoding="utf-8", errors="replace") as archivo:
        return archivo.read()


def _leer_md(ruta_archivo: str) -> str:
    """
    Lee un archivo .md y elimina la sintaxis Markdown para dejar texto plano:
      - Encabezados (#, ##, ###, ...)
      - Negritas y cursivas (**, *, __, _)
      - Código inline y bloques de código (`, ```)
      - Vínculos ([texto](url)) → conserva solo el texto del enlace
      - Imágenes (![alt](url)) → elimina completamente
    """
    with open(ruta_archivo, "r", encoding="utf-8", errors="replace") as archivo:
        texto = archivo.read()

    # Eliminar bloques de código (```...```)
    texto = re.sub(r"```[\s\S]*?```", "", texto)

    # Eliminar imágenes: ![alt](url)
    texto = re.sub(r"!\[.*?\]\(.*?\)", "", texto)

    # Convertir vínculos [texto](url) → texto
    texto = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", texto)

    # Eliminar encabezados (líneas que empiezan con #)
    texto = re.sub(r"^#+\s*", "", texto, flags=re.MULTILINE)

    # Eliminar negritas y cursivas (**texto**, *texto*, __texto__, _texto_)
    texto = re.sub(r"\*{1,2}([^*]+)\*{1,2}", r"\1", texto)
    texto = re.sub(r"_{1,2}([^_]+)_{1,2}", r"\1", texto)

    # Eliminar código inline (`texto`)
    texto = re.sub(r"`([^`]+)`", r"\1", texto)

    # Eliminar caracteres de escape de Markdown (\*)
    texto = re.sub(r"\\([*_`#\[\]()\\])", r"\1", texto)

    return texto


def _leer_json(ruta_archivo: str) -> str:
    """
    Lee un archivo .json, parsea su contenido y lo convierte a texto
    legible usando normalizar_json().
    """
    with open(ruta_archivo, "r", encoding="utf-8", errors="replace") as archivo:
        datos = json.load(archivo)
    return normalizar_json(datos)


def _leer_pdf(ruta_archivo: str) -> str:
    """
    Lee un archivo .pdf usando pdfplumber (preferido) o pypdf como fallback.
    Extrae el texto de todas las páginas y las concatena.
    """
    texto_total = []

    # Intentar con pdfplumber (mejor extracción de texto)
    try:
        import pdfplumber
        with pdfplumber.open(ruta_archivo) as pdf:
            for numero_pagina, pagina in enumerate(pdf.pages, start=1):
                texto_pagina = pagina.extract_text()
                if texto_pagina:
                    texto_total.append(f"[Página {numero_pagina}]\n{texto_pagina}")
        logger.info("PDF leído con pdfplumber: %s", ruta_archivo)
        return "\n".join(texto_total)

    except ImportError:
        logger.warning("pdfplumber no disponible, intentando con pypdf...")

    # Fallback: pypdf
    try:
        from pypdf import PdfReader
        lector = PdfReader(ruta_archivo)
        for numero_pagina, pagina in enumerate(lector.pages, start=1):
            texto_pagina = pagina.extract_text()
            if texto_pagina:
                texto_total.append(f"[Página {numero_pagina}]\n{texto_pagina}")
        logger.info("PDF leído con pypdf: %s", ruta_archivo)
        return "\n".join(texto_total)

    except ImportError:
        raise ImportError(
            "No se encontró pdfplumber ni pypdf. "
            "Instalá al menos uno con: pip install pdfplumber"
        )


# ---------------------------------------------------------------------------
# Función principal: leer_documentos
# ---------------------------------------------------------------------------

def leer_documentos(ruta_carpeta: str) -> list[dict]:
    """
    Recorre una carpeta y lee todos los archivos con extensión soportada
    (.txt, .md, .pdf, .json). Retorna una lista de diccionarios con la
    información de cada documento.

    Parámetros
    ----------
    ruta_carpeta : str
        Ruta absoluta o relativa a la carpeta que contiene los documentos.

    Retorna
    -------
    list[dict]
        Lista de dicts con estructura:
        {
            "texto":   str,   # Contenido limpio del documento
            "origen":  str,   # Nombre del archivo (sin ruta completa)
            "tipo":    str,   # Extensión del archivo (ej: "pdf", "txt")
        }

    Excepciones
    -----------
    FileNotFoundError
        Si la carpeta especificada no existe.
    """
    if not os.path.isdir(ruta_carpeta):
        raise FileNotFoundError(
            f"La carpeta de documentos no existe: '{ruta_carpeta}'"
        )

    extensiones_soportadas = {".txt", ".md", ".pdf", ".json"}
    lectores = {
        ".txt":  _leer_txt,
        ".md":   _leer_md,
        ".pdf":  _leer_pdf,
        ".json": _leer_json,
    }

    documentos = []

    for nombre_archivo in sorted(os.listdir(ruta_carpeta)):
        ruta_completa = os.path.join(ruta_carpeta, nombre_archivo)

        # Ignorar subdirectorios
        if not os.path.isfile(ruta_completa):
            continue

        _, extension = os.path.splitext(nombre_archivo)
        extension = extension.lower()

        if extension not in extensiones_soportadas:
            logger.debug("Archivo ignorado (extensión no soportada): %s", nombre_archivo)
            continue

        try:
            logger.info("Leyendo documento: %s", nombre_archivo)
            texto_crudo = lectores[extension](ruta_completa)
            texto_limpio = limpiar_texto(texto_crudo)

            if not texto_limpio:
                logger.warning("El archivo está vacío o no contiene texto: %s", nombre_archivo)
                continue

            documentos.append({
                "texto":  texto_limpio,
                "origen": nombre_archivo,
                "tipo":   extension.lstrip("."),
            })

        except Exception as error:
            logger.error("Error al leer '%s': %s", nombre_archivo, error)
            # Continuar con el siguiente documento sin interrumpir la ingesta
            continue

    logger.info("Total de documentos leídos: %d", len(documentos))
    return documentos


# ---------------------------------------------------------------------------
# Función: dividir_en_fragmentos
# ---------------------------------------------------------------------------

def dividir_en_fragmentos(
    texto: str,
    tamano: int = 500,
    solapamiento: int = 50
) -> list[str]:
    """
    Divide un texto largo en fragmentos más pequeños con solapamiento entre ellos.
    El solapamiento garantiza que el contexto no se pierda en los bordes de cada
    fragmento, mejorando la calidad de la búsqueda semántica.

    Estrategia de división:
      1. Primero intenta dividir respetando párrafos (doble salto de línea).
      2. Si un párrafo excede el tamaño máximo, lo divide por oraciones (punto + espacio).
      3. Como último recurso, divide por cantidad de caracteres.

    Parámetros
    ----------
    texto : str
        Texto a dividir (ya limpiado con limpiar_texto).
    tamano : int
        Tamaño máximo de cada fragmento en cantidad de caracteres. Default: 500.
    solapamiento : int
        Cantidad de caracteres compartidos entre fragmentos consecutivos. Default: 50.

    Retorna
    -------
    list[str]
        Lista de fragmentos de texto listos para ser embeddingizados.
    """
    if not texto or not texto.strip():
        return []

    if tamano <= 0:
        raise ValueError("El tamaño del fragmento debe ser mayor a 0.")

    if solapamiento >= tamano:
        raise ValueError("El solapamiento no puede ser mayor o igual al tamaño del fragmento.")

    fragmentos = []
    inicio = 0
    longitud_texto = len(texto)

    while inicio < longitud_texto:
        fin = inicio + tamano

        # Si no llegamos al final, buscar un punto de corte natural
        if fin < longitud_texto:
            # Buscar el último salto de línea o punto dentro del rango
            corte_linea = texto.rfind("\n", inicio, fin)
            corte_punto = texto.rfind(". ", inicio, fin)

            # Preferir corte en salto de línea, luego en punto, luego en espacio
            if corte_linea > inicio:
                fin = corte_linea + 1
            elif corte_punto > inicio:
                fin = corte_punto + 2  # incluir el punto y el espacio
            else:
                # Buscar el último espacio para no cortar palabras a la mitad
                corte_espacio = texto.rfind(" ", inicio, fin)
                if corte_espacio > inicio:
                    fin = corte_espacio + 1

        fragmento = texto[inicio:fin].strip()

        if fragmento:
            fragmentos.append(fragmento)

        # Avanzar con solapamiento
        inicio = fin - solapamiento

        # Protección contra bucle infinito si el solapamiento no avanza
        if inicio >= fin:
            inicio = fin

    logger.debug("Texto dividido en %d fragmentos.", len(fragmentos))
    return fragmentos
