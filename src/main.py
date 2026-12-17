# Copyright 2026 Stéphane Peillon
# SPDX-License-Identifier: Apache-2.0

import asyncio
import os
import time
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI, Depends, HTTPException, Security, Request, status
from fastapi.security import APIKeyHeader
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session
from typing import List, Optional

from . import models
from . import schemas
from . import crud
from .database import engine, get_db, SessionLocal
import flet.fastapi as flet_fastapi
from .gui import flet_main
from .constants import (
    ASSETS_DIR,
    SESSION_TIMEOUT,
    APP_VERSION,
    BAD_PASSWD_PENALTY,
    MAX_FAILED_ATTEMPTS,
    LOCKOUT_DURATION,
)
from .security import (
    security_logger,
    api_login_attempts,
    get_client_ip,
    constant_time_compare,
)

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

async def verify_api_key(request: Request, api_key: str = Security(api_key_header)):
    client_ip = get_client_ip(request)
    endpoint = f"{request.method} {request.url.path}"
    now = time.time()
    ip_data = api_login_attempts.get(client_ip, {"failed_attempts": 0, "locked_until": 0.0})

    # 1. Vérifier si l'adresse IP est actuellement bloquée
    if ip_data.get("locked_until", 0.0) > now:
        remaining_sec = int(ip_data["locked_until"] - now) + 1
        security_logger.warning(
            f"[REST_API] Requête REJETÉE (IP {client_ip} bloquée, {remaining_sec}s restantes) sur {endpoint}"
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Accès bloqué suite à des échecs répétés d'authentification (IP {client_ip}).",
            headers={"Retry-After": str(remaining_sec)},
        )

    # Réinitialisation si la période de blocage est expirée
    if ip_data.get("locked_until", 0.0) > 0 and ip_data["locked_until"] <= now:
        ip_data = {"failed_attempts": 0, "locked_until": 0.0}
        api_login_attempts[client_ip] = ip_data

    # 2. Clé manquante
    if not api_key:
        current_fails = ip_data.get("failed_attempts", 0) + 1
        if current_fails >= MAX_FAILED_ATTEMPTS:
            locked_until = now + LOCKOUT_DURATION
            api_login_attempts[client_ip] = {
                "failed_attempts": current_fails,
                "locked_until": locked_until,
            }
            security_logger.error(
                f"[REST_API] Requête non authentifiée depuis l'IP {client_ip} sur {endpoint} (tentative {current_fails}/{MAX_FAILED_ATTEMPTS}). "
                f"PÉNALITÉ ACTIVÉE : IP bloquée pendant {LOCKOUT_DURATION}s. (En-tête '{API_KEY_NAME}' absent)"
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Trop de tentatives non autorisées. IP bloquée.",
                headers={"Retry-After": str(LOCKOUT_DURATION)},
            )
        else:
            api_login_attempts[client_ip] = {
                "failed_attempts": current_fails,
                "locked_until": 0.0,
            }
            security_logger.warning(
                f"[REST_API] Requête non authentifiée depuis l'IP {client_ip} sur {endpoint} (tentative {current_fails}/{MAX_FAILED_ATTEMPTS}). "
                f"En-tête '{API_KEY_NAME}' absent."
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Clé d'API manquante. Renseignez l'en-tête 'X-API-Key'.",
                headers={"WWW-Authenticate": API_KEY_NAME},
            )

    # 3. Clé incorrecte
    if not constant_time_compare(api_key, API_KEY_VALUE):
        await asyncio.sleep(BAD_PASSWD_PENALTY)
        current_fails = ip_data.get("failed_attempts", 0) + 1
        if current_fails >= MAX_FAILED_ATTEMPTS:
            locked_until = now + LOCKOUT_DURATION
            api_login_attempts[client_ip] = {
                "failed_attempts": current_fails,
                "locked_until": locked_until,
            }
            security_logger.error(
                f"[REST_API] ÉCHEC authentification API depuis l'IP {client_ip} sur {endpoint} (tentative {current_fails}/{MAX_FAILED_ATTEMPTS}). "
                f"PÉNALITÉ ACTIVÉE : IP bloquée pendant {LOCKOUT_DURATION}s. Valeur essayée: '{api_key}'"
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Trop de tentatives d'authentification invalides. IP bloquée.",
                headers={"Retry-After": str(LOCKOUT_DURATION)},
            )
        else:
            api_login_attempts[client_ip] = {
                "failed_attempts": current_fails,
                "locked_until": 0.0,
            }
            security_logger.warning(
                f"[REST_API] ÉCHEC authentification API depuis l'IP {client_ip} sur {endpoint} (tentative {current_fails}/{MAX_FAILED_ATTEMPTS}). "
                f"Valeur essayée: '{api_key}'"
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Clé d'API invalide.",
                headers={"WWW-Authenticate": API_KEY_NAME},
            )

    # 4. Clé correcte : réinitialiser le compteur d'échecs
    if ip_data.get("failed_attempts", 0) > 0:
        api_login_attempts[client_ip] = {"failed_attempts": 0, "locked_until": 0.0}

    return api_key

