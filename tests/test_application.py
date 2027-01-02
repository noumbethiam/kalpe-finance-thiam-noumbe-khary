import re
import time

import pandas as pd
import pytest
from sqlalchemy import func, select

from app import services
from app.base import FabriqueSession, Transaction, Utilisateur
from ml.config import DEPENSES

ENTETE = "Transaction ID,Timestamp,Description,Amount,Currency\n"


def transactions(email):
    with FabriqueSession() as bdd:
        return bdd.scalars(select(Transaction).join(Utilisateur).where(Utilisateur.email == email)
                           .order_by(Transaction.date)).all()


# EF1 ---------------------------------------------------------------------------

def test_mot_de_passe_hache_et_connexion(nouveau_client):
    client = nouveau_client("awa@test.sn")
    with FabriqueSession() as bdd:
        empreinte = bdd.scalar(select(Utilisateur.mot_de_passe))
    assert empreinte.startswith("$argon2id$")
    client.post("/deconnexion", "/import")
    assert client.get("/").status_code == 303
    assert client.post("/connexion", email="awa@test.sn", mot_de_passe="faux").status_code == 401
    assert client.post("/connexion", email="awa@test.sn",
                       mot_de_passe="mot-de-passe-de-test").status_code == 303
    assert client.get("/").status_code == 200


@pytest.mark.parametrize("page", ["/", "/detail", "/transactions", "/transactions/1", "/import",
                                  "/prevision", "/api/prevision"])
def test_page_privee_redirige_visiteur(nouveau_client, page):
    reponse = nouveau_client().get(page)
    assert reponse.status_code == 303 and reponse.headers["location"] == "/connexion"


def test_formulaire_sans_jeton_refuse(nouveau_client):
    client = nouveau_client("awa@test.sn")
    assert client.http.post("/plafonds", data={"categorie": "ALIM", "montant": "1"}).status_code == 403


# EF2 ---------------------------------------------------------------------------

def test_cloisonnement_entre_utilisateurs(nouveau_client):
    a, b = nouveau_client("a@test.sn"), nouveau_client("b@test.sn")
    b.importer("U0602_banque.csv")
    cible = transactions("b@test.sn")[0]
    assert b.get(f"/transactions/{cible.id}").status_code == 200
    assert a.get(f"/transactions/{cible.id}").status_code == 404
    assert a.get(f"/api/transactions/{cible.id}").status_code == 404
    assert a.post(f"/transactions/{cible.id}/categorie", "/import",
                  categorie="LOISIR").status_code == 404
    assert transactions("b@test.sn")[0].categorie == cible.categorie
    assert "0 opérations" in a.get("/transactions").text


# EF3 ---------------------------------------------------------------------------

@pytest.mark.parametrize("fichier, nombre, source", [
    ("U0601_wave_2026T1.csv", 49, "Wave"),
    ("U0601_orange_money.csv", 90, "Orange Money"),
    ("U0601_banque.csv", 32, "Banque"),
])
def test_import_des_trois_formats(nouveau_client, fichier, nombre, source):
    client = nouveau_client("awa@test.sn")
    assert f"<b>{nombre}</b> ajoutées · <b>0</b> doublons ignorés" in client.importer(fichier)
    lignes = transactions("awa@test.sn")
    assert len(lignes) == nombre and {t.source for t in lignes} == {source}
    # EF5 : chaque transaction a une catégorie et un score.
    assert all(t.categorie and 0 < t.confiance <= 1 for t in lignes)


def test_accents_montants_et_sens(nouveau_client):
    client = nouveau_client("awa@test.sn")
    client.importer("U0601_orange_money.csv")
    client.importer("U0601_banque.csv")
    par_libelle = {t.libelle: t for t in transactions("awa@test.sn")}
    assert par_libelle["PAIEMENT MARCHAND Marché Mermoz 4"].montant == 6400
    retrait = par_libelle["Retrait agent 78*****51"]
    assert (retrait.montant, retrait.sens, retrait.date.day) == (22500, "debit", 1)
    assert par_libelle["VIR RECU ETS DIOUF"].categorie == "REVENU"


