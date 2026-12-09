import hashlib
import json

import pytest

from genpatientprofile.sites.aphp.code_cards import (
    CodeCardsRegistry,
    add_code_cards_to_row,
    extract_icd_codes_from_scenario,
)


@pytest.fixture
def bundle(tmp_path):
    exact, categories = (
        tmp_path / "cards_library",
        tmp_path / "cards_library_categories",
    )
    exact.mkdir()
    categories.mkdir()
    (exact / "index.csv").write_text(
        "code,fichier,classe_generation\nR53.+1,R53.md,emissible\nW00,W00.md,tronc_composition\nO04.-0.9,O04.md,emissible\n"
    )
    (categories / "index.csv").write_text(
        "code,fichier\nM14,M14.md\nI00-I99,block.md\n"
    )
    for name in ("R53", "W00", "O04"):
        (exact / f"{name}.md").write_text(
            f'<fiche_code code="{name}" version="test">{name} fiche</fiche_code>'
        )
    (categories / "M14.md").write_text("M14 category")
    (tmp_path / "codes.csv").write_text("code_atih,code\nR53+1,R53.+1\n")
    entries = {
        "R53.+1": {
            "statut": "fiche",
            "code": "R53.+1",
            "codable_mco": True,
            "fiche": "R53.md",
        },
        "O04.-0.9": {
            "statut": "fiche",
            "code": "O04.-0.9",
            "codable_mco": True,
            "fiche": "O04.md",
        },
        "W00.09": {
            "statut": "compose",
            "code": "W00.09",
            "codable_mco": True,
            "fiche": "W00.md",
            "raison": "tronc W00 + lieu 0 domicile + activité 9",
            "composition": {"tronc": "W00", "lieu": ["0", "domicile"]},
        },
        "W00.19": {
            "statut": "compose",
            "code": "W00.19",
            "codable_mco": True,
            "fiche": "W00.md",
            "raison": "tronc W00 + lieu 1 établissement collectif + activité 9",
        },
        "W00.05": {
            "statut": "composition_invalide",
            "code": "W00.05",
            "raison": "activité 5 hors table",
        },
        "W00": {
            "statut": "fiche",
            "code": "W00",
            "codable_mco": False,
            "fiche": "W00.md",
        },
        "U07.1": {
            "statut": "pere_interdit",
            "code": "U07.1",
            "codes_avec_fiche": ["U07.10", "U07.11"],
        },
        "M14.26": {
            "statut": "inconnu_atih",
            "code": "M14.26",
            "raison": "Inconnu du kit ATIH",
        },
    }
    export = {
        "format_version": 1,
        "library_version": "test",
        "resolutions": entries,
        "aliases": {
            "R53+1": "R53.+1",
            "O0490": "O04.-0.9",
            "O04.90": "O04.-0.9",
            "W0009": "W00.09",
            "W0019": "W00.19",
            "W0005": "W00.05",
            "M1426": "M14.26",
        },
        "bundle_sha256": {
            str(p.relative_to(tmp_path)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (
                exact / "index.csv",
                categories / "index.csv",
                tmp_path / "codes.csv",
            )
        },
    }
    (tmp_path / "code_card_resolutions.json").write_text(json.dumps(export))
    return exact, categories


def test_extensions_and_master_notation_keep_the_specific_card(bundle):
    registry = CodeCardsRegistry.from_dirs(*bundle)
    for raw, expected in [
        ("R53+1", "R53.+1"),
        ("O0490", "O04.-0.9"),
        ("O04.90", "O04.-0.9"),
    ]:
        card = registry.find(raw)
        assert card.input_code == raw
        assert card.card_code == expected
        assert 'version="test"' in card.text
    assert "I00" not in registry.category_index


def test_composed_codes_keep_each_context_and_share_only_card_body(bundle):
    result = CodeCardsRegistry.from_dirs(*bundle).build_prompt_section(
        ["W0009", "W0019"]
    )
    assert result.found_codes == ["W00.09", "W00.19"]
    assert result.missing_codes == []
    assert "domicile" in result.text and "établissement collectif" in result.text
    assert result.text.count("W00 fiche") == 1
    assert result.resolutions[0]["composition"]["lieu"] == ["0", "domicile"]


@pytest.mark.parametrize(
    "code,status",
    [
        ("W0005", "composition_invalide"),
        ("W00", "non_codable"),
        ("M1426", "inconnu_atih"),
        ("U07.1", "pere_interdit"),
        ("M149999", "absent_export"),
    ],
)
def test_negative_results_never_fall_back_to_categories(bundle, code, status):
    registry = CodeCardsRegistry.from_dirs(*bundle)
    result = registry.build_prompt_section([code])
    assert registry.find(code) is None
    assert result.found_codes == [] and result.missing_codes == [code]
    assert result.text == ""
    assert result.resolutions[0]["statut"] == status


def test_new_library_requires_official_export(bundle):
    (bundle[0].parent / "code_card_resolutions.json").unlink()
    with pytest.raises(ValueError, match="Résolution officielle requise"):
        CodeCardsRegistry.from_dirs(*bundle)


def test_export_from_another_library_is_rejected(bundle):
    with (bundle[0] / "index.csv").open("a") as stream:
        stream.write("I64,I64.md,emissible\n")
    with pytest.raises(ValueError, match="incompatible"):
        CodeCardsRegistry.from_dirs(*bundle)


def test_missing_file_is_reported_without_replacement(bundle):
    registry = CodeCardsRegistry.from_dirs(*bundle)
    (bundle[0] / "R53.md").unlink()
    assert registry.resolve("R53+1")["statut"] == "fiche_absente"
    assert registry.find("R53+1") is None


def test_scenario_codes_untouched_and_related_diagnosis_included(bundle):
    original = {
        "icd_primary_code": "R53+1",
        "case_management_type": "O0490",
        "text_secondary_icd_official": "W0009 : chute ; M1426 : arthropathie",
        "user_prompt": "Patient",
    }
    assert extract_icd_codes_from_scenario(original) == [
        "R53+1",
        "O0490",
        "W0009",
        "M1426",
    ]
    enriched = add_code_cards_to_row(original, CodeCardsRegistry.from_dirs(*bundle))
    assert original == {k: enriched[k] for k in original if k != "user_prompt"} | {
        "user_prompt": "Patient"
    }
    assert json.loads(enriched["code_cards_missing_codes"]) == ["M1426"]
    assert len(json.loads(enriched["code_cards_resolutions"])) == 4
    assert enriched["code_cards_version"] == "test"


def test_das_text_is_only_a_fallback():
    assert extract_icd_codes_from_scenario(
        {"dp": "I64", "das": ["R53+1"], "text_secondary_icd_official": "M1426"}
    ) == ["I64", "R53+1"]
    assert extract_icd_codes_from_scenario({"dp": "O04.-0.9", "das": "Z99NI"}) == [
        "O04.-0.9",
        "Z99NI",
    ]


def test_paths_cannot_escape_the_library(bundle):
    path = bundle[0].parent / "code_card_resolutions.json"
    data = json.loads(path.read_text())
    data["resolutions"]["R53.+1"]["fiche"] = "../outside.md"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="hors bibliothèque"):
        CodeCardsRegistry.from_dirs(*bundle).find("R53+1")
