"""Normalisation des libellés et identification du commerce.

« PAIEMENT MARCHAND Fast Foo dOuakam 6 » et « cb fast food ouakam 6 yoff »
désignent le même commerce : on retire casse, accents et préfixe de paiement,
puis on compare les noms avec une tolérance aux fautes de frappe.
"""
import re
import unicodedata
from difflib import SequenceMatcher

QUARTIERS = ("almadies", "colobane", "grand yoff", "guediawaye", "keur massar",
             "liberte", "medina", "mermoz", "ngor", "ouakam", "parcelles",
             "pikine", "plateau", "rufisque", "yoff")
SEUIL_COMMERCE = 0.84
SEUIL_TRANSFERT = 0.93   # plus strict : seul le motif change d'un transfert à l'autre


def normaliser(libelle: str) -> str:
    """Minuscules, sans accents ni ponctuation. L'astérisque des numéros masqués est gardé."""
    texte = unicodedata.normalize("NFKD", libelle or "")
    texte = texte.encode("ascii", "ignore").decode().lower()
    texte = re.sub(r"[^a-z0-9* ]", " ", texte)
    return re.sub(r"\s+", " ", texte).strip()


def _proche(a: str, b: str, seuil: float = 0.8) -> bool:
    return SequenceMatcher(None, a, b).ratio() >= seuil


def cle_commerce(libelle: str) -> str:
    """Nom du commerce sans le préfixe de paiement, même mal orthographié."""
    mots = normaliser(libelle).split()
    if len(mots) < 2:
        return " ".join(mots)
    premier = mots[0]
    # Préfixe collé au nom : « paiementgroupe ndiaye », « achatplage ouakam ».
    for prefixe in ("paiement", "achat"):
        if premier.startswith(prefixe) and len(premier) >= len(prefixe) + 3:
            mots[0] = premier[len(prefixe):]
            premier = prefixe
            mots.insert(0, prefixe)
            break
    if premier in ("cb", "achat", "paie") or _proche(premier, "achat", 0.88):
        reste = mots[1:]
    elif _proche(premier, "paiement"):
        reste = mots[1:]
    else:
        return " ".join(mots)
    # « marchand » ne se retire qu'après « paiement » : « marche mermoz » est un commerce.
    if premier[0] == "p" and len(reste) > 1:
        if reste[0] == "marc" or _proche(reste[0], "marchand"):
            reste = reste[1:]
        elif reste[0].startswith("marchand"):
            reste[0] = reste[0][len("marchand"):]
    return " ".join(reste)


def _numero(cle: str) -> str:
    """Numéro final du commerce : « chez modou 3 » n'est pas « chez modou 5 »."""
    chiffres = re.findall(r"\d+", cle)
    return chiffres[-1] if chiffres else ""


def _sans_quartier(cle: str) -> str:
    for quartier in QUARTIERS:
        if cle.endswith(" " + quartier) and len(cle) > len(quartier) + 4:
            return cle[: -len(quartier) - 1]
    return cle


def _abreviation(court: str, long: str) -> bool:
    """« alim cisse » abrège « alimentation cisse » : mot à mot, préfixe de 3 lettres ou plus."""
    a, b = court.split(), long.split()
    return len(a) == len(b) and all(
        x == y or (min(len(x), len(y)) >= 3 and (x.startswith(y) or y.startswith(x)))
        for x, y in zip(a, b))


def _jetons_masques(cle: str) -> set[str]:
    return {mot for mot in cle.split() if "*" in mot}


def score_commerce(cle_a: str, cle_b: str) -> float:
    """Ressemblance entre 0 et 1 de deux clés ; 0 si les numéros diffèrent."""
    if not cle_a or not cle_b:
        return 0.0
    if cle_a == cle_b:
        return 1.0
    if _numero(cle_a) != _numero(cle_b) or _jetons_masques(cle_a) != _jetons_masques(cle_b):
        return 0.0
    # Le quartier est parfois ajouté à la fin. On ne le retire que d'un seul côté :
    # sinon « fast food yoff » et « fast food ouakam » deviendraient le même commerce.
    paires = [(cle_a, cle_b), (_sans_quartier(cle_a), cle_b), (cle_a, _sans_quartier(cle_b))]
    meilleur = 0.0
    for a, b in paires:
        if a == b or _abreviation(a, b):
            return 0.99
        # Les espaces sont ignorés : « fast foo douakam » == « fast food ouakam ».
        meilleur = max(meilleur, SequenceMatcher(
            None, a.replace(" ", ""), b.replace(" ", "")).ratio())
    return meilleur


def meme_commerce(cle_a: str, cle_b: str) -> bool:
    transfert = cle_a.startswith(("tran", "envoi")) or cle_b.startswith(("tran", "envoi"))
    return score_commerce(cle_a, cle_b) >= (SEUIL_TRANSFERT if transfert else SEUIL_COMMERCE)


def chercher_correction(cle: str, corrections: dict[str, str]) -> str | None:
    """Catégorie choisie par l'utilisateur pour ce commerce, ou None.

    `corrections` associe la clé d'un commerce à la catégorie corrigée,
    pour UN SEUL utilisateur.
    """
    if cle in corrections:
        return corrections[cle]
    candidats = [autre for autre in corrections if meme_commerce(cle, autre)]
    if not candidats:
        return None
    return corrections[max(candidats, key=lambda autre: score_commerce(cle, autre))]
