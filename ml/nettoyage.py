"""Audit et nettoyage de transactions_train.csv.

Usage : python -m ml.nettoyage   (écrit docs/resultats/audit_anomalies.csv)
"""
import pandas as pd

from ml.config import CATEGORIE_PAR_TYPE, DONNEES, RESULTATS

SOURCES = {"WAVE ": "Wave", "OM": "Orange Money", "banque": "Banque", "especes": "Espèces"}
FACTEUR_ABERRANT = 20      # montant > 20 fois la médiane de l'utilisateur pour la catégorie
MIN_OBSERVATIONS = 4


def lire_dates(serie: pd.Series) -> pd.Series:
    iso = serie.str[4] == "-"
    return pd.to_datetime(serie.where(iso), format="%Y-%m-%d %H:%M:%S").fillna(
        pd.to_datetime(serie.where(~iso), format="%d/%m/%Y %H:%M"))


def marquer_aberrants(df: pd.DataFrame) -> pd.Series:
    """Vrai si le montant dépasse 20 fois la médiane habituelle.

    Référence : médiane utilisateur × catégorie, ou médiane de la catégorie
    si l'utilisateur a moins de 4 opérations.
    """
    groupe = df.groupby(["user_id", "categorie"])["montant"]
    globale = df.groupby("categorie")["montant"].transform("median")
    reference = groupe.transform("median").where(
        groupe.transform("size") >= MIN_OBSERVATIONS, globale)
    return df["montant"] > FACTEUR_ABERRANT * reference


def charger_train(avec_audit: bool = False):
    df = pd.read_csv(DONNEES / "transactions_train.csv", dtype=str, keep_default_na=False)
    n = len(df)
    audit = []

    def noter(anomalie, nombre, traitement, raison):
        audit.append((anomalie, int(nombre), round(100 * nombre / n, 2), traitement, raison))

    doublons = df.duplicated()
    noter("Lignes en double (toutes colonnes identiques)", doublons.sum(), "exclure",
          "Même transaction_id : une dépense serait comptée deux fois")
    df = df[~doublons].copy()

    variantes = df["source"].isin(SOURCES)
    noter("Source écrite autrement (« WAVE », « OM », « banque », « especes »)",
          variantes.sum(), "corriger", "Quatre sources réelles, huit graphies")
    df["source"] = df["source"].replace(SOURCES)

    non_iso = df["date_heure"].str[4] != "-"
    noter("Date au format JJ/MM/AAAA HH:MM", non_iso.sum(), "corriger",
          "Lue jour en premier ; l'ordre des transaction_id confirme cette lecture")
    df["date"] = lire_dates(df["date_heure"])

    df["montant"] = df["montant_fcfa"].astype(float)
    negatifs = df["montant"] < 0
    noter("Montant négatif", negatifs.sum(), "corriger",
          "La colonne sens porte déjà le signe : on garde la valeur absolue")
    df["montant"] = df["montant"].abs()

    vides = df["libelle"].str.strip() == ""
    noter("Libellé vide", vides.sum(), "conserver",
          "Montant et type restent utiles ; le modèle doit savoir traiter ce cas")

    # On déduit la catégorie du type d'opération quand il la détermine.
    df["categorie_origine"] = df["categorie"]
    attendue = df["type_operation"].map(CATEGORIE_PAR_TYPE)
    manquante = df["categorie"] == ""
    deduite = manquante & attendue.notna()
    noter("Catégorie manquante, déduite du type d'opération", deduite.sum(), "corriger",
          "Un achat de crédit est toujours TELECOM, un retrait toujours RETRAIT, etc.")
    noter("Catégorie manquante, non déductible", (manquante & ~deduite).sum(),
          "exclure de l'entraînement ; prédire pour la prévision",
          "Apprendre sur une étiquette absente est impossible, mais la dépense existe")
    contradictoire = ~manquante & attendue.notna() & (df["categorie"] != attendue)
    noter("Étiquette contredisant le type d'opération", contradictoire.sum(), "corriger",
          "Exemple : « Pass internet » classé SANTE")
    df["categorie"] = attendue.where(attendue.notna(), df["categorie"])

    df["aberrant"] = False
    connus = df["categorie"] != ""
    df.loc[connus, "aberrant"] = marquer_aberrants(df[connus])
    noter("Montant aberrant (> 20 fois la médiane habituelle)", df["aberrant"].sum(),
          "conserver pour le texte ; ramener à la médiane pour la prévision",
          "Rapport médian de 88 à la dépense habituelle : erreur de saisie probable")
    df = df.reset_index(drop=True)
    if not avec_audit:
        return df
    colonnes = ["anomalie", "lignes", "part_pct", "traitement", "justification"]
    return df, pd.DataFrame(audit, columns=colonnes)


def charger_test() -> pd.DataFrame:
    df = pd.read_csv(DONNEES / "transactions_test.csv", dtype=str, keep_default_na=False)
    df["date"] = lire_dates(df["date_heure"])
    df["montant"] = df["montant_fcfa"].astype(float).abs()
    return df


if __name__ == "__main__":
    donnees, rapport = charger_train(avec_audit=True)
    RESULTATS.mkdir(parents=True, exist_ok=True)
    rapport.to_csv(RESULTATS / "audit_anomalies.csv", index=False)
    print(rapport.drop(columns="justification").to_string(index=False))
    print("Lignes conservées :", len(donnees))
