from fastapi import FastAPI, Depends, HTTPException, status, Request, Form
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import RedirectResponse, JSONResponse
from sqlalchemy.orm import Session
import os

from backend.database.db import engine, get_db, Base
from backend.models import models
from backend.routes import auth, simulation, dashboard

# Create tables
models.Base.metadata.create_all(bind=engine)

app = FastAPI(title="Launchora AI — Venture Intelligence System")

# Static files & Templates
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# Include Routes
app.include_router(auth.router, prefix="/auth", tags=["Authentication"])
app.include_router(simulation.router, prefix="/api", tags=["Simulation"])
app.include_router(dashboard.router, prefix="/dashboard", tags=["Dashboard"])

@app.get("/")
async def root(request: Request, user: models.User = Depends(auth.get_current_user)):
    return templates.TemplateResponse("index.html", {"request": request, "user": user})

@app.get("/login")
async def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.get("/register")
async def register_page(request: Request):
    return templates.TemplateResponse("register.html", {"request": request})

@app.get("/api/view/{sim_id}")
async def view_simulation(request: Request, sim_id: int, db: Session = Depends(get_db), user: models.User = Depends(auth.get_current_user)):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    
    sim = db.query(models.Simulation).filter(models.Simulation.id == sim_id, models.Simulation.user_id == user.id).first()
    if not sim:
        raise HTTPException(status_code=404, detail="Simulation not found")
    
    results = json.loads(sim.results)
    params = json.loads(sim.parameters)
    
    return templates.TemplateResponse("result.html", {
        "request": request, "user": user, "product": sim.startup_name,
        "score": sim.score, "risk": sim.risk, "strategy": results['strategy'],
        "simulation": results['simulation'], "description": sim.description,
        "price": params.get('price'), "budget": params.get('budget'), 
        "scenario": sim.scenario
    })


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
