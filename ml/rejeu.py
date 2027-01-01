"""Rejoue les corrections dans l'ordre et mesure le taux d'apprentissage.

Usage : python -m ml.rejeu   (écrit predictions/corrections_rejeu.csv)
"""
import pandas as pd

from ml.config import DONNEES, PREDICTIONS, RESULTATS
from ml.texte import chercher_correction, cle_commerce


def rejouer(corrections: pd.DataFrame, repli: bool = True) -> pd.DataFrame:
    """Propose une catégorie avant chaque correction, avec le seul passé de l'utilisateur.

    1. Commerce déjà corrigé (tolérance aux variantes) : sa catégorie corrigée.
    2. `repli` : sinon, dernière correction faite depuis la même catégorie initiale.
       Ce repli n'existe que dans le rejeu, où l'on sait que la ligne SERA corrigée.
       L'application ne l'utilise pas : il reclasserait tous les commerces de la catégorie.
    3. Sinon : la catégorie initiale (rien n'est devinable).
    """
    par_commerce, par_categorie, couples = {}, {}, set()
    lignes = []
    ordre = corrections.sort_values(["date_correction", "transaction_id"], kind="stable")
    for c in ordre.itertuples():
        cle = cle_commerce(c.libelle)
        memoire = par_commerce.setdefault(c.user_id, {})
        proposition = chercher_correction(cle, memoire)
        if proposition is None and repli:
            proposition = par_categorie.get((c.user_id, c.categorie_initiale))
        couple = (c.user_id, c.categorie_initiale, c.categorie_corrigee)
        lignes.append((c.transaction_id, proposition or c.categorie_initiale,
                       c.categorie_corrigee, couple in couples))
        # On apprend seulement après avoir proposé.
        couples.add(couple)
        memoire[cle] = c.categorie_corrigee
        par_categorie[(c.user_id, c.categorie_initiale)] = c.categorie_corrigee
    return pd.DataFrame(lignes, columns=["transaction_id", "categorie_proposee",
                                         "attendue", "devinable"])


def taux(rejeu: pd.DataFrame) -> float:
    devinables = rejeu[rejeu["devinable"]]
    return (devinables["categorie_proposee"] == devinables["attendue"]).mean()


if __name__ == "__main__":
    donnees = pd.read_csv(DONNEES / "corrections_utilisateurs.csv")
    sans, avec = rejouer(donnees, repli=False), rejouer(donnees)
    texte = (f"Corrections : {len(avec)}, dont devinables : {avec['devinable'].sum()}\n"
             f"Taux, reconnaissance du commerce seule : {taux(sans):.4f}\n"
             f"Taux, avec repli par catégorie initiale : {taux(avec):.4f}\n")
    print(texte)
    RESULTATS.mkdir(parents=True, exist_ok=True)
    (RESULTATS / "rejeu.txt").write_text(texte, encoding="utf-8")
    PREDICTIONS.mkdir(exist_ok=True)
    # Même ordre de lignes que le fichier fourni.
    avec = avec.set_index("transaction_id").loc[donnees["transaction_id"]].reset_index()
    avec[["transaction_id", "categorie_proposee"]].to_csv(
        PREDICTIONS / "corrections_rejeu.csv", index=False)
