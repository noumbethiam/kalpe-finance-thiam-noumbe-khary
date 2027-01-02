import pandas as pd
import pytest

from ml.modele import predire
from ml.nettoyage import lire_dates
from ml.prevision import mediane_saison, wape
from ml.rejeu import rejouer, taux
from ml.texte import cle_commerce, meme_commerce


@pytest.mark.parametrize("variante", [
    "PAIEMENT MARCHAND Fast Foo dOuakam 6", "cb fast food ouakam 6", "PAEMENT MACHAND Fast Food Ouakam 6",
    "Fast Food Ouakam 6 Yoff", "PAIEMENTFast Food Ouakam 6"])
def test_variantes_du_meme_commerce(variante):
    assert meme_commerce(cle_commerce("Fast Food Ouakam 6"), cle_commerce(variante))


@pytest.mark.parametrize("a, b", [
    ("Chez Modou 3", "Chez Modou 5"), ("Fast Food Yoff", "Fast Food Ouakam"),
    ("Envoi 77*****40", "Envoi 78*****40"),
    ("Transfert à Khady S. loyer", "Transfert à Khady S. tissu")])
def test_commerces_differents(a, b):
    assert not meme_commerce(cle_commerce(a), cle_commerce(b))


def test_marche_n_est_pas_un_prefixe():
    assert cle_commerce("Paiement Marché Mermoz 3") == "marche mermoz 3"


def test_rejeu_n_utilise_que_le_passe():
    corrections = pd.DataFrame({
        "transaction_id": ["T1", "T2", "T3"], "user_id": ["U1", "U1", "U2"],
        "libelle": ["Taxi Sy", "CB TAXI SY", "Taxi Sy"], "categorie_initiale": ["TRANSP"] * 3,
        "categorie_corrigee": ["FAMILLE"] * 3,
        "date_correction": ["2025-01-01", "2025-01-02", "2025-01-03"]})
    rejeu = rejouer(corrections)
    assert list(rejeu["categorie_proposee"]) == ["TRANSP", "FAMILLE", "TRANSP"]
    assert taux(rejeu) == 1


def test_dates_melangees():
    dates = lire_dates(pd.Series(["2025-03-04 10:00:00", "04/03/2025 10:00"]))
    assert dates[0] == dates[1]


def test_prevision_ignore_un_mois_exceptionnel():
    neutre = {m: 1.0 for m in range(1, 13)}
    prevu = mediane_saison(pd.DataFrame([[100, 110, 5000, 90, 105]]).to_numpy(), [1, 2, 3, 4, 5], 6, neutre)
    assert prevu[0] == 105
    assert wape(pd.Series([100, 100]), pd.Series([50, 100])) == 0.25


def test_credit_toujours_revenu():
    from app.services import charger_modele
    categories, scores = predire(charger_modele(), ["Reçu de Astou C.", "CB Pharmacie Médina"],
                                 ["credit", "debit"], [42500, 4000])
    assert list(categories) == ["REVENU", "SANTE"] and scores[0] == 1
