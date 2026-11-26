"""Tests des droits d'accès et des versions, appliqués par le filtre Qdrant."""
import pytest

from maintidoc.securite import COMPTES_DEMO, NIVEAUX_PAR_ROLE, authentifier
from tests.conftest import faux_vecteur

PASSAGES = [
    ("p1", {"doc_id": "MAN-X", "version": "2.0", "niveau_acces": "public", "est_version_courante": True, "famille": "pompe", "modele": "PC-80"}),
    ("p2", {"doc_id": "MAN-X", "version": "1.0", "niveau_acces": "public", "est_version_courante": False, "famille": "pompe", "modele": "PC-80"}),
    ("p3", {"doc_id": "PRC-X", "version": "1.0", "niveau_acces": "technicien", "est_version_courante": True, "famille": "pompe", "modele": "PC-80"}),
    ("p4", {"doc_id": "BT-X", "version": "1.0", "niveau_acces": "expert", "est_version_courante": True, "famille": "pompe", "modele": "PC-80"}),
    ("p5", {"doc_id": "MAN-Y", "version": "2.0", "niveau_acces": "public", "est_version_courante": True, "famille": "compresseur", "modele": "CV-22"}),
    ("p6", {"doc_id": "GLO", "version": "1.0", "niveau_acces": "public", "est_version_courante": True, "famille": "general", "modele": "tous"}),
]


@pytest.fixture()
def index(qdrant_temporaire):
    import uuid
    ids = [str(uuid.uuid5(uuid.NAMESPACE_DNS, n)) for n, _ in PASSAGES]
    qdrant_temporaire.inserer(ids, [faux_vecteur(n) for n, _ in PASSAGES], [p for _, p in PASSAGES])
    return qdrant_temporaire


def _docs(index, role, **kw):
    u = COMPTES_DEMO[f"demo-{role}"]
    return {(r.payload["doc_id"], r.payload["version"])
            for r in index.rechercher(faux_vecteur("requete"), index.filtre_acces(u, **kw), k=20)}


def test_authentification():
    assert authentifier("demo-technicien").role == "technicien"
    assert authentifier("cle-inconnue") is None and authentifier(None) is None


def test_hierarchie_des_roles():
    assert NIVEAUX_PAR_ROLE["operateur"] == ("public",)
    assert "expert" not in NIVEAUX_PAR_ROLE["technicien"]
    assert set(NIVEAUX_PAR_ROLE["expert"]) == {"public", "technicien", "expert"}


def test_operateur_ne_voit_que_le_public(index):
    assert _docs(index, "operateur") == {("MAN-X", "2.0"), ("MAN-Y", "2.0"), ("GLO", "1.0")}


def test_technicien_sans_documents_experts(index):
    docs = _docs(index, "technicien")
    assert ("PRC-X", "1.0") in docs and ("BT-X", "1.0") not in docs


def test_expert_voit_tout_sauf_versions_remplacees(index):
    docs = _docs(index, "expert")
    assert ("BT-X", "1.0") in docs and ("MAN-X", "1.0") not in docs


def test_versions_remplacees_sur_demande(index):
    assert ("MAN-X", "1.0") in _docs(index, "technicien", inclure_versions_remplacees=True)


def test_filtre_famille_et_modele_garde_les_documents_generaux(index):
    assert _docs(index, "expert", famille="compresseur") == {("MAN-Y", "2.0"), ("GLO", "1.0")}
    assert _docs(index, "expert", modele="CV-22") == {("MAN-Y", "2.0"), ("GLO", "1.0")}