# Création des tables dans la base SQLite au démarrage
models.Base.metadata.create_all(bind=engine)

# Migration automatique pour les colonnes manquantes dans la table users
def ensure_user_schema():
    inspector = inspect(engine)
    if "users" in inspector.get_table_names():
        columns = [c["name"] for c in inspector.get_columns("users")]
        if "accepts_notifications" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN accepts_notifications BOOLEAN DEFAULT 1"))

ensure_user_schema()

# Migration automatique pour les colonnes manquantes dans la table sessions
def ensure_session_schema():
    inspector = inspect(engine)
    if "sessions" in inspector.get_table_names():
        columns = [c["name"] for c in inspector.get_columns("sessions")]
        if "cancelled" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE sessions ADD COLUMN cancelled BOOLEAN DEFAULT 0"))

ensure_session_schema()

# Recréation de la table notifications si le champ action est absent (pas de rétrocompatibilité requise)
def ensure_notification_schema():
    inspector = inspect(engine)
    if "notifications" in inspector.get_table_names():
        columns = [c["name"] for c in inspector.get_columns("notifications")]
        if "action" not in columns:
            with engine.begin() as conn:
                conn.execute(text("DROP TABLE notifications"))
            models.Base.metadata.create_all(bind=engine)

ensure_notification_schema()

# Migration / création automatique de la table subscriptions
def ensure_subscription_schema():
    inspector = inspect(engine)
    if "subscriptions" not in inspector.get_table_names():
        models.Base.metadata.create_all(bind=engine)

ensure_subscription_schema()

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

@asynccontextmanager
async def lifespan(app: FastAPI):
    print(f"{app.title} - version {app.version}")
    await flet_fastapi.app_manager.start()
    yield
    await flet_fastapi.app_manager.shutdown()

app = FastAPI(
    title="API d'inscription aux Ateliers Modèle Vivant",
    description="API REST avec interface Web Flet intégrée.",
    version=APP_VERSION,
    lifespan=lifespan,
)
# app = FastAPI(debug=False, docs_url=None, redoc_url=None, openapi_url=None) # secure prod

@app.middleware("http")
async def add_noindex_header(request: Request, call_next):
    # Disable indexation by Web robots by always returning additional keys in headers
    response = await call_next(request)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response

# --- USERS ENDPOINTS ---
@app.get("/api/users", response_model=List[schemas.UserResponse], tags=["Users"], dependencies=[Depends(verify_api_key)])
def read_users(db: Session = Depends(get_db)):
    return crud.get_users(db)

@app.post("/api/users", response_model=schemas.UserResponse, tags=["Users"], dependencies=[Depends(verify_api_key)])
def create_user(user: schemas.UserCreate, db: Session = Depends(get_db)):
    return crud.create_user(db, user)

@app.get("/api/users/{user_id}", response_model=schemas.UserResponse, tags=["Users"], dependencies=[Depends(verify_api_key)])
def read_user(user_id: int, db: Session = Depends(get_db)):
    user = crud.get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur non trouvé")
    return user

