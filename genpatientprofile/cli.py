"""Command-line interface for GenPatientProfile utilities."""

import argparse
import sys

from .referentials import ReferentialDownloadError, download_referentials
from .referentials import ZENODO_RECORD_ID


def main() -> None:
    parser = argparse.ArgumentParser(prog="genpatientprofile")
    commands = parser.add_subparsers(dest="command", required=True)
    download = commands.add_parser(
        "download-referentials",
        help="Télécharger les référentiels profile_generation depuis Zenodo.",
    )
    download.add_argument(
        "--destination",
        default="data/profile_generation/referentials",
        help="Répertoire d'installation des référentiels.",
    )
    download.add_argument(
        "--version",
        default=None,
        help="Version à installer (dernière version par défaut).",
    )
    download.add_argument(
        "--zenodo-record",
        default=ZENODO_RECORD_ID,
        help="Identifiant, URL de record ou DOI Zenodo.",
    )
    download.add_argument(
        "--overwrite",
        action="store_true",
        help="Remplacer un répertoire non vide.",
    )
    args = parser.parse_args()
    try:
        version = download_referentials(
            args.destination,
            version=args.version,
            zenodo_record=args.zenodo_record,
            overwrite=args.overwrite,
        )
    except (FileExistsError, ReferentialDownloadError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(f"Référentiels {version} installés dans {args.destination}")


if __name__ == "__main__":
    main()
