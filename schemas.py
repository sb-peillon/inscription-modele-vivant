from pydantic import BaseModel, EmailStr
from typing import Optional
from datetime import datetime

# --- USER SCHEMAS ---
class UserBase(BaseModel):
    nom: str
    prenom: str
    email: EmailStr
    telephone: Optional[str] = None

class UserCreate(UserBase):
    pass

class UserResponse(UserBase):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True


# --- SESSION SCHEMAS ---
class SessionBase(BaseModel):
    atelier: str
    date: Optional[datetime] = None
    capacity: int = 10

class SessionCreate(SessionBase):
    pass

class SessionUpdate(BaseModel):
    atelier: Optional[str] = None
    date: Optional[datetime] = None
    capacity: Optional[int] = None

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
    nom: str
    prenom: str
    email: EmailStr
    telephone: Optional[str] = None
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
