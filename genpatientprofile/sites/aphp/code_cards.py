from __future__ import annotations

import csv
import json
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping


_MISSING_VALUES = {"", "NA", "NAN", "NONE", "NULL"}
# Keep the entire token, including extensions and master notation. Never
# extract R53 from R53+1, or a valid prefix from an invalid code.
_CODE_RE = re.compile(r"(?<![\w.+-])[A-Z][0-9]{2}[A-Z0-9.+*-]*(?![\w.+-])")
RESOLUTIONS_FILENAME = "code_card_resolutions.json"


def _input_code(value: Any) -> str:
    if value is None:
        return ""
    code = str(value).strip().upper().strip("()[]{};:,").rstrip(".")
    return "" if code in _MISSING_VALUES else code


def _safe_path(directory: Path, relative: str) -> Path:
    path = directory / relative
    if not path.resolve().is_relative_to(directory.resolve()):
        raise ValueError(f"Chemin de fiche hors bibliothèque : {relative}")
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize_icd_code(value: Any) -> str:
    """Legacy formatting only; modern libraries use official resolver results.

    Examples
    --------
    A014 -> A01.4
    A01.4 -> A01.4
    C50. -> C50
    C50 -> C50
    D839 -> D83.9
    """
    if value is None:
        return ""

    code = str(value).strip().upper()
    code = code.strip("()[]{};:,")
    code = code.replace(" ", "")
    code = code.rstrip(".")

    if code in _MISSING_VALUES:
        return ""

    if not re.fullmatch(r"[A-Z][0-9]{2}[0-9A-Z.+*-]*", code):
        return ""

    if "." in code:
        return code

    if len(code) > 3 and code[3].isdigit():
        return f"{code[:3]}.{code[3:]}"

    return code


def category_code(value: Any) -> str:
    code = normalize_icd_code(value)
    if len(code) < 3:
        return ""
    return code[:3]


def _read_index(index_path: Path) -> list[dict[str, str]]:
    if not index_path.exists():
        return []

    text = index_path.read_text(encoding="utf-8-sig")
    sample = text[:4096]

    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel_tab

    rows: list[dict[str, str]] = []
    for row in csv.DictReader(text.splitlines(), dialect=dialect):
        rows.append(
            {
                str(k): ("" if v is None else str(v))
                for k, v in row.items()
                if k is not None
            }
        )
    return rows


def _extract_codes_from_value(value: Any) -> list[str]:
    if value is None:
        return []

    if isinstance(value, (list, tuple, set)):
        codes: list[str] = []
        for item in value:
            codes.extend(_extract_codes_from_value(item))
        return codes

    text = str(value).strip()
    if text.upper() in _MISSING_VALUES:
        return []

    codes = []
    for match in _CODE_RE.findall(text.upper()):
        code = _input_code(match)
        if code:
            codes.append(code)
    return codes


def extract_icd_codes_from_scenario(row: Mapping[str, Any]) -> list[str]:
    """Extract ICD-10 codes from a generated AP-HP scenario row.

    Prefer structured fields. Fallback to text_secondary_icd_official only for DAS.
    """
    ordered_keys = [
        # DP
        "icd_primary_code",
        "diagnostic_principal_code",
        "primary_icd_code",
        "dp",
        # DR / MDP if present
        "icd_related_code",
        "related_icd_code",
        "diagnostic_relie_code",
        "dr",
        "mdp",
        "case_management_type",
        # DAS
        "icd_secondary_code",
        "secondary_icd_codes",
        "diagnostic_associes",
        "diagnostics_associes",
        "das",
        "secondary_diagnoses",
    ]

    codes: list[str] = []

    for key in ordered_keys:
        if key in row:
            codes.extend(_extract_codes_from_value(row.get(key)))

    das_keys = ordered_keys[ordered_keys.index("icd_secondary_code") :]
    if not any(_extract_codes_from_value(row.get(k)) for k in das_keys):
        codes.extend(_extract_codes_from_value(row.get("text_secondary_icd_official")))

    deduped: list[str] = []
    seen: set[str] = set()

    for code in codes:
        if code and code not in seen:
            deduped.append(code)
            seen.add(code)

    return deduped


@dataclass(frozen=True)
class CodeCard:
    input_code: str
    card_code: str
    card_type: str
    path: Path
    text: str


