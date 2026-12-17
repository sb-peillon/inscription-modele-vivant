# Copyright 2026 Stéphane Peillon
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path

APP_VERSION = "0.10.1"

# Taille maximale (en caractères) des champs texte des entrées utilisateur
MAX_STRING_LENGTH = 48

# Anti brute-force (administrateur & API REST)
MAX_FAILED_ATTEMPTS = 3
LOCKOUT_DURATION = 60   # pénalité de 60 secondes (1 minute)
BAD_PASSWD_PENALTY = 1  # in seconds

# Chemins (valeurs dérivées de l'emplacement de ce fichier : src/)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SECURITY_LOG_FILE = PROJECT_ROOT / "data" / "security.log"
DB_PATH = PROJECT_ROOT / "data" / "inscriptions.db"
ASSETS_DIR = PROJECT_ROOT / "assets"

SESSION_TIMEOUT = 1200  # 20 minutes

# GUI
NEW_SESSION_KEY = "<Nouvelle>"
DEFAULT_SESSION_CAPACITY = "10"  # String
DEFAULT_WIDGET_HEIGHT = 55       # TextField height
MAX_REGISTRATIONS = 100          # Max number of registrations per session

# Date de début de l'année de cotisation (par défaut : 1er septembre)
# Paramétrable ici : tuple (mois, jour) ex: (9, 1), ou chaîne "09-01"
SUBSCRIPTION_START_DATE: tuple[int, int] = (9, 1)

# Domaines d'exemple : un email se terminant par l'un de ces domaines
# est considéré comme un utilisateur de test : il n'accepte pas les notifications.
NOTIFICATION_EXEMPT_EMAIL_SUFFIXES = ("@example.com", "@example.org", "@example.net")
