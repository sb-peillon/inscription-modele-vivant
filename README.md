Serveur Web d'inscription aux ateliers modèle vivant
La GUI peut être avec Flet ou Django. Sinon Flask ou Streamlit?
L'accès à la base SQLlite se fait par SQLAlchemy


# Extension Continue pour accès IA
Ouvrir le ficheir config.yaml avec l'engrenage de la fenêtre Continue
Obtenir une cl& API https://aistudio.google.com
[REDACTED]
https://aistudio.google.com/api-keys


# création environnement
python -m venv .venv


# code generation
Hello, c'est un projet python uvicorn fastapi pour créer un serveur web afin de prendre les inscriptions d'utilisateurs et les stocker dans une petite base SQLlite. La GUI sera avec Flet et l'accès SQLlite avec SQLAlchemy

# start server
.venv/bin/uvicorn main:app --reload --port 8000

# connect Web browser
Interface Web Flet (GUI) : http://127.0.0.1:8000/
Documentation OpenAPI (Swagger) : http://127.0.0.1:8000/docs
