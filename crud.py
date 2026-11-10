from sqlalchemy.orm import Session
import models
import schemas

def get_registrations(db: Session):
    return db.query(models.UserRegistration).order_by(models.UserRegistration.id.desc()).all()

def create_registration(db: Session, registration: schemas.RegistrationCreate):
    db_item = models.UserRegistration(
        nom=registration.nom,
        prenom=registration.prenom,
        email=registration.email,
        telephone=registration.telephone,
        atelier_date=registration.atelier_date
    )
    db.add(db_item)
    db.commit()
    db.refresh(db_item)
    return db_item

def delete_registration(db: Session, registration_id: int):
    db_item = db.query(models.UserRegistration).filter(models.UserRegistration.id == registration_id).first()
    if db_item:
        db.delete(db_item)
        db.commit()
        return True
    return False
