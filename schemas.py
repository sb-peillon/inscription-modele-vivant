from pydantic import BaseModel, EmailStr
from typing import Optional
from datetime import datetime

class RegistrationCreate(BaseModel):
    nom: str
    prenom: str
    email: EmailStr
    telephone: Optional[str] = None
    atelier_date: str

class RegistrationResponse(RegistrationCreate):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True
