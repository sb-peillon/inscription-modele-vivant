from sqlalchemy import Column, Integer, String, DateTime
from datetime import datetime
from database import Base

class UserRegistration(Base):
    __tablename__ = "registrations"

    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String, nullable=False)
    prenom = Column(String, nullable=False)
    email = Column(String, nullable=False, index=True)
    telephone = Column(String, nullable=True)
    atelier_date = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
