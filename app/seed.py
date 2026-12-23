from __future__ import annotations
from sqlalchemy import create_engine
from app.db import Base, engine, SessionLocal
from app import models  # noqa: F401
from app.auth import hash_password
from app.models import User

def init_db(seed_users: bool = True) -> None:
    Base.metadata.create_all(bind=engine)
    if seed_users:
        db = SessionLocal()
        try:
            if db.query(User).count() == 0:
                db.add(User(full_name="Организатор Фестиваля", email="organizer@fest.local", password_hash=hash_password("org12345"), role="organizer"))
                db.add(User(full_name="Посетитель Иван", email="visitor@fest.local", password_hash=hash_password("vis12345"), role="visitor"))
                db.commit()
        finally:
            db.close()
