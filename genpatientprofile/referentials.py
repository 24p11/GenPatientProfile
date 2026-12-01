"""Download and install versioned profile-generation referentials from Zenodo."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

ZENODO_RECORD_ID = "24686300"
ZENODO_API_URL = "https://zenodo.org/api/records"
ARCHIVE_PREFIXES = (
    "core-referentials-",
    "diagnostic-cards-",
    "category-cards-",
)


class ReferentialDownloadError(RuntimeError):
    """Raised when referentials cannot be downloaded or validated."""

def _record_id(value: str) -> str:
    """Return a numeric record identifier from an ID, record URL or DOI."""
    candidate = str(value).strip().rstrip("/").rsplit("/", 1)[-1]
    if candidate.startswith("zenodo."):
        candidate = candidate.removeprefix("zenodo.")
    if not candidate.isdigit():
        raise ReferentialDownloadError(
            f"Identifiant ou URL Zenodo invalide : {value!r}"
        )
    return candidate



def _read_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(
        url, headers={"User-Agent": "GenPatientProfile referentials downloader"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            raise ReferentialDownloadError(
                "Les fichiers du dépôt Zenodo ne sont pas publics."
            ) from exc
        raise ReferentialDownloadError(
            f"Zenodo a répondu avec le statut HTTP {exc.code}."
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ReferentialDownloadError(
            f"Impossible de contacter Zenodo : {exc}"
        ) from exc


def _resolve_record(version: str | None, zenodo_record: str) -> dict[str, Any]:
    base = f"{ZENODO_API_URL}/{_record_id(zenodo_record)}"
    if version is None:
        return _read_json(f"{base}/versions/latest")
    url: str | None = f"{base}/versions?size=100"
    while url:
        payload = _read_json(url)
        for record in payload.get("hits", {}).get("hits", []):
            if str(record.get("metadata", {}).get("version")) == version:
                return record
        url = payload.get("links", {}).get("next")
    raise ReferentialDownloadError(
        f"La version {version!r} n'existe pas dans le dépôt Zenodo."
    )


def _record_files(record: dict[str, Any]) -> list[dict[str, Any]]:
    if record.get("files"):
        return record["files"]
    url = record.get("links", {}).get("files")
    if not url:
        raise ReferentialDownloadError("Le dépôt Zenodo ne contient aucun fichier.")
    payload = _read_json(url)
    files = payload.get("entries", payload if isinstance(payload, list) else [])
    if not files:
        raise ReferentialDownloadError(
            "Le dépôt Zenodo ne contient aucun fichier accessible."
        )
    return files


def _download(url: str, destination: Path) -> None:
    request = urllib.request.Request(
        url, headers={"User-Agent": "GenPatientProfile referentials downloader"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            with destination.open("wb") as output:
                shutil.copyfileobj(response, output)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        raise ReferentialDownloadError(
            f"Échec du téléchargement de {destination.name} : {exc}"
        ) from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _extract(archive: Path, destination: Path) -> None:
    root = destination.resolve()
    with zipfile.ZipFile(archive) as zip_file:
        for member in zip_file.infolist():
            target = (destination / member.filename).resolve()
            if root != target and root not in target.parents:
                raise ReferentialDownloadError(
                    f"Chemin non sûr dans {archive.name} : {member.filename}"
                )
            if (member.external_attr >> 16) & 0o170000 == 0o120000:
                raise ReferentialDownloadError(
                    f"Lien symbolique refusé dans {archive.name} : {member.filename}"
                )
        zip_file.extractall(destination)


def download_referentials(
    destination: str | Path = "data/profile_generation/referentials",
    *,
    version: str | None = None,
    zenodo_record: str = ZENODO_RECORD_ID,
    overwrite: bool = False,
) -> str:
    """Download, validate and install a Zenodo referential release."""
    destination = Path(destination)
    if destination.exists() and any(destination.iterdir()) and not overwrite:
        raise FileExistsError(
            f"Le répertoire de destination n'est pas vide : {destination}. "
            "Utiliser overwrite=True ou --overwrite pour le remplacer."
        )

    record = _resolve_record(version, zenodo_record)
    installed_version = str(
        record.get("metadata", {}).get("version") or record["id"]
    )
    files = {item["key"]: item for item in _record_files(record)}
    archives = []
    for prefix in ARCHIVE_PREFIXES:
        matches = [
            name for name in files
            if name.startswith(prefix) and name.endswith(".zip")
        ]
        if len(matches) != 1:
            raise ReferentialDownloadError(
                f"Archive attendue introuvable ou ambiguë : {prefix}*.zip"
            )
        archives.append(matches[0])
    if "SHA256SUMS" not in files:
        raise ReferentialDownloadError("Le fichier SHA256SUMS est absent.")

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="genpatientprofile-") as temp_name:
        temp = Path(temp_name)
        for name in ["SHA256SUMS", *archives]:
            links = files[name].get("links", {})
            url = links.get("content") or links.get("self")
            if not url:
                raise ReferentialDownloadError(f"URL absente pour {name}.")
            _download(url, temp / name)

        expected = {}
        for line in (temp / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            parts = line.split(maxsplit=1)
            if len(parts) == 2:
                expected[parts[1].lstrip("*")] = parts[0].lower()
        for name in archives:
            if name not in expected or _sha256(temp / name) != expected[name]:
                raise ReferentialDownloadError(
                    f"Empreinte SHA-256 absente ou invalide : {name}"
                )

        staging = Path(
            tempfile.mkdtemp(prefix=".referentials-", dir=destination.parent)
        )
        try:
            for name in archives:
                _extract(temp / name, staging)
            (staging / "VERSION").write_text(
                f"version={installed_version}\nrecord={record['id']}\n",
                encoding="utf-8",
            )
            if destination.exists():
                if any(destination.iterdir()):
                    shutil.rmtree(destination)
                else:
                    destination.rmdir()
            staging.replace(destination)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    return installed_version
