#!/usr/bin/env python3

# Copyright 2026 Stéphane Peillon
# SPDX-License-Identifier: Apache-2.0

"""
Script d'importation des utilisateurs depuis un fichier CSV vers la table "users".

Règles de gestion :
- Si un utilisateur n'a aucun email, l'erreur est loguée sur stdout et la ligne est ignorée.
- Si un utilisateur a un email déjà existant (en base ou dans le CSV), l'erreur est loguée sur stdout et la ligne est ignorée.
- Les utilisateurs valides sont insérés dans la table "users".
"""

import argparse
import csv
import os
import sys
import unicodedata
from datetime import datetime, timezone
import logging
from typing import Dict, Optional, Set, Tuple

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from pathlib import Path

# Add project root directory to sys.path so src modules can be imported
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src import models
from src.crud import is_exempt_email
from src.database import Base, SQLALCHEMY_DATABASE_URL, SessionLocal, engine, enable_foreign_keys

# Configuration du logger pour écrire explicitement sur sys.stdout
logger = logging.getLogger("import_users")
logger.setLevel(logging.INFO)
# Éviter la duplication des handlers si réimporté
if not logger.handlers:
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_formatter = logging.Formatter("[%(levelname)s] %(message)s")
    stdout_handler.setFormatter(stdout_formatter)
    logger.addHandler(stdout_handler)


def normalize_header(name: str) -> str:
    """Normalise un nom de colonne (minuscules, sans accents, sans espaces ni tirets)."""
    if not name:
        return ""
    # Décomposer et retirer les accents
    nfkd = unicodedata.normalize("NFKD", name)
    without_accents = "".join(c for c in nfkd if not unicodedata.combining(c))
    # Nettoyer ponctuation / espaces
    cleaned = (
        without_accents.strip()
        .lower()
        .replace(" ", "")
        .replace("_", "")
        .replace("-", "")
    )
    return cleaned


def detect_columns(fieldnames: list[str]) -> Dict[str, str]:
    """
    Associe les champs attendus (prenom, nom, email, telephone)
    aux colonnes réelles présentes dans l'en-tête CSV.
    """
    mapping = {}
    candidates = {
        "prenom": ["prenom", "firstname", "first_name"],
        "nom": ["nom", "lastname", "last_name", "nomdefamille"],
        "email": ["email", "mail", "courriel", "adresseemail"],
        "telephone": ["telephone", "tel", "phone", "phonenumber", "portable"],
        "accepts_notifications": ["acceptsnotifications", "notifications", "notif"],
    }

    normalized_fields = {normalize_header(f): f for f in fieldnames if f}

    for key, aliases in candidates.items():
        for alias in aliases:
            norm_alias = normalize_header(alias)
            if norm_alias in normalized_fields:
                mapping[key] = normalized_fields[norm_alias]
                break

    return mapping


def get_existing_emails(db: Session) -> Set[str]:
    """Récupère l'ensemble des emails déjà existants dans la table users (en minuscules)."""
    rows = (
        db.query(models.User.email)
        .filter(models.User.email.isnot(None))
        .all()
    )
    return {r[0].strip().lower() for r in rows if r[0] and r[0].strip()}


