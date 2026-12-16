# Serveur d'Inscription Ateliers Modèle Vivant
[![License](https://shields.io)](https://opensource.org)

Serveur Web d'inscription aux ateliers modèle vivant, avec gestion de file d'attente.  
La GUI est réalisée avec FastAPI et Flet/Flutter (ASGI) pour des raisons de souplesse et d'interactivité.  
Sinon Flask (WSGI) était une autre possibilité. Django's too heavy for that.  
L'accès à la base SQLlite se fait par SQLAlchemy  
Les notifications par email se font par SMTP via Brevo (alternatives: Brevo [fr], MailJet [fr] Resend [us]...)  
Attention la modification des données d'une session (nom, date, heure...) empile une nouvelle série de mails suite à la mise à jour  
Note: les adresses mails @example.com .org ou .net ne déclenchent pas de notification par mail.  


## Features

Tables SQL:
* users    (données personnelles des inscrits)
* sessions (type de session d'atelier, date, nombre max de candidats)
* subscriptions (cotisation annuelle débutant au 1er septembre)
* registrations (inscription d'un utilisateur à une session)
* notifications (envoi de mail pour informer des création/annulation de sessions)

Les utilisateurs sont identifiés par leur email, ce qui permet de préremplir automatiquement le formulaire pour un utilisateur déjà connu. L'interface est mise à jour en temps réel pour tous les utilisateurs connectés.  
L'interface affiche les sessions à venir uniquement, mais les infos des sessions passées ainsi que des cotisations annuelles sont conservées en base de données.

Le mode administrateur permet de lire les infos personnelles des utilisateurs (autrement cachées), de supprimer des utilisateurs qui se désistent afin de gérer la liste d'attente, ainsi que les cotisations annuelles. Il permet aussi de gérer, modifier ou notifier les sessions d'atelier.

L'interface GUI est dynamique et reflête toute modication extérieure en temps-réel.

<img src="data/app_modele_vivant_1.png" alt="Mode Utilisateur" width="400">  <img src="data/app_modele_vivant_2.png" alt="Mode Admin" width="500">

## Author

* **Stephane Peillon** - [github](https://github.com/sb-peillon/inscription-modele-vivant)

## Licence

Copyright © 2026 Stéphane Peillon.

Ce projet est distribué sous licence **Apache 2.0**. Vous êtes libre de l'utiliser, de le modifier et de le distribuer, y compris à des fins commerciales, conformément aux termes de cette licence.
[Apache 2.0](https://www.apache.org/licenses/)

Pour plus de détails, veuillez consulter les fichiers joints :  
* `LICENSE` : Le texte intégral de la licence Apache 2.0.
* `NOTICE` : Les attributions et licences des dépendances tierces utilisées (FastAPI, Flet, SQLAlchemy, etc.).

### Note sur le code généré par IA
Certaines parties de ce code ont été développées avec l'assistance d'outils d'intelligence artificielle. Le choix de la licence Apache 2.0 garantit à tous les utilisateurs une sécurité juridique accrue concernant les droits d'usage et de brevets associés à ces portions de code.

## Coding environment
Le projet a été réalisé avec l'IDE VSCodium et python 3.13  

### Continue extension for AI access
Ouvrir le fichier `config.yaml` avec l'engrenage de la fenêtre Continue  
Obtenir une clé API <https://openrouter.ai/activity>


## Create environment
```
python -m venv .venv
source .venv/bin/activate
```

**Installation des dépendances :**  
```bash
pip install -r requirements.txt
```

## Configuration

Environment variables (w/o quotes), in file `.env` at root project location
```bash
API_KEY=my-long-secret-api-key
ADMIN_PASSWORD=my-admin-passwd

SMTP_HOST=smtp-relay.brevo.com
SMTP_USER=user@smtp-brevo.com
SMTP_PASSWORD=xsmtpsib-passsword
SMTP_FROM=atelierblanc@gmail.com
SMTP_USE_SSL=False
SMTP_USE_TLS=True
SMTP_PORT=587
# pour Brevo
SMTP_UNSUBSCRIBE={{ unsubscribe }}
# pour Mailjet
#   SMTP_UNSUBSCRIBE=[[UNSUB_LINK_FR]]
# pour Resend
#   SMTP_UNSUBSCRIBE={{{RESEND_UNSUBSCRIBE_URL}}}
# site web du service
#   SMTP_UNSUBSCRIBE=https://monsite.fr/desabonnement

# APP_TIMEZONE=
APP_URL=mysite.hopto.org:8000
INSCRIPTION_EMAIL=inscription@atelierblanc.com
```
If either admin password is defined, API_KEY can also be used as admin password (to never disclose)

## Start server
```bash
# For dev:
.venv/bin/uvicorn src.main:app --reload --port 8000
# For runtime:
.venv/bin/uvicorn src.main:app --port 8000 --host 0.0.0.0
```

## Connect Web browser
Interface Web Flet (GUI) : <http://127.0.0.1:8000/>  
Documentation OpenAPI (Swagger) : <http://127.0.0.1:8000/docs>  
Json format: <http://127.0.0.1:8000/openapi.json>  

## Deployment with Docker
**Security reasons**
* Ne surtout pas copier le fichier .env dans l'image Docker, ni dans Git  
* Ne pas lancer Docker avec `sudo`, ni utiliser le port 80 dans Docker  
```dockerfile
# Delete intermediate images
docker image prune
# Build image
docker build --no-cache -t image-ateliers .
# Run container
docker run -d \
  --name serveur-fastapi \
  -p 8000:8000 \
  --restart unless-stopped \
  --env-file .env \
  -e TZ=Europe/Paris
  image-ateliers
# Check environment variables
docker ps
docker exec -it serveur-fastapi env
# Check Docker size
docker system df
# See logs with timestamps
docker logs -f -t serveur-fastapi
# Stop container
docker stop serveur-fastapi
# Restart container
docker start serveur-fastapi
# Delete container
docker rm -f serveur-fastapi
# Delete inactive images & containers
docker system prune -a
# Read back the updated SQL database
docker cp serveur-fastapi:/app/data/inscriptions.db ./inscriptions.db
# or more secure if app still running:
docker exec serveur-fastapi python -c "import sqlite3; src=sqlite3.connect('/app/data/inscriptions.db'); dst=sqlite3.connect('/tmp/inscriptions_backup.db'); src.backup(dst); dst.close(); src.close()" && docker cp serveur-fastapi:/tmp/inscriptions_backup.db ./inscriptions_backup.db
# Check integrity
sqlite3 ./inscriptions_backup.db "PRAGMA integrity_check;"
# Other better possibility for persistent storage of data (Docker Volume) and enhanced security
docker volume create volume-ateliers
docker volume inspect volume-ateliers
docker run -d \
  --name serveur-fastapi \
  -p 8000:8000 \
  --restart unless-stopped \
  --env-file .env \
  -e TZ=Europe/Paris \
  -v volume-ateliers:/app/data \
  image-ateliers
# For even more security, you can add:
  --cap-drop=ALL \
  --security-opt=no-new-privileges \
  --read-only \
# Interactive Shell
docker exec -it serveur-fastapi sh
# Who attacked me
curl ipinfo.io/$IP
whois $IP
mtr $IP
```

Pour un hébergeur PaaS (Render, Railway, Hugging Face...) :  
N'incluez pas le fichier .env. Allez simplement dans l'interface web de l'hébergeur, dans l'onglet "Environment Variables" (ou "Secrets"), et saisissez vos clés/valeurs une par une. L'hébergeur les injectera directement dans votre conteneur de manière sécurisée.

## Big Splash screen for  ***assets/icons/loading-animation.png***

In file `.venv/lib/python3.13/site-packages/flet_web/web/index.html`  
Patch with following content by the end:
```html
      #loading img {
        width: 400px;
        max-width: 100vw;
        max-height: 100vh;
        object-fit: contain;
      }
```

## Database

On utilise les tables SQL suivantes:
```SQL
PRAGMA foreign_keys=OFF;

CREATE TABLE users (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, 
	nom VARCHAR NOT NULL, 
	prenom VARCHAR NOT NULL, 
	email VARCHAR NOT NULL,                    -- clé unique d'identification en cas d'homonymes
	telephone VARCHAR, 
	accepts_notifications BOOLEAN DEFAULT '1', -- session notification by mail
	created_at DATETIME, 
);

CREATE TABLE sessions (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, 
	atelier VARCHAR NOT NULL,               -- pose courte, pose longue, portrait
	date DATE,                              -- date de la séance
	start_time TIME,                        -- heure de début
	end_time TIME,                          -- heure de fin
	capacity INTEGER NOT NULL,              -- nombre max de participants avant liste d'attente
	cancelled BOOLEAN DEFAULT '0' NOT NULL, -- session annulée/supprimée
	created_at DATETIME, 
);

CREATE TABLE registrations (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	session_id INTEGER NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id)
	FOREIGN KEY(user_id) REFERENCES users (id), 
	FOREIGN KEY(session_id) REFERENCES sessions (id)
);

CREATE TABLE notifications (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	session_id INTEGER NOT NULL, 
	action VARCHAR NOT NULL, -- {create, modify, delete}
	sent_at DATETIME,        -- date d'envoi de la notification/mail
	status VARCHAR NOT NULL, -- {pending, sent, delivered, rejected, failed}
	PRIMARY KEY (id)
	FOREIGN KEY(user_id) REFERENCES users (id), 
	FOREIGN KEY(session_id) REFERENCES sessions (id)
);

CREATE TABLE subscriptions (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	year VARCHAR NOT NULL,     -- année de cotisation. Exemple: "2026" pour l'année 2026-2027
	paid BOOLEAN,              -- False si non payé, None si personne déjà venue mais non payé, True si payé
	PRIMARY KEY (id)
	FOREIGN KEY(user_id) REFERENCES users (id)
);
```

# Outstanding Work
1. REST API Endpoint Parity for Duplicate Detection:
	* While `gui.py` blocks duplicate submissions, /api/registrations in `main.py` should be updated to return an HTTP 400 Bad Request if crud.is_user_registered_to_session finds an existing record.

2. HTTPS / TLS Deployment:
	* Production deployment requires reverse proxy configuration (e.g., Nginx, Caddy, or Traefik) providing SSL/TLS termination for secure HTTPS and WSS (WebSocket) transport.
