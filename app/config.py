"""Réglages lus dans l'environnement (fichier .env en développement)."""
import os

from dotenv import load_dotenv

load_dotenv()


def _obligatoire(nom: str) -> str:
    valeur = os.getenv(nom)
    if not valeur:
        raise RuntimeError(f"Variable {nom} absente : copiez .env.example vers .env")
    return valeur


DATABASE_URL = _obligatoire("DATABASE_URL")
CLE_SECRETE = _obligatoire("CLE_SECRETE")
COOKIE_HTTPS = os.getenv("COOKIE_HTTPS", "non") == "oui"
TAILLE_MAX_IMPORT = 5 * 1024 * 1024
