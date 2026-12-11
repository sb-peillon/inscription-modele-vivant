# Copyright 2026 Stéphane Peillon
# SPDX-License-Identifier: Apache-2.0

from pydantic import BaseModel, EmailStr, Field
from typing import Optional, Literal
from datetime import datetime, date as date_type, time as time_type

from .constants import MAX_STRING_LENGTH

# --- USER SCHEMAS ---
class UserBase(BaseModel):
    nom: str = Field(max_length=MAX_STRING_LENGTH)
    prenom: str = Field(max_length=MAX_STRING_LENGTH)
    email: EmailStr = Field(max_length=MAX_STRING_LENGTH)
    telephone: Optional[str] = Field(default=None, max_length=MAX_STRING_LENGTH)
    accepts_notifications: bool = True

class UserCreate(UserBase):
    pass

class UserUpdate(BaseModel):
    nom: Optional[str] = Field(default=None, max_length=MAX_STRING_LENGTH)
    prenom: Optional[str] = Field(default=None, max_length=MAX_STRING_LENGTH)
    email: Optional[EmailStr] = Field(default=None, max_length=MAX_STRING_LENGTH)
    telephone: Optional[str] = Field(default=None, max_length=MAX_STRING_LENGTH)
    accepts_notifications: Optional[bool] = None

class UserResponse(UserBase):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True


# --- SESSION SCHEMAS ---
class SessionBase(BaseModel):
    atelier: str = Field(max_length=MAX_STRING_LENGTH)
    date: Optional[date_type] = None
    start_time: Optional[time_type] = None
    end_time: Optional[time_type] = None
    capacity: int = 10
    cancelled: bool = False

class SessionCreate(SessionBase):
    pass

class SessionUpdate(BaseModel):
    atelier: Optional[str] = Field(default=None, max_length=MAX_STRING_LENGTH)
    date: Optional[date_type] = None
    start_time: Optional[time_type] = None
    end_time: Optional[time_type] = None
    capacity: Optional[int] = None
    cancelled: Optional[bool] = None

class SessionResponse(SessionBase):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True


# --- REGISTRATION SCHEMAS ---
class RegistrationCreate(BaseModel):
    user_id: int
    session_id: int

class UserRegistrationCreate(BaseModel):
    nom: str = Field(max_length=MAX_STRING_LENGTH)
    prenom: str = Field(max_length=MAX_STRING_LENGTH)
    email: EmailStr = Field(max_length=MAX_STRING_LENGTH)
    telephone: Optional[str] = Field(default=None, max_length=MAX_STRING_LENGTH)
    accepts_notifications: Optional[bool] = True
    session_id: int

class RegistrationResponse(BaseModel):
    id: int
    user_id: int
    session_id: int
    created_at: datetime
    user: Optional[UserResponse] = None
    session: Optional[SessionResponse] = None

    class Config:
        from_attributes = True


# --- NOTIFICATION SCHEMAS ---
class NotificationBase(BaseModel):
    user_id: int
    session_id: int
    action: Literal["create", "modify", "delete"]
    sent_at: Optional[datetime] = None
    status: str = "pending"

class NotificationCreate(NotificationBase):
    pass

class NotificationUpdate(BaseModel):
    action: Optional[Literal["create", "modify", "delete"]] = None
    status: Optional[str] = None
    sent_at: Optional[datetime] = None

class NotificationResponse(NotificationBase):
    id: int
    user: Optional[UserResponse] = None
    session: Optional[SessionResponse] = None

    class Config:
        from_attributes = True


# --- SUBSCRIPTION SCHEMAS ---
class SubscriptionBase(BaseModel):
    user_id: int
    year: str
    paid: Optional[bool] = None

class SubscriptionCreate(SubscriptionBase):
    pass

class SubscriptionUpdate(BaseModel):
    paid: Optional[bool] = None

class SubscriptionResponse(SubscriptionBase):
    id: int
    user: Optional[UserResponse] = None

    class Config:
        from_attributes = True

