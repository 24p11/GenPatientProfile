import hashlib
import zipfile

import pytest

from genpatientprofile import referentials


def _zip(path, members):
    with zipfile.ZipFile(path, "w") as archive:
        for name, value in members.items():
            archive.writestr(name, value)


def test_download_referentials_validates_and_extracts(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    archives = {
        "core-referentials-2026.1.zip": {"cim.csv": "code\nA00\n"},
        "diagnostic-cards-2026.1.zip": {"cards_library/index.csv": "code\nA00\n"},
        "category-cards-2026.1.zip": {
            "cards_library_categories/index.csv": "code\nA\n"
        },
    }
    for name, members in archives.items():
        _zip(source / name, members)
    lines = [
        f"{hashlib.sha256((source / name).read_bytes()).hexdigest()}  {name}"
        for name in archives
    ]
    (source / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    files = [
        {"key": name, "links": {"content": f"test://{name}"}}
        for name in ["SHA256SUMS", *archives]
    ]
    monkeypatch.setattr(
        referentials,
        "_resolve_record",
        lambda version, zenodo_record: {
            "id": "123",
            "metadata": {"version": "2026.1"},
            "files": files,
        },
    )
    monkeypatch.setattr(
        referentials,
        "_download",
        lambda url, destination: destination.write_bytes(
            (source / url.removeprefix("test://")).read_bytes()
        ),
    )
    destination = tmp_path / "referentials"
    assert referentials.download_referentials(destination) == "2026.1"
    assert (destination / "cim.csv").is_file()
    assert (destination / "cards_library" / "index.csv").is_file()
    assert (destination / "cards_library_categories" / "index.csv").is_file()
    assert "version=2026.1" in (destination / "VERSION").read_text()

def test_record_id_accepts_id_url_and_doi():
    assert referentials._record_id("24686300") == "24686300"
    assert referentials._record_id("https://zenodo.org/records/24686300") == "24686300"
    assert referentials._record_id("10.5281/zenodo.24686300") == "24686300"


def test_download_refuses_non_empty_destination(tmp_path):
    destination = tmp_path / "referentials"
    destination.mkdir()
    (destination / "existing").write_text("keep")
    with pytest.raises(FileExistsError):
        referentials.download_referentials(destination)


def test_extract_rejects_parent_path(tmp_path):
    archive = tmp_path / "unsafe.zip"
    _zip(archive, {"../outside": "no"})
    with pytest.raises(referentials.ReferentialDownloadError):
        referentials._extract(archive, tmp_path / "destination")
