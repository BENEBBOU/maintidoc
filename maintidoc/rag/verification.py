"""Vérification du fondement d'une réponse, indépendante du LLM.

1. Faits vérifiables : valeurs chiffrées avec unité (2500 h, 45 N.m, 7.1 mm/s...) et références techniques
   (TP-100, GM-35, SEP-2202, 6308-2Z, A07...). Tout fait de la réponse doit figurer dans les sources (ou dans la
   question). Sinon il est signalé comme NON VÉRIFIÉ : c'est ainsi que l'on détecte une valeur hallucinée ou
   prise sur le mauvais modèle.
2. Attribution des citations : si le LLM n'a pas cité ses sources (fréquent avec un petit modèle), chaque phrase
   est rattachée à la source qui contient ses faits (ou, à défaut, avec laquelle elle partage le plus de mots).
"""
from __future__ import annotations

import re
import unicodedata

UNITES = r"(?:h|heures?|g|kg|mm/s|mm|m3/min|m3/h|m|bar|kW|N\.?m|°C|%|tr/min|L|dB\(A\)|mois|ans?|minutes?|semaines?)"
RE_VALEUR = re.compile(rf"(?<![\w.,])\d+(?:[  ]\d{{3}})*(?:[.,]\d+)?\s?{UNITES}(?![\w/])", re.I)
RE_REFERENCE = re.compile(r"\b(?:[A-Z]{1,4}-?\d{1,4}(?:-[A-Z0-9]+)*|\d{4}-[A-Z0-9]{1,3})\b")
RE_CITATION = re.compile(r"\[(S\d+)\]")
MOTS_VIDES = set("le la les de des du un une et en à a au aux pour par sur dans est sont il elle on que qui ce "
                 "cette ces se sa son ses avec ou ne pas plus doit faut être été tous toutes".split())


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace(",", ".").replace("heures", "h").replace("heure", "h")
    return re.sub(r"[\s ]", "", t)


def faits(texte: str) -> list[str]:
    sans_citations = RE_CITATION.sub("", texte)
    return list(dict.fromkeys([m.group(0).strip() for m in RE_VALEUR.finditer(sans_citations)] +
                              [m.group(0) for m in RE_REFERENCE.finditer(sans_citations)]))


def faits_non_verifies(reponse: str, textes_sources: list[str], question: str = "") -> list[str]:
    """Faits absents des sources, ou présents seulement hors contexte (« 6 mois » pris sur la ligne de
    l'alignement pour répondre sur le graissage). Les faits présents dans la question sont admis."""
    # sources : liste de textes, ou de couples (ref, texte) pour vérifier contre la source CITÉE
    sources = [s if isinstance(s, tuple) else (f"S{i}", s) for i, s in enumerate(textes_sources, 1)]
    par_ref = {ref: [l for l in t.splitlines() if l.strip()] for ref, t in sources}
    qn = _norm(question)
    signales = []
    for phrase in re.split(r"(?<=[.!?;])\s+|\n", reponse):
        citees = [r for r in RE_CITATION.findall(phrase) if r in par_ref]
        lignes = [l for r in (citees or par_ref) for l in par_ref[r]]   # la source citée, sinon toutes
        phrase = RE_CITATION.sub("", phrase)
        faits_phrase = faits(phrase)
        sans_faits = phrase
        for f in faits_phrase:
            sans_faits = sans_faits.replace(f, " ")
        # contexte = mots de la phrase (hors faits) + mots de la question à laquelle elle répond
        contexte_phrase = {m for m in _mots(sans_faits) | _mots(question) if not re.search(r"\d", m)}
        for f in faits_phrase:
            fn = _norm(f)
            if fn in qn or f in signales:
                continue
            # Le fait doit apparaître dans une ligne (± 1 voisine) de la source qui partage un mot avec la phrase :
            # une valeur ou une référence prise sur une autre ligne (autre opération, autre modèle) est signalée.
            ok = False
            for i, l in enumerate(lignes):
                if l.lstrip().startswith("|"):
                    # ligne de tableau : le fait et son contexte doivent être sur la même ligne
                    present, voisinage = fn in _norm(l), l
                else:
                    # texte courant : une phrase peut être coupée en fin de ligne -> fenêtre de 2 lignes
                    present = fn in _norm(" ".join(lignes[i:i + 2])) and fn not in _norm(" ".join(lignes[i + 1:i + 2]))
                    voisinage = " ".join(lignes[max(0, i - 1):i + 2])
                if present and contexte_phrase & _mots(voisinage):
                    ok = True
                    break
            if not ok:
                signales.append(f)
    return signales


def _mots(t: str) -> set[str]:
    return {m for m in re.findall(r"[a-zà-ÿ0-9]{3,}", t.lower()) if m not in MOTS_VIDES}


def attribuer_citations(reponse: str, sources: list[tuple[str, str]], seuil_mots: float = 0.35) -> tuple[str, bool]:
    """sources : [(ref, texte)]. Ajoute [Sn] aux phrases non citées. Renvoie (texte, citations_ajoutees)."""
    ajoute = False
    sortie = []
    for ligne in reponse.split("\n"):
        morceaux = re.split(r"(?<=[.!?;])\s+", ligne)
        nouvelle = []
        for phrase in morceaux:
            if not phrase.strip() or RE_CITATION.search(phrase):
                nouvelle.append(phrase)
                continue
            fp = [_norm(f) for f in faits(phrase)]
            meilleure, score = None, 0.0
            for ref, texte in sources:
                tn = _norm(texte)
                if fp:
                    s = sum(f in tn for f in fp) / len(fp)
                else:
                    mp = _mots(phrase)
                    s = len(mp & _mots(texte)) / len(mp) if len(mp) >= 3 else 0
                    s = s if s >= seuil_mots else 0
                if s > score:
                    meilleure, score = ref, s
            if meilleure and score > 0:
                fin = re.search(r"[.!?;:]\s*$", phrase)
                phrase = (phrase[:fin.start()] + f" [{meilleure}]" + phrase[fin.start():]) if fin else f"{phrase} [{meilleure}]"
                ajoute = True
            nouvelle.append(phrase)
        sortie.append(" ".join(nouvelle))
    return "\n".join(sortie), ajoute
