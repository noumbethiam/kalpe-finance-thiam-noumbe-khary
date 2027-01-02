"""Prévision du budget du mois suivant, par utilisateur et par catégorie.

Méthode retenue : médiane désaisonnalisée.
  1. diviser chaque mois passé par le facteur saisonnier de sa catégorie ;
  2. prendre la médiane, insensible aux mois de fête et aux montants aberrants ;
  3. multiplier par le facteur du mois à prévoir.

Usage : python -m ml.prevision   (compare les méthodes et écrit budget_juillet_2026.csv)
"""
import json

import joblib
import numpy as np
import pandas as pd

from ml.config import DEPENSES, DONNEES, MODELES, PREDICTIONS, RESULTATS
from ml.modele import predire
from ml.nettoyage import charger_train, marquer_aberrants


def facteurs_saisonniers(tableau: pd.DataFrame) -> dict[str, dict[int, float]]:
    """Pour chaque catégorie : dépense totale d'un mois / dépense totale médiane.

    `tableau` : index (user_id, categorie), une colonne pd.Period par mois.
    Un mois du calendrier jamais observé reçoit le facteur 1.
    """
    totaux = tableau.groupby(level="categorie").sum()
    facteurs = {}
    for categorie, serie in totaux.iterrows():
        ratios = serie / serie.median() if serie.median() > 0 else serie * 0 + 1
        moyens = ratios.groupby([mois.month for mois in serie.index]).mean()
        facteurs[categorie] = {m: float(moyens.get(m, 1.0)) for m in range(1, 13)}
    return facteurs


def mediane_saison(historique: np.ndarray, mois_passes: list[int], mois_cible: int,
                   facteurs: dict[int, float]) -> np.ndarray:
    """`historique` : une ligne par utilisateur, une colonne par mois (0 si rien dépensé)."""
    diviseurs = np.array([max(facteurs[m], 0.05) for m in mois_passes])
    return np.median(historique / diviseurs, axis=1) * facteurs[mois_cible]


def wape(reel, prevu) -> float:
    return float(np.abs(reel - prevu).sum() / reel.sum())


def tableau_mensuel() -> pd.DataFrame:
    """Dépenses nettoyées : 520 utilisateurs × 12 catégories en lignes, 24 mois en colonnes."""
    df = charger_train()
    df = df[df["sens"] == "debit"].copy()
    # Étiquette manquante : la dépense existe, on la classe avec le modèle.
    vides = df["categorie"] == ""
    modele = joblib.load(MODELES / "categorisation.joblib")
    lignes = df[vides]
    df.loc[vides, "categorie"] = predire(modele, lignes["libelle"], lignes["sens"],
                                         lignes["montant"], lignes["type_operation"])[0]
    # La correction de l'utilisateur prime sur la référence (README des données).
    corrections = pd.read_csv(DONNEES / "corrections_utilisateurs.csv").set_index(
        "transaction_id")["categorie_corrigee"]
    df["categorie"] = df["transaction_id"].map(corrections).fillna(df["categorie"])
    # Montant aberrant : ramené à la médiane de l'utilisateur pour la catégorie.
    aberrants = marquer_aberrants(df)
    medianes = df.groupby(["user_id", "categorie"])["montant"].transform("median")
    df.loc[aberrants, "montant"] = medianes[aberrants]

    df["mois"] = df["date"].dt.to_period("M")
    lignes = pd.MultiIndex.from_product([sorted(df["user_id"].unique()), DEPENSES],
                                        names=["user_id", "categorie"])
    colonnes = pd.period_range("2024-07", "2026-06", freq="M")
    return (df.groupby(["user_id", "categorie", "mois"])["montant"].sum().unstack(fill_value=0)
            .reindex(index=lignes, columns=colonnes, fill_value=0))


def prevoir(passe: pd.DataFrame, cible: pd.Period, methode: str) -> pd.Series:
    """`passe` ne contient que des mois strictement antérieurs à `cible`."""
    assert max(passe.columns) < cible
    if methode == "Dernier mois":
        return passe.iloc[:, -1]
    if methode == "Moyenne 3 mois":
        return passe.iloc[:, -3:].mean(axis=1)
    if methode == "Médiane 12 mois":
        return passe.iloc[:, -12:].median(axis=1)
    facteurs = facteurs_saisonniers(passe)
    morceaux = []
    for categorie, bloc in passe.groupby(level="categorie"):
        valeurs = mediane_saison(bloc.to_numpy(float), [m.month for m in passe.columns],
                                 cible.month, facteurs[categorie])
        morceaux.append(pd.Series(valeurs, index=bloc.index))
    return pd.concat(morceaux).reindex(passe.index)


METHODES = ["Dernier mois", "Moyenne 3 mois", "Médiane 12 mois", "Médiane désaisonnalisée"]


def comparer(tableau: pd.DataFrame) -> pd.DataFrame:
    # Trois derniers mois, plus juillet 2025 : le même mois du calendrier que la cible.
    lignes = {}
    for texte in ("2025-07", "2026-04", "2026-05", "2026-06"):
        cible = pd.Period(texte)
        passe = tableau[[m for m in tableau.columns if m < cible]]
        lignes[texte] = {m: wape(tableau[cible], prevoir(passe, cible, m)) for m in METHODES}
    resultat = pd.DataFrame(lignes)
    resultat["moyenne avr.-juin"] = resultat[["2026-04", "2026-05", "2026-06"]].mean(axis=1)
    return resultat.round(3)


if __name__ == "__main__":
    tableau = tableau_mensuel()
    resultat = comparer(tableau)
    RESULTATS.mkdir(parents=True, exist_ok=True)
    resultat.to_csv(RESULTATS / "comparaison_previsions.csv", index_label="methode")
    print(resultat.to_string())

    # Les facteurs servent aussi à l'application, pour des utilisateurs à historique court.
    MODELES.mkdir(exist_ok=True)
    (MODELES / "saison.json").write_text(json.dumps(facteurs_saisonniers(tableau), indent=1))

    prevision = prevoir(tableau, pd.Period("2026-07"), METHODES[-1]).round().astype(int)
    modele = pd.read_csv(DONNEES / "modele_soumission_budget.csv")
    modele["montant_prevu"] = prevision.loc[
        pd.MultiIndex.from_frame(modele[["user_id", "categorie"]])].to_numpy()
    PREDICTIONS.mkdir(exist_ok=True)
    modele.to_csv(PREDICTIONS / "budget_juillet_2026.csv", index=False)
    print("Lignes écrites :", len(modele), "- total prévu :", modele["montant_prevu"].sum())
