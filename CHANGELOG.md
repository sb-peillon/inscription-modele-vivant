# Journal des modifications (Changelog)

Les modifications notables du projet sont documentées dans ce fichier.

TODO:
Optimiser les envois de mails selon ceux déjà envoyés ou pas, ou ceux encore en attente, en particulier si annulation  
Faut-il contacter un user s'il passe de la liste d'attente à la liste principale (actuellement manuel pour contact humain)  

Lorsque le worker d'envoi de mails est lancé, l'appli ne s'arrête plus d'un simple ctrl-C (to check)?  

Exceptions à la déconnexion d'un client web desktop -> bug Flet 1.1.3 ?  
Android client deconnextion/reconnection issue. Workaround implemented.  
Hoping official fix in Flet 1.2  


Dans le fichier :  
`.venv/lib/python3.13/site-packages/flet_web/fastapi/flet_app.py`

Repèrer la méthode handle() et remplacer :

```python
await self.__receive_loop()
await send_loop_task
# disconnect this connection from a session
await app_manager.disconnect_session(
        self.__get_unique_session_id(self.__session.id),
        self.__session_timeout_seconds,
)
```

par :

```python
await self.__receive_loop()
try:
    await send_loop_task
except WebSocketDisconnect:
    logger.debug("WebSocket closed during send")
# disconnect this connection from a session
if self.__session:
    await app_manager.disconnect_session( 
        self.__get_unique_session_id(self.__session.id),
        self.__session_timeout_seconds,
    )
```

# v0.10.1 - 2026-12-17

### Added
* Store admin password in cache for the live session
* Set max session duration to 20 minutes

---

# v0.10.0 - 2026-12-16

### Changed
* AUTOINCREMENT for tables "users" and "sessions"  (existing database incompatibility)
* Max 100 registrations per session to avoid malicious flooding
* Compute height for each selected registration tab to avoid nested scrollbar

### Fixed
*  Display "no session" at start time instead of "loading sessions"

---

# v0.9.2 - 2026-12-15

### Added
* Email address ending with @example.com, @example.org or @example.net forces accepts_notifications=False
* PRAGMA foreign_keys = ON for SQLite

### Changed
* Sessions in dropdown lists and registration tabs are displayed by increasing order of date
* Automatic selection of the session for registration if a single one exists

---

# v0.9.1 - 2026-12-14

### Added
* Add "paid" field in update_user.py command-line tool
* Time penalty if wrong password (anti brute-force)
* Splash screen with photo of the Atelier

### Changed
* Security: Constant-time password check
* Max length (MAX_STRING_LENGTH) for user entry fields (nom, prenom, email, telephone, atelier) in Flet widgets and Pydantic schemas
* Centralized all module-level constants in src/constants.py

---

# v0.9.0 - 2026-12-10

### Added
* SQL Annual Subscription table, with new subscription year set to 1st September

### Changed
* The Annual Subscription buttons now have 3 states

---

# v0.8.0 - 2026-12-09

### Added
* Added command-line script to update a user in database

### Changed
* Source files refactoring into folder 'src'

---

# v0.7.0 - 2026-12-09

### Added
* Added 'Cotisation annuelle' checkbox in Admin mode (no callback for now)
* CSV users importation script
* Send mail notifications when session deleted or modified (except Capacity change)

### Changed
* Export mail templates in a separate text file

---

# v0.6.1 - 2026-12-01

### Added
* 'noindex' in HTTP answers to disable web indexation by robots
* Automatic split of phone numbers 2 digits by 2 digits

### Fixed
* Meilleure robustesse au bug de déconnexion/reconnexion Android

---

# v0.6.0 - 2026-11-30

### Added
* Sélection automatique du nouvel onglet et défilement lorsqu'un administrateur crée une session d'atelier
* Sélection automatique de la bonne liste d'inscrits et défilement quand on s'enregistre à une session (inscription déjà existante ou pas)
* Heures de début et de fin de session: SQL TIME type

