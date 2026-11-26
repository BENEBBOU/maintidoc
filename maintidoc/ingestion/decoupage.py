"""Découpage des pages en passages, chacun porteur de ses métadonnées (document, version, page, droits)."""
from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import asdict, dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from maintidoc.config import get_settings
from maintidoc.ingestion.extraction import PageExtraite

NAMESPACE = uuid.UUID("6f1c2b1e-5a3d-4c1e-9b8a-2d0f4e6a7c90")
_RE_SECTION = re.compile(r"^\s*(\d+(\.\d+)*\.?\s+[A-ZÉÈÀÂÎÔÛ].{2,80}(?<![.;:])|Prérequis|Étapes|Constat|Action demandée)\s*$", re.M)


@dataclass
class Passage:
    id: str
    texte: str                  # contenu indexé
    # --- document
    doc_id: str
    titre: str
    fichier: str
    famille: str
    modele: str
    type_doc: str
    version: str
    date_version: str
    statut: str                 # en_vigueur | remplace
    est_version_courante: bool
    niveau_acces: str           # public | technicien | expert
    licence: str
    sha256_document: str
    # --- position
    page: int
    section: str
    type_passage: str           # texte | tableau
    index_passage: int
    methode_extraction: str     # texte | ocr
    confiance_ocr: float | None

    def payload(self) -> dict:
        d = asdict(self)
        d.pop("id")
        return d


def _splitter() -> RecursiveCharacterTextSplitter:
    s = get_settings()
    return RecursiveCharacterTextSplitter(chunk_size=s.taille_passage, chunk_overlap=s.chevauchement_passage,
                                          separators=["\n\n", "\n", ". ", " ", ""])


def _sections(texte: str, debut: int, fin: int, defaut: str) -> tuple[str, str]:
    """Renvoie (libellé des sections couvertes par le passage, section en cours à la fin du passage)."""
    avant = [m.group(1).strip() for m in _RE_SECTION.finditer(texte[:debut])]
    dedans = [m.group(1).strip() for m in _RE_SECTION.finditer(texte[debut:fin])]
    initiale = avant[-1] if avant else defaut
    couvertes = ([initiale] if initiale and not (dedans and texte[debut:fin].lstrip().startswith(dedans[0])) else []) + dedans
    return " ; ".join(dict.fromkeys(s for s in couvertes if s)), (dedans[-1] if dedans else initiale)


def decouper_document(pages: list[PageExtraite], meta: dict, sha256: str) -> list[Passage]:
    """meta : entrée du catalogue (doc_id, titre, version, niveau_acces, ...)."""
    splitter = _splitter()
    passages: list[Passage] = []
    entete = f"[{meta['doc_id']} v{meta['version']} - {meta['titre']}]"
    section = ""

    def ajouter(texte, page, type_passage, section_p):
        idx = len(passages)
        pid = str(uuid.uuid5(NAMESPACE, f"{meta['doc_id']}|{meta['version']}|{page.numero}|{idx}|{hashlib.md5(texte.encode()).hexdigest()}"))
        passages.append(Passage(
            id=pid, texte=f"{entete}\n{('Section : ' + section_p + chr(10)) if section_p else ''}{texte}",
            doc_id=meta["doc_id"], titre=meta["titre"], fichier=meta["fichier"], famille=meta["famille"],
            modele=meta["modele"], type_doc=meta["type_doc"], version=meta["version"],
            date_version=meta["date_version"], statut=meta["statut"],
            est_version_courante=meta["statut"] == "en_vigueur", niveau_acces=meta["niveau_acces"],
            licence=meta["licence"], sha256_document=sha256, page=page.numero, section=section_p,
            type_passage=type_passage, index_passage=idx, methode_extraction=page.methode,
            confiance_ocr=page.confiance_ocr))

    for page in pages:
        section_debut_page = section
        # Texte courant : découpé en gardant la trace des sections couvertes par chaque passage
        if page.texte.strip():
            position = 0
            for morceau in splitter.split_text(page.texte):
                debut = page.texte.find(morceau[:50], position)
                debut = debut if debut >= 0 else position
                libelle, section = _sections(page.texte, debut, debut + len(morceau), section)
                position = debut
                ajouter(morceau, page, "texte", libelle)
        # Tableaux : un passage par tableau (découpé seulement s'il est très long), en-tête répété
        for tab in page.tableaux:
            section_tab = tab.section or section_debut_page
            md = tab.markdown
            lignes = md.splitlines()
            idx_sep = next((i for i, l in enumerate(lignes) if set(l.replace("|", "").strip()) <= {"-"} and "---" in l), 1)
            prefixe = "\n".join(lignes[:idx_sep + 1])
            bloc = []
            for ligne in lignes[idx_sep + 1:]:
                if len(prefixe) + sum(len(l) for l in bloc) + len(ligne) > get_settings().taille_passage * 1.5 and bloc:
                    ajouter(prefixe + "\n" + "\n".join(bloc), page, "tableau", section_tab)
                    bloc = []
                bloc.append(ligne)
            if bloc:
                ajouter(prefixe + "\n" + "\n".join(bloc), page, "tableau", section_tab)
    return passages
