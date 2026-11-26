"""Génère le corpus documentaire FICTIF de MaintiDoc (39 PDF + catalogue de métadonnées).

Fabricant inventé : « Atelia Industrie ». Deux familles d'équipements :
  - compresseurs d'air à vis  : CV-15, CV-22, CV-37
  - pompes centrifuges        : PC-50, PC-80, PC-125

Types de documents : manuels (v1 remplacée et v2 en vigueur), procédures, fiches de dépannage,
bulletins techniques internes, guides et procédures de consignation par famille, rapports
d'intervention SCANNÉS (image seule -> OCR), glossaire.
Chaque document porte un niveau d'accès (public / technicien / expert) déclaré dans data/catalogue.json.

Usage :  uv run python -m maintidoc.corpus.generer_corpus
"""
from __future__ import annotations

import io
import json
import random
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from maintidoc.config import get_settings

FABRICANT = "Atelia Industrie"
LICENCE = "Document fictif généré pour la formation MaintiDoc - usage interne autorisé"

# ---------------------------------------------------------------- polices
_POLICES = {
    "normal": ["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    "gras": ["C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
}


def _fichier_police(style: str) -> str | None:
    return next((p for p in _POLICES[style] if Path(p).exists()), None)


# =============================================================== données techniques (fictives)
COMPRESSEURS = {
    "CV-15": dict(puissance=15, pression=10, debit=2.4, huile="Atelia CompOil S46", vol_huile=8, vidange_v1=2000,
                  vidange_v2=3000, filtre_air=1000, separateur=4000, t_max=105, couple_bouchon=25,
                  courroie="tension 6 mm sous 25 N", bruit=68, poids=410, ref_sep="SEP-1502", ref_fa="FA-1510",
                  ref_fh="FH-1520", capteur="TP-100"),
    "CV-22": dict(puissance=22, pression=10, debit=3.6, huile="Atelia CompOil S46", vol_huile=12, vidange_v1=2000,
                  vidange_v2=3000, filtre_air=1000, separateur=4000, t_max=105, couple_bouchon=30,
                  courroie="tension 7 mm sous 30 N", bruit=70, poids=520, ref_sep="SEP-2202", ref_fa="FA-2210",
                  ref_fh="FH-2220", capteur="TP-100"),
    "CV-37": dict(puissance=37, pression=13, debit=5.9, huile="Atelia CompOil S68", vol_huile=20, vidange_v1=3000,
                  vidange_v2=4000, filtre_air=2000, separateur=6000, t_max=110, couple_bouchon=40,
                  courroie="entraînement direct (sans courroie)", bruit=72, poids=890, ref_sep="SEP-3702",
                  ref_fa="FA-3710", ref_fh="FH-3720", capteur="TP-200"),
}
POMPES = {
    "PC-50": dict(debit=50, hmt=32, vitesse=2900, puissance=7.5, roulement_ca="6306-2Z", roulement_coa="6305-2Z",
                  garniture="GM-35", graissage_v1=2000, graissage_v2=3000, graisse=8, couple_corps=45, npsh=2.8,
                  vib_max=4.5, poids=120, diam_roue=210),
    "PC-80": dict(debit=80, hmt=45, vitesse=2900, puissance=15, roulement_ca="6308-2Z", roulement_coa="6307-2Z",
                  garniture="GM-45", graissage_v1=2000, graissage_v2=2500, graisse=12, couple_corps=70, npsh=3.5,
                  vib_max=4.5, poids=210, diam_roue=250),
    "PC-125": dict(debit=125, hmt=58, vitesse=1450, puissance=30, roulement_ca="6311-2Z", roulement_coa="6310-2Z",
                   garniture="GM-60", graissage_v1=3000, graissage_v2=4000, graisse=20, couple_corps=110, npsh=4.2,
                   vib_max=7.1, poids=480, diam_roue=360),
}
FAMILLES = {"compresseur": "Compresseurs d'air à vis", "pompe": "Pompes centrifuges"}


# =============================================================== mise en page PDF
class PdfBuilder:
    L, H, MARGE = 595, 842, 50

    def __init__(self, ref: str, titre: str, version: str, niveau: str, date: str):
        self.doc = pymupdf.open()
        self.ref, self.titre, self.version, self.niveau, self.date = ref, titre, version, niveau, date
        self.page = None
        self.y = 0
        self.f_normal = pymupdf.Font(fontfile=_fichier_police("normal")) if _fichier_police("normal") else pymupdf.Font("helv")
        self.f_gras = pymupdf.Font(fontfile=_fichier_police("gras")) if _fichier_police("gras") else pymupdf.Font("hebo")
        self.nouvelle_page()

    # -- bas niveau
    def _police(self, gras: bool) -> tuple[str, pymupdf.Font]:
        return ("F1", self.f_gras) if gras else ("F0", self.f_normal)

    def _inserer_polices(self):
        for nom, style in (("F0", "normal"), ("F1", "gras")):
            fichier = _fichier_police(style)
            if fichier:
                self.page.insert_font(fontname=nom, fontfile=fichier)
            else:
                self.page.insert_font(fontname=nom, fontbuffer=(self.f_gras if style == "gras" else self.f_normal).buffer)

    def _ecrire(self, x, y, texte, taille=10, gras=False, couleur=(0, 0, 0)):
        nom, _ = self._police(gras)
        self.page.insert_text((x, y), texte, fontname=nom, fontsize=taille, color=couleur)

    def _lignes(self, texte, largeur, taille, gras=False) -> list[str]:
        _, f = self._police(gras)
        lignes, courant = [], ""
        for mot in texte.split():
            essai = f"{courant} {mot}".strip()
            if f.text_length(essai, fontsize=taille) > largeur and courant:
                lignes.append(courant)
                courant = mot
            else:
                courant = essai
        if courant:
            lignes.append(courant)
        return lignes

    def _place(self, hauteur):
        if self.y + hauteur > self.H - 60:
            self.nouvelle_page()

    # -- structure
    def nouvelle_page(self):
        self.page = self.doc.new_page(width=self.L, height=self.H)
        self._inserer_polices()
        gris = (0.35, 0.35, 0.35)
        self._ecrire(self.MARGE, 30, f"{FABRICANT} - {self.ref}", 8, couleur=gris)
        self._ecrire(self.L - 200, 30, f"Version {self.version} du {self.date}", 8, couleur=gris)
        self.page.draw_line((self.MARGE, 36), (self.L - self.MARGE, 36), color=gris, width=0.5)
        self.y = 60

    def titre_document(self, sous_titre: str = ""):
        for ligne in self._lignes(self.titre, self.L - 2 * self.MARGE, 18, True):
            self._ecrire(self.MARGE, self.y + 14, ligne, 18, True)
            self.y += 24
        if sous_titre:
            self._ecrire(self.MARGE, self.y + 10, sous_titre, 11, couleur=(0.2, 0.2, 0.5))
            self.y += 20
        self._ecrire(self.MARGE, self.y + 10, f"Référence : {self.ref}   |   Version : {self.version}   |   "
                                              f"Niveau d'accès : {self.niveau}", 9, couleur=(0.4, 0.1, 0.1))
        self.y += 28

    def section(self, texte):
        self._place(40)
        self.y += 8
        self._ecrire(self.MARGE, self.y + 12, texte, 13, True, couleur=(0.1, 0.2, 0.45))
        self.y += 22

    def paragraphe(self, texte, taille=10):
        lignes = self._lignes(texte, self.L - 2 * self.MARGE, taille)
        for ligne in lignes:
            self._place(taille + 4)
            self._ecrire(self.MARGE, self.y + taille, ligne, taille)
            self.y += taille + 4
        self.y += 6

    def liste(self, elements, numerotee=False):
        for i, el in enumerate(elements, 1):
            puce = f"{i}." if numerotee else "-"
            lignes = self._lignes(el, self.L - 2 * self.MARGE - 20, 10)
            for j, ligne in enumerate(lignes):
                self._place(14)
                if j == 0:
                    self._ecrire(self.MARGE + 4, self.y + 10, puce, 10)
                self._ecrire(self.MARGE + 20, self.y + 10, ligne, 10)
                self.y += 14
        self.y += 6

    def tableau(self, entetes, lignes, largeurs=None, legende=""):
        largeur_totale = self.L - 2 * self.MARGE
        largeurs = largeurs or [largeur_totale / len(entetes)] * len(entetes)
        largeurs = [w * largeur_totale / sum(largeurs) for w in largeurs]
        if legende:
            self._place(40)
            self._ecrire(self.MARGE, self.y + 10, legende, 9, True)
            self.y += 16
        for k, ligne in enumerate([entetes] + lignes):
            cellules = [self._lignes(str(c), w - 8, 9, gras=(k == 0)) or [""] for c, w in zip(ligne, largeurs)]
            h = max(len(c) for c in cellules) * 12 + 8
            self._place(h)
            x = self.MARGE
            if k == 0:
                self.page.draw_rect(pymupdf.Rect(self.MARGE, self.y, self.MARGE + largeur_totale, self.y + h),
                                    color=None, fill=(0.88, 0.9, 0.95))
            for cell, w in zip(cellules, largeurs):
                self.page.draw_rect(pymupdf.Rect(x, self.y, x + w, self.y + h), color=(0, 0, 0), width=0.6)
                for j, l in enumerate(cell):
                    self._ecrire(x + 4, self.y + 13 + 12 * j, l, 9, gras=(k == 0))
                x += w
            self.y += h
        self.y += 12

    def figure(self, dessin: Image.Image, legende: str, hauteur=190):
        self._place(hauteur + 30)
        tampon = io.BytesIO()
        dessin.save(tampon, format="PNG")
        largeur = hauteur * dessin.width / dessin.height
        x0 = (self.L - largeur) / 2
        self.page.insert_image(pymupdf.Rect(x0, self.y, x0 + largeur, self.y + hauteur), stream=tampon.getvalue())
        self.y += hauteur + 4
        self._ecrire(self.MARGE, self.y + 10, legende, 9, couleur=(0.3, 0.3, 0.3))
        self.y += 22

    def enregistrer(self, chemin: Path):
        n = len(self.doc)
        for i, page in enumerate(self.doc, 1):
            self.page = page
            self._ecrire(self.MARGE, self.H - 25, f"{self.ref} v{self.version} - Niveau d'accès : {self.niveau} - "
                                                   f"{LICENCE}", 7, couleur=(0.45, 0.45, 0.45))
            self._ecrire(self.L - self.MARGE - 45, self.H - 25, f"Page {i}/{n}", 8)
        self.doc.subset_fonts()                 # n'embarquer que les glyphes utilisés
        self.doc.save(chemin, garbage=3, deflate=True)
        self.doc.close()


# =============================================================== schémas (images)
def _police_pil(taille, gras=False):
    f = _fichier_police("gras" if gras else "normal")
    return ImageFont.truetype(f, taille) if f else ImageFont.load_default()


def schema_compresseur(modele: str) -> Image.Image:
    img = Image.new("RGB", (800, 420), "white")
    d = ImageDraw.Draw(img)
    f = _police_pil(18)
    blocs = [("Filtre à air", 30, 60), ("Bloc vis", 220, 60), ("Réservoir\nséparateur", 410, 60),
             ("Refroidisseur", 600, 60), ("Moteur", 220, 260), ("Filtre à huile", 410, 260)]
    for nom, x, y in blocs:
        d.rounded_rectangle([x, y, x + 170, y + 100], 12, outline=(30, 60, 120), width=4)
        d.multiline_text((x + 85, y + 50), nom, fill=(0, 0, 0), font=f, anchor="mm", align="center")
    for (x1, y1), (x2, y2) in [((200, 110), (220, 110)), ((390, 110), (410, 110)), ((580, 110), (600, 110)),
                               ((305, 260), (305, 160)), ((495, 160), (495, 260)), ((410, 310), (390, 310))]:
        d.line([x1, y1, x2, y2], fill=(200, 40, 40), width=5)
    d.text((30, 385), f"Schéma de principe du circuit air/huile - compresseur {modele}", fill=(0, 0, 0), font=f)
    return img


def schema_pompe(modele: str) -> Image.Image:
    img = Image.new("RGB", (800, 420), "white")
    d = ImageDraw.Draw(img)
    f = _police_pil(18)
    d.ellipse([60, 80, 300, 320], outline=(30, 60, 120), width=5)
    d.ellipse([150, 170, 210, 230], outline=(30, 60, 120), width=4)
    d.text((180, 330), "Volute / roue", fill=(0, 0, 0), font=f, anchor="mm")
    d.rectangle([300, 185, 560, 215], outline=(0, 0, 0), width=3)
    d.text((430, 170), "Arbre", fill=(0, 0, 0), font=f, anchor="mm")
    for x, nom in [(330, "Garniture\nmécanique"), (420, "Roulement\ncôté accouplement"), (520, "Roulement\ncôté opposé")]:
        d.rectangle([x - 20, 165, x + 20, 235], outline=(200, 40, 40), width=3)
        d.multiline_text((x, 285), nom, fill=(0, 0, 0), font=_police_pil(14), anchor="mm", align="center")
    d.rectangle([600, 140, 760, 260], outline=(30, 60, 120), width=4)
    d.text((680, 200), "Moteur", fill=(0, 0, 0), font=f, anchor="mm")
    d.text((30, 385), f"Coupe simplifiée - pompe centrifuge {modele}", fill=(0, 0, 0), font=f)
    return img


# =============================================================== documents
CATALOGUE: list[dict] = []


def _enregistrer(b: PdfBuilder, fichier: str, meta: dict):
    dossier = get_settings().dossier_corpus
    b.enregistrer(dossier / fichier)
    CATALOGUE.append({"doc_id": b.ref, "fichier": fichier, "titre": b.titre, "version": b.version,
                      "date_version": b.date, "niveau_acces": b.niveau, "proprietaire": FABRICANT,
                      "licence": LICENCE, **meta})


def manuel_compresseur(m: str, p: dict, version: str):
    v2 = version == "2.0"
    date = "2025-03-10" if v2 else "2022-06-01"
    vidange = p["vidange_v2"] if v2 else p["vidange_v1"]
    ref = f"MAN-{m}"
    b = PdfBuilder(ref, f"Manuel d'installation et de maintenance - Compresseur à vis {m}", version, "public", date)
    b.titre_document(f"Compresseurs d'air à vis lubrifiés - série CV - {FABRICANT}")
    if not v2:
        b.paragraphe("AVIS : cette version 1.0 est remplacée par la version 2.0 du 10/03/2025 "
                     "(nouveaux intervalles de vidange).")
    b.section("1. Présentation et consignes de sécurité")
    b.paragraphe(f"Le compresseur {m} est un compresseur d'air à vis à injection d'huile, entraîné par un moteur "
                 f"électrique de {p['puissance']} kW. Il fournit de l'air comprimé jusqu'à {p['pression']} bar pour "
                 f"les réseaux d'atelier. Toute intervention doit être réalisée machine arrêtée, consignée "
                 f"électriquement et après décompression complète du réservoir séparateur.")
    b.liste(["Ne jamais ouvrir le bouchon de remplissage d'huile sous pression.",
             "Porter des gants et des lunettes : l'huile peut dépasser 80 °C après arrêt.",
             "Vérifier l'absence de pression sur le manomètre avant tout démontage."])
    b.figure(schema_compresseur(m), f"Figure 1 - Circuit air/huile du compresseur {m}")
    b.section("2. Caractéristiques techniques")
    b.tableau(["Caractéristique", "Valeur"], [
        ["Puissance moteur", f"{p['puissance']} kW"], ["Pression maximale de service", f"{p['pression']} bar"],
        ["Débit d'air délivré", f"{p['debit']} m3/min"], ["Huile préconisée", p["huile"]],
        ["Volume d'huile", f"{p['vol_huile']} L"], ["Température maximale de refoulement", f"{p['t_max']} °C"],
        ["Entraînement", p["courroie"]], ["Niveau sonore", f"{p['bruit']} dB(A)"], ["Masse", f"{p['poids']} kg"]],
        [2, 1.4], legende=f"Tableau 1 - Caractéristiques du {m}")
    b.section("3. Installation")
    b.paragraphe(f"Installer le {m} dans un local ventilé dont la température ambiante reste comprise entre 5 °C et "
                 f"40 °C. Laisser un dégagement minimal de 1 m autour de la machine. Raccorder le réseau d'air par un "
                 f"flexible et une vanne d'isolement. Vérifier le sens de rotation du moteur à la première mise en "
                 f"service : un sens inversé déclenche le défaut A03.")
    b.section("4. Codes défaut affichés par le contrôleur")
    b.tableau(["Code", "Signification", "Action corrective"], [
        ["A01", f"Température de refoulement supérieure à {p['t_max']} °C",
         "Vérifier le niveau d'huile, nettoyer le refroidisseur, contrôler la ventilation du local."],
        ["A02", f"Pression supérieure à {p['pression'] + 0.5} bar", "Contrôler le pressostat et la vanne d'admission."],
        ["A03", "Sens de rotation inversé", "Inverser deux phases de l'alimentation (électricien habilité)."],
        ["A04", "Filtre à air colmaté (dépression excessive)", f"Remplacer la cartouche {p['ref_fa']}."],
        ["A05", "Niveau d'huile bas", f"Compléter avec {p['huile']} jusqu'au repère MAX."],
        ["A07", f"Défaut du capteur de pression {p['capteur']}", "Vérifier le câblage puis remplacer le capteur."]],
        [0.6, 2, 2.6], legende="Tableau 2 - Codes défaut")
    b.section("5. Maintenance préventive")
    b.tableau(["Opération", "Intervalle", "Pièce / produit"], [
        ["Contrôle du niveau d'huile", "Quotidien", "-"],
        ["Purge des condensats", "Hebdomadaire", "-"],
        ["Remplacement du filtre à air", f"{p['filtre_air']} h", p["ref_fa"]],
        ["Vidange d'huile et remplacement du filtre à huile", f"{vidange} h ou 1 an", f"{p['huile']} ({p['vol_huile']} L), {p['ref_fh']}"],
        ["Remplacement du séparateur d'huile", f"{p['separateur']} h", p["ref_sep"]],
        ["Contrôle de la courroie / de l'accouplement", "500 h", p["courroie"]]],
        [2.4, 1.2, 2], legende=f"Tableau 3 - Plan de maintenance préventive du {m} (version {version})")
    b.paragraphe(f"Couple de serrage du bouchon de vidange : {p['couple_bouchon']} N.m. Utiliser exclusivement "
                 f"l'huile {p['huile']} ; le mélange avec une autre huile peut provoquer un moussage et le défaut A01.")
    b.section("6. Pièces de rechange")
    b.tableau(["Désignation", "Référence"], [["Cartouche filtre à air", p["ref_fa"]], ["Filtre à huile", p["ref_fh"]],
                                            ["Séparateur d'huile", p["ref_sep"]], ["Capteur de pression", p["capteur"]]],
              [2, 1], legende="Tableau 4 - Pièces de rechange")
    _enregistrer(b, f"{ref}_v{version}.pdf", dict(famille="compresseur", modele=m, type_doc="manuel",
                                                  statut="en_vigueur" if v2 else "remplace",
                                                  remplace_par=None if v2 else f"{ref} v2.0"))


def manuel_pompe(m: str, p: dict, version: str):
    v2 = version == "2.0"
    date = "2025-02-17" if v2 else "2021-11-15"
    graissage = p["graissage_v2"] if v2 else p["graissage_v1"]
    ref = f"MAN-{m}"
    b = PdfBuilder(ref, f"Manuel d'installation et de maintenance - Pompe centrifuge {m}", version, "public", date)
    b.titre_document(f"Pompes centrifuges monocellulaires - série PC - {FABRICANT}")
    if not v2:
        b.paragraphe("AVIS : cette version 1.0 est remplacée par la version 2.0 du 17/02/2025 "
                     "(nouveaux intervalles de graissage).")
    b.section("1. Présentation et consignes de sécurité")
    b.paragraphe(f"La pompe {m} est une pompe centrifuge monocellulaire à roue fermée de diamètre {p['diam_roue']} mm, "
                 f"entraînée par un moteur de {p['puissance']} kW à {p['vitesse']} tr/min. Ne jamais faire "
                 f"fonctionner la pompe à sec ni vanne de refoulement fermée plus de 30 secondes.")
    b.liste(["Consigner le moteur et fermer les vannes d'aspiration et de refoulement avant toute intervention.",
             "Vidanger le corps de pompe : le liquide peut être chaud ou sous pression.",
             "Ne pas toucher l'accouplement en rotation ; remettre le carter de protection après intervention."])
    b.figure(schema_pompe(m), f"Figure 1 - Coupe simplifiée de la pompe {m}")
    b.section("2. Caractéristiques techniques")
    b.tableau(["Caractéristique", "Valeur"], [
        ["Débit nominal", f"{p['debit']} m3/h"], ["Hauteur manométrique totale (HMT)", f"{p['hmt']} m"],
        ["Vitesse de rotation", f"{p['vitesse']} tr/min"], ["Puissance moteur", f"{p['puissance']} kW"],
        ["NPSH requis", f"{p['npsh']} m"], ["Diamètre de roue", f"{p['diam_roue']} mm"],
        ["Garniture mécanique", p["garniture"]], ["Vibrations admissibles (ISO 10816)", f"{p['vib_max']} mm/s"],
        ["Masse", f"{p['poids']} kg"]], [2, 1.4], legende=f"Tableau 1 - Caractéristiques de la {m}")
    b.section("3. Installation")
    b.paragraphe(f"Fixer la pompe sur un massif rigide et aligner l'accouplement (défaut d'alignement maximal 0,05 mm). "
                 f"La conduite d'aspiration doit être courte, sans point haut, et garantir un NPSH disponible supérieur "
                 f"d'au moins 0,5 m au NPSH requis de {p['npsh']} m afin d'éviter la cavitation.")
    b.section("4. Codes alarme du coffret de commande")
    b.tableau(["Code", "Signification", "Action corrective"], [
        ["P01", "Cavitation détectée (bruit, chute de pression d'aspiration)",
         "Vérifier le niveau de la bâche, le filtre d'aspiration et le NPSH disponible."],
        ["P02", "Fuite à la garniture mécanique", f"Remplacer la garniture {p['garniture']} (procédure PRC)."],
        ["P03", f"Vibrations supérieures à {p['vib_max']} mm/s", "Contrôler l'alignement, l'équilibrage de la roue et les roulements."],
        ["P04", "Marche à sec (absence de débit)", "Arrêter la pompe, réamorcer, vérifier la vanne d'aspiration."],
        ["P05", "Surintensité moteur", "Vérifier le point de fonctionnement et l'état des roulements."]],
        [0.6, 2, 2.6], legende="Tableau 2 - Codes alarme")
    b.section("5. Maintenance préventive")
    b.tableau(["Opération", "Intervalle", "Détail"], [
        ["Contrôle visuel des fuites", "Quotidien", "Garniture et joints de corps"],
        ["Mesure des vibrations", "Mensuel", f"Seuil d'alarme {p['vib_max']} mm/s"],
        ["Graissage des roulements", f"{graissage} h", f"{p['graisse']} g de graisse lithium EP2 par roulement"],
        ["Contrôle de l'alignement", "6 mois", "Tolérance 0,05 mm"],
        ["Remplacement des roulements", "20 000 h", f"{p['roulement_ca']} (côté accouplement), {p['roulement_coa']} (côté opposé)"]],
        [2, 1.1, 2.4], legende=f"Tableau 3 - Plan de maintenance préventive de la {m} (version {version})")
    b.paragraphe(f"Couple de serrage des boulons du corps de pompe : {p['couple_corps']} N.m, serrage en croix en "
                 f"deux passes.")
    b.section("6. Pièces de rechange")
    b.tableau(["Désignation", "Référence"], [["Garniture mécanique", p["garniture"]],
                                            ["Roulement côté accouplement", p["roulement_ca"]],
                                            ["Roulement côté opposé", p["roulement_coa"]],
                                            ["Joint de corps", f"JC-{m[3:]}"]],
              [2, 1], legende="Tableau 4 - Pièces de rechange")
    _enregistrer(b, f"{ref}_v{version}.pdf", dict(famille="pompe", modele=m, type_doc="manuel",
                                                  statut="en_vigueur" if v2 else "remplace",
                                                  remplace_par=None if v2 else f"{ref} v2.0"))


def procedure_compresseur(m, p):
    ref = f"PRC-{m}-SEP"
    b = PdfBuilder(ref, f"Procédure - Remplacement du séparateur d'huile du compresseur {m}", "1.2", "technicien", "2024-09-05")
    b.titre_document("Procédure d'intervention - réservée aux techniciens habilités")
    b.section("Prérequis")
    b.liste([f"Séparateur neuf {p['ref_sep']} et joint associé.", "Clé dynamométrique 10-60 N.m.",
             "Consignation électrique (procédure LOT-CV) et décompression totale."])
    b.section("Étapes")
    b.liste([f"Arrêter le {m}, consigner et attendre 10 minutes que la pression retombe à 0 bar.",
             "Déposer le capot supérieur puis débrancher la ligne de retour d'huile.",
             "Dévisser les 8 vis du couvercle du réservoir séparateur.",
             f"Extraire l'ancien séparateur et poser le neuf ({p['ref_sep']}) avec un joint neuf.",
             f"Serrer les vis du couvercle en croix à {p['couple_bouchon'] + 15} N.m.",
             "Rebrancher la ligne de retour d'huile et contrôler le niveau d'huile.",
             "Remettre en service et vérifier l'absence de fuite après 30 minutes de fonctionnement.",
             "Remettre à zéro le compteur « séparateur » du contrôleur."], numerotee=True)
    b.paragraphe(f"Indicateur d'usure : une perte de charge du séparateur supérieure à 1 bar ou une consommation "
                 f"d'huile anormale (traces d'huile dans le réseau) impose le remplacement anticipé du séparateur, "
                 f"sans attendre les {p['separateur']} h.")
    _enregistrer(b, f"{ref}.pdf", dict(famille="compresseur", modele=m, type_doc="procedure", statut="en_vigueur", remplace_par=None))


def procedure_pompe(m, p):
    ref = f"PRC-{m}-GM"
    b = PdfBuilder(ref, f"Procédure - Remplacement de la garniture mécanique de la pompe {m}", "1.1", "technicien", "2024-05-21")
    b.titre_document("Procédure d'intervention - réservée aux techniciens habilités")
    b.section("Prérequis")
    b.liste([f"Garniture mécanique neuve {p['garniture']}.", "Joint de corps neuf.", "Consignation (procédure LOT-PC)."])
    b.section("Étapes")
    b.liste(["Consigner le moteur, fermer les vannes et vidanger le corps de pompe.",
             "Déposer le carter de protection et désaccoupler le moteur.",
             "Démonter le corps de pompe et extraire la roue (écrou de roue filetage à gauche).",
             f"Retirer l'ancienne garniture, nettoyer la portée d'arbre et monter la garniture {p['garniture']} sans "
             f"toucher les faces de friction.",
             f"Remonter la roue puis le corps avec un joint neuf ; serrer les boulons en croix à {p['couple_corps']} N.m.",
             "Réaligner l'accouplement (tolérance 0,05 mm) et remettre le carter de protection.",
             "Remplir la pompe, purger l'air et démarrer vanne de refoulement entrouverte.",
             "Contrôler l'absence de fuite : un léger suintement est acceptable pendant les 2 premières heures."], numerotee=True)
    _enregistrer(b, f"{ref}.pdf", dict(famille="pompe", modele=m, type_doc="procedure", statut="en_vigueur", remplace_par=None))


def depannage(famille, m, p):
    ref = f"FDR-{m}"
    b = PdfBuilder(ref, f"Fiche de dépannage rapide - {m}", "1.0", "technicien", "2024-01-15")
    b.titre_document("Arbre de diagnostic - symptômes, causes probables, actions")
    if famille == "compresseur":
        lignes = [["Le compresseur ne démarre pas", "Arrêt d'urgence enclenché, défaut A03, fusible", "Réarmer, vérifier l'ordre des phases"],
                  ["Pression insuffisante", "Fuites réseau, filtre à air colmaté (A04), vanne d'admission", "Rechercher les fuites, remplacer " + p["ref_fa"]],
                  ["Huile dans le réseau d'air", "Séparateur usé, retour d'huile bouché", f"Remplacer {p['ref_sep']} (procédure PRC-{m}-SEP)"],
                  ["Arrêt en A01", "Refroidisseur encrassé, niveau d'huile bas", "Souffler le refroidisseur, compléter l'huile"],
                  ["Soupape de sécurité qui fuit", "Pression de service trop élevée", f"Régler le pressostat sous {p['pression']} bar"]]
    else:
        lignes = [["Débit insuffisant", "Vanne partiellement fermée, roue usée, air à l'aspiration", "Contrôler vannes et étanchéité de l'aspiration"],
                  ["Bruit de cailloux (P01)", "Cavitation : NPSH disponible insuffisant", f"Augmenter le niveau de bâche, NPSH requis {p['npsh']} m"],
                  ["Fuite à l'arbre (P02)", "Garniture mécanique usée ou montée à sec", f"Remplacer {p['garniture']} (procédure PRC-{m}-GM)"],
                  ["Échauffement des roulements", "Excès ou manque de graisse, désalignement", f"Graisser avec {p['graisse']} g, réaligner"],
                  ["Vibrations (P03)", "Désalignement, roue déséquilibrée", f"Mesurer : seuil {p['vib_max']} mm/s"]]
    b.tableau(["Symptôme", "Causes probables", "Actions"], lignes, [1.6, 2.2, 2.2], legende=f"Tableau 1 - Dépannage du {m}")
    b.paragraphe("Si le défaut persiste après ces actions, ouvrir un ticket de maintenance corrective et joindre les "
                 "relevés (pressions, températures, intensité moteur, vibrations).")
    _enregistrer(b, f"{ref}.pdf", dict(famille=famille, modele=m, type_doc="depannage", statut="en_vigueur", remplace_par=None))


BULLETINS = {
    "CV-15": "Sur les CV-15 fabriqués entre janvier et avril 2024, la vanne thermostatique VT-15A peut rester bloquée en "
             "position froide, provoquant de la condensation dans l'huile. Remplacer par la vanne VT-15B.",
    "CV-22": "Sur les CV-22 des lots 2023-07 à 2023-11, le capteur de pression TP-100 présente une dérive pouvant "
             "atteindre 0,4 bar et déclencher des défauts A07 intempestifs. Remplacer par le capteur TP-110 et "
             "mettre à jour le contrôleur en version 3.2.",
    "CV-37": "Sur les CV-37, une usure prématurée de l'accouplement élastique a été constatée en fonctionnement "
             "intermittent (plus de 20 démarrages par heure). Limiter à 10 démarrages par heure et contrôler "
             "l'accouplement toutes les 1000 h.",
    "PC-50": "Sur les PC-50 pompant de l'eau chargée, la garniture GM-35 standard s'use en moins de 3000 h. "
             "Utiliser la garniture carbure de silicium GM-35-SiC.",
    "PC-80": "Sur les PC-80, la durée de vie du roulement 6308-2Z côté accouplement est réduite à environ 12 000 h "
             "lorsque la température du fluide dépasse 60 °C. Remplacer par le roulement 6308-C3 et graisser toutes "
             "les 1500 h.",
    "PC-125": "Sur les PC-125 installées en aspiration négative, des cas de cavitation ont été relevés au démarrage. "
              "Installer un clapet de pied et démarrer avec la vanne de refoulement fermée au tiers.",
}


def bulletin(famille, m):
    ref = f"BT-{m}-2025-01"
    b = PdfBuilder(ref, f"Bulletin technique interne - {m}", "1.0", "expert", "2025-05-12")
    b.titre_document("Diffusion restreinte - experts et ingénieurs maintenance")
    b.section("Constat")
    b.paragraphe(BULLETINS[m])
    b.section("Action demandée")
    b.paragraphe("Appliquer la modification lors de la prochaine intervention préventive et tracer l'opération dans "
                 "la GMAO. Ce bulletin ne doit pas être communiqué aux clients ni aux sous-traitants.")
    _enregistrer(b, f"{ref}.pdf", dict(famille=famille, modele=m, type_doc="bulletin_technique", statut="en_vigueur", remplace_par=None))


def documents_famille():
    # Guides de maintenance préventive (public)
    for fam, nom in FAMILLES.items():
        ref = f"GUI-{'CV' if fam == 'compresseur' else 'PC'}"
        b = PdfBuilder(ref, f"Guide de maintenance préventive - {nom}", "3.0", "public", "2025-01-08")
        b.titre_document("Bonnes pratiques communes à la gamme")
        if fam == "compresseur":
            b.paragraphe("Un compresseur à vis bien entretenu consomme moins d'énergie : 1 bar de pression en trop "
                         "représente environ 7 % de consommation électrique supplémentaire. Les fuites d'un réseau "
                         "d'air comprimé représentent souvent 20 à 30 % du débit produit.")
            b.liste(["Purger les condensats chaque semaine (ou installer une purge automatique).",
                     "Maintenir la température du local entre 5 et 40 °C.",
                     "Tenir un carnet d'entretien : heures de marche, vidanges, filtres remplacés."])
            b.tableau(["Modèle", "Vidange d'huile", "Filtre à air", "Séparateur"],
                      [[m, f"{p['vidange_v2']} h", f"{p['filtre_air']} h", f"{p['separateur']} h"] for m, p in COMPRESSEURS.items()],
                      legende="Tableau récapitulatif des intervalles (manuels v2.0)")
        else:
            b.paragraphe("La cavitation est la première cause de détérioration des roues de pompes centrifuges : elle "
                         "apparaît lorsque le NPSH disponible devient inférieur au NPSH requis. La seconde cause de "
                         "panne est le défaut d'alignement de l'accouplement, qui réduit la durée de vie des roulements.")
            b.liste(["Ne jamais réguler le débit par la vanne d'aspiration.",
                     "Mesurer les vibrations mensuellement et suivre leur tendance.",
                     "Graisser les roulements selon l'intervalle du manuel, sans excès."])
            b.tableau(["Modèle", "Graissage", "Graisse par roulement", "Vibrations max"],
                      [[m, f"{p['graissage_v2']} h", f"{p['graisse']} g", f"{p['vib_max']} mm/s"] for m, p in POMPES.items()],
                      legende="Tableau récapitulatif (manuels v2.0)")
        _enregistrer(b, f"{ref}.pdf", dict(famille=fam, modele="tous", type_doc="guide", statut="en_vigueur", remplace_par=None))

    # Procédures de consignation (technicien)
    for fam, code in (("compresseur", "CV"), ("pompe", "PC")):
        ref = f"LOT-{code}"
        b = PdfBuilder(ref, f"Procédure de consignation - {FAMILLES[fam]}", "2.1", "technicien", "2024-10-02")
        b.titre_document("Consignation / déconsignation (méthode LOTO)")
        etapes = ["Prévenir l'exploitation et identifier l'équipement par son repère.",
                  "Arrêter l'équipement par la commande normale.",
                  "Séparer de toutes les sources d'énergie (sectionneur électrique cadenassé).",
                  "Poser un cadenas personnel et une étiquette de consignation."]
        etapes += (["Dissiper l'énergie résiduelle : décompresser le réservoir jusqu'à 0 bar et attendre 10 minutes."]
                   if fam == "compresseur" else
                   ["Fermer et cadenasser les vannes d'aspiration et de refoulement, vidanger le corps de pompe."])
        etapes += ["Vérifier l'absence d'énergie (VAT électrique, manomètre à zéro).",
                   "Déconsignation : retirer outils et personnel, remettre les protections, retirer les cadenas dans l'ordre inverse."]
        b.liste(etapes, numerotee=True)
        _enregistrer(b, f"{ref}.pdf", dict(famille=fam, modele="tous", type_doc="procedure", statut="en_vigueur", remplace_par=None))

    # Retours d'expérience internes (expert)
    rex = {"compresseur": "Sur 42 interventions curatives en 2024 sur la gamme CV, 38 % concernaient le séparateur "
                          "d'huile et 26 % le capteur de pression. Le coût moyen d'un arrêt non planifié est estimé à "
                          "1 800 euros. Recommandation : passer à une maintenance conditionnelle basée sur la perte "
                          "de charge du séparateur.",
           "pompe": "Sur 57 interventions curatives en 2024 sur la gamme PC, 45 % concernaient les garnitures "
                    "mécaniques et 31 % les roulements. 70 % des défaillances de roulements étaient associées à un "
                    "défaut d'alignement supérieur à 0,1 mm. Recommandation : contrôle laser de l'alignement."}
    for fam, texte in rex.items():
        ref = f"REX-{'CV' if fam == 'compresseur' else 'PC'}-2024"
        b = PdfBuilder(ref, f"Retour d'expérience 2024 - {FAMILLES[fam]}", "1.0", "expert", "2025-02-03")
        b.titre_document("Analyse des défaillances - document interne")
        b.paragraphe(texte)
        _enregistrer(b, f"{ref}.pdf", dict(famille=fam, modele="tous", type_doc="retour_experience", statut="en_vigueur", remplace_par=None))

    # Glossaire (public)
    b = PdfBuilder("GLO-001", "Glossaire de la maintenance industrielle", "1.0", "public", "2023-09-01")
    b.titre_document()
    b.tableau(["Terme", "Définition"], [
        ["NPSH", "Net Positive Suction Head : charge nette absolue à l'aspiration. Le NPSH disponible doit dépasser le NPSH requis par la pompe pour éviter la cavitation."],
        ["HMT", "Hauteur manométrique totale fournie par une pompe, exprimée en mètres de colonne de liquide."],
        ["Garniture mécanique", "Dispositif d'étanchéité entre l'arbre tournant et le corps de pompe, composé de deux faces de friction."],
        ["Séparateur d'huile", "Élément filtrant qui retient l'huile entraînée par l'air dans un compresseur à vis lubrifié."],
        ["Consignation (LOTO)", "Ensemble des opérations qui mettent un équipement en sécurité vis-à-vis de toutes les énergies."],
        ["GMAO", "Gestion de la maintenance assistée par ordinateur."],
        ["Maintenance conditionnelle", "Maintenance déclenchée par la mesure d'un indicateur d'état (vibrations, perte de charge...)."]],
        [1, 3], legende="Tableau 1 - Termes usuels")
    _enregistrer(b, "GLO-001.pdf", dict(famille="general", modele="tous", type_doc="glossaire", statut="en_vigueur", remplace_par=None))


def rapport_scanne(famille, m, texte_lignes, ref, date):
    """Rapport d'intervention manuscrit scanné : la page ne contient QU'UNE image (OCR nécessaire)."""
    img = Image.new("RGB", (1240, 1754), (250, 248, 240))
    d = ImageDraw.Draw(img)
    y = 120
    for i, ligne in enumerate(texte_lignes):
        d.text((110, y), ligne, fill=(20, 20, 60), font=_police_pil(40 if i == 0 else 30, gras=(i == 0)))
        y += 70 if i == 0 else 52
    img = img.rotate(0.7, fillcolor=(250, 248, 240), resample=Image.BICUBIC).filter(ImageFilter.GaussianBlur(0.6))
    tampon = io.BytesIO()
    img.save(tampon, format="JPEG", quality=70)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=tampon.getvalue())
    fichier = f"{ref}.pdf"
    doc.save(get_settings().dossier_corpus / fichier)
    doc.close()
    CATALOGUE.append({"doc_id": ref, "fichier": fichier, "titre": f"Rapport d'intervention scanné - {m}",
                      "version": "1.0", "date_version": date, "niveau_acces": "technicien", "proprietaire": FABRICANT,
                      "licence": LICENCE, "famille": famille, "modele": m, "type_doc": "rapport_intervention",
                      "statut": "en_vigueur", "remplace_par": None})


