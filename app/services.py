"""Règles métier : import, catégorisation, corrections, prévision, alertes.

Chaque fonction reçoit l'identifiant de l'utilisateur connecté et filtre dessus.
"""
import json
from functools import lru_cache

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.base import Correction, Plafond, Transaction
from app.releves import lire_releve
from ml.config import DEPENSES, MODELES
from ml.modele import predire
from ml.prevision import mediane_saison
from ml.texte import chercher_correction, cle_commerce, meme_commerce, normaliser


@lru_cache
def charger_modele():
    return joblib.load(MODELES / "categorisation.joblib")


@lru_cache
def charger_saison() -> dict:
    brut = json.loads((MODELES / "saison.json").read_text())
    return {cat: {int(m): f for m, f in mois.items()} for cat, mois in brut.items()}


def corrections_de(bdd: Session, utilisateur_id: int) -> dict[str, str]:
    lignes = bdd.execute(select(Correction.cle, Correction.categorie)
                         .where(Correction.utilisateur_id == utilisateur_id))
    return {cle: categorie for cle, categorie in lignes}


def importer(bdd: Session, utilisateur_id: int, octets: bytes) -> dict:
    operations, rejets = lire_releve(octets)
    bilan = {"lues": len(operations) + len(rejets), "ajoutees": 0, "doublons": 0, "rejets": rejets}
    if not operations:
        return bilan
    categories, scores = predire(
        charger_modele(), [o.libelle for o in operations], [o.sens for o in operations],
        [o.montant for o in operations], [o.type_operation for o in operations])

    corrections, connues, lignes = corrections_de(bdd, utilisateur_id), {}, []
    for o, categorie, score in zip(operations, categories, scores):
        cle, origine = cle_commerce(o.libelle), "modele"
        if cle not in connues:
            connues[cle] = chercher_correction(cle, corrections)
        if connues[cle]:   # la préférence de l'utilisateur passe avant le modèle
            categorie, score, origine = connues[cle], 1.0, "correction"
        lignes.append(dict(vars(o), utilisateur_id=utilisateur_id, cle=cle, categorie=categorie,
                           confiance=round(min(float(score), 1.0), 4), origine=origine))
    # La contrainte d'unicité de PostgreSQL écarte les doublons, même entre deux fichiers.
    requete = (insert(Transaction).on_conflict_do_nothing(constraint="uq_sans_doublon")
               .returning(Transaction.id))
    ajoutees = bdd.execute(requete, lignes).scalars().all()
    bdd.commit()
    bilan["ajoutees"] = len(ajoutees)
    bilan["doublons"] = len(operations) - len(ajoutees)
    return bilan


def corriger(bdd: Session, transaction: Transaction, categorie: str) -> int:
    """Mémorise la préférence et l'applique aux opérations du même commerce.

    Renvoie le nombre d'autres opérations reclassées.
    """
    uid, cle = transaction.utilisateur_id, transaction.cle
    transaction.categorie, transaction.confiance = categorie, 1.0
    transaction.origine = "manuel"
    if not cle:   # libellé vide : rien à généraliser
        bdd.commit()
        return 0
    bdd.execute(insert(Correction).values(utilisateur_id=uid, cle=cle, categorie=categorie)
                .on_conflict_do_update(constraint="uq_correction_commerce",
                                       set_={"categorie": categorie}))
    autres = bdd.scalars(select(Transaction).where(
        Transaction.utilisateur_id == uid, Transaction.id != transaction.id,
        Transaction.sens == transaction.sens, Transaction.origine != "manuel")).all()
    nombre = 0
    for autre in autres:
        if meme_commerce(cle, autre.cle):
            autre.categorie, autre.confiance, autre.origine = categorie, 1.0, "correction"
            nombre += 1
    bdd.commit()
    return nombre


def tableau_depenses(bdd: Session, utilisateur_id: int) -> pd.DataFrame:
    """12 catégories en lignes, un mois par colonne, sans trou entre le premier et le dernier."""
    lignes = bdd.execute(select(Transaction.date, Transaction.categorie, Transaction.montant)
                         .where(Transaction.utilisateur_id == utilisateur_id,
                                Transaction.sens == "debit",
                                Transaction.categorie.in_(DEPENSES))).all()
    if not lignes:
        return pd.DataFrame(index=DEPENSES)
    df = pd.DataFrame(lignes, columns=["date", "categorie", "montant"])
    df["mois"] = df["date"].dt.to_period("M")
    tous = pd.period_range(df["mois"].min(), df["mois"].max(), freq="M")
    return (df.groupby(["categorie", "mois"])["montant"].sum().unstack(fill_value=0)
            .reindex(index=DEPENSES, columns=tous, fill_value=0))


