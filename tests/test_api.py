"""Tests de l'API FastAPI : authentification, autorisations, catalogue filtré, accès aux PDF cités."""
import pytest
from fastapi.testclient import TestClient

from maintidoc.api import main
from maintidoc.rag.chaine import ReponseRAG, Source


@pytest.fixture()
def api(monkeypatch):
    # L'index et le LLM sont remplacés : on teste ici la couche API et la sécurité
    monkeypatch.setattr(main.qdrant_store, "statistiques", lambda: {"points": 0})
    monkeypatch.setattr(main, "obtenir_llm", lambda: (None, "test"))
    monkeypatch.setattr(main, "_journaliser", lambda *a, **k: None)

    def faux_repondre(question, u, **kw):
        src = Source("S1", "MAN-PC-80", "Manuel PC-80", "2.0", 2, "5. Maintenance préventive", "tableau", "public",
                     0.8, "Graissage des roulements : 2500 h", "MAN-PC-80_v2.0.pdf", citee=True)
        return ReponseRAG(question, "Toutes les 2500 h [S1].", [src], True, mode="test", utilisateur=u.identifiant, role=u.role)

    monkeypatch.setattr(main, "repondre", faux_repondre)
    return TestClient(main.app)


def h(role):
    return {"X-API-Key": f"demo-{role}"}


def test_sante(api):
    assert api.get("/health").json()["statut"] == "ok"


def test_authentification_obligatoire(api):
    assert api.post("/ask", json={"question": "test question"}).status_code == 401
    assert api.post("/ask", json={"question": "test question"}, headers={"X-API-Key": "faux"}).status_code == 401


def test_question_renvoie_references(api):
    r = api.post("/ask", json={"question": "Graissage PC-80 ?"}, headers=h("technicien")).json()
    assert r["fondee"] and r["sources"][0]["reference"] == "MAN-PC-80 v2.0, p. 2, 5. Maintenance préventive"


def test_validation_entree(api):
    assert api.post("/ask", json={"question": "x"}, headers=h("technicien")).status_code == 422
    assert api.post("/ask", json={"question": "valide ?", "k": 50}, headers=h("technicien")).status_code == 422


def test_catalogue_filtre_par_role(api):
    nb = {role: len(api.get("/documents", headers=h(role)).json()) for role in ("operateur", "technicien", "expert")}
    assert nb["operateur"] < nb["technicien"] < nb["expert"]
    niveaux = {d["niveau_acces"] for d in api.get("/documents", headers=h("technicien")).json()}
    assert "expert" not in niveaux


def test_pdf_cite_accessible_et_protege(api):
    ok = api.get("/documents/MAN-PC-80/2.0/pdf", headers=h("operateur"))
    assert ok.status_code == 200 and ok.content[:5] == b"%PDF-"
    # document expert : 404 pour un technicien (on ne révèle pas son existence), 200 pour un expert
    assert api.get("/documents/BT-PC-80-2025-01/1.0/pdf", headers=h("technicien")).status_code == 404
    assert api.get("/documents/BT-PC-80-2025-01/1.0/pdf", headers=h("expert")).status_code == 200


def test_televersement_reserve_admin(api):
    fichier = {"fichier": ("x.pdf", b"%PDF-1.4 test", "application/pdf")}
    data = {"doc_id": "TEST-1", "titre": "Test", "famille": "pompe"}
    assert api.post("/documents", files=fichier, data=data, headers=h("expert")).status_code == 403


def test_televersement_refuse_non_pdf(api):
    fichier = {"fichier": ("x.pdf", b"ceci n'est pas un pdf", "application/pdf")}
    data = {"doc_id": "TEST-2", "titre": "Test", "famille": "pompe"}
    assert api.post("/documents", files=fichier, data=data, headers=h("admin")).status_code == 415
