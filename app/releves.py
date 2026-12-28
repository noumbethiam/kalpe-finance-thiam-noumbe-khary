"""Lecture des trois formats de relevé. Aucune base de données ici : texte → opérations."""
import csv
import hashlib
import io
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

TYPES_CONNUS = {"paiement_marchand", "transfert_envoye", "transfert_recu", "virement_emis",
                "virement_recu", "paiement_facture", "achat_credit", "retrait", "frais"}


class FormatInconnu(ValueError):
    pass


@dataclass
class Operation:
    source: str
    empreinte: str
    date: datetime
    libelle: str
    montant: int
    sens: str
    type_operation: str = ""


@dataclass
class Rejet:
    ligne: int
    contenu: str
    motif: str


def decoder(octets: bytes) -> str:
    try:
        return octets.decode("utf-8-sig")   # retire aussi le BOM des relevés bancaires
    except UnicodeDecodeError:
        return octets.decode("cp1252", errors="replace")


def lire_montant(texte: str) -> float:
    """« 5 000 FCFA », « 22 500,00 » ou « -6000 » → nombre."""
    propre = "".join(texte.upper().replace("FCFA", "").split()).replace(",", ".")
    try:
        return float(propre)
    except ValueError:
        raise ValueError(f"montant illisible : « {texte.strip()} »") from None


def lire_date(texte: str, *formats: str) -> datetime:
    for modele in formats:
        try:
            return datetime.strptime(texte.strip(), modele)
        except ValueError:
            continue
    raise ValueError(f"date illisible : « {texte.strip()} »")


def _positif(valeur: float) -> int:
    if not 0 < valeur < 2_000_000_000:   # refuse aussi « nan »
        raise ValueError("montant nul, négatif ou hors limites")
    return round(valeur)


def _reference(texte: str) -> str:
    if not texte.strip():
        raise ValueError("référence absente")
    return texte.strip()[:64]


def _wave(champs, _vues) -> Operation:
    reference, date, libelle, montant, devise = champs
    if devise.strip() != "XOF":
        raise ValueError(f"devise non prise en charge : « {devise.strip()} »")
    valeur = lire_montant(montant)
    return Operation("Wave", _reference(reference),
                     lire_date(date, "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S"),
                     libelle.strip(), _positif(abs(valeur)), "debit" if valeur < 0 else "credit")


def _orange(champs, _vues) -> Operation:
    reference, date, operation, libelle, sens, montant = champs
    sens = {"débit": "debit", "crédit": "credit"}.get(sens.strip().lower())
    if sens is None:
        raise ValueError("sens inconnu (débit ou crédit attendu)")
    operation = operation.strip()
    return Operation("Orange Money", _reference(reference),
                     lire_date(date, "%d/%m/%Y %H:%M", "%d/%m/%Y"), libelle.strip(),
                     _positif(lire_montant(montant)), sens,
                     operation if operation in TYPES_CONNUS else "")


def _banque(champs, vues: Counter) -> Operation:
    date, libelle, debit, credit = champs
    if bool(debit.strip()) == bool(credit.strip()):
        raise ValueError("il faut un débit ou un crédit, et un seul")
    sens = "debit" if debit.strip() else "credit"
    jour, montant = lire_date(date, "%d/%m/%Y"), _positif(lire_montant(debit or credit))
    # Pas d'identifiant bancaire : on hache le contenu. Le rang distingue deux achats
    # réellement identiques le même jour, sans créer de doublon au réimport.
    contenu = (jour.date().isoformat(), libelle.strip(), montant, sens)
    vues[contenu] += 1
    empreinte = hashlib.sha256(repr((contenu, vues[contenu])).encode()).hexdigest()
    return Operation("Banque", empreinte, jour, libelle.strip(), montant, sens)


# En-tête de colonnes → (séparateur, lecteur de ligne)
FORMATS = {
    "Transaction ID,Timestamp,Description,Amount,Currency": (",", _wave),
    "Référence;Date;Opération;Libellé;Sens;Montant": (";", _orange),
    "Date opération;Libellé;Débit;Crédit": (";", _banque),
}


def lire_releve(octets: bytes) -> tuple[list[Operation], list[Rejet]]:
    """Reconnaît le format à ses colonnes (le nom du fichier est ignoré)."""
    lignes = decoder(octets).splitlines()
    for debut, ligne in enumerate(lignes[:10]):
        if ligne.strip() in FORMATS:
            separateur, lecteur = FORMATS[ligne.strip()]
            break
    else:
        raise FormatInconnu("Format non reconnu : relevé Wave, Orange Money ou bancaire attendu.")

    operations, rejets, vues = [], [], Counter()
    nb_colonnes = len(ligne.split(separateur))
    corps = csv.reader(io.StringIO("\n".join(lignes[debut + 1:])), delimiter=separateur)
    for champs in corps:
        if not any(c.strip() for c in champs):
            continue
        try:
            if len(champs) != nb_colonnes:
                raise ValueError(f"{nb_colonnes} colonnes attendues, {len(champs)} trouvées")
            operation = lecteur(champs, vues)
            operation.libelle = operation.libelle[:300]
            operations.append(operation)
        except ValueError as erreur:
            rejets.append(Rejet(debut + 1 + corps.line_num, separateur.join(champs)[:120],
                                str(erreur)))
    return operations, rejets
