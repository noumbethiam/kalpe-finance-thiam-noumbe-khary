"""Application web Kalpé Finance (FastAPI + gabarits Jinja)."""
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

import pandas as pd
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from app import services
from app.base import (CATEGORIES, NOMS, Plafond, Transaction, Utilisateur, creer_tables,
                      session_bdd)
from app.config import CLE_SECRETE, COOKIE_HTTPS, TAILLE_MAX_IMPORT
from app.releves import FormatInconnu
from ml.config import DEPENSES

DOSSIER = Path(__file__).parent
PAR_PAGE = 50
hacheur = PasswordHasher()
EMPREINTE_FACTICE = hacheur.hash("aucun compte")
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.",
        "nov.", "déc."]
MOIS_LONGS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
              "septembre", "octobre", "novembre", "décembre"]


@asynccontextmanager
async def demarrage(_app):
    creer_tables()
    services.charger_modele()
    yield


app = FastAPI(title="Kalpé Finance", lifespan=demarrage)
app.add_middleware(SessionMiddleware, secret_key=CLE_SECRETE, same_site="lax",
                   https_only=COOKIE_HTTPS, max_age=8 * 3600)
app.mount("/static", StaticFiles(directory=DOSSIER / "static"), name="static")
gabarits = Jinja2Templates(directory=DOSSIER / "templates")
gabarits.env.filters["fcfa"] = lambda n: f"{int(n):,}".replace(",", "\u00a0") + "\u00a0F"
gabarits.env.filters["mois"] = lambda p: f"{MOIS[p.month - 1]} {p.year}"
gabarits.env.filters["mois_long"] = lambda p: f"{MOIS_LONGS[p.month - 1]} {p.year}"
gabarits.env.globals["NOMS"] = NOMS


class NonConnecte(Exception):
    pass


@app.exception_handler(NonConnecte)
async def vers_connexion(_requete, _erreur):
    return RedirectResponse("/connexion", status_code=303)


# --- Sécurité -----------------------------------------------------------------

def utilisateur_connecte(requete: Request, bdd: Session = Depends(session_bdd)) -> Utilisateur:
    identifiant = requete.session.get("utilisateur_id")
    utilisateur = bdd.get(Utilisateur, identifiant) if identifiant else None
    if utilisateur is None:
        raise NonConnecte
    return utilisateur


def verifier_jeton(requete: Request, jeton: str = Form("")) -> None:
    """Protection CSRF : le formulaire doit renvoyer le jeton placé dans la session."""
    attendu = requete.session.get("jeton", "")
    if not attendu or not secrets.compare_digest(jeton.encode(), attendu.encode()):
        raise HTTPException(403, "Formulaire expiré : rechargez la page.")


def ma_transaction(identifiant: int, utilisateur: Utilisateur = Depends(utilisateur_connecte),
                   bdd: Session = Depends(session_bdd)) -> Transaction:
    """404 si la transaction n'existe pas OU appartient à quelqu'un d'autre."""
    transaction = bdd.scalar(select(Transaction).where(
        Transaction.id == identifiant, Transaction.utilisateur_id == utilisateur.id))
    if transaction is None:
        raise HTTPException(404, "Transaction introuvable")
    return transaction


def page(requete: Request, nom: str, statut: int = 200, **contexte):
    requete.session.setdefault("jeton", secrets.token_urlsafe(32))
    contexte |= {"jeton": requete.session["jeton"], "message": requete.session.pop("message", None),
                 "connecte": "utilisateur_id" in requete.session}
    return gabarits.TemplateResponse(requete, nom, contexte, status_code=statut)


def ouvrir_session(requete: Request, utilisateur: Utilisateur):
    requete.session.clear()
    requete.session["utilisateur_id"] = utilisateur.id
    return RedirectResponse("/", status_code=303)


# --- Comptes (EF1) ------------------------------------------------------------

@app.get("/inscription")
def formulaire_inscription(requete: Request):
    return page(requete, "compte.html", mode="inscription")


@app.post("/inscription", dependencies=[Depends(verifier_jeton)])
def inscription(requete: Request, email: str = Form(""), mot_de_passe: str = Form(""),
                bdd: Session = Depends(session_bdd)):
    email, erreur = email.strip().lower(), None
    if "@" not in email[1:-1] or len(email) > 254:
        erreur = "Adresse e-mail invalide."
    elif not 8 <= len(mot_de_passe) <= 128:
        erreur = "Le mot de passe doit compter entre 8 et 128 caractères."
    else:
        utilisateur = Utilisateur(email=email, mot_de_passe=hacheur.hash(mot_de_passe))
        bdd.add(utilisateur)
        try:
            bdd.commit()
            return ouvrir_session(requete, utilisateur)
        except IntegrityError:
            bdd.rollback()
            erreur = "Cette adresse est déjà utilisée."
    return page(requete, "compte.html", 400, mode="inscription", erreur=erreur, email=email)


@app.get("/connexion")
def formulaire_connexion(requete: Request):
    return page(requete, "compte.html", mode="connexion")


