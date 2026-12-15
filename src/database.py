# Copyright 2026 Stéphane Peillon
# SPDX-License-Identifier: Apache-2.0

import os
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

from .constants import DB_PATH

SQLALCHEMY_DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}")

engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})


def _enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    """Active le mode de référentiel pour chaque connexion SQLite."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.close()


def enable_foreign_keys(db_engine):
    """
    Active la contrainte de clés étrangères sur les connexions SQLite.

    SQLite désactive par défaut le mode de référentiel (foreign keys).
    Sans cette pragma, les clés étrangères définies dans les modèles
    (par exemple ``Registration.user_id`` ou ``Registration.session_id``)
    ne seraient pas vérifiées. Ignoré pour les autres dialectes.
    """
    if db_engine.dialect.name != "sqlite":
        return db_engine
    event.listen(db_engine, "connect", _enable_sqlite_foreign_keys)
    return db_engine


enable_foreign_keys(engine)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
