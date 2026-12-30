"""Stockage médias : validation stricte des téléversements et lecture sûre des fichiers."""

import re
import shutil
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.datastructures import UploadFile

# Extensions images autorisées -> signature (magic bytes) attendue en tête de fichier.
# Le SVG est volontairement exclu (risque de script actif).
IMAGE_SIGNATURES: dict[str, list[bytes]] = {
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".webp": [b"RIFF"],
}

# Nom de fichier média : alphanumériques, point, tiret, underscore (jamais de `/` ni `..`).
MEDIA_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class MediaError(ValueError):
    """Téléversement refusé (extension, contenu ou taille invalides)."""


def _matches_signature(extension: str, head: bytes) -> bool:
    """Vérifie que les premiers octets correspondent au format revendué."""
    if extension == ".webp":
        # Le WEBP exige 'RIFF' en tête et 'WEBP' aux octets 8..12.
        return head.startswith(b"RIFF") and head[8:12] == b"WEBP"
    return any(head.startswith(signature) for signature in IMAGE_SIGNATURES[extension])


async def save_image_upload(
    upload: UploadFile, upload_dir: Path, event_id: uuid.UUID, max_size_mb: int
) -> str:
    """Valide et enregistre une image ; retourne le nom de fichier stocké (UUID + extension).

    Refusé par `MediaError` si : extension non autorisée (SVG exclu), magic bytes
    incohérents avec l'extension, ou taille > `max_size_mb`.
    """
    original = (upload.filename or "").lower()
    extension = Path(original).suffix
    if extension not in IMAGE_SIGNATURES:
        raise MediaError(f"Extension non autorisée : {extension or '(aucune)'}")

    payload = await upload.read()
    max_bytes = max_size_mb * 1024 * 1024
    if not payload:
        raise MediaError("Fichier vide.")
    if len(payload) > max_bytes:
        raise MediaError(f"Fichier trop volumineux (max {max_size_mb} Mo).")
    if not _matches_signature(extension, payload[:16]):
        raise MediaError("Contenu du fichier incohérent avec son extension.")

    target_dir = upload_dir / str(event_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{extension}"
    (target_dir / filename).write_bytes(payload)
    return filename


def event_media_dir(upload_dir: Path, event_id: uuid.UUID) -> Path:
    """Dossier média d'un événement : `upload_dir/<event_id>`."""
    return upload_dir / str(event_id)


def delete_event_media(upload_dir: Path, event_id: uuid.UUID) -> bool:
    """Supprime le dossier média d'un événement ; `True` si un dossier a été retiré.

    `ignore_errors` : un média disparu entre-temps ne doit pas faire échouer la
    suppression de l'événement (le dossier est ensuite vérifié absent).
    """
    target = event_media_dir(upload_dir, event_id)
    if not target.is_dir():
        return False
    shutil.rmtree(target, ignore_errors=True)
    return not target.exists()


def resolve_media_path(upload_dir: Path, event_id: uuid.UUID, filename: str) -> Path:
    """Chemin absolu d'un média, en refusant toute évasion du répertoire de l'événement."""
    if not MEDIA_FILENAME_RE.fullmatch(filename) or ".." in filename:
        raise HTTPException(status_code=404, detail="Média introuvable.")
    base = (upload_dir / str(event_id)).resolve()
    candidate = (base / filename).resolve()
    if candidate.parent != base or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Média introuvable.")
    return candidate


def register_media_route(app: FastAPI) -> None:
    """Expose `GET /media/{event_id}/{filename}` en lecture seule et sûre."""

    @app.get("/media/{event_id}/{filename}")
    async def serve_media(request: Request, event_id: uuid.UUID, filename: str) -> FileResponse:
        """Sert une image d'événement depuis le répertoire de téléversement."""
        settings = request.app.state.settings
        path = resolve_media_path(settings.upload_dir, event_id, filename)
        return FileResponse(path)
