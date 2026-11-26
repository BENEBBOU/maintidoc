"""Correction automatique des citations mal placées (sans jamais valider un fait issu d'un autre modèle)."""
from maintidoc.rag.chaine import Source, _corriger_citations
from maintidoc.rag.verification import faits_non_verifies


def S(ref, doc, titre, extrait):
    return Source(ref, doc, titre, "2.0", 2, "", "texte", "public", 0.6, extrait, "f.pdf")


PC80 = S("S1", "MAN-PC-80", "Manuel pompe PC-80", "|Graissage des roulements|2500 h|12 g|\n"
         "Couple de serrage des boulons du corps de pompe : 70 N.m, serrage en croix.")
PIECES_PC80 = S("S2", "MAN-PC-80", "Manuel pompe PC-80", "|Garniture mécanique|GM-45|")
PC50 = S("S3", "MAN-PC-50", "Manuel pompe PC-50", "|Graissage des roulements|3000 h|8 g|")
CV22 = S("S1", "MAN-CV-22", "Manuel compresseur CV-22", "|A07|Défaut du capteur de pression TP-100|")
CV37 = S("S2", "MAN-CV-37", "Manuel compresseur CV-37", "|A07|Défaut du capteur de pression TP-200|")


def _verifier(texte, sources, q):
    return faits_non_verifies(texte, [(s.ref, s.extrait) for s in sources], q)


def test_citation_redirigee_vers_la_bonne_source():
    q = "Quel est le couple de serrage des boulons du corps de pompe PC-80 ?"
    texte, corrige = _corriger_citations("Le couple de serrage des boulons est de 70 N.m [S2].", [PC80, PIECES_PC80, PC50], q)
    assert corrige and texte == "Le couple de serrage des boulons est de 70 N.m [S1]."
    assert _verifier(texte, [PC80, PIECES_PC80, PC50], q) == []


def test_citation_d_un_autre_modele_redirigee():
    q = "Quel est l'intervalle de graissage des roulements de la PC-80 ?"
    texte, corrige = _corriger_citations("Graissage des roulements tous les 2500 h [S3].", [PC80, PIECES_PC80, PC50], q)
    assert corrige and "[S1]" in texte


def test_fait_d_un_autre_modele_jamais_valide():
    q = "Que signifie le code A07 sur le CV-22 ?"
    texte, corrige = _corriger_citations("A07 : capteur de pression TP-200 défaillant [S1].", [CV22, CV37], q)
    assert not corrige and _verifier(texte, [CV22, CV37], q) == ["TP-200"]


def test_citation_directe_d_un_autre_modele_signalee():
    # Cas réel : le LLM cite lui-même le manuel du CV-37 pour une question sur le CV-22
    from maintidoc.rag.chaine import _faits_autre_modele
    q = "Que signifie le code défaut A07 sur le compresseur CV-22 ?"
    texte = "Le code A07 sur le CV-22 signifie que le capteur de pression TP-200 a défailli [S2]."
    assert _faits_autre_modele(texte, [CV22, CV37], q) == ["TP-200 (source d'un autre modèle : MAN-CV-37)"]
    assert _faits_autre_modele("Le code A07 indique un défaut du capteur TP-100 [S1].", [CV22, CV37], q) == []