@app.post("/connexion", dependencies=[Depends(verifier_jeton)])
def connexion(requete: Request, email: str = Form(""), mot_de_passe: str = Form(""),
              bdd: Session = Depends(session_bdd)):
    utilisateur = bdd.scalar(select(Utilisateur).where(
        Utilisateur.email == email.strip().lower()))
    try:
        # Même calcul si le compte n'existe pas : le temps de réponse ne révèle rien.
        hacheur.verify(utilisateur.mot_de_passe if utilisateur else EMPREINTE_FACTICE, mot_de_passe)
        if utilisateur:
            return ouvrir_session(requete, utilisateur)
    except Argon2Error:
        pass
    return page(requete, "compte.html", 401, mode="connexion", email=email,
                erreur="Adresse ou mot de passe incorrect.")


@app.post("/deconnexion", dependencies=[Depends(verifier_jeton)])
def deconnexion(requete: Request):
    requete.session.clear()
    return RedirectResponse("/connexion", status_code=303)


# --- Accueil, détail, prévision, plafonds (EF7, EF8) ----------------------------

def _periode(texte: str, defaut: pd.Period) -> pd.Period:
    try:
        return pd.Period(texte, freq="M") if texte else defaut
    except ValueError:
        return defaut


@app.get("/")
def accueil(requete: Request, mois: str = "",
            utilisateur: Utilisateur = Depends(utilisateur_connecte),
            bdd: Session = Depends(session_bdd)):
    """Un seul mois à la fois : le total, puis l'état de chaque budget."""
    depenses = services.tableau_depenses(bdd, utilisateur.id)
    if depenses.shape[1] == 0:
        return page(requete, "accueil.html", vide=True)
    premier, dernier = depenses.columns[0], depenses.columns[-1]
    choisi = min(max(_periode(mois, dernier), premier), dernier)
    plafonds = services.plafonds_de(bdd, utilisateur.id)
    prevision = services.prevoir(depenses, dernier + 1)
    return page(requete, "accueil.html", vide=False, choisi=choisi, dernier=dernier,
                precedent=choisi - 1 if choisi > premier else None,
                suivant=choisi + 1 if choisi < dernier else None,
                total=int(depenses[choisi].sum()), derniers_mois=depenses.sum().tail(6),
                tous_les_mois=list(depenses.columns)[::-1],
                budgets=services.etat_budgets(depenses[choisi], plafonds),
                risques=[a for a in services.alertes(depenses, plafonds, prevision)
                         if a["niveau"] == "risque"])


@app.get("/detail")
def detail_depenses(requete: Request, du: str = "", au: str = "",
                    utilisateur: Utilisateur = Depends(utilisateur_connecte),
                    bdd: Session = Depends(session_bdd)):
    """Graphiques et tableau, filtrés par période."""
    depenses = services.tableau_depenses(bdd, utilisateur.id)
    if depenses.shape[1] == 0:
        return RedirectResponse("/", status_code=303)
    mois = list(depenses.columns)
    debut, fin = sorted((_periode(du, mois[0]), _periode(au, mois[-1])))
    choix = depenses[[m for m in mois if debut <= m <= fin]]
    par_categorie = choix.sum(axis=1).sort_values(ascending=False)
    return page(requete, "detail.html", mois=mois, debut=debut, fin=fin, detail=choix,
                par_mois=choix.sum(), par_categorie=par_categorie[par_categorie > 0],
                total=int(choix.to_numpy().sum()))


@app.get("/prevision")
def page_prevision(requete: Request, budgets: str = "",
                   utilisateur: Utilisateur = Depends(utilisateur_connecte),
                   bdd: Session = Depends(session_bdd)):
    depenses = services.tableau_depenses(bdd, utilisateur.id)
    if depenses.shape[1] == 0:
        return page(requete, "prevision.html", vide=True)
    dernier = depenses.columns[-1]
    prevision = services.prevoir(depenses, dernier + 1)
    plafonds = services.plafonds_de(bdd, utilisateur.id)
    risques = [services.expliquer(depenses, a, dernier + 1)
               for a in services.alertes(depenses, plafonds, prevision) if a["niveau"] == "risque"]
    return page(requete, "prevision.html", vide=False, cible=dernier + 1, dernier=dernier, risques=risques,
                prevision=prevision, total=sum(prevision.values()), nb_mois=depenses.shape[1],
                depenses=depenses[dernier], plafonds=plafonds,
                ouvrir_budgets=bool(budgets))


@app.post("/plafonds", dependencies=[Depends(verifier_jeton)])
def fixer_plafond(requete: Request, categorie: str = Form(...), montant: str = Form(""),
                  utilisateur: Utilisateur = Depends(utilisateur_connecte),
                  bdd: Session = Depends(session_bdd)):
    chiffres = "".join(montant.split())
    if categorie not in DEPENSES or (chiffres and not (chiffres.isdecimal()
                                                       and int(chiffres) < 2_000_000_000)):
        raise HTTPException(400, "Budget invalide : saisissez un nombre entier de francs.")
    if chiffres and int(chiffres) > 0:
        bdd.execute(insert(Plafond).values(utilisateur_id=utilisateur.id, categorie=categorie,
                                           montant=int(chiffres))
                    .on_conflict_do_update(constraint="uq_plafond",
                                           set_={"montant": int(chiffres)}))
    else:   # champ vidé : plus de plafond
        bdd.execute(delete(Plafond).where(Plafond.utilisateur_id == utilisateur.id,
                                          Plafond.categorie == categorie))
    bdd.commit()
    requete.session["message"] = f"Budget mis à jour : {NOMS[categorie]}."
    return RedirectResponse("/prevision?budgets=1#budgets", status_code=303)


