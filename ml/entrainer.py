"""Valide puis entraîne le modèle de catégorisation, et prédit le test.

Usage : python -m ml.entrainer                (validation croisée + modèle final, ~6 min)
        python -m ml.entrainer --sans-validation
"""
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from sklearn.model_selection import GroupKFold

from ml.config import CATEGORIES, DONNEES, GRAINE, MODELES, PREDICTIONS, RESULTATS
from ml.modele import construire, predire, preparer
from ml.nettoyage import charger_test, charger_train
from ml.regles import categorie_par_regles


def entrainer(df: pd.DataFrame):
    modele = construire()
    modele.fit(preparer(df["libelle"], df["sens"], df["montant"]), df["categorie"])
    return modele


def appliquer(modele, df: pd.DataFrame, avec_type: bool = True):
    types = df["type_operation"] if avec_type else None
    return predire(modele, df["libelle"], df["sens"], df["montant"], types)


def valider(df: pd.DataFrame) -> None:
    """GroupKFold : aucun utilisateur n'est à la fois en entraînement et en validation."""
    predites = np.empty(len(df), dtype=object)
    sans_type = np.empty(len(df), dtype=object)
    scores = np.zeros(len(df))
    par_pli = []
    for pli, (appr, val) in enumerate(GroupKFold(5).split(df, groups=df["user_id"]), 1):
        modele = entrainer(df.iloc[appr])
        bloc = df.iloc[val]
        predites[val], scores[val] = appliquer(modele, bloc)
        sans_type[val] = appliquer(modele, bloc, avec_type=False)[0]
        par_pli.append(f1_score(bloc["categorie"], predites[val], average="macro"))
        print(f"pli {pli} : F1 macro = {par_pli[-1]:.4f}", flush=True)
    regles = [categorie_par_regles(l, t) for l, t in zip(df["libelle"], df["type_operation"])]
    # Note : on évalue contre l'étiquette nettoyée ; le bruit restant pénalise un peu le score.
    f1 = {nom: f1_score(df["categorie"], p, average="macro")
          for nom, p in [("Baseline par règles", regles), ("Modèle", predites),
                         ("Modèle sans le type d'opération (cas Wave et banque)", sans_type)]}
    texte = "\n".join(f"{nom} : F1 macro = {v:.4f}" for nom, v in f1.items())
    texte += f"\nPlis : {np.round(par_pli, 4).tolist()} ; écart-type {np.std(par_pli):.4f}\n\n"
    texte += classification_report(df["categorie"], predites, digits=3)
    print(texte)
    (RESULTATS / "categorisation.txt").write_text(texte, encoding="utf-8")
    pd.DataFrame(confusion_matrix(df["categorie"], predites, labels=CATEGORIES),
                 index=CATEGORIES, columns=CATEGORIES).to_csv(RESULTATS / "matrice_confusion.csv")
    erreurs = df.assign(predite=predites, confiance=scores.round(3))
    erreurs = erreurs[erreurs["predite"] != erreurs["categorie"]]
    colonnes = ["transaction_id", "type_operation", "libelle", "montant", "categorie",
                "predite", "confiance"]
    erreurs[colonnes].to_csv(MODELES / "erreurs_validation.csv", index=False)
    erreurs[colonnes].sample(40, random_state=GRAINE).to_csv(
        RESULTATS / "echantillon_erreurs.csv", index=False)


if __name__ == "__main__":
    for dossier in (RESULTATS, MODELES, PREDICTIONS):
        dossier.mkdir(parents=True, exist_ok=True)
    train = charger_train()
    train = train[train["categorie"] != ""].reset_index(drop=True)
    if "--sans-validation" not in sys.argv:
        valider(train)
    final = entrainer(train)
    joblib.dump(final, MODELES / "categorisation.joblib", compress=3)
    test = charger_test()
    test["categorie_predite"], _ = appliquer(final, test)
    gabarit = pd.read_csv(DONNEES / "modele_soumission_categories.csv")[["transaction_id"]]
    sortie = gabarit.merge(test[["transaction_id", "categorie_predite"]], how="left")
    assert sortie["categorie_predite"].notna().all() and sortie["transaction_id"].is_unique
    sortie.to_csv(PREDICTIONS / "categories_test.csv", index=False)
    print("Prédictions de test :", len(sortie))
