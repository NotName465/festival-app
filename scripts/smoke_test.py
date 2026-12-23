import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi.testclient import TestClient
from app.main import app
from app.db import SessionLocal
from app.services.demo_data import load_demo_data

with TestClient(app) as client:
    db = SessionLocal()
    print("demo:", load_demo_data(db))
    db.close()
    print("GET /", client.get("/").status_code)
    print("GET /schedule", client.get("/schedule").status_code)
    print("GET /program", client.get("/program").status_code)
    print("GET /venues", client.get("/venues").status_code)
    r = client.post("/login", data={"email":"organizer@fest.local","password":"org12345"}, follow_redirects=False)
    print("login org", r.status_code, r.headers.get("location"))
    print("GET /organizer", client.get("/organizer").status_code)
    r2 = client.post("/api/schedule/generate", data={"mode":"optimized"})
    print("generate:", r2.status_code, r2.text[:600])
