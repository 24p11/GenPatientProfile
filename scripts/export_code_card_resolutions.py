"""Export official recode-icd answers; run with the recode-icd Python environment.

This is a referential packaging step, never a dependency of generation.
See docs/code-cards.md. No fiche or source table is modified.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def export(
    bundle: Path, recode_root: Path, output: Path, extra_codes: list[str]
) -> None:
    if output.exists():
        raise ValueError(f"L'export existe déjà : {output}")
    sys.path.insert(0, str(recode_root / "src"))
    from recode_icd.couverture import charge_contexte, resoudre_code
    from recode_icd.notations import ecriture_pointee
    from recode_icd.recommendations.code_expr import CodeExprError

    processed = recode_root / "referentials/processed"
    notations = recode_root / "referentials/curation/notations_codes.yaml"
    ctx = charge_contexte(
        processed_dir=processed,
        index_path=bundle / "cards_library/index.csv",
        notations_path=notations,
    )
    if ctx.composition is None:
        raise ValueError("Tables de composition du chapitre XX requises")
    with (bundle / "codes.csv").open(encoding="utf-8-sig", newline="") as stream:
        delivered = list(csv.DictReader(stream))
    official = {row["code_atih"]: row for row in ctx.atih.iter_rows(named=True)}
    if set(official) != {row["code_atih"] for row in delivered}:
        raise ValueError("Le kit du résolveur ne correspond pas au codes.csv livré")
    for row in delivered:
        actual = official[row["code_atih"]]
        for column in (
            "code",
            "statut_mco",
            "codable_mco",
            "interdit_dp",
            "interdit_dr",
            "interdit_das",
        ):
            if str(actual[column]).lower() != row[column].lower():
                raise ValueError(
                    f"Divergence avec codes.csv : {row['code_atih']} / {column}"
                )
        if str(actual["millesime"]) != row["millesime_kit"]:
            raise ValueError("Millésime du kit incompatible")
    with (bundle / "cards_library/index.csv").open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        versions = {row["version"] for row in csv.DictReader(stream)}
    if len(versions) != 1:
        raise ValueError("Une seule version de fiches est requise")
    library_version = versions.pop()
    if {row["version_livraison"] for row in delivered} != {
        library_version.split(".", 1)[-1]
    }:
        raise ValueError("Versions des codes et des fiches incompatibles")

    candidates = (
        set(ctx.merged["code"].to_list())
        | set(ctx.atih["code"].to_list())
        | set(ctx.fiches)
    )
    for row in delivered:
        candidates.update((row["code_atih"], ecriture_pointee(row["code_atih"])))
    # Also export compact/dotted forms of master nodes absent from the ATIH kit.
    for code in list(candidates):
        try:
            compact = ctx.notations.cle_compacte(code)
        except CodeExprError:
            continue
        if compact:
            candidates.update((compact, ecriture_pointee(compact)))
    candidates.update(extra_codes)
    aliases, resolutions = {}, {}
    for i, raw in enumerate(sorted(candidates)):
        try:
            canonical = ctx.notations.resout_ecriture(raw)
        except CodeExprError:
            canonical = raw
        aliases[raw] = canonical
        if canonical not in resolutions:
            result = json.loads(resoudre_code(raw, ctx).to_json())
            # Alias requests retain their own input in the consuming registry.
            result.pop("saisie")
            resolutions[canonical] = result
        if i and i % 10000 == 0:
            print(f"{i}/{len(candidates)} écritures résolues", flush=True)
    source_files = [
        notations,
        *(
            processed / name
            for name in (
                "atih_codes.parquet",
                "merged_codes.parquet",
                "chapitre_xx_troncs.parquet",
                "chapitre_xx_valeurs.parquet",
                "chapitre_xx_codes.parquet",
            )
        ),
    ]
    commit = subprocess.check_output(
        ["git", "-C", str(recode_root), "rev-parse", "HEAD"], text=True
    ).strip()
    payload = {
        "format_version": 1,
        "library_version": library_version,
        "resolver": "recode_icd.couverture.resoudre_code",
        "resolver_commit": commit,
        "resolver_source_sha256": {
            str(p.relative_to(recode_root)): digest(p)
            for p in sorted((recode_root / "src/recode_icd").rglob("*.py"))
        },
        "resolver_data_sha256": {
            str(p.relative_to(recode_root)): digest(p) for p in source_files
        },
        "bundle_sha256": {
            name: digest(bundle / name)
            for name in (
                "codes.csv",
                "cards_library/index.csv",
                "cards_library_categories/index.csv",
            )
        },
        "aliases": aliases,
        "resolutions": resolutions,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation avoids replacing an existing reference export.
    with output.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, separators=(",", ":"))
        stream.write("\n")
    print(f"{len(resolutions)} réponses / {len(aliases)} écritures : {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--recode-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extra-code", action="append", default=[])
    args = parser.parse_args()
    export(
        args.bundle.resolve(),
        args.recode_root.resolve(),
        args.output.resolve(),
        args.extra_code,
    )
