from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

import models
import schemas
import crud
from database import engine, get_db
import flet_fastapi
from gui import flet_main

# Création des tables dans la base SQLite au démarrage
models.Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="API d'inscription aux Ateliers Modèle Vivant",
    description="API REST avec interface web Flet intégrée pour enregistrer et consulter les inscriptions.",
    version="1.0.0"
)

# Endpoints REST API
@app.get("/api/registrations", response_model=List[schemas.RegistrationResponse], tags=["Registrations"])
def read_registrations(db: Session = Depends(get_db)):
    return crud.get_registrations(db)

@app.post("/api/registrations", response_model=schemas.RegistrationResponse, tags=["Registrations"])
def create_registration(registration: schemas.RegistrationCreate, db: Session = Depends(get_db)):
    return crud.create_registration(db, registration)

@app.delete("/api/registrations/{registration_id}", tags=["Registrations"])
def delete_registration(registration_id: int, db: Session = Depends(get_db)):
    success = crud.delete_registration(db, registration_id)
    if not success:
        raise HTTPException(status_code=404, detail="Inscription non trouvée")
    return {"message": "Inscription supprimée avec succès"}

# Intégration de l'application GUI Flet sur la racine Web /
app.mount("/", flet_fastapi.app(flet_main))
