# Copyright 2026 Stéphane Peillon
# SPDX-License-Identifier: Apache-2.0

from sqlalchemy import Column, Integer, String, DateTime, Date, Time, ForeignKey, Boolean
from sqlalchemy.orm import relationship
from datetime import datetime
from .database import Base

class User(Base):
    __tablename__ = "users"
    # SQLite : clause AUTOINCREMENT sur la clé primaire afin de ne pas
    # réutiliser une clé libérée par la suppression d'une ligne
    __table_args__ = {"sqlite_autoincrement": True}

    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String, nullable=False)
    prenom = Column(String, nullable=False)
    email = Column(String, nullable=False, index=True)
    telephone = Column(String, nullable=True)
    accepts_notifications = Column(Boolean, default=True, server_default="1")
    created_at = Column(DateTime, default=datetime.utcnow)

    registrations = relationship("Registration", back_populates="user", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")
    subscriptions = relationship("Subscription", back_populates="user", cascade="all, delete-orphan")


class Session(Base):
    __tablename__ = "sessions"
    # SQLite : clause AUTOINCREMENT sur la clé primaire afin de ne pas
    # réutiliser une clé libérée par la suppression d'une ligne
    __table_args__ = {"sqlite_autoincrement": True}

    id = Column(Integer, primary_key=True, index=True)
    atelier = Column(String, nullable=False)  # pose courte, pose longue, portrait
    date = Column(Date, nullable=True)     # date de la séance
    start_time = Column(Time, nullable=True)  # heure de début
    end_time = Column(Time, nullable=True)    # heure de fin
    capacity = Column(Integer, nullable=False, default=10) # nombre max de participants avant liste d'attente
    cancelled = Column(Boolean, default=False, server_default="0", nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    registrations = relationship("Registration", back_populates="session", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="session", cascade="all, delete-orphan")


class Registration(Base):
    __tablename__ = "registrations"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("sessions.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="registrations")
    session = relationship("Session", back_populates="registrations")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("sessions.id"), nullable=False)
    action = Column(String, nullable=False)                     # create, modify, delete
    sent_at = Column(DateTime, nullable=True)                   # date d'envoi de la notification/mail
    status = Column(String, nullable=False, default="pending")  # pending, sent, delivered, rejected, failed...

    user = relationship("User", back_populates="notifications")
    session = relationship("Session", back_populates="notifications")


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    year = Column(String, nullable=False)  # année de cotisation. Exemple: "2026" pour l'année 2026-2027
    paid = Column(Boolean, nullable=True)  # False si non payé, None si personne déjà venue mais non payé, True si payé

    user = relationship("User", back_populates="subscriptions")

