from __future__ import annotations
# Демо-набор для отладки и показа жюри.
# Обычный вариант: 8 выступлений разных жанров, одна площадка на реконструкции
# и 3 комплекта оборудования. Конфликтный вариант: добавляем кучу больших сетов,
# которые помещаются только на Главную сцену — полного решения заведомо нет.
from datetime import datetime
from sqlalchemy.orm import Session
from ..models import User, Venue, Resource, Event, EventResource, TechRider, Registration
from ..auth import hash_password
from ..services.scheduling import check_placement

def load_demo_data(db: Session, conflict_mode: bool = False, reset: bool = False) -> dict:
    # При обычном запуске (установка, bootstrap_demo.py) данные не перезаписываем.
    # Кнопки на странице организатора передают reset=True, чтобы переключить набор.
    if db.query(Event).count() > 0:
        if not reset:
            return {"status": "already_loaded", "events": db.query(Event).count()}
        for model in (Registration, TechRider, EventResource, Event, Venue, Resource):
            db.query(model).delete()
        db.commit()
    # Демо-пользователи создаются при инициализации БД (organizer, visitor),
    # поэтому здесь добавляем только недостающих, не перезаписывая существующих.
    demo_users = [
        ("Организатор Фестиваля", "organizer@fest.local", "org12345", "organizer"),
        ("Посетитель Иван", "visitor@fest.local", "vis12345", "visitor"),
        ("Посетитель Мария", "maria@fest.local", "vis12345", "visitor"),
    ]
    existing_emails = {u.email for u in db.query(User).all()}
    for full_name, email, password, role in demo_users:
        if email not in existing_emails:
            db.add(User(full_name=full_name, email=email,
                        password_hash=hash_password(password), role=role))
    db.flush()
    venues = [
        Venue(name="Главная сцена", capacity=500, location="Парк Горького, центр", is_active=True, description="Открытая большая сцена"),
        Venue(name="Малая сцена", capacity=150, location="Парк Горького, восток", is_active=True, description="Камерные выступления"),
        Venue(name="Лаборатория звука", capacity=60, location="Парк Горького, павильон 3", is_active=True, description="Мастер-классы и лекции"),
        Venue(name="Резервный зал (на реконструкции)", capacity=200, location="Парк Горького, павильон 1", is_active=False, description="Временно недоступна"),
    ]
    db.add_all(venues)
    db.flush()
    resources = [
        Resource(name="Звуковая установка", kind="sound", total_quantity=2, description="Основной комплект звука"),
        Resource(name="Световое оборудование", kind="light", total_quantity=1, description="Световая установка для сцены"),
        Resource(name="Проектор", kind="video", total_quantity=1, description="Для видеоинсталляций и презентаций"),
    ]
    db.add_all(resources)
    db.flush()
    res = {r.name: r for r in resources}
    venue = {v.name: v for v in venues}

    specs = [
        ("Открытие фестиваля", "Торжественное открытие", "Церемония", "Оркестр «Горизонт»", 60, 300, "Главная сцена", ["Звуковая установка", "Световое оборудование"], 15, True, False),
        ("Электро-сет «Ночной город»", "Вечерний электронный сет", "Электроника", "Диджей Антон", 90, 400, "Главная сцена", ["Звуковая установка", "Световое оборудование"], 20, True, True),
        ("Акустический концерт", "Живой акустический концерт", "Акустика", "Трио «Север»", 60, 140, "Малая сцена", ["Звуковая установка"], 15, True, False),
        ("Лекция «История синтезатора»", "Лекция и демонстрация", "Лекция", "А. Волков", 45, 50, "Лаборатория звука", ["Проектор"], 0, False, True),
        ("Мастер-класс по микшированию", "Практический мастер-класс", "Мастер-класс", "И. Соколов", 60, 40, "Лаборатория звука", ["Звуковая установка"], 0, False, False),
        ("Инди-сет «Ветер»", "Инди-рок выступление", "Инди", "Группа «Ветер»", 60, 120, "Малая сцена", ["Звуковая установка", "Световое оборудование"], 15, True, False),
        ("Джазовая импровизация", "Вечерний джаз", "Джаз", "Квартет «Пульс»", 75, 130, "Малая сцена", ["Звуковая установка"], 20, True, True),
        ("Финальный гала-концерт", "Закрытие фестиваля", "Финал", "Все участники", 90, 450, "Главная сцена", ["Звуковая установка", "Световое оборудование"], 30, True, True),
    ]
    if conflict_mode:
        # Крупные сеты на 480 мест помещаются только на Главную сцену,
        # а света всего один комплект — всем вместе точно не встать.
        specs += [(f"Сет-дубль №{i}", "Дополнительный крупный сет", "Электроника", f"Джойнт {i}",
                   120, 480, "Главная сцена", ["Звуковая установка", "Световое оборудование"],
                   20, True, True) for i in range(1, 36)]

    for title, desc, genre, speaker, dur, req_cap, vname, rnames, sc, needs_sound, needs_light in specs:
        ev = Event(title=title, description=desc, genre=genre, speaker=speaker,
                   duration_minutes=dur, required_capacity=req_cap, status="draft")
        db.add(ev)
        db.flush()
        db.add(TechRider(event_id=ev.id, sound_check_minutes=sc, needs_sound=needs_sound,
                         needs_light=needs_light, needs_projector=("Проектор" in rnames),
                         stage_notes=f"Саундчек {sc} мин, площадка: {vname}", contact_name=speaker))
        for rn in rnames:
            db.add(EventResource(event_id=ev.id, resource_id=res[rn].id, quantity=1))
        # Желаемую площадку не задаём: алгоритм сам выбирает по вместимости и свободному времени.
    db.commit()
    return {"status": "loaded", "events": len(specs), "venues": len(venues), "resources": len(resources)}
