"""Utilidades de nombres, red y versiones para Youtube-JOMB."""
from __future__ import annotations

import os
import re
import socket

KNOWN_EXTS = {
    "mp3",
    "m4a",
    "mp4",
    "wav",
    "flac",
    "aac",
    "alac",
    "wma",
    "aiff",
    "ogg",
    "webm",
    "mkv",
    "avi",
}

_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def limpiar_nombre_simple(nombre: str | None) -> str:
    """Elimina caracteres inválidos y nombres reservados básicos para archivos."""
    if not nombre:
        return ""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(nombre))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        return ""
    stem = cleaned.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED:
        return f"_{cleaned}"
    return cleaned


def strip_known_extension(name: str | None) -> str:
    """Remueve la extensión del nombre si coincide con KNOWN_EXTS."""
    if not name:
        return ""
    base, ext = os.path.splitext(name)
    if ext and ext.lstrip(".").lower() in KNOWN_EXTS:
        return base.rstrip(" .")
    return name


def tiene_conexion(host: str = "8.8.8.8", port: int = 53, timeout: float = 3.0) -> bool:
    """Verifica conectividad TCP sin mutar el timeout global de sockets."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def version_tuple(version: str | tuple[int, ...] | None) -> tuple[int, ...]:
    """Convierte una versión (ej. '1.2.3') en tupla numérica normalizada."""
    if isinstance(version, tuple):
        parts = [int(x) for x in version]
    else:
        raw = str(version or "")
        # Ignora sufijos de pre-release tras '-' para no inflar la tupla
        core = raw.split("-", 1)[0]
        matches = re.findall(r"\d+", core)
        parts = [int(x) for x in matches] if matches else [0]
    return tuple(parts)


def is_newer_version(remote: str, local: str) -> bool:
    """Retorna True si remote es mayor que local, igualando longitudes con ceros."""
    r_parts = list(version_tuple(remote))
    l_parts = list(version_tuple(local))
    size = max(len(r_parts), len(l_parts))
    r_parts.extend([0] * (size - len(r_parts)))
    l_parts.extend([0] * (size - len(l_parts)))
    return tuple(r_parts) > tuple(l_parts)
