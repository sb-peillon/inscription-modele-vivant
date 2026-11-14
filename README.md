# Serveur d'Inscription Modèle Vivant

Serveur Web d'inscription aux ateliers modèle vivant  
La GUI peut être avec FastAPI et Flet (ASGI). Sinon Flask (WSGI). Django's too heavy for that  
L'accès à la base SQLlite se fait par SQLAlchemy  

## Author

* **Stephane Peillon** - [@votre_github](https://github.com)


## Extension Continue pour accès IA
Ouvrir le ficheir `config.yaml` avec l'engrenage de la fenêtre Continue  
Obtenir une clé API <https://aistudio.google.com>  
ou <https://openrouter.ai/activity>


## création environnement
```
python -m venv .venv
source .venv/bin/activate
```

**Installation des dépendances :**
```bash
pip install -r requirements.txt
```


## start server
```bash
.venv/bin/uvicorn main:app --reload --port 8000
.venv/bin/uvicorn main:app --reload --port 8000 --host 192.168.10.89
```

## connect Web browser
Interface Web Flet (GUI) : <http://127.0.0.1:8000/>  
Documentation OpenAPI (Swagger) : <http://127.0.0.1:8000/docs>


## code generation

On utilise 3 tables SQL:
```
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
