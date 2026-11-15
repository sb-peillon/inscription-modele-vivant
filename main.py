import os
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session
from typing import List

import models
import schemas
import crud
from database import engine, get_db, SessionLocal
import flet_fastapi
from gui import flet_main

# Chargement du fichier .env
load_dotenv()

# Clé d'API configurée via variable d'environnement (obligatoire dans .env)
API_KEY_NAME = "X-API-Key"
API_KEY_VALUE = os.getenv("API_KEY")

if not API_KEY_VALUE:
    raise RuntimeError(
        "Sécurité : la variable d'environnement 'API_KEY' n'est pas définie dans .env. "
        "Veuillez configurer une clé secrète dans le fichier .env pour démarrer l'application."
    )

api_key_header = APIKeyHeader(name=API_KEY_NAME, auto_error=False)

async def verify_api_key(api_key: str = Security(api_key_header)):
    if not api_key or api_key != API_KEY_VALUE:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Clé d'API manquante ou invalide. Renseignez l'en-tête 'X-API-Key'.",
            headers={"WWW-Authenticate": API_KEY_NAME},
        )
    return api_key

# Chemin absolu vers le dossier des assets
ASSETS_DIR = Path(__file__).resolve().parent / "data"

# Création des tables dans la base SQLite au démarrage
models.Base.metadata.create_all(bind=engine)

# Initialisation des sessions par défaut si la table est vide
def init_default_sessions():
    db = SessionLocal()
    try:
        if not crud.get_sessions(db):
            default_sessions = [
                schemas.SessionCreate(atelier="Pose courte", capacity=12),
                schemas.SessionCreate(atelier="Pose longue", capacity=10),
                schemas.SessionCreate(atelier="Portrait", capacity=8),
            ]
            for s in default_sessions:
                crud.create_session(db, s)
    finally:
        db.close()

init_default_sessions()

app = FastAPI(
    title="API d'inscription aux Ateliers Modèle Vivant",
    description="API REST avec interface web Flet intégrée.",
    version="0.3.1"
)
# app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None) # secure prod

# --- USERS ENDPOINTS ---
@app.get("/api/users", response_model=List[schemas.UserResponse], tags=["Users"], dependencies=[Depends(verify_api_key)])
def read_users(db: Session = Depends(get_db)):
    return crud.get_users(db)

@app.post("/api/users", response_model=schemas.UserResponse, tags=["Users"], dependencies=[Depends(verify_api_key)])
def create_user(user: schemas.UserCreate, db: Session = Depends(get_db)):
    return crud.create_user(db, user)

# --- SESSIONS ENDPOINTS ---
@app.get("/api/sessions", response_model=List[schemas.SessionResponse], tags=["Sessions"], dependencies=[Depends(verify_api_key)])
def read_sessions(db: Session = Depends(get_db)):
    return crud.get_sessions(db)

@app.post("/api/sessions", response_model=schemas.SessionResponse, tags=["Sessions"], dependencies=[Depends(verify_api_key)])
def create_session(session: schemas.SessionCreate, db: Session = Depends(get_db)):
    return crud.create_session(db, session)

@app.put("/api/sessions/{session_id}", response_model=schemas.SessionResponse, tags=["Sessions"], dependencies=[Depends(verify_api_key)])
def update_session(session_id: int, session: schemas.SessionUpdate, db: Session = Depends(get_db)):
    updated = crud.update_session(db, session_id, atelier=session.atelier, date=session.date, capacity=session.capacity)
    if not updated:
        raise HTTPException(status_code=404, detail="Session non trouvée")
    return updated

@app.delete("/api/sessions/{session_id}", tags=["Sessions"], dependencies=[Depends(verify_api_key)])
def delete_session(session_id: int, db: Session = Depends(get_db)):
    success = crud.delete_session(db, session_id)
    if not success:
        raise HTTPException(status_code=404, detail="Session non trouvée")
    return {"message": "Session supprimée avec succès"}

# --- REGISTRATIONS ENDPOINTS ---
@app.get("/api/registrations", response_model=List[schemas.RegistrationResponse], tags=["Registrations"], dependencies=[Depends(verify_api_key)])
def read_registrations(db: Session = Depends(get_db)):
    return crud.get_registrations(db)

@app.post("/api/registrations", response_model=schemas.RegistrationResponse, tags=["Registrations"], dependencies=[Depends(verify_api_key)])
def create_registration(data: schemas.UserRegistrationCreate, db: Session = Depends(get_db)):
    return crud.register_user_to_session(db, data)

@app.delete("/api/registrations/{registration_id}", tags=["Registrations"], dependencies=[Depends(verify_api_key)])
def delete_registration(registration_id: int, db: Session = Depends(get_db)):
    success = crud.delete_registration(db, registration_id)
    if not success:
        raise HTTPException(status_code=404, detail="Inscription non trouvée")
    return {"message": "Inscription supprimée avec succès"}

# Intégration de l'application GUI Flet sur la racine Web / avec les assets du dossier data
app.mount("/", flet_fastapi.app(flet_main, assets_dir=str(ASSETS_DIR)))
