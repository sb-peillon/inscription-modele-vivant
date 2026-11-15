# Serveur d'Inscription Modèle Vivant

Serveur Web d'inscription aux ateliers modèle vivant, avec gestion de file d'attente.  
La GUI peut être avec FastAPI et Flet (ASGI). Sinon Flask (WSGI). Django's too heavy for that  
Pour des raisons de souplesse et d'interactivité, FastAPI/Flet a été retenu.
L'accès à la base SQLlite se fait par SQLAlchemy  

## Features

Tables SQL:
* users (données personnelles des inscrits)
* sessions (date, type de session d'atelier, et nombre max de candidats)
* registrations (inscrition d'un user à une session)

Les utilisateurs sont identifiés par leur email, ce qui permet de préremplir automatiquement le formulaire pour un utilisateur déjà connu. L'interface est mise à jour en temps réel pour tous les utilisateurs connectés.  
L'interface affiche les sessions à venir uniquement, mais les infos des sessions passées sont conservées en base de données.

Le mode administrateur permet de lire les infos personnelles des utilisateurs (autrement cachées), de supprimer des utilisateurs qui se désistent afin de gérer la liste d'attente, et gérer ou modifier des sessions d'atelier.  

## Author

* **Stephane Peillon** - [@votre_github](https://github.com)


## Extension Continue pour accès IA
Ouvrir le ficheir `config.yaml` avec l'engrenage de la fenêtre Continue  
Obtenir une clé API <https://aistudio.google.com>  
ou <https://openrouter.ai/activity>


## Create environnement
```
python -m venv .venv
source .venv/bin/activate
```

**Installation des dépendances :**
```bash
pip install -r requirements.txt
```

## Configuration

Environment variables, in file `.env`at root project location
```bash
API_KEY="my-secret-api-key"
ADMIN_PASSWORD="my-admin-passwd"
```
If either admin password is defined, API_KEY can also be used as admin password (to never disclose)

## Start server
```bash
.venv/bin/uvicorn main:app --reload --port 8000
.venv/bin/uvicorn main:app --reload --port 8000 --host 192.168.10.89
```

## Connect Web browser
Interface Web Flet (GUI) : <http://127.0.0.1:8000/>  
Documentation OpenAPI (Swagger) : <http://127.0.0.1:8000/docs>


## Database

On utilise 3 tables SQL:
```SQL
CREATE TABLE users (
	id INTEGER NOT NULL, 
	nom VARCHAR NOT NULL, 
	prenom VARCHAR NOT NULL, 
	email VARCHAR NOT NULL, # aussi une clé en cas d'homonymes
	telephone VARCHAR, 
	created_at DATETIME, 
	PRIMARY KEY (id)
);

CREATE TABLE sessions (
	id INTEGER NOT NULL, 
	atelier VARCHAR NOT NULL, # pose courte, pose longue, portrait
	date DATETIME, # date de la scéance
	capacity INTEGER NOT NULL, # nombre max de participants avant liste d'attente
	created_at DATETIME, 
	PRIMARY KEY (id)
);

CREATE TABLE registrations (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	session_id INTEGER NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id)
);
```

# Outstanding Work
1. REST API Endpoint Parity for Duplicate Detection:
	* While `gui.py` blocks duplicate submissions, /api/registrations in `main.py` should be updated to return an HTTP 400 Bad Request if crud.is_user_registered_to_session finds an existing record.
