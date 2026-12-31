"""Baseline : catégorisation par mots-clés, sans apprentissage."""
from ml.config import CATEGORIE_PAR_TYPE
from ml.texte import normaliser

# L'ordre compte : la première règle qui correspond l'emporte.
REGLES = [
    ("TELECOM", ["recharge 7", "achat credit", "pass internet", "pass appels", "forfait", "fibre"]),
    ("FACTURE", ["woyofal", "senelec", "seneau", "sen eau", "facture eau"]),
    ("RETRAIT", ["retrait dab", "retrait agent", "retrait point", "multiservices"]),
    ("FRAIS", ["agios", "commission", "frais", "cotisation carte"]),
    ("REVENU", ["salaire", "recu de", "depot", "paiement client", "vir recu"]),
    ("EPARGNE", ["tontine", "natt", "caisse femmes", "epargne"]),
    ("LOGEM", ["loyer", "bailleur", "caution", "location chambre", "syndic", "agence immobiliere"]),
    ("SANTE", ["pharmacie", "clinique", "cabinet dr", "labo", "ordonnance", "consultation"]),
    ("EDUC", ["ecole", "librairie", "formation", "scolarite", "inscription", "cours particuliers",
              "centre de langues"]),
    ("HABILL", ["tailleur", "tissu", "couture", "coiffure", "tresses", "salon", "cosmetiques",
                "chaussures", "pret a porter"]),
    ("LOISIR", ["cinema", "streaming", "salle de sport", "plage", "abonnement tv", "concert",
                "match", "sortie"]),
    ("TRANSP", ["taxi", "vtc", "clando", "billet bus", "carburant", "garage", "covoiturage",
                "course moto", "station"]),
    ("RESTO", ["restaurant", "fast food", "dibiterie", "pizzeria", "tangana", "cafe", "dejeuner",
               "repas", "thieboudienne"]),
    ("ALIM", ["marche ", "boutique", "superette", "mini market", "alimentation", "boucherie",
              "boulangerie", "hyper", "grande surface", "legumes", "poisson", "riz", "courses"]),
    ("FAMILLE", ["maman", "baye", "tabaski", "bapteme", "mariage", "deuil", "cadeau", "popote",
                 "depense maison", "petit frere", "ndogou", "transfert", "envoi"]),
]


def categorie_par_regles(libelle: str, type_operation: str = "") -> str:
    if type_operation in CATEGORIE_PAR_TYPE:
        return CATEGORIE_PAR_TYPE[type_operation]
    texte = normaliser(libelle) + " "
    for categorie, mots in REGLES:
        if any(mot in texte for mot in mots):
            return categorie
    return "FAMILLE" if type_operation == "transfert_envoye" else "ALIM"