@dataclass(frozen=True)
class CodeCardsResult:
    codes: list[str]
    found_codes: list[str]
    missing_codes: list[str]
    text: str
    resolutions: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class CodeCardsRegistry:
    exact_dir: Path
    category_dir: Path
    exact_index: dict[str, Path]
    category_index: dict[str, Path]
    resolution_table: dict[str, dict[str, Any]] | None = None
    aliases: dict[str, str] = field(default_factory=dict)
    version: str = "legacy"

    @classmethod
    def from_dirs(
        cls,
        exact_dir: Path,
        category_dir: Path,
        resolutions_path: Path | None = None,
    ) -> CodeCardsRegistry:
        exact_rows = _read_index(exact_dir / "index.csv")
        modern = any("classe_generation" in row for row in exact_rows)
        export_path = resolutions_path or exact_dir.parent / RESOLUTIONS_FILENAME
        export = None
        if export_path.is_file():
            export = json.loads(export_path.read_text(encoding="utf-8"))
            if export.get("format_version") != 1:
                raise ValueError("Format d'export du résolveur non pris en charge")
            for relative, expected in export["bundle_sha256"].items():
                path = _safe_path(exact_dir.parent, relative)
                if not path.is_file() or _sha256(path) != expected:
                    raise ValueError(
                        f"Export du résolveur incompatible avec {relative}"
                    )
            # Always bind the export to the actual exact library being read.
            if export["bundle_sha256"].get("cards_library/index.csv") != _sha256(
                exact_dir / "index.csv"
            ):
                raise ValueError(
                    "Export du résolveur incompatible avec l'index des fiches"
                )
        elif modern:
            raise ValueError(
                f"Résolution officielle requise pour ces fiches : {export_path}. "
                "Produire cet export avec scripts/export_code_card_resolutions.py "
                "(voir docs/code-cards.md)."
            )
        exact_index: dict[str, Path] = {}
        category_index: dict[str, Path] = {}

        # Contrat recode-icd (docs/livraison/CONTRAT.md, format_version 1) :
        # la colonne canonique du chemin est `fichier` ; `filepath` est le
        # nom historique, accepté en repli pour les bibliothèques
        # antérieures au contrat.
        for row in exact_rows:
            code = (_input_code if export else normalize_icd_code)(row.get("code"))
            filepath = row.get("fichier") or row.get("filepath")
            if code and filepath:
                exact_index[code] = _safe_path(exact_dir, filepath)

        for row in _read_index(category_dir / "index.csv"):
            code = _input_code(row.get("code"))
            if not re.fullmatch(r"[A-Z][0-9]{2}", code):
                continue
            filepath = row.get("fichier") or row.get("filepath")
            if code and filepath:
                category_index[code] = _safe_path(category_dir, filepath)

        return cls(
            exact_dir=exact_dir,
            category_dir=category_dir,
            exact_index=exact_index,
            category_index=category_index,
            resolution_table=export["resolutions"] if export else None,
            aliases=export["aliases"] if export else {},
            version=export["library_version"] if export else "legacy",
        )

    def resolve(self, code: str) -> dict[str, Any]:
        """Return a traceable result without changing the scenario code."""
        raw = _input_code(code)
        if self.resolution_table is not None:
            canonical = self.aliases.get(raw, raw)
            result = dict(
                self.resolution_table.get(canonical)
                or {
                    "statut": "absent_export",
                    "code": None,
                    "raison": "Écriture absente de l'export officiel ; aucune substitution par une catégorie. Réexporter avec ce code pour obtenir le motif officiel.",
                }
            )
            result["saisie"] = raw
            result["version_fiches"] = self.version
            if result.get("statut") in {"fiche", "compose"}:
                if result.get("codable_mco") is not True:
                    result["statut_resolveur"] = result["statut"]
                    result["statut"] = "non_codable"
                    result["raison"] = (
                        "Code non codable seul ; sa fiche ne valide pas le code du scénario. "
                        + result.get("raison", "")
                    )
                else:
                    relative = result.get("fiche")
                    path = _safe_path(self.exact_dir, relative) if relative else None
                    if path is None or not path.is_file():
                        result["statut"] = "fiche_absente"
                        result["raison"] = (
                            "Fichier annoncé par le résolveur absent de la bibliothèque."
                        )
            return result

        # Historical Zenodo libraries have no official resolution table.
        normalized = normalize_icd_code(raw)
        if normalized and (path := self.exact_index.get(normalized)) and path.is_file():
            return {
                "saisie": raw,
                "code": normalized,
                "statut": "fiche_legacy",
                "fiche": str(path.relative_to(self.exact_dir)),
                "raison": "Correspondance historique, statut MCO non vérifié.",
                "version_fiches": self.version,
            }
        cat = category_code(raw)
        if cat and (path := self.category_index.get(cat)) and path.is_file():
            return {
                "saisie": raw,
                "code": cat,
                "statut": "contexte_categorie",
                "fiche": str(path.relative_to(self.category_dir)),
                "raison": "Contexte de catégorie uniquement ; aucune fiche exacte ni validation du code.",
                "version_fiches": self.version,
            }
        return {
            "saisie": raw,
            "code": normalized,
            "statut": "absent",
            "raison": "Aucune fiche disponible.",
            "version_fiches": self.version,
        }

    def _card(self, result: Mapping[str, Any]) -> CodeCard | None:
        status = result["statut"]
        if status not in {"fiche", "compose", "fiche_legacy", "contexte_categorie"}:
            return None
        category = status == "contexte_categorie"
        path = _safe_path(
            self.category_dir if category else self.exact_dir, result["fiche"]
        )
        return CodeCard(
            input_code=result["saisie"],
            card_code=result["code"],
            card_type="category" if category else "code",
            path=path,
            text=path.read_text(encoding="utf-8"),
        )

    def find(self, code: str) -> CodeCard | None:
        return self._card(self.resolve(code))

    def build_prompt_section(self, codes: Iterable[str]) -> CodeCardsResult:
        raw_codes = list(
            dict.fromkeys(c for value in codes if (c := _input_code(value)))
        )
        resolutions = [self.resolve(code) for code in raw_codes]
        found_codes: list[str] = []
        missing: list[str] = []
        parts: list[str] = []
        seen_paths: set[Path] = set()
        for result in resolutions:
            card = self._card(result)
            if card is None:
                missing.append(result["saisie"])
                continue
            if result["statut"] == "contexte_categorie":
                # Kept for historical libraries, but never reported as an exact match.
                missing.append(result["saisie"])
                parts.append(
                    f"Contexte de catégorie pour {result['saisie']} : aucune validation de ce code."
                )
            elif card.card_code not in found_codes:
                found_codes.append(card.card_code)
            if result["statut"] == "compose":
                parts.append(
                    f"Code du scénario {result['saisie']} : {result['raison']}"
                )
            if card.path not in seen_paths:
                parts.append(card.text.strip())
                seen_paths.add(card.path)
        if parts:
            parts.insert(
                0,
                "**FICHES DESCRIPTIVES DES CODES CIM-10 DU SCÉNARIO :**\n\n"
                "Les fiches précisent le périmètre des codes du scénario. "
                "Choisir des formulations compatibles, sans ajouter de diagnostic non codé. "
                "Une fiche de catégorie fournit du contexte et ne valide pas un code. "
                "Pour un code composé, respecter sa décomposition ci-dessous.",
            )
        return CodeCardsResult(
            codes=raw_codes,
            found_codes=found_codes,
            missing_codes=missing,
            text="\n\n".join(parts),
            resolutions=resolutions,
        )


def append_code_cards_to_user_prompt(
    user_prompt: str,
    cards_text: str,
) -> str:
    if not cards_text:
        return user_prompt
    return user_prompt.rstrip() + "\n\n" + cards_text.strip() + "\n"


def add_code_cards_to_row(
    row: Mapping[str, Any],
    registry: CodeCardsRegistry,
) -> dict[str, Any]:
    out = dict(row)

    codes = extract_icd_codes_from_scenario(out)
    result = registry.build_prompt_section(codes)

    out["code_cards_codes"] = json.dumps(result.codes, ensure_ascii=False)
    out["code_cards_found_codes"] = json.dumps(result.found_codes, ensure_ascii=False)
    out["code_cards_missing_codes"] = json.dumps(
        result.missing_codes,
        ensure_ascii=False,
    )
    out["code_cards_resolutions"] = json.dumps(result.resolutions, ensure_ascii=False)
    out["code_cards_version"] = registry.version
    out["code_cards_text"] = result.text

    if result.text and out.get("user_prompt"):
        out["user_prompt"] = append_code_cards_to_user_prompt(
            str(out["user_prompt"]),
            result.text,
        )

    return out