def test_lignes_rejetees_avec_motif(nouveau_client):
    client = nouveau_client("awa@test.sn")
    page = client.importer((ENTETE + "WV1,2026-01-05T15:07:05Z,Taxi Sy,-1500,XOF\n"
                            "WV2,32/01/2026,Taxi Sy,-1500,XOF\n"
                            "WV3,2026-01-05T15:07:05Z,Taxi Sy,abc,XOF\n"
                            "WV4,2026-01-05T15:07:05Z,Taxi Sy,-1500,EUR\n"
                            "WV5,trop court\n").encode())
    assert "<b>1</b> ajoutées" in page and "<b>4</b> rejetées" in page
    for motif in ("date illisible", "montant illisible", "devise non prise en charge",
                  "5 colonnes attendues"):
        assert motif in page
    assert re.search(r'<td class="n">3</td><td>date illisible', page)


def test_fichier_inconnu(nouveau_client):
    assert "Format non reconnu" in nouveau_client("awa@test.sn").importer(b"a,b\n1,2\n")


# EF4 ---------------------------------------------------------------------------

def test_mars_compte_une_seule_fois(nouveau_client):
    client = nouveau_client("awa@test.sn")
    client.importer("U0601_wave_2026T1.csv")
    assert "<b>17</b> doublons ignorés" in client.importer("U0601_wave_mars_juin.csv")
    assert sum(t.date.month == 3 for t in transactions("awa@test.sn")) == 17


def test_banque_reimport_et_achats_identiques(nouveau_client):
    client = nouveau_client("awa@test.sn")
    ligne = "05/01/2026;CB Taxi Sy;1 500,00;\n"
    releve = ("RELEVE DE COMPTE;X\nPériode;x\n\nDate opération;Libellé;Débit;Crédit\n"
              + ligne * 2).encode("utf-8-sig")
    assert "<b>2</b> ajoutées" in client.importer(releve)   # deux vrais achats
    assert "<b>0</b> ajoutées · <b>2</b> doublons" in client.importer(releve)


# EF6 ---------------------------------------------------------------------------

def test_correction_apprise_pour_cet_utilisateur_seulement(nouveau_client):
    a, b = nouveau_client("a@test.sn"), nouveau_client("b@test.sn")
    a.importer((ENTETE + "WV1,2026-01-05T10:00:00Z,Paiement Fast Food Ouakam 6,-3000,XOF\n").encode())
    premiere = transactions("a@test.sn")[0]
    assert premiere.categorie == "RESTO"
    a.post(f"/transactions/{premiere.id}/categorie", "/import", categorie="FAMILLE")
    suite = (ENTETE + "WV2,2026-02-05T10:00:00Z,CB FAST FOO DOUAKAM 6 YOFF,-2500,XOF\n"
             "WV3,2026-02-06T10:00:00Z,CB Fast Food Yoff,-2500,XOF\n").encode()
    a.importer(suite)
    b.importer(suite)
    assert [t.categorie for t in transactions("a@test.sn")] == ["FAMILLE", "FAMILLE", "RESTO"]
    assert [t.categorie for t in transactions("b@test.sn")] == ["RESTO", "RESTO"]


# EF7, EF8 ----------------------------------------------------------------------

def test_prevision_tableau_et_alertes(nouveau_client):
    client = nouveau_client("awa@test.sn")
    for fichier in ("U0601_wave_2026T1.csv", "U0601_wave_mars_juin.csv",
                    "U0601_orange_money.csv", "U0601_banque.csv"):
        client.importer(fichier)
    prevision = client.get("/api/prevision").json()
    assert prevision["mois"] == "2026-07" and len(prevision["categories"]) == 12
    assert prevision["total"] == sum(prevision["categories"].values()) > 0
    assert 70_000 < prevision["categories"]["LOGEM"] < 90_000   # loyer de 81 000 F
    client.post("/plafonds", "/prevision", categorie="ALIM", montant="1 000")
    accueil = client.get("/").text
    assert "dépassé de" in accueil and "Attention au mois prochain" in accueil
    total = lambda url: re.search(r'class="total">([^<]+)<', client.get(url).text)[1]
    assert total("/detail") != total("/detail?du=2026-02&au=2026-03")
    assert total("/") == total("/?mois=2026-06") != total("/?mois=2026-05")
    assert total("/") == total("/?mois=2030-01")   # mois hors des données : le dernier


def test_correction_ramene_a_la_meme_liste(nouveau_client):
    client = nouveau_client("awa@test.sn")
    client.importer("U0601_banque.csv")
    cible = transactions("awa@test.sn")[0]
    reponse = client.post(f"/transactions/{cible.id}/categorie", "/import", categorie="LOISIR",
                          p="1", q="VIR & co", filtre="REVENU")
    assert reponse.headers["location"] == "/transactions?p=1&q=VIR+%26+co&categorie=REVENU"
    assert "Retenu : " in client.get("/transactions").text


