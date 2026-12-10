# Copyright 2026 Stéphane Peillon
# SPDX-License-Identifier: Apache-2.0

from sqlalchemy.orm import Session
from . import models
from . import schemas

# --- USERS ---
def get_users(db: Session):
    return db.query(models.User).order_by(models.User.id.asc()).all()

def get_user_by_id(db: Session, user_id: int):
    return db.query(models.User).filter(models.User.id == user_id).first()

def get_user_by_email(db: Session, email: str):
    return db.query(models.User).filter(models.User.email == email).first()

def get_user_by_name_and_email(db: Session, nom: str, prenom: str, email: str):
    return db.query(models.User).filter(
        models.User.nom == nom,
        models.User.prenom == prenom,
        models.User.email == email
    ).first()

def create_user(db: Session, user: schemas.UserCreate):
    db_user = models.User(
        nom=user.nom,
        prenom=user.prenom,
        email=user.email,
        telephone=user.telephone,
        accepts_notifications=user.accepts_notifications
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    return db_user

def get_or_create_user(db: Session, nom: str, prenom: str, email: str, telephone: str = None, accepts_notifications: bool = True):
    # Met à jour les paramètres autres que l'email si différents

    # On cherche par email uniquement
    db_user = get_user_by_email(db, email)
    if not db_user:
        db_user = models.User(
            nom=nom,
            prenom=prenom,
            email=email,
            telephone=telephone,
            accepts_notifications=accepts_notifications if accepts_notifications is not None else True
        )
        db.add(db_user)
        db.commit()
        db.refresh(db_user)

    else:
        updated = False

        # Met à jour prénom et nom si différents
        if prenom and db_user.prenom != prenom:
            db_user.prenom = prenom
            updated = True
        if nom and db_user.nom != nom:
            db_user.nom = nom
            updated = True

        # Met à jour le téléphone s'il a été renseigné
        if telephone and db_user.telephone != telephone:
            db_user.telephone = telephone
            updated = True
        if accepts_notifications is not None and db_user.accepts_notifications != accepts_notifications:
            db_user.accepts_notifications = accepts_notifications
            updated = True
        if updated:
            db.commit()
            db.refresh(db_user)
    return db_user

def update_user(
    db: Session,
    user_id: int,
    nom: str = None,
    prenom: str = None,
    email: str = None,
    telephone: str = None,
    accepts_notifications: bool = None
):
    db_user = get_user_by_id(db, user_id)
    if not db_user:
        return None
    if nom is not None:
        db_user.nom = nom
    if prenom is not None:
        db_user.prenom = prenom
    if email is not None:
        db_user.email = email
    if telephone is not None:
        db_user.telephone = telephone
    if accepts_notifications is not None:
        db_user.accepts_notifications = accepts_notifications
    db.commit()
    db.refresh(db_user)
    return db_user

def delete_user(db: Session, user_id: int):
    db_user = get_user_by_id(db, user_id)
    if not db_user:
        return False
    db.delete(db_user)
    db.commit()
    return True

# --- SESSIONS ---
def get_sessions(db: Session):
    return db.query(models.Session).order_by(models.Session.id.asc()).all()

def get_session_by_id(db: Session, session_id: int):
    return db.query(models.Session).filter(models.Session.id == session_id).first()

def create_session(db: Session, session: schemas.SessionCreate):
    db_session = models.Session(
        atelier=session.atelier,
        date=session.date,
        start_time=session.start_time,
        end_time=session.end_time,
        capacity=session.capacity,
        cancelled=session.cancelled
    )
    db.add(db_session)
    db.commit()
    db.refresh(db_session)
    return db_session

def update_session(db: Session, session_id: int, atelier: str = None, date = None, start_time = None, end_time = None, capacity: int = None, cancelled: bool = None):
    db_session = get_session_by_id(db, session_id)
    if not db_session:
        return None
    if atelier is not None:
        db_session.atelier = atelier
    db_session.date = date
    db_session.start_time = start_time
    db_session.end_time = end_time
    if capacity is not None:
        db_session.capacity = capacity
    if cancelled is not None:
        db_session.cancelled = cancelled
    db.commit()
    db.refresh(db_session)
    return db_session

def delete_session(db: Session, session_id: int):
    db_session = get_session_by_id(db, session_id)
    if not db_session:
        return False
    db_session.cancelled = True
    db.commit()
    return True

# --- REGISTRATIONS ---
def get_registrations(db: Session):
    return db.query(models.Registration).order_by(models.Registration.id.asc()).all()

def get_registrations_by_session(db: Session, session_id: int):
    return db.query(models.Registration).filter(models.Registration.session_id == session_id).order_by(models.Registration.id.asc()).all()

def create_registration(db: Session, registration: schemas.RegistrationCreate):
    db_item = models.Registration(
        user_id=registration.user_id,
        session_id=registration.session_id
    )
    db.add(db_item)
    db.commit()
    db.refresh(db_item)
    return db_item

def is_user_registered_to_session(db: Session, email: str, session_id: int):
    user = get_user_by_email(db, email)
    if not user:
        return None
    return db.query(models.Registration).filter(
        models.Registration.user_id == user.id,
        models.Registration.session_id == session_id
    ).first()

def register_user_to_session(db: Session, data: schemas.UserRegistrationCreate):
    # Met à jour prenom, nom, téléphone si différents de ceux associés à l'email
    user = get_or_create_user(
        db,
        nom=data.nom,
        prenom=data.prenom,
        email=data.email,
        telephone=data.telephone,
        accepts_notifications=data.accepts_notifications if data.accepts_notifications is not None else True
    )
    
    # Vérifier si déjà inscrit à cette session
    existing = db.query(models.Registration).filter(
        models.Registration.user_id == user.id,
        models.Registration.session_id == data.session_id
    ).first()
    
    if existing:
        return existing
        
    db_reg = models.Registration(
        user_id=user.id,
        session_id=data.session_id
    )
    db.add(db_reg)
    db.commit()
    db.refresh(db_reg)
    return db_reg

def delete_registration(db: Session, registration_id: int):
    db_item = db.query(models.Registration).filter(models.Registration.id == registration_id).first()
    if db_item:
        db.delete(db_item)
        db.commit()
        return True
    return False

# --- NOTIFICATIONS ---
def get_notifications(db: Session):
    return db.query(models.Notification).order_by(models.Notification.id.asc()).all()

def get_pending_or_failed_notifications(db: Session):
    return db.query(models.Notification).filter(
        models.Notification.status.in_(["pending", "failed"])
    ).order_by(models.Notification.id.asc()).all()

def get_notifications_by_session(db: Session, session_id: int):
    return db.query(models.Notification).filter(models.Notification.session_id == session_id).order_by(models.Notification.id.asc()).all()

def create_notification(db: Session, notification: schemas.NotificationCreate):
    db_item = models.Notification(
        user_id=notification.user_id,
        session_id=notification.session_id,
        action=notification.action,
        sent_at=notification.sent_at,
        status=notification.status or "pending"
    )
    db.add(db_item)
    db.commit()
    db.refresh(db_item)
    return db_item

def create_notifications_for_session(db: Session, session_id: int, action: str = "create"):
    # Récupérer tous les utilisateurs acceptant les notifications
    users = db.query(models.User).filter(models.User.accepts_notifications == True).all()
    # Récupérer les identifiants d'utilisateurs ayant déjà une notification *non envoyée* pour cette session et cette action
    existing_user_ids = {
        row[0] for row in db.query(models.Notification.user_id).filter(
            models.Notification.session_id == session_id,
            models.Notification.action == action,
            models.Notification.status.in_(["pending", "failed"])
        ).all()
    }
    new_notifs = []
    for user in users:
        if user.id not in existing_user_ids:
            notif = models.Notification(
                user_id=user.id,
                session_id=session_id,
                action=action,
                status="pending"
            )
            db.add(notif)
            new_notifs.append(notif)
    if new_notifs:
        db.commit()
    return new_notifs

def delete_notifications_by_session(db: Session, session_id: int):
    deleted = db.query(models.Notification).filter(models.Notification.session_id == session_id).delete()
    db.commit()
    return deleted

def get_notification_by_id(db: Session, notification_id: int):
    return db.query(models.Notification).filter(models.Notification.id == notification_id).first()

def update_notification(db: Session, notification_id: int, action: str = None, status: str = None, sent_at = None):
    db_item = get_notification_by_id(db, notification_id)
    if not db_item:
        return None
    if action is not None:
        db_item.action = action
    if status is not None:
        db_item.status = status
    if sent_at is not None:
        db_item.sent_at = sent_at
    db.commit()
    db.refresh(db_item)
    return db_item

def delete_notification(db: Session, notification_id: int):
    db_item = get_notification_by_id(db, notification_id)
    if not db_item:
        return False
    db.delete(db_item)
    db.commit()
    return True
