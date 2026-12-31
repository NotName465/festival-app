from __future__ import annotations
# Инициализация БД и создание служебных аккаунтов при первом запуске.
# Демонстрационный набор данных не загружается автоматически — им управляет организатор/скрипт.
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.seed import init_db

if __name__ == "__main__":
    init_db()
    print("Database initialized.")