# --- Import (EF3, EF4, EF5) -----------------------------------------------------

@app.get("/import")
def formulaire_import(requete: Request, _u: Utilisateur = Depends(utilisateur_connecte)):
    return page(requete, "import.html")


@app.post("/import", dependencies=[Depends(verifier_jeton)])
def importer(requete: Request, fichiers: list[UploadFile],
             utilisateur: Utilisateur = Depends(utilisateur_connecte),
             bdd: Session = Depends(session_bdd)):
    bilans = []
    for fichier in fichiers:
        octets = fichier.file.read(TAILLE_MAX_IMPORT + 1)
        bilan = {"nom": fichier.filename}
        try:
            if len(octets) > TAILLE_MAX_IMPORT:
                raise FormatInconnu("Fichier trop volumineux (5 Mo au maximum).")
            bilan |= services.importer(bdd, utilisateur.id, octets)
        except FormatInconnu as erreur:
            bilan["erreur"] = str(erreur)
        bilans.append(bilan)
    return page(requete, "import.html", bilans=bilans)


# --- Transactions et corrections (EF2, EF5, EF6) ----------------------------------

@app.get("/transactions")
def liste(requete: Request, p: int = 1, categorie: str = "", q: str = "",
          utilisateur: Utilisateur = Depends(utilisateur_connecte),
          bdd: Session = Depends(session_bdd)):
    conditions = [Transaction.utilisateur_id == utilisateur.id]
    if categorie in NOMS:
        conditions.append(Transaction.categorie == categorie)
    if q.strip():
        conditions.append(or_(Transaction.libelle.icontains(q.strip(), autoescape=True),
                              Transaction.cle.in_(services.cles_proches(bdd, utilisateur.id, q))))
    nombre = bdd.scalar(select(func.count()).select_from(Transaction).where(*conditions))
    pages = max(1, -(-nombre // PAR_PAGE))
    p = min(max(1, p), pages)
    lignes = bdd.scalars(select(Transaction).where(*conditions)
                         .order_by(Transaction.date.desc(), Transaction.id.desc())
                         .limit(PAR_PAGE).offset((p - 1) * PAR_PAGE)).all()
    return page(requete, "transactions.html", lignes=lignes, nombre=nombre, p=p, pages=pages,
                categorie=categorie, q=q, categories=CATEGORIES,
                commerces=services.commerces_frequents(bdd, utilisateur.id))


@app.get("/transactions/{identifiant}")
def detail(requete: Request, transaction: Transaction = Depends(ma_transaction)):
    return page(requete, "transaction.html", t=transaction, categories=CATEGORIES)


@app.post("/transactions/{identifiant}/categorie", dependencies=[Depends(verifier_jeton)])
def corriger(requete: Request, categorie: str = Form(...),
             p: int = Form(1), q: str = Form(""), filtre: str = Form(""),
             transaction: Transaction = Depends(ma_transaction),
             bdd: Session = Depends(session_bdd)):
    """p, q et filtre ramènent l'utilisateur à l'endroit de la liste où il se trouvait."""
    if categorie not in NOMS:
        raise HTTPException(400, "Catégorie inconnue")
    autres = services.corriger(bdd, transaction, categorie)
    accord = "s" if autres > 1 else ""
    suite = f" {autres} autre{accord} opération{accord} de ce commerce corrigée{accord} aussi." if autres else ""
    requete.session["message"] = f"Retenu : {transaction.libelle} ira dans {NOMS[categorie]}.{suite}"
    return RedirectResponse(
        "/transactions?" + urlencode({"p": p, "q": q, "categorie": filtre}), status_code=303)


# --- API JSON ---------------------------------------------------------------------

@app.get("/api/transactions/{identifiant}")
def api_transaction(t: Transaction = Depends(ma_transaction)):
    return {"id": t.id, "date": t.date, "source": t.source, "libelle": t.libelle,
            "montant": t.montant, "sens": t.sens, "categorie": t.categorie,
            "confiance": t.confiance, "origine": t.origine}


@app.get("/api/prevision")
def api_prevision(utilisateur: Utilisateur = Depends(utilisateur_connecte),
                  bdd: Session = Depends(session_bdd)):
    depenses = services.tableau_depenses(bdd, utilisateur.id)
    if depenses.shape[1] == 0:
        return {"mois": None, "categories": {}, "total": 0}
    cible = depenses.columns[-1] + 1
    prevision = services.prevoir(depenses, cible)
    return {"mois": str(cible), "categories": prevision, "total": sum(prevision.values())}
