# ==============================================================================
# ÉTAPE 1 : Le "Builder" (Installation des dépendances et compilation)
# ==============================================================================
FROM python:3.13-slim AS builder

WORKDIR /app

# Variables d'environnement pour optimiser pip et Python lors du build
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Installation des outils de compilation requis pour certaines dépendances Python
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Copie et installation des dépendances dans un dossier isolé (/app/wheels)
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/app/wheels -r requirements.txt


# ==============================================================================
# ÉTAPE 2 : Le "Runner" (L'image finale ultra-légère pour la production)
# ==============================================================================
FROM python:3.13-slim AS runner

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# 1. On récupère UNIQUEMENT les bibliothèques Python compilées à l'étape précédente
COPY --from=builder /app/wheels /usr/local

# To display big Splash screen
COPY foobar index.htm[l] /usr/local/lib/python3.13/site-packages/flet_web/web/

# 2. Sécurité : Gestion des utilisateurs et création propre du dossier /app/data pour stockage base SQLite
RUN groupadd appgrp && useradd -m -g appgrp appuser && \
    mkdir -p /app/data && \
    chown -R appuser:appgrp /app && \
    chmod 750 /app/data

# 3. Copie du code source avec les permissions appropriées d'un seul coup
COPY --chown=appuser:appgrp . .

# 4. Bascule sur l'utilisateur non-privilégié
USER appuser

EXPOSE 8000

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
