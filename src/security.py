# Copyright 2026 Stéphane Peillon
# SPDX-License-Identifier: Apache-2.0

import time
import logging
import secrets
from pathlib import Path
from fastapi import Request

# Durée et seuil pour l'anti brute-force (administrateur & API REST)
MAX_FAILED_ATTEMPTS = 3
LOCKOUT_DURATION = 60  # pénalité de 60 secondes (1 minute)

# Dictionnaires de suivi des échecs par IP :
# { client_ip: {"failed_attempts": int, "locked_until": float} }
admin_login_attempts: dict[str, dict] = {}
api_login_attempts: dict[str, dict] = {}

# Configuration du fichier et du logger de sécurité
SECURITY_LOG_FILE = Path(__file__).resolve().parent.parent / "data" / "security.log"

security_logger = logging.getLogger("atelier_blanc.security")
security_logger.setLevel(logging.INFO)
if not security_logger.handlers:
    formatter = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    ch = logging.StreamHandler()
    ch.setFormatter(formatter)
    security_logger.addHandler(ch)
    try:
        fh = logging.FileHandler(SECURITY_LOG_FILE, encoding="utf-8")
        fh.setFormatter(formatter)
        security_logger.addHandler(fh)
    except Exception:
        pass


def get_client_ip(request: Request) -> str:
    """Extrait l'adresse IP cliente d'une requête FastAPI (compatible reverse-proxy)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"


def constant_time_compare(provided: str, expected: str) -> bool:
    """Compare deux valeurs en temps constant pour éviter l'attaque par timing.

    Les deux arguments sont encodés en UTF-8 afin de supporter
    des chaînes non-ASCII (secrets.compare_digest exige des ASCII pour str).
    Retourne False si un des deux arguments n'est pas une str.
    """
    if not isinstance(provided, str) or not isinstance(expected, str):
        return False
    return secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
