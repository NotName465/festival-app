# Основной файл сервера: страницы, вход/роли и API.
# Все проверки прав и бизнес-правил держим здесь и в services/, чтобы обойти их через браузер не получилось.
from __future__ import annotations
from datetime import datetime
from time import perf_counter
from fastapi import FastAPI, Request, Form, HTTPException, Depends
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware
import os

from .db import get_db, BASE_DIR
from .auth import hash_password, verify_password, create_session, read_session
from .models import User, Event, Venue, Resource, EventResource, Registration, TechRider
from .seed import init_db
from .services.scheduling import (
    check_placement, find_conflicts_for_schedule, active_registrations_count,
    event_end, event_block_start, get_resource_usage, Conflict,
)
from .services.bridge import to_input, apply_schedule, FESTIVAL_START, FESTIVAL_END
from .services.algorithm import build_baseline, build_optimized, hard_violations, _idle_score
from .services.demo_data import load_demo_data

app = FastAPI(title="Фестиваль «Набережная»")
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
# Графики из docs/ (генерируются scripts/experiment.py) показываем прямо на странице «Сводка».
DOCS_DIR = os.path.join(os.path.dirname(BASE_DIR), "docs")
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))

# В базе и API статусы храним латиницей (на них опираются проверки и алгоритм),
# а на страницах показываем человекочитаемые русские названия.
STATUS_LABELS = {
    "draft": "Черновик",
    "scheduled": "Запланировано",
    "cancelled": "Отменено",
    "completed": "Завершено",
    "unplaced": "Не размещено",
    "active": "Активна",
    "confirmed": "Согласован",
}
KIND_LABELS = {
    "equipment": "Оборудование",
    "sound": "Звук",
    "light": "Свет",
    "video": "Видео",
}
templates.env.globals["status_label"] = lambda s: STATUS_LABELS.get(s, s)
templates.env.globals["kind_label"] = lambda s: KIND_LABELS.get(s, s)
templates.env.globals["KIND_LABELS"] = KIND_LABELS
# Внимание: SessionMiddleware уже использует cookie "session" для flash-сообщений,
# поэтому нашу авторизационную куку назвали fest_session, иначе они перезаписывают друг друга.
app.add_middleware(SessionMiddleware, secret_key=os.environ.get("FESTIVAL_SECRET", "dev-secret-change-in-prod-2026"))

@app.on_event("startup")
def on_startup():
    init_db()

def current_user(request: Request, db: Session = Depends(get_db)):
    s = read_session(request)
    if not s:
        return None
    return db.get(User, s.get("uid"))

def require_user(request: Request, db: Session = Depends(get_db)):
    u = current_user(request, db)
    if not u:
        raise HTTPException(status_code=401, detail="Требуется авторизация")
    return u

def require_organizer(request: Request, db: Session = Depends(get_db)):
    u = require_user(request, db)
    if u.role != "organizer":
        raise HTTPException(status_code=403, detail="Доступ только для организатора")
    return u

def flash(request: Request, message: str, kind: str = "info"):
    request.session.setdefault("flash", []).append({"message": message, "kind": kind})

def pop_flash(request: Request):
    return request.session.pop("flash", [])

def base_ctx(request: Request, db: Session, user, **kwargs):
    ctx = {"request": request, "user": user, "flash": pop_flash(request)}
    ctx.update(kwargs)
    return ctx

