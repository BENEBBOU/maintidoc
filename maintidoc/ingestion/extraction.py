"""Extraction du contenu des PDF avec PyMuPDF, tableaux en Markdown, et OCR local si la page n'a pas de texte.

OCR local (aucun appel réseau) :
  - Tesseract (langue « fra ») s'il est installé sur la machine : meilleure qualité pour le français ;
  - sinon RapidOCR (modèles ONNX embarqués dans le paquet Python), qui perd parfois espaces et accents.
"""
from __future__ import annotations

import re
import shutil
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import pymupdf

SEUIL_TEXTE_OCR = 40          # en dessous de ce nombre de caractères, la page est considérée comme scannée
DPI_OCR = 200
MARGE_ENTETE, MARGE_PIED = 42, 40   # zones (en points) des en-têtes / pieds de page répétés, exclues
RE_TITRE = re.compile(r"^\s*(\d+(\.\d+)*\.?\s+[A-ZÉÈÀÂÎÔÛ].{2,80}(?<![.;:])|Prérequis|Étapes|Constat|Action demandée)\s*$")


@dataclass
class Tableau:
    markdown: str
    section: str | None       # titre de section situé au-dessus du tableau sur la page (si trouvé)


@dataclass
class PageExtraite:
    numero: int                                   # numérotation humaine (1 = première page)
    texte: str                                    # texte courant (hors tableaux, en-têtes et pieds de page)
    tableaux: list[Tableau] = field(default_factory=list)
    methode: str = "texte"                        # "texte" ou "ocr"
    confiance_ocr: float | None = None
    moteur_ocr: str | None = None


def normaliser(texte: str) -> str:
    """Corrige les artefacts courants d'extraction PDF (traits d'union conditionnels, espaces insécables...)."""
    texte = unicodedata.normalize("NFC", texte)
    texte = (texte.replace("­", "-").replace(" ", " ").replace("‑", "-")
             .replace("ﬁ", "fi").replace("ﬂ", "fl").replace("’", "'"))
    texte = re.sub(r"[ \t]+", " ", texte)
    texte = re.sub(r"\n{3,}", "\n\n", texte)
    return texte.strip()


# ---------------------------------------------------------------- OCR
def moteur_ocr_disponible() -> str:
    return "tesseract" if shutil.which("tesseract") else "rapidocr"


@lru_cache(maxsize=1)
def _rapidocr():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def ocr_page(page: pymupdf.Page) -> tuple[str, float, str]:
    pix = page.get_pixmap(dpi=DPI_OCR)
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]
    if moteur_ocr_disponible() == "tesseract":
        import pytesseract
        from PIL import Image
        donnees = pytesseract.image_to_data(Image.fromarray(image), lang="fra", output_type=pytesseract.Output.DICT)
        confs = [float(c) for c, t in zip(donnees["conf"], donnees["text"]) if t.strip() and float(c) >= 0]
        texte = pytesseract.image_to_string(Image.fromarray(image), lang="fra")
        return texte, (np.mean(confs) / 100 if confs else 0.0), "tesseract"
    resultat, _ = _rapidocr()(image)
    if not resultat:
        return "", 0.0, "rapidocr"
    resultat.sort(key=lambda r: (round(r[0][0][1] / 20), r[0][0][0]))      # lignes de haut en bas
    return "\n".join(r[1] for r in resultat), float(np.mean([float(r[2]) for r in resultat])), "rapidocr"


# ---------------------------------------------------------------- extraction
def _blocs_utiles(page: pymupdf.Page):
    h = page.rect.height
    return [b for b in page.get_text("blocks", sort=True)
            if b[6] == 0 and b[1] >= MARGE_ENTETE and b[3] <= h - MARGE_PIED and b[4].strip()]


def extraire_pdf(chemin: Path, ocr: bool = True) -> list[PageExtraite]:
    pages = []
    with pymupdf.open(chemin) as doc:
        for i, page in enumerate(doc, start=1):
            if ocr and len(page.get_text("text").strip()) < SEUIL_TEXTE_OCR and page.get_images():
                texte, conf, moteur = ocr_page(page)
                pages.append(PageExtraite(i, normaliser(texte), [], "ocr", round(conf, 3), moteur))
                continue
            blocs = _blocs_utiles(page)
            tableaux, zones = [], []
            for t in page.find_tables().tables:
                md = t.to_markdown().strip()
                if md.count("\n") < 2:                        # en-tête + séparateur + au moins une ligne
                    continue
                bbox = pymupdf.Rect(t.bbox)
                legende = next((b[4].strip() for b in blocs
                                if bbox.y0 - 25 <= b[3] <= bbox.y0 + 1 and b[4].strip().lower().startswith("tableau")), "")
                titres_au_dessus = [normaliser(b[4]) for b in blocs if b[3] <= bbox.y0 and RE_TITRE.match(normaliser(b[4]))]
                tableaux.append(Tableau(normaliser((legende + "\n" if legende else "") + md.replace("<br>", " ")),
                                        titres_au_dessus[-1] if titres_au_dessus else None))
                zones.append(bbox)
            texte = "\n".join(b[4].strip() for b in blocs
                              if not any(pymupdf.Rect(b[:4]).intersects(z) for z in zones))
            pages.append(PageExtraite(i, normaliser(texte), tableaux))
    return pages
