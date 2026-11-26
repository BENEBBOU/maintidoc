"""API FastAPI de MaintiDoc.

Lancement :  uv run uvicorn maintidoc.api.main:app --port 8000
Docs interactives : http://localhost:8000/docs
Authentification : en-tête X-API-Key (comptes de démonstration : demo-operateur, demo-technicien, demo-expert, demo-admin)
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Security, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from maintidoc import __version__
from maintidoc.config import get_settings
from maintidoc.index import qdrant_store
from maintidoc.index.embeddings import BGEM3Embeddings
from maintidoc.ingestion.pipeline import ajouter_document, charger_catalogue
from maintidoc.rag.chaine import repondre
from maintidoc.rag.llm import obtenir_llm
from maintidoc.securite import Utilisateur, authentifier

app = FastAPI(title="MaintiDoc API", version=__version__,
              description="Assistant documentaire pour techniciens de maintenance - étape 1 (RAG textuel sourcé).")
_cle_api = APIKeyHeader(name="X-API-Key", auto_error=False)


def utilisateur_courant(cle: str | None = Security(_cle_api)) -> Utilisateur:
    u = authentifier(cle)
    if u is None:
        raise HTTPException(status_code=401, detail="Clé d'API absente ou invalide (en-tête X-API-Key).")
    return u


# ---------------------------------------------------------------- schémas
class Question(BaseModel):
    question: str = Field(min_length=3, max_length=1000, examples=["Quel est l'intervalle de graissage des roulements de la PC-80 ?"])
    k: int = Field(default=5, ge=1, le=10)
    famille: Literal["compresseur", "pompe"] | None = None
    modele: str | None = Field(default=None, examples=["PC-80"])


class Recherche(Question):
    inclure_versions_remplacees: bool = False


# ---------------------------------------------------------------- routes
@app.get("/health")
def sante():
    return {"statut": "ok", "version": __version__, "index": qdrant_store.statistiques(), "llm": obtenir_llm()[1]}


@app.get("/moi")
def moi(u: Utilisateur = Depends(utilisateur_courant)):
    return {"identifiant": u.identifiant, "role": u.role, "niveaux_autorises": u.niveaux_autorises,
            "peut_ingerer": u.peut_ingerer}


@app.post("/ask")
def poser_question(q: Question, u: Utilisateur = Depends(utilisateur_courant)):
    r = repondre(q.question, u, k=q.k, famille=q.famille, modele=q.modele)
    _journaliser(u, q.question, r.fondee, [s.doc_id for s in r.sources])
    return r.to_dict()


@app.post("/search")
def rechercher(q: Recherche, u: Utilisateur = Depends(utilisateur_courant)):
    filtre = qdrant_store.filtre_acces(u, q.famille, q.modele, q.inclure_versions_remplacees)
    res = qdrant_store.rechercher(BGEM3Embeddings().embed_query(q.question), filtre, q.k)
    return [{"score": round(r.score, 4), "doc_id": r.payload["doc_id"], "version": r.payload["version"],
             "page": r.payload["page"], "section": r.payload["section"], "type_passage": r.payload["type_passage"],
             "niveau_acces": r.payload["niveau_acces"], "texte": r.payload["texte"]} for r in res]


@app.get("/documents")
def lister_documents(u: Utilisateur = Depends(utilisateur_courant)):
    """Catalogue filtré : un utilisateur ne voit pas l'existence des documents qui lui sont interdits."""
    return [{k: m[k] for k in ("doc_id", "titre", "version", "date_version", "statut", "famille", "modele",
                               "type_doc", "niveau_acces")}
            for m in charger_catalogue() if u.peut_lire(m["niveau_acces"])]


@app.get("/documents/{doc_id}/{version}/pdf")
def ouvrir_pdf(doc_id: str, version: str, u: Utilisateur = Depends(utilisateur_courant)):
    """Ouvre le PDF cité (ajouter #page=N dans le navigateur) : c'est ce qui rend les références vérifiables."""
    meta = next((m for m in charger_catalogue() if m["doc_id"] == doc_id and m["version"] == version), None)
    if meta is None or not u.peut_lire(meta["niveau_acces"]):
        raise HTTPException(status_code=404, detail="Document introuvable.")      # 404 : ne révèle pas l'existence
    return FileResponse(get_settings().dossier_corpus / meta["fichier"], media_type="application/pdf",
                        filename=meta["fichier"], content_disposition_type="inline")


@app.post("/documents", status_code=201)
def televerser(fichier: UploadFile = File(...), doc_id: str = Form(...), titre: str = Form(...),
               version: str = Form("1.0"), famille: Literal["compresseur", "pompe", "general"] = Form(...),
               modele: str = Form("tous"), type_doc: str = Form("manuel"),
               niveau_acces: Literal["public", "technicien", "expert"] = Form("technicien"),
               u: Utilisateur = Depends(utilisateur_courant)):
    if not u.peut_ingerer:
        raise HTTPException(status_code=403, detail="Rôle non autorisé à ajouter des documents.")
    if not (fichier.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Seuls les fichiers PDF sont acceptés.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{1,60}", doc_id) or not re.fullmatch(r"\d+(\.\d+)*", version):
        raise HTTPException(status_code=422, detail="doc_id ou version invalide.")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        shutil.copyfileobj(fichier.file, tmp)
    entete = Path(tmp.name).read_bytes()[:5]
    if entete != b"%PDF-":
        Path(tmp.name).unlink()
        raise HTTPException(status_code=415, detail="Le fichier n'est pas un PDF valide.")
    destination = get_settings().dossier_corpus / f"{doc_id}_v{version}.pdf"
    shutil.move(tmp.name, destination)
    meta = dict(doc_id=doc_id, titre=titre, version=version, date_version=date.today().isoformat(),
                niveau_acces=niveau_acces, proprietaire=u.identifiant, famille=famille, modele=modele,
                type_doc=type_doc, statut="en_vigueur", remplace_par=None,
                licence=f"Document ajouté par {u.identifiant} - droits à vérifier par le gestionnaire documentaire")
    return ajouter_document(destination, meta)


def _journaliser(u: Utilisateur, question: str, fondee: bool, docs: list[str]):
    """Journal d'audit minimal (qui a demandé quoi, quelles sources ont été utilisées)."""
    chemin = get_settings().registre_ingestion.parent / "journal_requetes.jsonl"
    with chemin.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"utilisateur": u.identifiant, "role": u.role, "question": question,
                            "fondee": fondee, "documents": docs, "date": date.today().isoformat()},
                           ensure_ascii=False) + "\n")