@app.get("/", response_class=HTMLResponse)
def index(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    return templates.TemplateResponse("index.html", base_ctx(request, db, user))

@app.get("/register", response_class=HTMLResponse)
def register_form(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    return templates.TemplateResponse("register.html", base_ctx(request, db, user))

@app.post("/register")
def register(request: Request, full_name: str = Form(...), email: str = Form(...),
             password: str = Form(...), confirm_password: str | None = Form(None),
             role: str = Form("visitor"), db: Session = Depends(get_db)):
    # Роль организатора выдаётся только при развёртывании (seed/demo), а не через публичную форму.
    if role != "visitor":
        raise HTTPException(403, "Самостоятельная регистрация доступна только посетителям")
    if confirm_password is not None and confirm_password != password:
        flash(request, "Пароли не совпадают", "error")
        return RedirectResponse("/register", status_code=303)
    if len(password) < 6:
        flash(request, "Пароль должен быть не короче 6 символов", "error")
        return RedirectResponse("/register", status_code=303)
    if db.query(User).filter(User.email == email.strip().lower()).first():
        flash(request, "Пользователь с такой почтой уже существует", "error")
        return RedirectResponse("/register", status_code=303)
    u = User(full_name=full_name.strip(), email=email.strip().lower(),
             password_hash=hash_password(password), role=role)
    db.add(u)
    db.commit()
    flash(request, "Регистрация успешна. Войдите в систему.", "success")
    return RedirectResponse("/login", status_code=303)

@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse("login.html", base_ctx(request, db, current_user(request, db)))

@app.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    # Вход по почте, имени или коду участника (00000001 и т.п.) — как в проекте-референсе.
    ident = email.strip()
    if ident.isdigit():
        u = db.get(User, int(ident))
    else:
        u = (db.query(User).filter(User.email == ident.lower()).first()
             or db.query(User).filter(User.full_name == ident).first())
    if not u or not verify_password(password, u.password_hash):
        flash(request, "Неверная почта, имя, код участника или пароль", "error")
        return RedirectResponse("/login", status_code=303)
    resp = RedirectResponse("/schedule", status_code=303)
    resp.set_cookie("fest_session", create_session(u.id, u.role), httponly=True, samesite="lax")
    return resp

@app.post("/logout")
def logout():
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie("fest_session")
    return resp

# ---------- Страницы ----------
@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return RedirectResponse("/static/favicon.svg", status_code=302)

@app.get("/schedule", response_class=HTMLResponse)
def schedule_page(request: Request, venue_id: str = "", date: str = "",
                  db: Session = Depends(get_db)):
    """Расписание с отбором по площадке и дню."""
    user = current_user(request, db)
    q = db.query(Event).filter(Event.status == "scheduled", Event.start_time.is_not(None))
    venue_id_value: int | None = None
    if venue_id:
        try:
            venue_id_value = int(venue_id)
            q = q.filter(Event.venue_id == venue_id_value)
        except ValueError:
            venue_id = ""
    if date:
        try:
            d = datetime.strptime(date, "%Y-%m-%d").date()
            q = q.filter(Event.start_time >= datetime.combine(d, datetime.min.time()),
                         Event.start_time < datetime.combine(d, datetime.max.time()))
        except ValueError:
            flash(request, "Некорректный формат даты", "error")
    events = q.order_by(Event.start_time).all()
    venues = db.query(Venue).all()
    unplaced = db.query(Event).filter(Event.status.in_(["unplaced", "draft"])).all()
    conflicts = find_conflicts_for_schedule(db)
    return templates.TemplateResponse("schedule.html", base_ctx(
        request, db, user, events=events, venues=venues,
        unplaced=unplaced, conflicts=conflicts,
        selected_venue=venue_id_value, selected_date=date or "",
        dates=["2026-07-10", "2026-07-11", "2026-07-12"],
    ))

@app.get("/program", response_class=HTMLResponse)
def program_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse("program.html", base_ctx(
        request, db, current_user(request, db),
        events=db.query(Event).all(), venues=db.query(Venue).all(),
        resources=db.query(Resource).all()))

@app.get("/venues", response_class=HTMLResponse)
def venues_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse("venues.html", base_ctx(
        request, db, current_user(request, db),
        venues=db.query(Venue).all(), resources=db.query(Resource).all()))

def festival_stats(db: Session) -> dict:
    """Сводка для страницы «Сводка» и /api/stats: 4 метрики + загрузка площадок и оборудования."""
    events = db.query(Event).all()
    venues = db.query(Venue).all()
    resources = db.query(Resource).all()
    scheduled = [e for e in events if e.status == "scheduled" and e.start_time is not None]
    unplaced_count = sum(1 for e in events if e.status in ("draft", "unplaced"))
    conflicts = find_conflicts_for_schedule(db)
    issue_count = sum(len(c["issues"]) for c in conflicts)
    registrations = db.query(Registration).filter(Registration.status == "active").count()

    inp = to_input(db)
    base = build_baseline(inp)
    started = perf_counter()
    opt = build_optimized(inp)
    elapsed_ms = round((perf_counter() - started) * 1000, 2)
    base_idle = int(_idle_score(inp, base))
    opt_idle = int(_idle_score(inp, opt))
    q_base = 100000 * len(base.placements) - base_idle
    q_opt = 100000 * len(opt.placements) - opt_idle

    total_minutes = int((FESTIVAL_END - FESTIVAL_START).total_seconds() // 60)
    venue_bars = []
    for v in venues:
        evs = [e for e in scheduled if e.venue_id == v.id]
        mins = sum(int((event_end(e) - event_block_start(e)).total_seconds() // 60)
                   for e in evs if event_block_start(e) and event_end(e))
        venue_bars.append({
            "name": v.name, "events": len(evs), "minutes": mins,
            "pct": round(min(100.0, 100.0 * mins / total_minutes), 1) if total_minutes else 0.0,
        })
    resource_bars = []
    for r in resources:
        peak = get_resource_usage(db, r.id, FESTIVAL_START, FESTIVAL_END)
        resource_bars.append({
            "name": r.name, "peak": peak, "total": r.total_quantity,
            "pct": round(min(100.0, 100.0 * peak / r.total_quantity), 1) if r.total_quantity else 0.0,
        })
    return {
        "total_events": len(events), "scheduled": len(scheduled), "unplaced": unplaced_count,
        "completeness": round(100.0 * len(scheduled) / len(events), 1) if events else 0.0,
        "conflicts": issue_count, "registrations": registrations,
        "q_baseline": q_base, "q_optimized": q_opt, "delta_q": q_opt - q_base,
        "idle_baseline": base_idle, "idle_optimized": opt_idle, "elapsed_ms": elapsed_ms,
        "violations": hard_violations(inp, opt),
        "venue_bars": venue_bars, "resource_bars": resource_bars,
    }

@app.get("/charts/{filename}", include_in_schema=False)
def chart_file(filename: str):
    # Отдаём только готовые PNG-графики, без доступа к остальным файлам docs/.
    if not (filename.startswith("fig_") and filename.endswith(".png")):
        raise HTTPException(404)
    path = os.path.join(DOCS_DIR, os.path.basename(filename))
    if not os.path.isfile(path):
        raise HTTPException(404)
    return FileResponse(path)

@app.get("/stats", response_class=HTMLResponse)
def stats_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse("stats.html", base_ctx(
        request, db, current_user(request, db), stats=festival_stats(db)))

@app.get("/api/stats")
def api_stats(db: Session = Depends(get_db)):
    return festival_stats(db)

@app.get("/my-registrations", response_class=HTMLResponse)
def my_registrations_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    regs = db.query(Registration).filter(Registration.user_id == user.id, Registration.status == "active").all()
    return templates.TemplateResponse("my_registrations.html", base_ctx(request, db, user, regs=regs))

@app.post("/api/demo/load")
def api_load_demo(request: Request, conflict_mode: bool = False, reset: bool = False,
                  user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    result = load_demo_data(db, conflict_mode=conflict_mode, reset=reset)
    return {"ok": True, **result}

@app.post("/api/venues")
def api_create_venue(name: str = Form(...), capacity: int = Form(...), location: str = Form(""),
                     is_active: bool = Form(True), description: str = Form(""),
                     user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    if capacity <= 0:
        raise HTTPException(400, "Вместимость должна быть положительной")
    if db.query(Venue).filter(Venue.name == name).first():
        raise HTTPException(400, "Площадка с таким названием уже существует")
    v = Venue(name=name, capacity=capacity, location=location, is_active=is_active, description=description)
    db.add(v); db.commit()
    return {"ok": True, "id": v.id}

@app.post("/api/venues/{venue_id}/edit")
def api_edit_venue(venue_id: int, name: str = Form(...), capacity: int = Form(...),
                   location: str = Form(""), description: str = Form(""),
                   is_active: list[str] = Form([]),
                   user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    v = db.get(Venue, venue_id)
    if not v:
        raise HTTPException(404, "Площадка не найдена")
    name = name.strip()
    if not name:
        raise HTTPException(400, "Название не может быть пустым")
    if capacity <= 0:
        raise HTTPException(400, "Вместимость должна быть положительной")
    if name != v.name and db.query(Venue).filter(Venue.name == name).first():
        raise HTTPException(400, "Площадка с таким названием уже существует")
    new_active = "true" in is_active
    scheduled = db.query(Event).filter(Event.venue_id == v.id, Event.status == "scheduled").all()
    if v.is_active and not new_active and scheduled:
        raise HTTPException(409, "На площадке есть запланированные выступления — сначала перенесите их")
    if capacity < v.capacity:
        problems = []
        for ev in scheduled:
            if ev.required_capacity > capacity:
                problems.append(f"'{ev.title}' требует {ev.required_capacity} мест")
            reg_count = active_registrations_count(db, ev.id)
            if reg_count > capacity:
                problems.append(f"на '{ev.title}' уже записано {reg_count} зрителей")
        if problems:
            raise HTTPException(409, "Уменьшение вместимости ломает расписание: " + "; ".join(problems))
    v.name = name
    v.capacity = capacity
    v.location = location.strip()
    v.description = description.strip()
    v.is_active = new_active
    db.commit()
    return {"ok": True, "capacity": v.capacity, "is_active": v.is_active}

@app.post("/api/venues/{venue_id}/toggle")
def api_toggle_venue(venue_id: int, user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    v = db.get(Venue, venue_id)
    if not v:
        raise HTTPException(404, "Площадка не найдена")
    # Не даём закрыть сцену, на которую уже поставлены выступления
    if v.is_active and db.query(Event).filter(Event.venue_id == v.id, Event.status == "scheduled").count() > 0:
        raise HTTPException(409, "На площадке есть запланированные мероприятия — сначала перенесите их")
    v.is_active = not v.is_active
    db.commit()
    return {"ok": True, "is_active": v.is_active}

def parse_resource_needs(form, resource_ids: list[int], db: Session) -> dict[int, int]:
    """Собрать, сколько штук каждого вида оборудования нужно выступлению.
    Для каждого отмеченного resource_ids берём поле qty_<id>; если его нет — 1 штука."""
    needs: dict[int, int] = {}
    for rid in set(resource_ids):
        res = db.get(Resource, rid)
        if not res:
            raise HTTPException(400, f"Вид оборудования #{rid} не найден")
        raw = form.get(f"qty_{rid}")
        try:
            qty = int(raw) if raw not in (None, "") else 1
        except (TypeError, ValueError):
            raise HTTPException(400, f"Некорректное количество для «{res.name}»")
        if qty < 1:
            raise HTTPException(400, f"Количество для «{res.name}» должно быть не меньше 1")
        if qty > res.total_quantity:
            raise HTTPException(400, f"«{res.name}» всего {res.total_quantity} шт. — столько и можно указать")
        needs[rid] = qty
    return needs

@app.post("/api/resources")
def api_create_resource(name: str = Form(...), total_quantity: int = Form(1), kind: str = Form("equipment"),
                        description: str = Form(""),
                        user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    name = name.strip()
    if not name:
        raise HTTPException(400, "Название вида оборудования не может быть пустым")
    if total_quantity < 1:
        raise HTTPException(400, "Количество должно быть ≥ 1")
    if db.query(Resource).filter(Resource.name == name).first():
        raise HTTPException(400, "Такой вид оборудования уже добавлен")
    r = Resource(name=name, total_quantity=total_quantity, kind=kind.strip() or "equipment", description=description.strip())
    db.add(r); db.commit()
    return {"ok": True, "id": r.id}

@app.post("/api/resources/{resource_id}/edit")
def api_edit_resource(resource_id: int, name: str = Form(...), total_quantity: int = Form(...),
                      kind: str = Form("equipment"), description: str = Form(""),
                      user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    r = db.get(Resource, resource_id)
    if not r:
        raise HTTPException(404, "Ресурс не найден")
    name = name.strip()
    if not name:
        raise HTTPException(400, "Название не может быть пустым")
    if total_quantity < 1:
        raise HTTPException(400, "Количество должно быть ≥ 1")
    if name != r.name and db.query(Resource).filter(Resource.name == name).first():
        raise HTTPException(400, "Ресурс с таким названием уже существует")
    peak = get_resource_usage(db, r.id, FESTIVAL_START, FESTIVAL_END)
    if total_quantity < peak:
        raise HTTPException(409, f"В расписании одновременно нужно до {peak} шт. — столько и оставьте")
    r.name = name
    r.kind = kind.strip() or "equipment"
    r.total_quantity = total_quantity
    r.description = description.strip()
    db.commit()
    return {"ok": True, "total_quantity": r.total_quantity}

@app.post("/api/events")
async def api_create_event(request: Request, title: str = Form(...), description: str = Form(""), genre: str = Form(""),
                           speaker: str = Form(""), duration_minutes: int = Form(60), required_capacity: int = Form(0),
                           sound_check_minutes: int = Form(0), needs_sound: bool = Form(True),
                           needs_light: bool = Form(False), needs_projector: bool = Form(False),
                           resource_ids: list[int] = Form([]),
                           user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    if not title.strip():
        raise HTTPException(400, "Название не может быть пустым")
    if duration_minutes < 15 or duration_minutes > 600:
        raise HTTPException(400, "Длительность должна быть от 15 до 600 минут")
    if required_capacity < 0:
        raise HTTPException(400, "Требуемое число мест не может быть отрицательным")
    if not 0 <= sound_check_minutes <= 120:
        raise HTTPException(400, "Саундчек должен быть от 0 до 120 минут")
    needs = parse_resource_needs(await request.form(), resource_ids, db)
    ev = Event(title=title.strip(), description=description, genre=genre, speaker=speaker,
               duration_minutes=duration_minutes, required_capacity=required_capacity, status="draft")
    db.add(ev); db.flush()
    db.add(TechRider(event_id=ev.id, sound_check_minutes=sound_check_minutes, needs_sound=needs_sound,
                     needs_light=needs_light, needs_projector=needs_projector))
    for rid, qty in needs.items():
        db.add(EventResource(event_id=ev.id, resource_id=rid, quantity=qty))
    db.commit()
    return {"ok": True, "id": ev.id}

@app.post("/api/events/{event_id}/edit")
async def api_edit_event(request: Request, event_id: int,
                   title: str | None = Form(None), description: str | None = Form(None),
                   genre: str | None = Form(None), speaker: str | None = Form(None),
                   duration_minutes: int | None = Form(None), required_capacity: int | None = Form(None),
                   status: str | None = Form(None),
                   edit_rider: str | None = Form(None), sound_check_minutes: int | None = Form(None),
                   needs_sound: bool = Form(False), needs_light: bool = Form(False),
                   needs_projector: bool = Form(False),
                   edit_resources: str | None = Form(None), resource_ids: list[int] = Form([]),
                   venue_id: str | None = Form(None), start_time: str | None = Form(None),
                   user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    ev = db.get(Event, event_id)
    if not ev:
        raise HTTPException(404, "Мероприятие не найдено")
    if title is not None:
        if not title.strip():
            raise HTTPException(400, "Название не может быть пустым")
        ev.title = title.strip()
    for attr, val in (("description", description), ("genre", genre), ("speaker", speaker)):
        if val is not None:
            setattr(ev, attr, val.strip())
    if duration_minutes is not None:
        if not 15 <= duration_minutes <= 600:
            raise HTTPException(400, "Длительность должна быть от 15 до 600 минут")
        ev.duration_minutes = duration_minutes
    if required_capacity is not None:
        if required_capacity < 0:
            raise HTTPException(400, "Требуемое число мест не может быть отрицательным")
        ev.required_capacity = required_capacity
    if status is not None and status not in ("draft", "scheduled", "cancelled", "completed", "unplaced"):
        raise HTTPException(400, "Неизвестный статус")
    if edit_rider:
        sc = sound_check_minutes if sound_check_minutes is not None else 0
        if not 0 <= sc <= 120:
            raise HTTPException(400, "Саундчек должен быть от 0 до 120 минут")
        rider = ev.tech_rider or TechRider()
        ev.tech_rider = rider
        rider.sound_check_minutes = sc
        rider.needs_sound = needs_sound
        rider.needs_light = needs_light
        rider.needs_projector = needs_projector
    if edit_resources:
        needs = parse_resource_needs(await request.form(), resource_ids, db)
        db.query(EventResource).filter(EventResource.event_id == ev.id).delete()
        db.flush()
        for rid, qty in needs.items():
            db.add(EventResource(event_id=ev.id, resource_id=rid, quantity=qty))
        db.flush()
        db.expire(ev, ["resource_links"])
    new_status = status or ev.status
    # Всё, что не «запланировано», не держит сцену и не держит записи зрителей.
    if new_status != "scheduled":
        ev.venue_id = None
        ev.start_time = None
        ev.end_time = None
        for reg in ev.registrations:
            if reg.status == "active":
                reg.status = "cancelled"
        ev.status = new_status
        ev.unplaced_reason = "Снято с расписания организатором" if new_status == "unplaced" else ""
        db.commit()
        return {"ok": True, "status": ev.status}
    target_venue = ev.venue_id
    if venue_id:
        try:
            target_venue = int(venue_id)
        except ValueError:
            raise HTTPException(400, "Площадка выбрана некорректно")
    if start_time:
        try:
            start = datetime.fromisoformat(start_time)
        except ValueError:
            raise HTTPException(400, "Некорректное время (формат YYYY-MM-DDTHH:MM)")
    else:
        start = ev.start_time
    if not target_venue or not start:
        raise HTTPException(409, "Для статуса «запланировано» укажите площадку и время")
    # Сначала проверяем обновлённые параметры, и только при чистой проверке сохраняем.
    db.flush()
    conflicts = check_placement(db, ev, target_venue, start)
    cap = db.get(Venue, target_venue).capacity
    reg_count = active_registrations_count(db, ev.id)
    if reg_count > cap:
        conflicts.append(Conflict("registrations_over_capacity", f"Активных записей ({reg_count}) больше вместимости площадки ({cap})", ev.id))
    if conflicts:
        db.rollback()
        raise HTTPException(409, {"conflicts": [c.message for c in conflicts]})
    ev.venue_id = target_venue
    ev.start_time = start
    ev.end_time = event_end(ev)
    ev.status = "scheduled"
    ev.unplaced_reason = ""
    db.commit()
    return {"ok": True, "status": ev.status}

@app.post("/api/events/{event_id}/resources")
def api_set_event_resources(event_id: int, resource_ids: list[int] = Form([]),
                            quantities: list[int] = Form([]),
                            user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    ev = db.get(Event, event_id)
    if not ev:
        raise HTTPException(404)
    qty_by_rid = dict(zip(resource_ids, quantities))
    needs = {}
    for rid in set(resource_ids):
        res = db.get(Resource, rid)
        if not res:
            raise HTTPException(400, f"Вид оборудования #{rid} не найден")
        qty = qty_by_rid.get(rid, 1)
        if qty < 1 or qty > res.total_quantity:
            raise HTTPException(400, f"«{res.name}» нужно от 1 до {res.total_quantity} шт.")
        needs[rid] = qty
    db.query(EventResource).filter(EventResource.event_id == event_id).delete()
    for rid, qty in needs.items():
        db.add(EventResource(event_id=event_id, resource_id=rid, quantity=qty))
    db.commit()
    return {"ok": True}

@app.post("/api/events/{event_id}/confirm-rider")
def api_confirm_rider(event_id: int, contact_name: str = Form(""), contact_phone: str = Form(""),
                      stage_notes: str = Form(""), user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    # Согласование технического райдера с исполнителем.
    ev = db.get(Event, event_id)
    if not ev or not ev.tech_rider:
        raise HTTPException(404)
    ev.tech_rider.contact_name = contact_name
    ev.tech_rider.contact_phone = contact_phone
    ev.tech_rider.stage_notes = (stage_notes + " [райдер согласован]").strip()
    db.commit()
    return {"ok": True, "status": "confirmed"}

@app.post("/api/events/{event_id}/manual-place")
def api_manual_place(event_id: int, venue_id: int = Form(...), start_time: str = Form(...),
                     user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    ev = db.get(Event, event_id)
    if not ev:
        raise HTTPException(404)
    try:
        start = datetime.fromisoformat(start_time)
    except ValueError:
        raise HTTPException(400, "Некорректное время (формат YYYY-MM-DDTHH:MM)")
    # Сначала всё проверяем, и только потом меняем запись в БД:
    # полного расписания с конфликтом быть не должно.
    conflicts = check_placement(db, ev, venue_id, start)
    if conflicts:
        raise HTTPException(409, {"conflicts": [c.message for c in conflicts]})
    ev.venue_id = venue_id
    ev.start_time = start
    ev.end_time = event_end(ev)
    ev.status = "scheduled"
    ev.unplaced_reason = ""
    db.commit()
    return {"ok": True}

@app.post("/api/events/{event_id}/move")
def api_move_event(event_id: int, venue_id: int = Form(...), start_time: str = Form(...),
                   user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    return api_manual_place(event_id, venue_id, start_time, user, db)

@app.post("/api/move")
def api_move_form(event_id: int = Form(...), venue_id: int = Form(...), start_time: str = Form(...),
                  user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    return api_manual_place(event_id, venue_id, start_time, user, db)

@app.post("/api/cancel")
def api_cancel_form(event_id: int = Form(...), user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    return api_set_status(event_id, "cancelled", user, db)

@app.post("/api/events/{event_id}/status")
def api_set_status(event_id: int, status: str = Form(...),
                   user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    if status not in ("draft", "scheduled", "cancelled", "completed", "unplaced"):
        raise HTTPException(400)
    ev = db.get(Event, event_id)
    if not ev:
        raise HTTPException(404)
    if status == "scheduled":
        if not ev.venue_id or not ev.start_time:
            raise HTTPException(409, "Для статуса «запланировано» укажите площадку и время")
        conflicts = check_placement(db, ev, ev.venue_id, ev.start_time)
        if conflicts:
            raise HTTPException(409, {"conflicts": [c.message for c in conflicts]})
        ev.end_time = event_end(ev)
        ev.unplaced_reason = ""
    if status in ("cancelled", "draft", "unplaced"):
        # Вместе с выступлением снимаем регистрации; сцена и оборудование освобождаются автоматически
        for reg in ev.registrations:
            if reg.status == "active":
                reg.status = "cancelled"
        ev.venue_id = None
        ev.start_time = None
        ev.end_time = None
    ev.status = status
    ev.unplaced_reason = "Снято с расписания организатором" if status == "unplaced" else ""
    db.commit()
    return {"ok": True, "status": status}

@app.post("/api/schedule/generate")
def api_generate_schedule(mode: str = Form("optimized"),
                          user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    inp = to_input(db)
    result = build_optimized(inp) if mode == "optimized" else build_baseline(inp)
    apply_schedule(db, result)
    return {
        "ok": True, "mode": mode, "placed": len(result.placements),
        "total": len(inp.events),
        "complete": len(result.placements) == len(inp.events),
        "unplaced": [{"id": eid, "title": next(e.title for e in inp.events if e.id == eid), "reasons": reasons}
                     for eid, reasons in result.unplaced.items()],
        "violations": hard_violations(inp, result),
        "baseline": {"placed": len(build_baseline(inp).placements)},
        "optimized_idle": _idle_score(inp, result),
    }

@app.post("/api/conflicts/scan")
def api_scan_conflicts(user: User = Depends(require_organizer), db: Session = Depends(get_db)):
    return {"ok": True, "conflicts": find_conflicts_for_schedule(db),
            "unplaced": [{"id": e.id, "title": e.title,
                          "reasons": [e.unplaced_reason or (
                              "черновик: ещё не размещено в расписании" if e.status == "draft"
                              else "нет свободного временного интервала с учётом всех ограничений")]}
                         for e in db.query(Event).filter(Event.status.in_(["unplaced", "draft"])).all()]}

# ---------- API для посетителя ----------
@app.post("/api/events/{event_id}/register")
def api_register(event_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    if user.role != "visitor":
        raise HTTPException(403, "Регистрация на мероприятия доступна только посетителям")
    ev = db.get(Event, event_id)
    if not ev or ev.status != "scheduled":
        raise HTTPException(409, "Мероприятие не запланировано")
    # Отменённую регистрацию можно переиспользовать, а активную — никак нельзя дублировать
    # (в таблице ещё и уникальный индекс на пару user_id/event_id стоит).
    existing = db.query(Registration).filter(Registration.user_id == user.id, Registration.event_id == event_id).first()
    if existing and existing.status == "active":
        raise HTTPException(409, "Вы уже зарегистрированы на это мероприятие")
    cap = ev.venue.capacity if ev.venue else 0
    count = active_registrations_count(db, event_id)
    if count >= cap:
        raise HTTPException(409, "Нет свободных мест")
    reg = existing or Registration(user_id=user.id, event_id=event_id)
    reg.status = "active"
    db.add(reg)
    db.commit()
    return {"ok": True, "remaining": cap - count - 1}

@app.post("/api/events/{event_id}/unregister")
def api_unregister(event_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    reg = db.query(Registration).filter(Registration.user_id == user.id, Registration.event_id == event_id).first()
    if not reg or reg.status != "active":
        raise HTTPException(404, "Активная регистрация не найдена")
    reg.status = "cancelled"
    db.commit()
    return {"ok": True}

@app.get("/api/state")
def api_state(db: Session = Depends(get_db)):
    return {"events": len(db.query(Event).all()), "venues": len(db.query(Venue).all())}

@app.get("/health")
def health(db: Session = Depends(get_db)):
    # Простая проверка, что приложение и БД отвечают.
    db.query(Event.id).limit(1).all()
    return {"ok": True}