# Performance -------------------------------------------------------------------

def test_mille_lignes_en_moins_de_dix_secondes(nouveau_client):
    client = nouveau_client("awa@test.sn")
    lignes = "".join(f"P{i},2026-01-05T10:00:00Z,CB Marché Mermoz {i % 300},-{500 + i},XOF\n"
                     for i in range(1000))
    debut = time.perf_counter()
    assert "<b>1000</b> ajoutées" in client.importer((ENTETE + lignes).encode())
    assert time.perf_counter() - debut < 10
    with FabriqueSession() as bdd:
        assert bdd.scalar(select(func.count()).select_from(Transaction)) == 1000


def test_recherche_tolere_les_fautes_et_propose_des_commerces(nouveau_client):
    client = nouveau_client("awa@test.sn")
    for releve in ("wave_2026T1", "wave_mars_juin", "orange_money", "banque"):
        client.importer(f"U0601_{releve}.csv")
    page = client.get("/transactions?q=March%C3%A9+Mermoz+4").text
    assert "MARHCE MERMOZ 4" in page.upper() and "Tout afficher" in page
    assert '<option value="Marche Mermoz 4">' in page
    # Un autre compte ne voit pas ces commerces.
    assert "Marche Mermoz" not in nouveau_client("binta@test.sn").get("/transactions").text


def test_reimporter_un_releve_le_dit_clairement(nouveau_client):
    client = nouveau_client("awa@test.sn")
    assert "rien n'a changé" not in client.importer("U0601_banque.csv")
    assert "rien n'a changé" in client.importer("U0601_banque.csv")
    for page in ("/transactions", "/prevision", "/detail", "/import"):
        assert "Retour à l'accueil" in client.get(page).text


def test_accueil_montre_les_derniers_mois(nouveau_client):
    client = nouveau_client("awa@test.sn")
    for releve in ("wave_2026T1", "wave_mars_juin"):
        client.importer(f"U0601_{releve}.csv")
    page = client.get("/?mois=2026-05").text
    assert "Vos 6 derniers mois" in page and page.count('<li><a href="/?mois=') == 6
    assert '<a href="/?mois=2026-05" aria-current="true"' in page
    # La liste propose tous les mois, et le mois affiché y est sélectionné.
    assert '<option value="2026-05" selected>Mai 2026</option>' in page
    assert '<option value="2026-01" >Janvier 2026</option>' in page


def test_le_pourquoi_suit_la_situation_de_la_personne():
    mois = pd.period_range("2026-02", "2026-06", freq="M")

    def raison(montants, plafond, cible="2026-07"):
        depenses = pd.DataFrame(0, index=DEPENSES, columns=mois)
        depenses.loc["TRANSP"] = montants
        cible = pd.Period(cible)
        risque = {"categorie": "TRANSP", "plafond": plafond,
                  "montant": services.prevoir(depenses, cible)["TRANSP"]}
        assert risque["montant"] > plafond
        return services.expliquer(depenses, risque, cible)

    toujours = raison([30_000] * 5, 20_000)
    assert toujours["habitude"] and len(toujours["mois_au_dessus"]) == 5 and not toujours["trop_bas"]
    parfois = raison([10_000, 30_000, 10_000, 30_000, 30_000], 20_000)
    assert [m.month for m in parfois["mois_au_dessus"]] == [3, 5, 6]
    assert raison([30_000] * 5, 200)["trop_bas"]
    # En août, le transport coûte plus cher : seul ce mois-là fait dépasser.
    saison = raison([20_000] * 5, 25_000, cible="2026-08")
    assert not saison["habitude"] and saison["hausse_saison"] > 30 and not saison["mois_au_dessus"]


def test_le_pourquoi_est_ecrit_en_mots(nouveau_client):
    client = nouveau_client("awa@test.sn")
    client.importer("U0601_wave_mars_juin.csv")
    assert "Que faire ?" not in client.get("/prevision").text
    client.post("/plafonds", "/prevision", categorie="ALIM", montant="100")
    page = client.get("/prevision").text
    assert "Que faire ?" in page and "très bas par rapport à vos habitudes" in page
