from __future__ import annotations
from sqlalchemy import text
from app.db import Base, engine, SessionLocal
from app import models  # noqa: F401
from app.auth import hash_password
from app.models import User

def init_db(seed_users: bool = True) -> None:
    Base.metadata.create_all(bind=engine)
    # Для уже существующей базы добавляем новое поле без пересоздания таблицы.
    with engine.connect() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(events)"))}
        if "unplaced_reason" not in cols:
            conn.execute(text("ALTER TABLE events ADD COLUMN unplaced_reason TEXT NOT NULL DEFAULT ''"))
            conn.commit()
    if seed_users:
        db = SessionLocal()
        try:
            if db.query(User).count() == 0:
                db.add(User(full_name="Организатор Фестиваля", email="organizer@fest.local", password_hash=hash_password("org12345"), role="organizer"))
                db.add(User(full_name="Посетитель Иван", email="visitor@fest.local", password_hash=hash_password("vis12345"), role="visitor"))
                db.commit()
        finally:
            db.close()