def generer():
    s = get_settings()
    s.dossier_corpus.mkdir(parents=True, exist_ok=True)
    for f in s.dossier_corpus.glob("*.pdf"):
        f.unlink()
    CATALOGUE.clear()
    random.seed(0)
    for m, p in COMPRESSEURS.items():
        for v in ("1.0", "2.0"):
            manuel_compresseur(m, p, v)
        procedure_compresseur(m, p)
        depannage("compresseur", m, p)
        bulletin("compresseur", m)
    for m, p in POMPES.items():
        for v in ("1.0", "2.0"):
            manuel_pompe(m, p, v)
        procedure_pompe(m, p)
        depannage("pompe", m, p)
        bulletin("pompe", m)
    documents_famille()
    rapport_scanne("compresseur", "CV-37", [
        "RAPPORT D'INTERVENTION N° RI-2025-0142",
        "Date : 14/04/2025     Site : Atelier B     Technicien : T. Durand",
        "Equipement : compresseur CV-37, numéro de série 37-2291",
        "Motif : arrêts répétés en défaut A01 (température élevée).",
        "Constat : refroidisseur fortement encrassé par des poussières,",
        "niveau d'huile correct, température de refoulement 112 C.",
        "Actions : nettoyage du refroidisseur à l'air comprimé,",
        "remplacement du filtre à air FA-3710.",
        "Résultat : température stabilisée à 92 C après 2 heures.",
        "Recommandation : nettoyer le refroidisseur tous les 3 mois."], "RI-2025-0142", "2025-04-14")
    rapport_scanne("pompe", "PC-80", [
        "RAPPORT D'INTERVENTION N° RI-2025-0207",
        "Date : 03/06/2025     Site : Station de relevage 2     Technicien : S. Benali",
        "Equipement : pompe centrifuge PC-80, repère P-204",
        "Motif : alarme P03 vibrations élevées (6,2 mm/s).",
        "Constat : désalignement de l'accouplement de 0,25 mm,",
        "roulement 6308-2Z côté accouplement bruyant.",
        "Actions : remplacement du roulement côté accouplement,",
        "réalignement au laser à 0,03 mm.",
        "Résultat : vibrations ramenées à 2,1 mm/s.",
        "Recommandation : contrôle de l'alignement tous les 6 mois."], "RI-2025-0207", "2025-06-03")
    s.catalogue.write_text(json.dumps(CATALOGUE, indent=2, ensure_ascii=False), encoding="utf-8")
    return CATALOGUE


if __name__ == "__main__":
    cat = generer()
    print(f"{len(cat)} documents générés dans {get_settings().dossier_corpus}")
    from collections import Counter
    print("Par famille :", dict(Counter(d["famille"] for d in cat)))
    print("Par niveau  :", dict(Counter(d["niveau_acces"] for d in cat)))
    print("Par type    :", dict(Counter(d["type_doc"] for d in cat)))
