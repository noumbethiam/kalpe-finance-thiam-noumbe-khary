"""Crée le compte de démonstration avec les relevés simulés de U0601.

Usage : python -m app.demo   (sans effet si le compte existe déjà)
"""
import os
from pathlib import Path

from sqlalchemy import select

from app import services
from app.base import FabriqueSession, Plafond, Utilisateur, creer_tables
from app.main import hacheur

RELEVES = Path(__file__).resolve().parent.parent / "tests" / "releves"
PLAFONDS = {"ALIM": 60_000, "RESTO": 25_000, "TRANSP": 30_000, "LOGEM": 85_000, "FAMILLE": 45_000}


def creer_demo() -> None:
    email = os.getenv("DEMO_EMAIL", "demo@kalpe.example")
    mot_de_passe = os.getenv("DEMO_MOT_DE_PASSE")
    if not mot_de_passe:
        print("DEMO_MOT_DE_PASSE absent : pas de compte de démonstration.")
        return
    creer_tables()
    with FabriqueSession() as bdd:
        if bdd.scalar(select(Utilisateur).where(Utilisateur.email == email)):
            print("Compte de démonstration déjà présent.")
            return
        utilisateur = Utilisateur(email=email, mot_de_passe=hacheur.hash(mot_de_passe))
        bdd.add(utilisateur)
        bdd.flush()
        bdd.add_all(Plafond(utilisateur_id=utilisateur.id, categorie=c, montant=m)
                    for c, m in PLAFONDS.items())
        bdd.commit()
        for fichier in sorted(RELEVES.glob("U0601_*.csv")):
            bilan = services.importer(bdd, utilisateur.id, fichier.read_bytes())
            print(f"{fichier.name} : {bilan['ajoutees']} ajoutées, {bilan['doublons']} doublons")


if __name__ == "__main__":
    creer_demo()
