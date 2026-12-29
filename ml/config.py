"""Chemins et constantes partagés par les scripts de ml/ et par l'application."""
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DONNEES = RACINE / "data"
MODELES = RACINE / "models"
PREDICTIONS = RACINE / "predictions"
RESULTATS = RACINE / "docs" / "resultats"
GRAINE = 42

DEPENSES = ["ALIM", "RESTO", "TRANSP", "LOGEM", "FACTURE", "TELECOM",
            "SANTE", "EDUC", "LOISIR", "HABILL", "FAMILLE", "FRAIS"]
CATEGORIES = DEPENSES + ["EPARGNE", "RETRAIT", "REVENU"]

# Ces types d'opération déterminent la catégorie à eux seuls.
CATEGORIE_PAR_TYPE = {
    "achat_credit": "TELECOM",
    "paiement_facture": "FACTURE",
    "retrait": "RETRAIT",
    "frais": "FRAIS",
    "transfert_recu": "REVENU",
    "virement_recu": "REVENU",
}
