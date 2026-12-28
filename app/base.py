"""Connexion PostgreSQL et tables."""
from datetime import datetime

from sqlalchemy import (CheckConstraint, ForeignKey, Index, String, UniqueConstraint,
                        create_engine, func)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.config import DATABASE_URL

moteur = create_engine(DATABASE_URL, pool_pre_ping=True)
FabriqueSession = sessionmaker(moteur, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Utilisateur(Base):
    __tablename__ = "utilisateur"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    mot_de_passe: Mapped[str] = mapped_column(String(200))  # empreinte Argon2, jamais en clair
    cree_le: Mapped[datetime] = mapped_column(server_default=func.now())


class Categorie(Base):
    __tablename__ = "categorie"
    code: Mapped[str] = mapped_column(String(10), primary_key=True)
    libelle: Mapped[str] = mapped_column(String(60))
    type: Mapped[str] = mapped_column(String(10))  # depense, neutre ou revenu


class Transaction(Base):
    __tablename__ = "transaction"
    id: Mapped[int] = mapped_column(primary_key=True)
    utilisateur_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(20))
    empreinte: Mapped[str] = mapped_column(String(64))  # référence du relevé, ou hachage (banque)
    date: Mapped[datetime]
    libelle: Mapped[str] = mapped_column(String(300))
    cle: Mapped[str] = mapped_column(String(300))       # nom du commerce normalisé
    montant: Mapped[int]                                # francs CFA, toujours positif
    sens: Mapped[str] = mapped_column(String(6))
    type_operation: Mapped[str] = mapped_column(String(30), default="")
    categorie: Mapped[str] = mapped_column(ForeignKey("categorie.code"))
    confiance: Mapped[float]
    origine: Mapped[str] = mapped_column(String(10))    # modele, correction ou manuel
    __table_args__ = (
        UniqueConstraint("utilisateur_id", "source", "empreinte", name="uq_sans_doublon"),
        CheckConstraint("montant > 0", name="ck_montant_positif"),
        CheckConstraint("sens IN ('debit', 'credit')", name="ck_sens"),
        CheckConstraint("confiance BETWEEN 0 AND 1", name="ck_confiance"),
        Index("ix_transaction_utilisateur_date", "utilisateur_id", "date"),
    )


class Correction(Base):
    """Préférence d'un utilisateur pour un commerce. Passe avant le modèle."""
    __tablename__ = "correction"
    id: Mapped[int] = mapped_column(primary_key=True)
    utilisateur_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id", ondelete="CASCADE"))
    cle: Mapped[str] = mapped_column(String(300))
    categorie: Mapped[str] = mapped_column(ForeignKey("categorie.code"))
    modifiee_le: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
    __table_args__ = (UniqueConstraint("utilisateur_id", "cle", name="uq_correction_commerce"),)


class Plafond(Base):
    __tablename__ = "plafond"
    id: Mapped[int] = mapped_column(primary_key=True)
    utilisateur_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id", ondelete="CASCADE"))
    categorie: Mapped[str] = mapped_column(ForeignKey("categorie.code"))
    montant: Mapped[int]
    __table_args__ = (
        UniqueConstraint("utilisateur_id", "categorie", name="uq_plafond"),
        CheckConstraint("montant > 0", name="ck_plafond_positif"),
    )


CATEGORIES = [
    ("ALIM", "Alimentation", "depense"), ("RESTO", "Restauration", "depense"),
    ("TRANSP", "Transport", "depense"), ("LOGEM", "Logement", "depense"),
    ("FACTURE", "Eau et électricité", "depense"), ("TELECOM", "Téléphone et internet", "depense"),
    ("SANTE", "Santé", "depense"), ("EDUC", "Éducation et formation", "depense"),
    ("LOISIR", "Loisirs et abonnements", "depense"), ("HABILL", "Habillement et beauté", "depense"),
    ("FAMILLE", "Famille et cérémonies", "depense"), ("FRAIS", "Frais financiers", "depense"),
    ("EPARGNE", "Épargne et tontine", "neutre"), ("RETRAIT", "Retrait d'espèces", "neutre"),
    ("REVENU", "Revenus", "revenu"),
]
NOMS = {code: nom for code, nom, _ in CATEGORIES}


def creer_tables() -> None:
    Base.metadata.create_all(moteur)
    with FabriqueSession() as bdd:
        for code, libelle, genre in CATEGORIES:
            bdd.merge(Categorie(code=code, libelle=libelle, type=genre))
        bdd.commit()


def session_bdd():
    """Dépendance FastAPI : une session par requête, toujours refermée."""
    bdd: Session = FabriqueSession()
    try:
        yield bdd
    finally:
        bdd.close()
