# Utiliser une image Python officielle stable et légère
FROM python:3.13-slim

# Définir le dossier de travail dans le conteneur
WORKDIR /app

# 1. CORRECTION : Installer d'abord les dépendances système en mode ROOT
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# 2. CORRECTION : Créer le groupe et l'utilisateur (sans chown ici car /app est encore vide)
RUN groupadd appgrp && useradd -m -g appgrp appuser

# 3. Copier le fichier des dépendances
COPY requirements.txt .

# 4. Installer les bibliothèques Python nécessaires
RUN pip install --no-cache-dir -r requirements.txt

# Copier le code ET appliquer les bons droits d'un coup (appuser:appgrp)
COPY --chown=appuser:appgrp . .

# Garantir les droits sur le répertoire SQLite
RUN chown -R appuser:appgrp /app/data && chmod 750 /app/data

# Basculer sur l'utilisateur non-privilégié APRÈS toutes les installations
USER appuser

# Variable recommandée pour éviter l'écriture de fichiers .pyc inutiles par Python
ENV PYTHONDONTWRITEBYTECODE=1
# Variable pour permettre le sortie des logs sans buffer
ENV PYTHONUNBUFFERED=1

# Exposer le port (8000 par défaut pour FastAPI / 7860 pour Hugging Face)
EXPOSE 8000

# Commande de lancement avec Uvicorn
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