def prevoir(depenses: pd.DataFrame, cible: pd.Period) -> dict[str, int]:
    """Montant prévu par catégorie pour `cible`, avec les seuls mois antérieurs."""
    passe = depenses[[m for m in depenses.columns if m < cible]]
    if passe.shape[1] == 0:
        return {}
    saison = charger_saison()
    return {categorie: round(float(mediane_saison(
        passe.loc[[categorie]].to_numpy(float), [m.month for m in passe.columns],
        cible.month, saison[categorie])[0])) for categorie in DEPENSES}


def plafonds_de(bdd: Session, utilisateur_id: int) -> dict[str, int]:
    lignes = bdd.execute(select(Plafond.categorie, Plafond.montant)
                         .where(Plafond.utilisateur_id == utilisateur_id))
    return {categorie: montant for categorie, montant in lignes}


def cles_proches(bdd: Session, utilisateur_id: int, recherche: str) -> list[str]:
    """Commerces de l'utilisateur qui contiennent la recherche, ou lui ressemblent (fautes de frappe)."""
    cherche = normaliser(recherche)
    if not cherche:
        return []
    cles = bdd.scalars(select(Transaction.cle).distinct()
                       .where(Transaction.utilisateur_id == utilisateur_id))
    return [cle for cle in cles if cherche in cle or meme_commerce(cherche, cle)]


def commerces_frequents(bdd: Session, utilisateur_id: int, nombre: int = 40) -> list[str]:
    """Suggestions de recherche, sans les transferts entre personnes ni les variantes d'un même nom."""
    retenus: list[str] = []
    for cle in bdd.scalars(select(Transaction.cle).where(Transaction.utilisateur_id == utilisateur_id)
                           .group_by(Transaction.cle).order_by(func.count().desc(), Transaction.cle)):
        if (cle and "*" not in cle and not cle.startswith(("tran", "trna", "envoi"))
                and not any(meme_commerce(cle, autre) for autre in retenus)):
            retenus.append(cle)
        if len(retenus) == nombre:
            break
    return sorted(cle.title() for cle in retenus)


def etat_budgets(depenses_du_mois: pd.Series, plafonds: dict[str, int]) -> list[dict]:
    """Un budget par ligne, le plus entamé en premier. `ecart` > 0 : dépensé en trop."""
    etats = []
    for categorie, plafond in plafonds.items():
        depense = int(depenses_du_mois[categorie])
        etats.append({"categorie": categorie, "depense": depense, "plafond": plafond,
                      "ecart": depense - plafond, "part": min(100, round(100 * depense / plafond))})
    return sorted(etats, key=lambda e: e["depense"] / e["plafond"], reverse=True)


def alertes(depenses: pd.DataFrame, plafonds: dict[str, int], prevision: dict[str, int]) -> list:
    """« depasse » : dernier mois au-dessus du plafond. « risque » : mois suivant prévu au-dessus."""
    resultat = []
    for categorie, plafond in plafonds.items():
        depense = int(depenses.loc[categorie].iloc[-1]) if depenses.shape[1] else 0
        if depense > plafond:
            resultat.append({"categorie": categorie, "niveau": "depasse",
                             "montant": depense, "plafond": plafond})
        if prevision.get(categorie, 0) > plafond:
            resultat.append({"categorie": categorie, "niveau": "risque",
                             "montant": prevision[categorie], "plafond": plafond})
    return sorted(resultat, key=lambda a: (a["niveau"], a["plafond"] - a["montant"]))


def expliquer(depenses: pd.DataFrame, alerte: dict, cible: pd.Period) -> dict:
    """La vraie raison d'un risque, tirée du calcul : les habitudes, la saison, ou les deux."""
    categorie, prevu, plafond = alerte["categorie"], alerte["montant"], alerte["plafond"]
    facteur = charger_saison()[categorie][cible.month]
    mois_normal = prevu / facteur    # la prévision, sans l'effet de la saison
    recents = depenses.loc[categorie].iloc[-6:]
    return {"categorie": categorie, "prevu": prevu, "plafond": plafond, "ecart": prevu - plafond,
            "habitude": mois_normal > plafond,
            "hausse_saison": round(100 * (facteur - 1)) if facteur >= 1.1 or mois_normal <= plafond else 0,
            "mois_au_dessus": [m for m, montant in recents.items() if montant > plafond],
            "nb_recents": len(recents),
            "trop_bas": mois_normal > 2 * plafond}