def import_users_from_csv(
    csv_filepath: str,
    db: Session,
    dry_run: bool = False,
) -> Tuple[int, int, int]:
    """
    Importe les utilisateurs depuis un fichier CSV.

    Retourne un tuple :
        (total_lignes, total_importes, total_erreurs)
    """
    if not os.path.exists(csv_filepath):
        logger.error(f"Le fichier CSV '{csv_filepath}' n'existe pas.")
        return 0, 0, 1

    existing_emails = get_existing_emails(db)
    logger.info(
        f"Début de l'importation depuis '{csv_filepath}' "
        f"({len(existing_emails)} email(s) déjà présent(s) en base)."
    )

    total_rows = 0
    imported_count = 0
    error_count = 0

    with open(csv_filepath, mode="r", encoding="utf-8-sig", newline="") as f:
        # Essayer de détecter le délimiteur CSV
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
            dialect.delimiter = ","

        reader = csv.DictReader(f, dialect=dialect)
        if not reader.fieldnames:
            logger.error("Le fichier CSV est vide ou n'a pas d'en-tête.")
            return 0, 0, 1

        col_map = detect_columns(reader.fieldnames)
        if "email" not in col_map:
            logger.error(
                f"Impossible de trouver la colonne 'Email' dans l'en-tête: {reader.fieldnames}"
            )
            return 0, 0, 1

        for row_idx, row in enumerate(reader, start=2):  # start=2 car ligne 1 = en-tête
            total_rows += 1

            # Extraction et nettoyage des champs
            raw_prenom = row.get(col_map.get("prenom", ""), "") or ""
            raw_nom = row.get(col_map.get("nom", ""), "") or ""
            raw_email = row.get(col_map.get("email", ""), "") or ""
            raw_phone = row.get(col_map.get("telephone", ""), "") or ""

            prenom = raw_prenom.strip()
            nom = raw_nom.strip()
            email = raw_email.strip()
            phone = raw_phone.strip() or None

            user_desc = f"{prenom} {nom}".strip() or f"ligne {row_idx}"

            # Cas 1 : Aucun email fourni
            if not email:
                logger.error(
                    f"Ligne {row_idx}: Aucun email pour l'utilisateur '{user_desc}'. Utilisateur ignoré."
                )
                error_count += 1
                continue

            # Cas 2 : Email déjà existant (en base ou déjà vu dans ce CSV)
            email_lower = email.lower()
            if email_lower in existing_emails:
                logger.error(
                    f"Ligne {row_idx}: L'email '{email}' existe déjà en base pour '{user_desc}'. Utilisateur ignoré."
                )
                error_count += 1
                continue

            # Cas valide : création de l'utilisateur
            # Un email de domaine exemple désactive les notifications
            new_user = models.User(
                prenom=prenom,
                nom=nom,
                email=email,
                telephone=phone,
                accepts_notifications=not is_exempt_email(email),
                created_at=datetime.now(timezone.utc),
            )
            db.add(new_user)
            existing_emails.add(email_lower)
            imported_count += 1

    if dry_run:
        db.rollback()
        logger.info(
            f"[DRY-RUN] Simulation terminée. Aucun changement n'a été enregistré."
        )
    else:
        db.commit()
        logger.info("Modifications enregistrées en base de données.")

    logger.info(
        f"Résumé : {total_rows} ligne(s) analysée(s), "
        f"{imported_count} utilisateur(s) importé(s), "
        f"{error_count} erreur(s) (ignorés)."
    )
    return total_rows, imported_count, error_count


def main():
    parser = argparse.ArgumentParser(
        description="Importer des utilisateurs depuis un fichier CSV vers la table 'users'."
    )
    parser.add_argument(
        "csv_file",
        nargs="?",
        default="contacts_modele_vivant.csv",
        help="Chemin vers le fichier CSV (par défaut: contacts_modele_vivant.csv)",
    )
    parser.add_argument(
        "--file",
        "-f",
        dest="csv_file_opt",
        default=None,
        help="Chemin alternatif vers le fichier CSV.",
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
    csv_path = args.csv_file_opt or args.csv_file

    # Création du moteur et de la session
    if args.db_url:
        db_engine = create_engine(args.db_url)
        enable_foreign_keys(db_engine)
        models.Base.metadata.create_all(bind=db_engine)
        session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
        db = session_factory()
    else:
        models.Base.metadata.create_all(bind=engine)
        db = SessionLocal()

    try:
        total, imported, errors = import_users_from_csv(
            csv_filepath=csv_path,
            db=db,
            dry_run=args.dry_run,
        )
        # Code de sortie : 0 si au moins des lignes ont été traitées, 1 si erreur critique
    except Exception as e:
        logger.error(f"Une erreur inattendue est survenue: {e}")
        db.rollback()
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
