# 1. Utiliser une image Python officielle stable et légère
FROM python:3.13-slim

# 2. Définir le dossier de travail dans le conteneur
WORKDIR /app

# 3. Installer les dépendances système nécessaires (optionnel mais recommandé pour éviter les bugs)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# 4. Copier d'abord le fichier des dépendances pour optimiser le cache Docker
COPY requirements.txt .

# 5. Installer les bibliothèques Python nécessaires
RUN pip install --no-cache-dir -r requirements.txt

# 6. Copier tout le reste du code source du projet dans le conteneur
COPY . .

# 7. Exposer le port sur lequel l'application va écouter (8000 par défaut pour FastAPI)
#    7860 pour Hugging Face Spaces
EXPOSE 8000

# 8. Commande de lancement avec Uvicorn
# On utilise 0.0.0.0 pour que l'application soit accessible depuis l'extérieur du conteneur
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
