#!/usr/bin/env python3
# Script that adds or updates a user in the SQL database
# User removal is not recommended for history and databse integrity reasons
# Removal can be simulated by disabling mail notification

# user content is read from command line.
# only email is mandatory that is the unique key for a user. Other fields for a given email can be updated

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import create_engine, func
from sqlalchemy.orm import Session, sessionmaker

# Add project root directory to sys.path so src modules can be imported
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.gui import format_phone_number
from src import models
from src.database import SessionLocal, engine


def format_user(user: Optional[models.User]) -> str:
    """Format user attributes as a readable string for logging."""
    if user is None:
        return "None (utilisateur inexistant)"
    tel_str = repr(user.telephone) if user.telephone is not None else "None"
    return (
        f"ID: {user.id} | "
        f"Prénom: {repr(user.prenom)} | "
        f"Nom: {repr(user.nom)} | "
        f"Email: {repr(user.email)} | "
        f"Téléphone: {tel_str} | "
        f"Notifications: {user.accepts_notifications}"
    )


def parse_notifications_value(value: Optional[str]) -> Optional[bool]:
    """Parse string representation of boolean for notifications."""
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized in ("true", "1", "yes", "oui", "y"):
        return True
    if normalized in ("false", "0", "no", "non", "n"):
        return False
    raise ValueError(
        f"Valeur invalide pour les notifications : '{value}'. "
        "Utilisez true/false, 1/0, yes/no."
    )


def update_or_create_user(
    db: Session,
    email: str,
    nom: Optional[str] = None,
    prenom: Optional[str] = None,
    telephone: Optional[str] = None,
    telephone_provided: bool = False,
    accepts_notifications: Optional[bool] = None,
    dry_run: bool = False,
) -> models.User:
    """
    Add or update a user identified by their email address.
    Logs before and after content update on stdout.
    """
    clean_email = email.strip()

    # Look for existing user with case-insensitive email match
    user = (
        db.query(models.User)
        .filter(func.lower(models.User.email) == clean_email.lower())
        .first()
    )

    if user is not None:
        # User exists: capture content BEFORE update
        print(f"[INFO] Utilisateur trouvé en base (ID: {user.id}).")
        print(f"[BEFORE] {format_user(user)}")

        # Update only fields that were explicitly provided
        modified = False
        if nom is not None and user.nom != nom:
            user.nom = nom
            modified = True
        if prenom is not None and user.prenom != prenom:
            user.prenom = prenom
            modified = True
        if telephone_provided and user.telephone != telephone:
            user.telephone = format_phone_number(telephone)
            modified = True
        if (
            accepts_notifications is not None
            and user.accepts_notifications != accepts_notifications
        ):
            user.accepts_notifications = accepts_notifications
            modified = True

        if modified:
            if not dry_run:
                db.commit()
                db.refresh(user)
            print(f"[AFTER]  {format_user(user)}")
            if dry_run:
                print("[DRY-RUN] Simulation : mise à jour non enregistrée en base.")
            else:
                print(f"[SUCCESS] Utilisateur (ID: {user.id}) mis à jour avec succès.")
        else:
            print("[INFO] Aucune modification détectée (les valeurs fournies sont identiques aux valeurs existantes).")
            print(f"[AFTER]  {format_user(user)}")

    else:
        # User does not exist: log BEFORE as None, then create
        print(f"[INFO] Aucun utilisateur existant avec l'email '{clean_email}'. Création d'un nouvel utilisateur.")
        print(f"[BEFORE] {format_user(None)}")

        new_user = models.User(
            nom=nom if nom is not None else "",
            prenom=prenom if prenom is not None else "",
            email=clean_email,
            telephone=format_phone_number(telephone) if telephone_provided else None,
            accepts_notifications=(
                accepts_notifications if accepts_notifications is not None else True
            ),
            created_at=datetime.now(timezone.utc),
        )
        db.add(new_user)

        if not dry_run:
            db.commit()
            db.refresh(new_user)
            print(f"[AFTER]  {format_user(new_user)}")
            print(f"[SUCCESS] Nouvel utilisateur (ID: {new_user.id}) créé avec succès.")
        else:
            # Under dry-run, simulate attributes for logging
            new_user.id = "(nouveau)"
            print(f"[AFTER]  {format_user(new_user)}")
            print("[DRY-RUN] Simulation : création non enregistrée en base.")
            db.rollback()

        user = new_user

    return user