### Changed
* Refactoring complet du code de gui.py
* Inversion prénom et nom dans les tables pour cohérence avec formulaire
* Lors d'une suppression d'inscrit, affiche l'ordre dans la liste au lieu du user_id
* Changed SQL 'date DATETIME' to 'data DATE'
* L'envoi de mails de notification ne se fait que si les sessions correspondantes ne sont pas passées

### Fixed
* Workaround blocage GUI quand websocket déconnectée (mobile passe en veille) et qu'un email existant était saisi
* Bug DatePicker dans Docker qui doit paramétrer le fuseau horaire local avec TZ
* Possibilité de mettre à jour les noms, prénoms et téléphone d'un utilisateur existant
* 0 session bug

---

# v0.5.0 - 2026-11-25

### Added
* Switch to Flet v1.1.3 instead of very obsolete 0.19.0

### Changed
* Le bouton "Supprimer" a été changé en Icone pour tenir dans la largeur d'un écran de Mobile
* Pression longue nécessaire pou supprimer un inscrit

### Fixed
* Calendrier en français
* Switch automatique bouton session: Créer vs Mettre à jour

---

# v0.4.1 - 2026-11-23

### Fixed
* "Page is disconnected" issue

---

# v0.4.0 - 2026-11-23

### Added
* Notification par mail lorsque qu'une nouvelle session d'atelier est ajoutée  
* L'envoi de la notication se fait manuellement par un bouton en mode administrateur
* Migration automatique de la base SQL existante

---

# v0.3.3 - 2026-11-16

### Security
* Journalisation des requêtes REST API non authentifiées ou avec mauvaise clé d'API (`[REST_API]`) dans la console et dans `data/security.log`.
* Protection anti force-brute sur l'API REST : blocage automatique par adresse IP pendant 60 secondes après 3 tentatives infructueuses (HTTP 429 Too Many Requests avec en-tête `Retry-After`).
* Création du module centralisé `security.py` pour unifier les politiques d'authentification et les logs d'audit.

---

# v0.3.2 - 2026-11-16

### Added
* Docker container
* Journalisation (logs console et fichier `security.log`) des tentatives de connexion administrateur infructueuses

---

# v0.3.1 - 2026-11-15

### Added
* Protection anti force-brute sur l'accès administrateur : blocage temporaire d'une minute par adresse IP après 3 tentatives infructueuses consécutives avec notification du décompte restant.

### Security
* Suppression de la valeur par défaut pour API_KEY : la clé secrète doit être obligatoirement définie dans le fichier .env

---

# v0.3.0 - 2026-11-15

### Added
* Mode administrateur : remplacement du formulaire d'inscription par un formulaire de gestion des sessions (création, modification, suppression)
* Liste déroulante des sessions ordonnées de la plus récente à la plus ancienne avec item '<Nouvelle>' par défaut
* Saisie de la date d'atelier avec sélecteur calendrier (DatePicker)
* Boutons 'Ajouter/mettre à jour' et 'Supprimer' avec confirmation et avertissement d'effacement des inscrits
* Seulement les sessions non passées sont listées (date du jour à minuit), mais conservées en base

---

# v0.2.3 - 2026-11-14

### Added
* Real-time multi-client synchronization (PubSub)
* Mandatory selection of Atelier w/o default value

### Fixed
* Display local time in registration lists

---

# v0.2.2 - 2026-11-14

### Added
* Administrator mode (password read from email cell)
* email, phone and delete bouton available in admin mode
* Real-time multi-client synchronization (PubSub)

### Fixed
* Display for Android mobile
* Duplicated registration

---

## v0.2.1 - 2026-11-13

### Added
* Form autocompletion

### Fixed
* Masked mails and phones

---

## v0.2.0 - 2026-11-13

### Added
* Add waiting lists

### Fixed
* 3 SQL tables, one for users, sessions & registrations

---

## v0.1.0 - 2026-11-09

### Added
* Version initiale
* Single SQL table