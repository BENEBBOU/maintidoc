"""Tests de la vérification du fondement (détection des valeurs hallucinées, attribution des citations)."""
from maintidoc.rag.verification import attribuer_citations, faits, faits_non_verifies

TABLEAU = ("|Opération|Intervalle|Détail|\n|Graissage des roulements|2500 h|12 g de graisse lithium EP2 par roulement|\n"
           "|Contrôle de l'alignement|6 mois|Tolérance 0,05 mm|")
CODES = "|A07|Défaut du capteur de pression TP-100|Vérifier le câblage puis remplacer le capteur.|"


def test_extraction_des_faits():
    assert faits("Serrer à 45 N.m puis graisser (12 g) ; référence GM-45 et roulement 6308-2Z.") == \
        ["45 N.m", "12 g", "GM-45", "6308-2Z"]


def test_valeur_correcte_verifiee():
    assert faits_non_verifies("Graissage des roulements toutes les 2500 h, 12 g de graisse.", [TABLEAU]) == []


def test_valeur_absente_signalee():
    assert faits_non_verifies("Le graissage se fait toutes les 4000 h.", [TABLEAU]) == ["4000 h"]


def test_reference_d_un_autre_modele_signalee():
    assert faits_non_verifies("A07 : capteur de pression TP-200 défaillant.", [CODES]) == ["TP-200"]


def test_valeur_prise_sur_la_mauvaise_ligne_signalee():
    # « 6 mois » existe, mais pour l'alignement, pas pour le graissage
    assert faits_non_verifies("Le graissage des roulements est effectué chaque 6 mois.", [TABLEAU]) == ["6 mois"]
    assert faits_non_verifies("L'alignement se contrôle tous les 6 mois.", [TABLEAU]) == []


def test_faits_de_la_question_admis():
    assert faits_non_verifies("Pour la PC-80 : 2500 h.", [TABLEAU], question="graissage de la PC-80 ?") == []


def test_attribution_automatique_des_citations():
    texte, ajoute = attribuer_citations("Graisser toutes les 2500 h. Remplacer le capteur TP-100.",
                                        [("S1", TABLEAU), ("S2", CODES)])
    assert ajoute and texte == "Graisser toutes les 2500 h [S1]. Remplacer le capteur TP-100 [S2]."


def test_phrase_deja_citee_inchangee():
    texte, ajoute = attribuer_citations("Graisser toutes les 2500 h [S1].", [("S1", TABLEAU)])
    assert not ajoute and texte == "Graisser toutes les 2500 h [S1]."


# --- Erreurs réelles observées avec Qwen2.5-0.5B lors de l'évaluation (non-régression) ---
MAINT_CV22 = ("|Remplacement du filtre à air|1000 h|FA-2210|\n|Vidange d'huile et remplacement du filtre à huile|3000 h ou 1 an|FH-2220|\n"
              "|Remplacement du séparateur d'huile|4000 h|SEP-2202|")
CODES_CV37 = "|A07|Défaut du capteur de pression TP-200|Vérifier le câblage puis remplacer le capteur.|"
GRAISSAGE_PC50 = "|Graissage des roulements|3000 h|8 g de graisse lithium EP2 par roulement|"


def test_reference_prise_sur_la_mauvaise_ligne():
    q = "Quelle est la référence du séparateur d'huile du CV-22 ?"
    assert faits_non_verifies("La référence du séparateur d'huile du CV-22 est FA-2210 [S1].", [("S1", MAINT_CV22)], q) == ["FA-2210"]
    assert faits_non_verifies("La référence du séparateur d'huile du CV-22 est SEP-2202 [S1].", [("S1", MAINT_CV22)], q) == []


def test_fait_verifie_contre_la_source_citee():
    # TP-200 existe dans S2 (CV-37) mais la phrase cite S1 (CV-22) : signalé
    srcs = [("S1", CODES), ("S2", CODES_CV37)]
    assert faits_non_verifies("A07 : capteur de pression TP-200 défaillant [S1].", srcs, "A07 CV-22 ?") == ["TP-200"]


def test_bonne_valeur_mauvaise_source():
    # 2500 h est la bonne valeur (PC-80, S1) mais la phrase cite le manuel de la PC-50 (S2)
    srcs = [("S1", TABLEAU), ("S2", GRAISSAGE_PC50)]
    q = "Quel est l'intervalle de graissage des roulements de la pompe PC-80 ?"
    assert faits_non_verifies("Graissage des roulements tous les 2500 h [S2].", srcs, q) == ["2500 h"]
    assert faits_non_verifies("Graissage des roulements tous les 2500 h [S1].", srcs, q) == []


def test_fait_coupe_en_fin_de_ligne():
    # texte courant extrait du PDF : la valeur est coupée entre deux lignes (faux positif corrigé)
    prose = ("Couple de serrage des boulons du corps de pompe : 70\nN.m, serrage en croix en deux passes.\n"
             "Tableau 4 - Pièces de rechange")
    q = "Quel est le couple de serrage des boulons du corps de pompe PC-80 ?"
    assert faits_non_verifies("Le couple de serrage des boulons du corps est de 70 N.m [S1].", [("S1", prose)], q) == []
    assert faits_non_verifies("Le couple de serrage des boulons du corps est de 90 N.m [S1].", [("S1", prose)], q) == ["90 N.m"]
