"""Droits d'accès : chaque document porte un niveau, chaque utilisateur un rôle.

Niveaux (du moins au plus restreint) : public < technicien < expert
Rôle -> niveaux consultables :
    operateur  : public
    technicien : public, technicien
    expert     : public, technicien, expert   (bulletins techniques internes, retours d'expérience)
    admin      : tout + ingestion de documents

Étape 1 : authentification minimale par clé d'API (en-tête X-API-Key) avec des comptes de démonstration.
Elle sera remplacée à l'étape 4 (sécurité et déploiement) par un fournisseur d'identité.
"""
from dataclasses import dataclass

NIVEAUX = ("public", "technicien", "expert")

NIVEAUX_PAR_ROLE: dict[str, tuple[str, ...]] = {
    "operateur": ("public",),
    "technicien": ("public", "technicien"),
    "expert": ("public", "technicien", "expert"),
    "admin": ("public", "technicien", "expert"),
}

ROLES_INGESTION = {"admin"}


@dataclass(frozen=True)
class Utilisateur:
    identifiant: str
    role: str

    @property
    def niveaux_autorises(self) -> tuple[str, ...]:
        return NIVEAUX_PAR_ROLE[self.role]

    @property
    def peut_ingerer(self) -> bool:
        return self.role in ROLES_INGESTION

    def peut_lire(self, niveau_document: str) -> bool:
        return niveau_document in self.niveaux_autorises


# Comptes de démonstration (clé d'API -> utilisateur). À NE PAS utiliser en production.
COMPTES_DEMO: dict[str, Utilisateur] = {
    "demo-operateur": Utilisateur("operateur.demo", "operateur"),
    "demo-technicien": Utilisateur("technicien.demo", "technicien"),
    "demo-expert": Utilisateur("expert.demo", "expert"),
    "demo-admin": Utilisateur("admin.demo", "admin"),
}


def authentifier(cle_api: str | None) -> Utilisateur | None:
    return COMPTES_DEMO.get(cle_api or "")
