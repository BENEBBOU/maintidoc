"""Tests du pipeline d'ingestion : extraction, OCR, tableaux, découpage et métadonnées."""
import pytest

from maintidoc.ingestion.decoupage import decouper_document
from maintidoc.ingestion.extraction import extraire_pdf, normaliser
from maintidoc.ingestion.pipeline import valider_meta


def test_normalisation_artefacts_pdf():
    assert normaliser("PC­80 :  GM­45") == "PC-80 : GM-45"


def test_catalogue_complet(catalogue):
    assert 30 <= len(catalogue) <= 50
    assert {m["famille"] for m in catalogue.values()} >= {"compresseur", "pompe"}
    for meta in catalogue.values():
        valider_meta(meta)                         # métadonnées obligatoires et niveau d'accès valide


def test_extraction_texte_et_tableaux(corpus, catalogue):
    meta = catalogue[("MAN-PC-80", "2.0")]
    pages = extraire_pdf(corpus / meta["fichier"])
    assert len(pages) == 2 and all(p.methode == "texte" for p in pages)
    tableaux = [t for p in pages for t in p.tableaux]
    assert len(tableaux) == 4
    plan = next(t for t in tableaux if "Plan de maintenance" in t.markdown)
    assert "2500 h" in plan.markdown and plan.section == "5. Maintenance préventive"
    # en-têtes / pieds de page répétés exclus du texte
    assert all("Page 1/2" not in p.texte and "Atelia Industrie - MAN-PC-80" not in p.texte for p in pages)


def test_ocr_document_scanne(corpus, catalogue):
    meta = catalogue[("RI-2025-0142", "1.0")]
    pages = extraire_pdf(corpus / meta["fichier"])
    assert pages[0].methode == "ocr"
    assert pages[0].confiance_ocr > 0.5
    texte = pages[0].texte.replace(" ", "").upper()
    assert "A01" in texte and "CV-37" in texte


@pytest.mark.parametrize("cle", [("MAN-CV-22", "2.0"), ("MAN-CV-22", "1.0"), ("BT-PC-80-2025-01", "1.0")])
def test_decoupage_metadonnees(corpus, catalogue, cle):
    meta = catalogue[cle]
    passages = decouper_document(extraire_pdf(corpus / meta["fichier"]), meta, "sha-test")
    assert passages
    ids = [p.id for p in passages]
    assert len(ids) == len(set(ids))
    for p in passages:
        assert p.doc_id == meta["doc_id"] and p.version == meta["version"]
        assert p.niveau_acces == meta["niveau_acces"] and p.page >= 1
        assert p.est_version_courante == (meta["statut"] == "en_vigueur")
        assert p.texte.startswith(f"[{meta['doc_id']} v{meta['version']}")
        assert len(p.texte) <= 2000


def test_identifiants_deterministes(corpus, catalogue):
    meta = catalogue[("GLO-001", "1.0")]
    a = decouper_document(extraire_pdf(corpus / meta["fichier"]), meta, "x")
    b = decouper_document(extraire_pdf(corpus / meta["fichier"]), meta, "x")
    assert [p.id for p in a] == [p.id for p in b]        # réindexation = remplacement, pas de doublons
