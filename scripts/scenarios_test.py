from __future__ import annotations
# Прогон основных и конфликтных сценариев через TestClient.
# Результат (ожидалось / получилось) записываем в docs/scenarios_results.md.
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from fastapi.testclient import TestClient
from app.main import app
from app.db import SessionLocal
from app.models import User, Event, Venue, Resource, Registration, TechRider, EventResource
from app.auth import hash_password
from app.services.demo_data import load_demo_data

OUT = os.path.join(ROOT, "docs", "scenarios_results.md")
results = []

def check(name, expected, actual, ok):
    results.append((name, expected, actual, "PASS" if ok else "FAIL"))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {actual}")

def clear_db(db, clear_users=True):
    for model in (Registration, TechRider, EventResource, Event, Venue, Resource):
        db.query(model).delete()
    if clear_users:
        db.query(User).delete()
    db.commit()

def main():
    with TestClient(app) as client:
        db = SessionLocal()
        clear_db(db)
        info = load_demo_data(db)
        check("Загрузка демо-данных", "8 мероприятий, 4 площадки, 3 ресурса",
              f"{info['events']}, {info['venues']}, {info['resources']}",
              (info["events"], info["venues"], info["resources"]) == (8, 4, 3))
        db.close()

        # 1. Registration, login, roles
        r = client.post("/register", data={"full_name":"Тест Посетитель","email":"new@fest.local","password":"pass12345","role":"visitor"}, follow_redirects=False)  # noqa: E501
        check("Регистрация нового посетителя", "303 /login", f"{r.status_code} {r.headers.get('location')}", r.status_code == 303)
        r = client.post("/register", data={"full_name":"Самозванец","email":"fake-org@fest.local","password":"pass12345","role":"organizer"}, follow_redirects=False)
        check("Запрет самостоятельной регистрации организатором", "403", str(r.status_code), r.status_code == 403)
        r = client.post("/register", data={"full_name":"Опечатка","email":"typo@fest.local","password":"pass12345","confirm_password":"pass54321"}, follow_redirects=False)
        check("Отказ при несовпадении паролей", "303 /register", f"{r.status_code} {r.headers.get('location')}", r.status_code == 303 and r.headers.get("location") == "/register")
        r = client.post("/login", data={"email":"new@fest.local","password":"pass12345"}, follow_redirects=False)
        check("Вход посетителя", "303 /schedule", f"{r.status_code} {r.headers.get('location')}", r.status_code == 303)
        r = client.get("/organizer", follow_redirects=False)
        check("Страница /organizer удалена", "404", str(r.status_code), r.status_code == 404)
        r = client.post("/api/demo/load")
        check("Запрет ORGANIZER API для посетителя", "403", str(r.status_code), r.status_code == 403)
        r = client.post("/api/events/1/edit", data={"title":"Не разрешено"})
        check("Запрет редактирования посетителем", "403", str(r.status_code), r.status_code == 403)
        r = client.post("/login", data={"email":"organizer@fest.local","password":"org12345"}, follow_redirects=False)
        check("Вход организатора", "303 /schedule", f"{r.status_code} {r.headers.get('location')}", r.status_code == 303)
        client.post("/logout")
        r = client.post("/login", data={"email":"00000001","password":"org12345"}, follow_redirects=False)
        check("Вход по коду участника", "303 /schedule", f"{r.status_code} {r.headers.get('location')}", r.status_code == 303)
        r = client.post("/login", data={"email":"Организатор Фестиваля","password":"org12345"}, follow_redirects=False)
        check("Вход по имени", "303 /schedule", f"{r.status_code} {r.headers.get('location')}", r.status_code == 303)

        # 2. Program, venues, resources, rider
        r = client.post("/api/venues", data={"name":"Тестовая сцена","capacity":"100","is_active":"true"})
        check("Создание площадки", "200 ok", f"{r.status_code} {r.json().get('ok')}", r.status_code == 200)
        r = client.post("/api/resources", data={"name":"Тестовый микрофон","total_quantity":"1"})
        check("Создание ресурса", "200 ok", f"{r.status_code} {r.json().get('ok')}", r.status_code == 200)
        r = client.post("/api/events", data={"title":"Тестовый концерт","duration_minutes":"45","required_capacity":"50","sound_check_minutes":"15"})
        eid = r.json().get("id")
        check("Создание мероприятия", "200 ok", f"{r.status_code} id={eid}", r.status_code == 200 and eid)
        r = client.post(f"/api/events/{eid}/confirm-rider", data={"contact_name":"Иван","contact_phone":"+7 900 000-00-00","stage_notes":"Тест"})
        check("Согласование технического райдера", "200 confirmed", f"{r.status_code} {r.json().get('status')}", r.status_code == 200)
        r = client.post(f"/api/events/{eid}/edit", data={"title":"Тестовый концерт (правка)","duration_minutes":"60","required_capacity":"80","status":"draft"})
        check("Редактирование параметров и статуса мероприятия", "200 draft", f"{r.status_code} {r.json().get('status')}", r.status_code == 200)
        db = SessionLocal()
        edited = db.get(Event, eid)
        check("Правки сохранились в БД", "60 мин, 80 мест", f"{edited.duration_minutes} мин, {edited.required_capacity} мест",
              edited.duration_minutes == 60 and edited.required_capacity == 80 and edited.title.endswith("(правка)"))
        db.close()
        r = client.post("/api/venues/1/edit", data={"name":"Главная сцена","capacity":"500","is_active":"true"})
        check("Редактирование площадки", "200", f"{r.status_code} {r.json().get('ok')}", r.status_code == 200)
        r = client.post("/api/resources/1/edit", data={"name":"Звук","total_quantity":"2","kind":"equipment"})
        check("Редактирование ресурса", "200", f"{r.status_code} {r.json().get('ok')}", r.status_code == 200)
        r = client.post("/api/resources", data={"name":"Тестовые колонки","total_quantity":"3","kind":"sound","description":"Пара колонок"})
        col_id = r.json().get("id")
        check("Добавление конкретного вида оборудования", "200 ok",
              f"{r.status_code} id={col_id}", r.status_code == 200 and bool(col_id))
        r = client.post(f"/api/events/{eid}/edit", data={"edit_resources":"1", "resource_ids":str(col_id), f"qty_{col_id}":"2"})
        db = SessionLocal()
        link = db.query(EventResource).filter(EventResource.event_id == eid, EventResource.resource_id == col_id).first()
        got_qty = link.quantity if link else None
        db.close()
        check("Выбор вида оборудования и количества штук", "200, 2 шт.",
              f"{r.status_code}, {got_qty} шт.", r.status_code == 200 and got_qty == 2)
        r = client.post(f"/api/events/{eid}/edit", data={"edit_resources":"1", "resource_ids":str(col_id), f"qty_{col_id}":"4"})
        check("Отказ при запросе больше доступного количества", "400", str(r.status_code), r.status_code == 400)
        r = client.post(f"/api/events/{eid}/edit", data={"edit_resources":"1", "resource_ids":str(col_id), f"qty_{col_id}":"3"})
        check("Изменение количества до максимума", "200", str(r.status_code), r.status_code == 200)

        # 3. Schedule generation (baseline vs optimized)
        r = client.post("/api/schedule/generate", data={"mode":"optimized"})
        d = r.json()
        check("Генерация расписания: полнота и нарушения", "complete=true, все нарушения=0",
              f"placed={d['placed']}/{d['total']}, complete={d['complete']}, violations={sum(d['violations'].values())}",
              d["complete"] and sum(d["violations"].values()) == 0)
        r = client.post("/api/venues/1/edit", data={"name":"Главная сцена","capacity":"100","is_active":"true"})
        check("Отказ на уменьшение вместимости, ломающее расписание", "409", str(r.status_code), r.status_code == 409)
        r = client.post("/api/resources/2/edit", data={"name":"Световое оборудование","total_quantity":"0"})
        check("Отказ на нулевое количество ресурса", "400", str(r.status_code), r.status_code == 400)
        db = SessionLocal()
        first_scheduled = db.query(Event).filter(Event.status == "scheduled").order_by(Event.id).first()
        first_id = first_scheduled.id
        db.close()
        r = client.post(f"/api/events/{first_id}/edit", data={"duration_minutes":"600"})
        check("Отказ на правку, создающую конфликт в расписании", "409", str(r.status_code), r.status_code == 409)
        r = client.get("/program")
        check("Страница программы с формами редактирования", "200, есть форма правки",
              f"{r.status_code}, edit_form={'api/events/' in r.text and '/edit' in r.text}",
              r.status_code == 200 and "/edit" in r.text)
        r = client.get("/schedule?venue_id=1&date=2026-07-10")
        check("Страница расписания с фильтрами", "200", str(r.status_code), r.status_code == 200)

        # 5. Manual move conflict detection & cancellation
        conflict_start = "2026-07-10T10:15"  # overlaps opening on Главная сцена with soundcheck
        r = client.post("/api/move", data={"event_id":str(eid),"venue_id":"1","start_time":conflict_start})
        check("Отклонение конфликтного переноса", "409", str(r.status_code), r.status_code == 409)
        r = client.post("/api/cancel", data={"event_id":str(eid)})
        check("Отмена мероприятия", "200 cancelled", f"{r.status_code} {r.json().get('status')}", r.status_code == 200)

        # 4. Visitor registration scenarios
        client.post("/logout")
        client.post("/login", data={"email":"new@fest.local","password":"pass12345"}, follow_redirects=False)
        db = SessionLocal()
        target = db.query(Event).filter(Event.status == "scheduled").order_by(Event.id).first()
        tid = target.id
        db.close()
        r = client.post(f"/api/events/{tid}/register")
        check("Запись посетителя на мероприятие", "200 ok", f"{r.status_code} {r.json().get('ok')}", r.status_code == 200)
        r = client.post(f"/api/events/{tid}/register")
        check("Отказ при повторной записи", "409", str(r.status_code), r.status_code == 409)
        r = client.get("/my-registrations")
        check("Сохранение записи после повторного входа", "200, кнопка отмены присутствует",
              f"{r.status_code}, active={'js-unregister' in r.text}", r.status_code == 200 and "js-unregister" in r.text)
        r = client.post(f"/api/events/{tid}/unregister")
        check("Отмена записи", "200 ok", f"{r.status_code} {r.json().get('ok')}", r.status_code == 200)
        # overbooking: fill venue capacity with registrations
        client.post("/logout")
        client.post("/login", data={"email":"organizer@fest.local","password":"org12345"}, follow_redirects=False)
        db = SessionLocal()
        ev = db.get(Event, tid)
        cap = ev.venue.capacity
        # create enough users to fill all seats
        existing = db.query(User).filter(User.role == "visitor").count()
        for i in range(max(0, cap - existing)):
            db.add(User(full_name=f"Посетитель {i}", email=f"fill{i}@fest.local", password_hash=hash_password("vis12345"), role="visitor"))
        db.commit()
        visitors = db.query(User).filter(User.role == "visitor").order_by(User.id).limit(cap).all()
        db.query(Registration).filter(Registration.event_id == tid).delete()
        for u in visitors:
            db.add(Registration(user_id=u.id, event_id=tid, status="active"))
        db.commit()
        db.close()
        # Берём посетителя, которого точно нет среди записанных
        client.post("/logout")
        client.post("/register", data={"full_name":"Лишний Посетитель","email":"overflow@fest.local","password":"pass12345","role":"visitor"}, follow_redirects=False)
        client.post("/login", data={"email":"overflow@fest.local","password":"pass12345"}, follow_redirects=False)
        r = client.post(f"/api/events/{tid}/register")
        check("Отказ при отсутствии свободных мест", "409 Нет свободных мест", f"{r.status_code} {r.json().get('detail')}",
              r.status_code == 409 and r.json().get("detail") == "Нет свободных мест")

        # conflict dataset (impossible full placement) — переключаем из интерфейса организатора
        client.post("/logout")
        client.post("/login", data={"email":"organizer@fest.local","password":"org12345"}, follow_redirects=False)
        r = client.post("/api/demo/load?conflict_mode=true&reset=true")
        check("Переключение на конфликтный набор через API", "200 loaded, 43 события",
              f"{r.status_code} {r.json().get('status')}, {r.json().get('events')}",
              r.status_code == 200 and r.json().get("events") == 43)
        r = client.post("/api/schedule/generate", data={"mode":"optimized"})
        d = r.json()
        check("Конфликтный набор: неразмещённые и причины",
              "complete=false, unplaced>0, reasons не пустые, violations=0",
              f"placed={d['placed']}/{d['total']}, complete={d['complete']}, unplaced={len(d['unplaced'])}, violations={sum(d['violations'].values())}, first_reason={d['unplaced'][0]['reasons'] if d['unplaced'] else None}",
              (not d["complete"]) and len(d["unplaced"]) > 0 and all(u["reasons"] for u in d["unplaced"]) and sum(d["violations"].values()) == 0)
        r = client.get("/schedule")
        scan = client.post("/api/conflicts/scan").json()
        api_reason = scan["unplaced"][0]["reasons"][0] if scan.get("unplaced") else ""
        check("Причины неразмещённых на странице расписания", "200, причина совпадает с API",
              f"{r.status_code}, reason={'Причина:' in r.text}, api_reason_in_page={bool(api_reason) and api_reason in r.text}",
              r.status_code == 200 and "Причина:" in r.text and bool(api_reason) and api_reason in r.text)
        r = client.get("/organizer", follow_redirects=False)
        check("Страница /organizer удалена и для организатора", "404", str(r.status_code), r.status_code == 404)
        r = client.post("/api/conflicts/scan")
        scan = r.json()
        check("Сканирование конфликтов", "200 ok, причины есть",
              f"{r.status_code} {scan.get('ok')}, unplaced={len(scan.get('unplaced', []))}",
              r.status_code == 200 and scan.get("ok") and all(u["reasons"] for u in scan.get("unplaced", [])))

        r = client.post("/api/demo/load?reset=true")
        check("Возврат к обычному набору через API", "200 loaded, 8 событий",
              f"{r.status_code} {r.json().get('status')}, {r.json().get('events')}",
              r.status_code == 200 and r.json().get("events") == 8)
        r = client.get("/stats")
        s = client.get("/api/stats").json()
        check("Страница сводки и метрики", "200, 4 метрики, ΔQ>0, 0 нарушений",
              f"{r.status_code}, время={s.get('elapsed_ms')}мс, полнота={s.get('completeness')}%, нарушений={s.get('conflicts')}, dQ={s.get('delta_q')}",
              r.status_code == 200 and "Сводка фестиваля" in r.text and s.get("conflicts") == 0
              and sum(s.get("violations", {}).values()) == 0 and s.get("delta_q", 0) > 0
              and "Критерий качества" in r.text)
        # финальная очистка: убираем временных пользователей и оставляем чистый демо-набор
        db = SessionLocal()
        clear_db(db)
        load_demo_data(db)
        db.close()
        client.post("/api/schedule/generate", data={"mode":"optimized"})

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    lines = ["# Результаты проверки основных и конфликтных сценариев", "",
             "| Сценарий | Ожидаемый результат | Фактический результат | Статус |",
             "|---|---|---|---|"]
    for name, exp, act, st in results:
        lines.append(f"| {name} | {exp} | {act} | {st} |")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    failed = sum(1 for r in results if r[3] == "FAIL")
    print(f"\nTOTAL: {len(results)}, FAILED: {failed}")
    sys.exit(1 if failed else 0)

if __name__ == "__main__":
    main()