def main():
    parser = argparse.ArgumentParser(
        description="Ajouter ou mettre à jour un utilisateur dans la base de données SQL."
    )
    parser.add_argument(
        "email",
        nargs="?",
        default=None,
        help="Adresse email de l'utilisateur (clé unique obligatoire).",
    )
    parser.add_argument(
        "--email",
        "-e",
        dest="email_opt",
        default=None,
        help="Adresse email de l'utilisateur (optionnel si spécifié en argument positionnel).",
    )
    parser.add_argument(
        "--nom",
        "-n",
        "--lastname",
        dest="nom",
        default=None,
        help="Nom de famille de l'utilisateur.",
    )
    parser.add_argument(
        "--prenom",
        "-p",
        "--firstname",
        dest="prenom",
        default=None,
        help="Prénom de l'utilisateur.",
    )
    parser.add_argument(
        "--telephone",
        "-t",
        "--phone",
        "--tel",
        dest="telephone",
        default=None,
        help="Numéro de téléphone de l'utilisateur. Utiliser '' pour supprimer.",
    )
    parser.add_argument(
        "--notifications",
        "--notif",
        "--accepts-notifications",
        dest="notifications",
        default=None,
        help="Activer ou désactiver les notifications par email (true/false, 1/0, yes/no).",
    )
    parser.add_argument(
        "--enable-notifications",
        dest="enable_notif",
        action="store_true",
        default=False,
        help="Activer les notifications par email (équivalent à --notifications true).",
    )
    parser.add_argument(
        "--disable-notifications",
        dest="disable_notif",
        action="store_true",
        default=False,
        help="Désactiver les notifications par email (équivalent à --notifications false).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Exécute le script en simulation sans modifier la base de données.",
    )
    parser.add_argument(
        "--db-url",
        default=None,
        help="URL de la base de données SQLAlchemy (optionnel, par défaut celle de src/database.py)."
            " Exemple: sqlite:///data/toto.db",
    )

    args = parser.parse_args()

    # Determine email
    email = args.email_opt or args.email
    if not email or not email.strip():
        parser.error(
            "L'adresse email est obligatoire (clé unique). "
            "Exemple : python3 script/update_user.py user@example.com --prenom Jean --nom Dupont"
        )

    # Resolve notifications boolean
    if args.enable_notif and args.disable_notif:
        parser.error(
            "Impossible de spécifier à la fois --enable-notifications et --disable-notifications."
        )

    accepts_notifications: Optional[bool] = None
    if args.enable_notif:
        accepts_notifications = True
    elif args.disable_notif:
        accepts_notifications = False
    elif args.notifications is not None:
        try:
            accepts_notifications = parse_notifications_value(args.notifications)
        except ValueError as err:
            parser.error(str(err))

    # Resolve telephone: empty string means clear telephone (set to None)
    telephone: Optional[str] = None
    telephone_provided = False
    if args.telephone is not None:
        telephone_provided = True
        telephone = args.telephone.strip() or None

    nom: Optional[str] = None
    if args.nom is not None:
        nom = args.nom.strip()

    prenom: Optional[str] = None
    if args.prenom is not None:
        prenom = args.prenom.strip()

    # Database session setup
    if args.db_url:
        db_engine = create_engine(args.db_url)
        models.Base.metadata.create_all(bind=db_engine)
        session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
        db = session_factory()
    else:
        # Ensure database file path resolves properly regardless of current working directory
        db_file = PROJECT_ROOT / "data" / "inscriptions.db"
        if not Path("./data/inscriptions.db").exists() and db_file.exists():
            db_engine = create_engine(
                f"sqlite:///{db_file}", connect_args={"check_same_thread": False}
            )
            models.Base.metadata.create_all(bind=db_engine)
            session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
            db = session_factory()
        else:
            models.Base.metadata.create_all(bind=engine)
            db = SessionLocal()

    try:
        update_or_create_user(
            db=db,
            email=email,
            nom=nom,
            prenom=prenom,
            telephone=telephone,
            telephone_provided=telephone_provided,
            accepts_notifications=accepts_notifications,
            dry_run=args.dry_run,
        )
    except Exception as e:
        db.rollback()
        print(f"[ERROR] Une erreur est survenue : {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
