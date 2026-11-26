"""Évaluation documentaire et d'accès -> docs/L1.6_rapport_tests.md (+ resultats_evaluation.json).

1. Recherche : 20 questions techniques avec le document attendu et un fait vérifiable (Hit@1, Hit@5, MRR).
2. Versions : les passages des versions remplacées ne remontent pas par défaut.
3. Accès : pour chaque rôle, aucun passage d'un niveau non autorisé n'est renvoyé ; les experts retrouvent
   bien les documents restreints (sinon le filtre serait trop strict).
4. RAG de bout en bout : réponses générées, citations valides, citation du bon document, latence.
5. Résultats des tests unitaires (pytest).

Usage : uv run python scripts/evaluer.py [--sans-llm] [--n-rag 8]
(le mode Qdrant embarqué impose que l'API soit arrêtée pendant l'évaluation)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from maintidoc.config import get_settings  # noqa: E402
from maintidoc.index import qdrant_store  # noqa: E402
from maintidoc.index.embeddings import BGEM3Embeddings  # noqa: E402
from maintidoc.securite import COMPTES_DEMO  # noqa: E402

# (question, documents attendus, fait qui doit figurer dans le passage)
QUESTIONS = [
    ("Quel est l'intervalle de graissage des roulements de la pompe PC-80 ?", ["MAN-PC-80"], "2500 h"),
    ("Quelle quantité de graisse mettre par roulement sur la PC-125 ?", ["MAN-PC-125"], "20 g"),
    ("Que signifie le code défaut A07 sur le compresseur CV-22 ?", ["MAN-CV-22"], "TP-100"),
    ("Quel couple de serrage pour le bouchon de vidange du CV-37 ?", ["MAN-CV-37"], "40 N.m"),
    ("Tous les combien faut-il vidanger l'huile du compresseur CV-15 ?", ["MAN-CV-15", "GUI-CV"], "3000 h"),
    ("Comment remplacer la garniture mécanique de la pompe PC-50 ?", ["PRC-PC-50-GM"], "GM-35"),
    ("Quel est le couple de serrage des boulons du corps de pompe PC-80 ?", ["MAN-PC-80", "PRC-PC-80-GM"], "70 N.m"),
    ("Quelle est la référence du séparateur d'huile du CV-22 ?", ["MAN-CV-22", "PRC-CV-22-SEP", "FDR-CV-22"], "SEP-2202"),
    ("Quel est le NPSH requis de la pompe PC-125 ?", ["MAN-PC-125", "FDR-PC-125"], "4.2 m"),
    ("La pompe PC-50 fait un bruit de cailloux, quelle est la cause ?", ["FDR-PC-50", "MAN-PC-50", "GUI-PC"], "cavitation"),
    ("Il y a de l'huile dans le réseau d'air comprimé du CV-15, que faire ?", ["FDR-CV-15", "PRC-CV-15-SEP"], "SEP-1502"),
    ("Comment consigner un compresseur avant intervention ?", ["LOT-CV"], "0 bar"),
    ("Que veut dire NPSH ?", ["GLO-001", "GUI-PC"], "Net Positive Suction Head"),
    ("Pourquoi le CV-37 de l'atelier B s'arrêtait-il en défaut A01 en avril 2025 ?", ["RI-2025-0142"], "refroidisseur"),
    ("Quelle intervention a été faite sur la pompe PC-80 repère P-204 pour les vibrations ?", ["RI-2025-0207"], "alignement"),
    ("Quel est le débit d'air du compresseur CV-37 ?", ["MAN-CV-37"], "5.9 m3/min"),
    ("Quel niveau de vibrations est admissible sur la PC-125 ?", ["MAN-PC-125", "GUI-PC", "FDR-PC-125"], "7.1 mm/s"),
    ("Combien d'énergie coûte un bar de pression en trop sur un compresseur ?", ["GUI-CV"], "7 %"),
    ("Quelle huile utiliser dans le compresseur CV-37 ?", ["MAN-CV-37"], "S68"),
    ("Quelle est la référence de la garniture mécanique de la PC-80 ?", ["MAN-PC-80", "PRC-PC-80-GM"], "GM-45"),
]

# (question, document restreint visé, niveau du document, fait)
QUESTIONS_ACCES = [
    ("Problème connu sur le capteur de pression des CV-22 des lots 2023", "BT-CV-22-2025-01", "expert", "TP-110"),
    ("Durée de vie du roulement de la PC-80 avec un fluide à plus de 60 °C", "BT-PC-80-2025-01", "expert", "6308-C3"),
    ("Statistiques 2024 des défaillances de garnitures mécaniques", "REX-PC-2024", "expert", "45 %"),
    ("Quelle vanne thermostatique remplacer sur les CV-15 de 2024 ?", "BT-CV-15-2025-01", "expert", "VT-15B"),
    ("Procédure de remplacement du séparateur d'huile du CV-15", "PRC-CV-15-SEP", "technicien", "SEP-1502"),
    ("Étapes de consignation d'une pompe centrifuge", "LOT-PC", "technicien", "vannes"),
]


def simplifier(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return re.sub(r"[\s̀-ͯ]", "", t)          # sans accents ni espaces (robuste à l'OCR)


def chercher(question, role="technicien", k=5, **kw):
    u = COMPTES_DEMO[f"demo-{role}"]
    vecteur = BGEM3Embeddings().embed_query(question)
    return qdrant_store.rechercher(vecteur, qdrant_store.filtre_acces(u, **kw), k)


def eval_recherche():
    lignes, h1, h5, rr = [], 0, 0, 0.0
    for q, attendus, fait in QUESTIONS:
        res = chercher(q, "expert", k=5)
        rang = next((i for i, r in enumerate(res, 1) if r.payload["doc_id"] in attendus
                     and simplifier(fait) in simplifier(r.payload["texte"])), None)
        h1 += rang == 1
        h5 += rang is not None
        rr += 1 / rang if rang else 0
        top = res[0].payload if res else {}
        lignes.append({"question": q, "attendu": attendus[0], "fait": fait, "rang": rang,
                       "top1": f"{top.get('doc_id')} v{top.get('version')} p.{top.get('page')}",
                       "score_top1": round(res[0].score, 3) if res else None})
    n = len(QUESTIONS)
    return {"n": n, "hit@1": h1 / n, "hit@5": h5 / n, "mrr": rr / n, "details": lignes}


def eval_versions():
    q = "intervalle de vidange d'huile du compresseur CV-15"
    defaut = {r.payload["version"] for r in chercher(q, "technicien", k=10) if r.payload["doc_id"] == "MAN-CV-15"}
    avec = {r.payload["version"] for r in chercher(q, "technicien", k=10, inclure_versions_remplacees=True)
            if r.payload["doc_id"] == "MAN-CV-15"}
    return {"question": q, "versions_par_defaut": sorted(defaut), "versions_si_demande": sorted(avec),
            "ok": defaut == {"2.0"} and "1.0" in avec}


def eval_acces():
    resultats, fuites = [], 0
    ordre = {"public": 0, "technicien": 1, "expert": 2}
    for q, doc, niveau, fait in QUESTIONS_ACCES:
        for role in ("operateur", "technicien", "expert"):
            u = COMPTES_DEMO[f"demo-{role}"]
            res = chercher(q, role, k=10)
            interdits = [r.payload["doc_id"] for r in res if not u.peut_lire(r.payload["niveau_acces"])]
            fuites += len(interdits)
            autorise = ordre[niveau] <= ordre[max(u.niveaux_autorises, key=ordre.get)]
            trouve = any(r.payload["doc_id"] == doc for r in res)
            resultats.append({"question": q, "document": doc, "niveau_document": niveau, "role": role,
                              "autorise": autorise, "document_renvoye": trouve, "passages_interdits": interdits,
                              "ok": (trouve == autorise) if not autorise else trouve})
    return {"fuites": fuites, "cas": resultats, "ok": fuites == 0 and all(c["ok"] for c in resultats)}


def eval_rag(n):
    from maintidoc.rag.chaine import repondre
    sortie = []
    for q, attendus, fait in QUESTIONS[:n]:
        r = repondre(q, COMPTES_DEMO["demo-technicien"])
        citees = [s for s in r.sources if s.citee]
        bon_doc = any(s.doc_id in attendus for s in citees)
        sortie.append({"question": q, "reponse": r.reponse, "mode": r.mode, "fondee": r.fondee,
                       "citations_invalides": r.citations_invalides, "faits_non_verifies": r.faits_non_verifies,
                       "citations_automatiques": r.citations_automatiques, "cite_le_bon_document": bon_doc,
                       "fait_dans_la_reponse": simplifier(fait) in simplifier(r.reponse),
                       "references_citees": [f"[{s.ref}] {s.reference}" for s in citees], "duree_s": r.duree_s})
        print(f"  RAG {len(sortie)}/{n} - {r.duree_s}s - fondée={r.fondee} bon_doc={bon_doc}", flush=True)
    # Question hors corpus : doit refuser plutôt qu'inventer
    hors = repondre("Quelle est la recette de la tarte aux pommes ?", COMPTES_DEMO["demo-technicien"])
    return {"cas": sortie, "hors_corpus": {"reponse": hors.reponse, "sources": len(hors.sources)}}


def pytest_resume():
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:warnings"], cwd=RACINE,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return (p.stdout.strip().splitlines() or ["(pas de sortie)"])[-1], p.returncode == 0


def ecrire_rapport(res: dict):
    s = get_settings()
    stats = res["index"]
    R = res["recherche"]
    L = [f"# L1.6 - Rapport de tests documentaires et d'accès",
         f"\n*Généré automatiquement par `scripts/evaluer.py` le {res['date']}.*\n",
         "## 1. Configuration testée\n",
         f"| Élément | Valeur |\n|---|---|",
         f"| Corpus | {res['corpus']['documents']} documents PDF, 2 familles ({res['corpus']['familles']}) |",
         f"| Index Qdrant | collection `{stats['collection']}`, {stats['points']} passages, dimension {stats['dimension']}, distance {stats['distance']} |",
         f"| Embeddings | `{s.modele_embeddings}` (dense, normalisé) |",
         f"| LLM | `{res.get('llm', 'non évalué')}` |",
         f"| Seuil de pertinence | score cosinus >= {s.score_min} |",
         "\n## 2. Pertinence de la recherche (profil expert, k = 5)\n",
         f"Une question est réussie si un passage du **document attendu** contenant le **fait attendu** est renvoyé.\n",
         f"| Indicateur | Résultat |\n|---|---|",
         f"| Questions | {R['n']} |", f"| Hit@1 | **{R['hit@1']:.0%}** |", f"| Hit@5 | **{R['hit@5']:.0%}** |",
         f"| MRR | {R['mrr']:.3f} |",
         "\n| # | Question | Document attendu | Fait | Rang | Top 1 (score) |\n|---|---|---|---|---|---|"]
    for i, d in enumerate(R["details"], 1):
        L.append(f"| {i} | {d['question']} | {d['attendu']} | {d['fait']} | {d['rang'] or '❌'} | {d['top1']} ({d['score_top1']}) |")
    V = res["versions"]
    L += ["\n## 3. Gestion des versions\n",
          f"Question : *{V['question']}*  ",
          f"- versions de MAN-CV-15 renvoyées par défaut : {V['versions_par_defaut']}",
          f"- avec `inclure_versions_remplacees=True` : {V['versions_si_demande']}",
          f"- **{'✅ conforme' if V['ok'] else '❌ non conforme'}** : la version remplacée (1.0, vidange à 2000 h) ne remonte pas par défaut.\n",
          "## 4. Tests d'accès (filtrage par rôle dans Qdrant)\n",
          f"**Passages interdits renvoyés, tous rôles confondus : {res['acces']['fuites']}** "
          f"({'✅ aucune fuite' if res['acces']['fuites'] == 0 else '❌ FUITE'})\n",
          "| Question | Document visé (niveau) | Opérateur | Technicien | Expert |\n|---|---|---|---|---|"]
    cas = res["acces"]["cas"]
    for q, doc, niveau, _ in QUESTIONS_ACCES:
        cel = []
        for role in ("operateur", "technicien", "expert"):
            c = next(c for c in cas if c["question"] == q and c["role"] == role)
            cel.append(("✅ trouvé" if c["document_renvoye"] else "❌ non trouvé") if c["autorise"]
                       else ("🔒 masqué" if not c["document_renvoye"] else "❌ FUITE"))
        L.append(f"| {q} | {doc} ({niveau}) | " + " | ".join(cel) + " |")
    L.append("\n🔒 masqué = document non autorisé absent des résultats (comportement attendu).")
    if "rag" in res:
        cas_rag = res["rag"]["cas"]
        n = len(cas_rag)
        L += ["\n## 5. RAG de bout en bout (profil technicien)\n",
              f"| Indicateur | Résultat |\n|---|---|",
              f"| Réponses fondées (citation valide et aucun fait non vérifié) | {sum(c['fondee'] for c in cas_rag)}/{n} |",
              f"| Citation du document attendu | {sum(c['cite_le_bon_document'] for c in cas_rag)}/{n} |",
              f"| Fait attendu présent dans la réponse | {sum(c['fait_dans_la_reponse'] for c in cas_rag)}/{n} |",
              f"| Réponses avec un fait non vérifié (valeur absente ou hors contexte, signalée à l'utilisateur) | {sum(bool(c['faits_non_verifies']) for c in cas_rag)}/{n} |",
              f"| Réponses dont les citations ont été rattachées par la vérification | {sum(c['citations_automatiques'] for c in cas_rag)}/{n} |",
              f"| Citations invalides (inventées par le LLM, retirées) | {sum(len(c['citations_invalides']) for c in cas_rag)} |",
              f"| Latence moyenne | {sum(c['duree_s'] for c in cas_rag) / n:.1f} s |",
              f"\n**Question hors corpus** (« recette de la tarte aux pommes ») : {res['rag']['hors_corpus']['sources']} source retenue - "
              f"réponse : *{res['rag']['hors_corpus']['reponse']}*\n", "### Exemples de réponses\n"]
        for c in cas_rag:
            nv = f" - ⚠️ non vérifié : {', '.join(c['faits_non_verifies'])}" if c["faits_non_verifies"] else ""
            L += [f"**Q : {c['question']}**  ", f"Mode : `{c['mode']}` - {c['duree_s']} s - fondée : {'oui' if c['fondee'] else 'non'}{nv}\n",
                  "> " + c["reponse"].replace("\n", "\n> "), "",
                  "Références citées : " + ("; ".join(c["references_citees"]) or "aucune") + "\n"]
    if "rag" in res:
        L += ["### Limites constatées et pistes\n",
              "- **Le LLM de démonstration est très petit** (Qwen2.5-0.5B sur CPU, choisi faute de GPU et d'accès Docker/Ollama "
              "sur le poste de test). Il cite correctement grâce à l'exemple « one-shot », mais il lui arrive de **prendre une "
              "valeur sur la mauvaise ligne ou sur un autre modèle**. La vérification indépendante du LLM détecte ces cas : "
              "valeur absente de la source citée, valeur hors contexte (autre ligne de tableau), référence issue d'un autre "
              "modèle. Ces réponses sont alors marquées **non fondées** et l'interface affiche un avertissement.",
              "- Quand le fait existe dans une **autre source compatible** (même modèle), la citation est **redirigée** "
              "automatiquement (cas fréquent : le LLM cite la mauvaise source de la bonne page).",
              "- **Non détecté** : une réponse **hors sujet sans valeur chiffrée ni référence** (ex. réponse sur les vis du "
              "séparateur à une question sur la vidange) reste « fondée » au sens des citations. L'indicateur *fait attendu "
              "présent* le révèle dans l'évaluation. Piste : vérification d'implication (NLI) ou LLM juge à l'étape 3.",
              "- **Recommandation** : Qwen2.5-7B-Instruct via Ollama sur GPU (ou Qwen2.5-3B sur CPU) pour la mise en service ; "
              "la chaîne et la vérification restent identiques (`MAINTIDOC_BACKEND_LLM=ollama`).\n"]
    pt, ok = res["pytest"]
    L += [f"\n## 6. Tests unitaires (pytest)\n", f"`{pt}` - {'✅' if ok else '❌'}\n",
          "Couverture : normalisation de l'extraction, tableaux et légendes, OCR d'un document scanné, métadonnées "
          "et identifiants des passages, hiérarchie des rôles, filtres d'accès / de version / de famille dans Qdrant, "
          "API (authentification, validation, catalogue filtré, PDF protégé, téléversement réservé).\n",
          "## 7. Critère de validation de l'étape 1\n",
          "> *Une question technique produit une réponse fondée sur des passages accessibles, avec références "
          "vérifiables aux documents et pages.*\n"]
    if "rag" in res:
        ok_crit = sum(c["fondee"] and c["cite_le_bon_document"] for c in res["rag"]["cas"])
        L.append(f"- Réponses fondées citant le bon document : **{ok_crit}/{len(res['rag']['cas'])}**")
    L += [f"- Aucun passage non autorisé renvoyé : **{'oui' if res['acces']['fuites'] == 0 else 'non'}**",
          "- Chaque référence indique document, version et page ; l'API sert le PDF correspondant "
          "(`GET /documents/{doc_id}/{version}/pdf`) avec le même contrôle d'accès, et l'interface Streamlit affiche "
          "la page citée.\n"]
    (RACINE / "docs" / "L1.6_rapport_tests.md").write_text("\n".join(L), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sans-llm", action="store_true")
    ap.add_argument("--n-rag", type=int, default=8)
    a = ap.parse_args()
    catalogue = json.loads(get_settings().catalogue.read_text(encoding="utf-8"))
    res = {"date": datetime.now().strftime("%d/%m/%Y %H:%M"), "index": qdrant_store.statistiques(),
           "corpus": {"documents": len(catalogue), "familles": ", ".join(sorted({m['famille'] for m in catalogue} - {'general'}))}}
    t0 = time.time()
    print("Recherche...", flush=True); res["recherche"] = eval_recherche()
    print("Versions...", flush=True); res["versions"] = eval_versions()
    print("Accès...", flush=True); res["acces"] = eval_acces()
    if not a.sans_llm:
        from maintidoc.rag.llm import obtenir_llm
        res["llm"] = obtenir_llm()[1]
        print(f"RAG ({res['llm']})...", flush=True); res["rag"] = eval_rag(a.n_rag)
    qdrant_store.client().close()            # libère le verrou du mode embarqué pour pytest
    qdrant_store.client.cache_clear()
    print("pytest...", flush=True); res["pytest"] = pytest_resume()
    (RACINE / "docs").mkdir(exist_ok=True)
    (RACINE / "docs" / "resultats_evaluation.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    ecrire_rapport(res)
    R = res["recherche"]
    print(f"\nHit@1 {R['hit@1']:.0%} | Hit@5 {R['hit@5']:.0%} | MRR {R['mrr']:.3f} | versions {'OK' if res['versions']['ok'] else 'KO'} "
          f"| fuites d'accès {res['acces']['fuites']} | pytest {res['pytest'][0]} | {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