@app.put("/api/users/{user_id}", response_model=schemas.UserResponse, tags=["Users"], dependencies=[Depends(verify_api_key)])
def update_user(user_id: int, user: schemas.UserUpdate, db: Session = Depends(get_db)):
    updated = crud.update_user(
        db,
        user_id=user_id,
        nom=user.nom,
        prenom=user.prenom,
        email=user.email,
        telephone=user.telephone,
        accepts_notifications=user.accepts_notifications,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Utilisateur non trouvé")
    return updated

@app.delete("/api/users/{user_id}", tags=["Users"], dependencies=[Depends(verify_api_key)])
def delete_user(user_id: int, db: Session = Depends(get_db)):
    success = crud.delete_user(db, user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Utilisateur non trouvé")
    return {"message": "Utilisateur supprimé avec succès"}

# --- SESSIONS ENDPOINTS ---
@app.get("/api/sessions", response_model=List[schemas.SessionResponse], tags=["Sessions"], dependencies=[Depends(verify_api_key)])
def read_sessions(db: Session = Depends(get_db)):
    return crud.get_sessions(db)

@app.post("/api/sessions", response_model=schemas.SessionResponse, tags=["Sessions"], dependencies=[Depends(verify_api_key)])
def create_session(session: schemas.SessionCreate, db: Session = Depends(get_db)):
    return crud.create_session(db, session)

@app.put("/api/sessions/{session_id}", response_model=schemas.SessionResponse, tags=["Sessions"], dependencies=[Depends(verify_api_key)])
def update_session(session_id: int, session: schemas.SessionUpdate, db: Session = Depends(get_db)):
    updated = crud.update_session(
        db,
        session_id,
        atelier=session.atelier,
        date=session.date,
        start_time=session.start_time,
        end_time=session.end_time,
        capacity=session.capacity,
        cancelled=session.cancelled,
    )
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

# --- NOTIFICATIONS ENDPOINTS ---
@app.get("/api/notifications", response_model=List[schemas.NotificationResponse], tags=["Notifications"], dependencies=[Depends(verify_api_key)])
def read_notifications(session_id: Optional[int] = None, db: Session = Depends(get_db)):
    if session_id is not None:
        return crud.get_notifications_by_session(db, session_id)
    return crud.get_notifications(db)

@app.post("/api/notifications", response_model=schemas.NotificationResponse, tags=["Notifications"], dependencies=[Depends(verify_api_key)])
def create_notification(notification: schemas.NotificationCreate, db: Session = Depends(get_db)):
    if not db.query(models.User).filter(models.User.id == notification.user_id).first():
        raise HTTPException(status_code=404, detail="Utilisateur non trouvé")
    if not db.query(models.Session).filter(models.Session.id == notification.session_id).first():
        raise HTTPException(status_code=404, detail="Session non trouvée")
    return crud.create_notification(db, notification)

@app.get("/api/notifications/{notification_id}", response_model=schemas.NotificationResponse, tags=["Notifications"], dependencies=[Depends(verify_api_key)])
def read_notification(notification_id: int, db: Session = Depends(get_db)):
    notification = crud.get_notification_by_id(db, notification_id)
    if not notification:
        raise HTTPException(status_code=404, detail="Notification non trouvée")
    return notification

@app.put("/api/notifications/{notification_id}", response_model=schemas.NotificationResponse, tags=["Notifications"], dependencies=[Depends(verify_api_key)])
def update_notification(notification_id: int, notification: schemas.NotificationUpdate, db: Session = Depends(get_db)):
    updated = crud.update_notification(db, notification_id, action=notification.action, status=notification.status, sent_at=notification.sent_at)
    if not updated:
        raise HTTPException(status_code=404, detail="Notification non trouvée")
    return updated

@app.delete("/api/notifications/{notification_id}", tags=["Notifications"], dependencies=[Depends(verify_api_key)])
def delete_notification(notification_id: int, db: Session = Depends(get_db)):
    success = crud.delete_notification(db, notification_id)
    if not success:
        raise HTTPException(status_code=404, detail="Notification non trouvée")
    return {"message": "Notification supprimée avec succès"}

# --- SUBSCRIPTIONS ENDPOINTS ---
@app.get("/api/subscriptions", response_model=List[schemas.SubscriptionResponse], tags=["Subscriptions"], dependencies=[Depends(verify_api_key)])
def read_subscriptions(user_id: Optional[int] = None, year: Optional[str] = None, db: Session = Depends(get_db)):
    if user_id is not None and year is not None:
        sub = crud.get_subscription(db, user_id, year)
        return [sub] if sub else []
    elif user_id is not None:
        return crud.get_subscriptions_by_user(db, user_id)
    elif year is not None:
        return crud.get_subscriptions_by_year(db, year)
    return crud.get_subscriptions(db)

@app.post("/api/subscriptions", response_model=schemas.SubscriptionResponse, tags=["Subscriptions"], dependencies=[Depends(verify_api_key)])
def create_or_update_subscription(sub: schemas.SubscriptionCreate, db: Session = Depends(get_db)):
    if not db.query(models.User).filter(models.User.id == sub.user_id).first():
        raise HTTPException(status_code=404, detail="Utilisateur non trouvé")
    return crud.set_subscription(db, user_id=sub.user_id, year=sub.year, paid=sub.paid)

@app.get("/api/subscriptions/{subscription_id}", response_model=schemas.SubscriptionResponse, tags=["Subscriptions"], dependencies=[Depends(verify_api_key)])
def read_subscription(subscription_id: int, db: Session = Depends(get_db)):
    sub = crud.get_subscription_by_id(db, subscription_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Cotisation non trouvée")
    return sub

@app.put("/api/subscriptions/{subscription_id}", response_model=schemas.SubscriptionResponse, tags=["Subscriptions"], dependencies=[Depends(verify_api_key)])
def update_subscription(subscription_id: int, sub_update: schemas.SubscriptionUpdate, db: Session = Depends(get_db)):
    sub = crud.get_subscription_by_id(db, subscription_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Cotisation non trouvée")
    sub.paid = sub_update.paid
    db.commit()
    db.refresh(sub)
    return sub

@app.delete("/api/subscriptions/{subscription_id}", tags=["Subscriptions"], dependencies=[Depends(verify_api_key)])
def delete_subscription(subscription_id: int, db: Session = Depends(get_db)):
    success = crud.delete_subscription(db, subscription_id)
    if not success:
        raise HTTPException(status_code=404, detail="Cotisation non trouvée")
    return {"message": "Cotisation supprimée avec succès"}

# Intégration de l'application GUI Flet sur la racine Web / avec les assets du dossier data
app.mount("/", flet_fastapi.app(
    flet_main,
    assets_dir=str(ASSETS_DIR),
    session_timeout_seconds=SESSION_TIMEOUT,
    # no_cdn=True  # requires text polices to be downloaded locally beforehand
))
