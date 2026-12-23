from __future__ import annotations
# Загрузка демо-данных при установке (install.sh). Повторный запуск ничего не дублирует.
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.seed import init_db
from app.db import SessionLocal
from app.services.demo_data import load_demo_data

if __name__ == "__main__":
    init_db()
    db = SessionLocal()
    try:
        print(load_demo_data(db))
    finally:
        db.close()
