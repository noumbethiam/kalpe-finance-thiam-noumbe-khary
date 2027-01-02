"""Les tests tournent sur une base PostgreSQL séparée, recréée à chaque lancement."""
import os
import re
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from dotenv import load_dotenv

load_dotenv()
url = make_url(os.environ["DATABASE_URL"]).set(database="kalpe_test")
admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
with admin.connect() as connexion:
    connexion.execute(text("DROP DATABASE IF EXISTS kalpe_test WITH (FORCE)"))
    connexion.execute(text("CREATE DATABASE kalpe_test"))
os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
os.environ.setdefault("CLE_SECRETE", "cle-de-test")

from fastapi.testclient import TestClient  # noqa: E402

from app.base import Base, creer_tables, moteur  # noqa: E402
from app.main import app  # noqa: E402

RELEVES = Path(__file__).parent / "releves"
MOT_DE_PASSE = "mot-de-passe-de-test"


class Client:
    """Navigateur simulé : gère le jeton CSRF comme un vrai formulaire."""

    def __init__(self, http):
        self.http = http

    def get(self, url):
        return self.http.get(url, follow_redirects=False)

    def post(self, url, formulaire="/connexion", files=None, **champs):
        jeton = re.search(r'name="jeton" value="([^"]+)"', self.http.get(formulaire).text)[1]
        return self.http.post(url, data={"jeton": jeton, **champs}, files=files,
                              follow_redirects=False)

    def inscrire(self, email):
        assert self.post("/inscription", "/inscription", email=email,
                         mot_de_passe=MOT_DE_PASSE).status_code == 303
        return self

    def importer(self, contenu, nom="releve.csv"):
        if isinstance(contenu, str):
            contenu = (RELEVES / contenu).read_bytes()
        return self.post("/import", "/import", files={"fichiers": (nom, contenu)}).text


@pytest.fixture
def nouveau_client():
    creer_tables()
    clients = []

    def fabriquer(email=None):
        http = TestClient(app)
        clients.append(http)
        client = Client(http)
        return client.inscrire(email) if email else client

    yield fabriquer
    for http in clients:
        http.close()
    moteur.dispose()
    Base.metadata.drop_all(moteur)
