---
name: Demo data loader
description: Load demo festival data (program, venues, resources, visitors, tech riders) into the running Festival Management System
---
# Загрузка демонстрационных данных

Используется при установке продукта агентом opencode.

## Процедура
1. Убедитесь, что приложение запущено: `curl -fsS http://127.0.0.1:8000/api/state`.
2. Выполните идемпотентную загрузку: `python3 scripts/bootstrap_demo.py` (или POST `/api/demo/load` под учётной записью организатора `organizer@fest.local` / `org12345`).
3. Проверьте, что загружены: 4 площадки (1 недоступна), 3 ресурса, 8 мероприятий с техническими райдерами, 3 пользователя.
4. Не перезаписывайте существующие данные повторно: загрузчик идемпотентен и возвращает `already_loaded`.

Загрузчик данных: `app/services/demo_data.py`.
