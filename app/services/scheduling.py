from __future__ import annotations
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import select
from ..models import Event, Venue, Resource, EventResource, Registration, TechRider

FESTIVAL_START = datetime(2026, 7, 10, 10, 0)
FESTIVAL_END = datetime(2026, 7, 12, 23, 0)
SLOT_STEP_MINUTES = 15

@dataclass
class Conflict:
    kind: str
    message: str
    event_id: int | None = None
    related_event_id: int | None = None

@dataclass
class PlacementResult:
    placed: list[int] = field(default_factory=list)
    unplaced: list[dict] = field(default_factory=list)  # {event_id, title, reasons:[]}
    conflicts: list[Conflict] = field(default_factory=list)

def event_end(ev: Event) -> Optional[datetime]:
    if ev.start_time is None:
        return None
    return ev.start_time + timedelta(minutes=ev.duration_minutes)

def event_block_start(ev: Event) -> Optional[datetime]:
    """Thematic constraint: venue blocked earlier for soundcheck."""
    if ev.start_time is None:
        return None
    sc = ev.tech_rider.sound_check_minutes if ev.tech_rider else 0
    return ev.start_time - timedelta(minutes=max(0, sc))

def overlaps(a_start, a_end, b_start, b_end) -> bool:
    return a_start < b_end and b_start < a_end

def get_resource_usage(db: Session, resource_id: int, start: datetime, end: datetime, exclude_event_id: int | None = None) -> int:
    """Peak simultaneous usage of a resource in [start, end) across scheduled events.

    Resource occupation includes soundcheck block (thematic rule for music festival).
    """
    q = (
        select(Event, EventResource.quantity)
        .join(EventResource, EventResource.event_id == Event.id)
        .where(
            EventResource.resource_id == resource_id,
            Event.status == "scheduled",
            Event.start_time.is_not(None),
        )
    )
    usage = []
    for ev, qty in db.execute(q).all():
        if exclude_event_id and ev.id == exclude_event_id:
            continue
        ev_start = event_block_start(ev)
        ev_end = event_end(ev)
        if ev_start and ev_end and overlaps(start, end, ev_start, ev_end):
            usage.append((ev_start, ev_end, qty))
    points = {start, end}
    for s, e, _ in usage:
        points.add(max(start, s))
        points.add(min(end, e))
    peak = 0
    for pt in sorted(points):
        peak = max(peak, sum(qty for s, e, qty in usage if s <= pt < e))
    return peak

def active_registrations_count(db: Session, event_id: int) -> int:
    return db.query(Registration).filter(Registration.event_id == event_id, Registration.status == "active").count()

def venue_conflicts(db: Session, ev: Event, venue_id: int, start: datetime, end: datetime, ignore_event_id: int | None = None) -> list[Conflict]:
    conflicts = []
    venue = db.get(Venue, venue_id)
    if not venue:
        return [Conflict("venue_missing", "Площадка не найдена", ev.id)]
    if not venue.is_active:
        conflicts.append(Conflict("venue_inactive", f"Площадка '{venue.name}' недоступна (неактивна)", ev.id))
    if ev.required_capacity > venue.capacity:
        conflicts.append(Conflict("capacity_venue", f"Требуемая вместимость ({ev.required_capacity}) превышает вместимость площадки '{venue.name}' ({venue.capacity})", ev.id))
    # thematic: soundcheck block
    block_start = start - timedelta(minutes=(ev.tech_rider.sound_check_minutes if ev.tech_rider else 0))
    if block_start < FESTIVAL_START or end > FESTIVAL_END:
        conflicts.append(Conflict("outside_window", f"Мероприятие выходит за рамки фестиваля ({FESTIVAL_START:%d.%m %H:%M} - {FESTIVAL_END:%d.%m %H:%M}) с учётом саундчека", ev.id))
    # overlap with other events on same venue (including their soundcheck blocks)
    others = db.query(Event).filter(Event.venue_id == venue_id, Event.status == "scheduled", Event.start_time.is_not(None)).all()
    for other in others:
        if ignore_event_id and other.id == ignore_event_id:
            continue
        o_start = event_block_start(other)
        o_end = event_end(other)
        if o_start and o_end and overlaps(block_start, end, o_start, o_end):
            conflicts.append(Conflict("venue_overlap", f"Пересечение с '{other.title}' на площадке '{venue.name}' ({o_start:%d.%m %H:%M}-{o_end:%d.%m %H:%M} с учётом саундчека)", ev.id, other.id))
    # performer conflict (thematic realism): same speaker cannot perform at overlapping times anywhere
    if ev.speaker:
        speaker_events = db.query(Event).filter(Event.status == "scheduled", Event.start_time.is_not(None), Event.speaker == ev.speaker).all()
        for other in speaker_events:
            if ignore_event_id and other.id == ignore_event_id:
                continue
            o_start = event_block_start(other)
            o_end = event_end(other)
            if o_start and o_end and overlaps(block_start, end, o_start, o_end):
                conflicts.append(Conflict("speaker_overlap", f"Исполнитель '{ev.speaker}' уже занят в '{other.title}'", ev.id, other.id))
    return conflicts

def resource_conflicts(db: Session, ev: Event, start: datetime, end: datetime, ignore_event_id: int | None = None) -> list[Conflict]:
    conflicts = []
    links = db.query(EventResource).filter(EventResource.event_id == ev.id).all()
    for link in links:
        res = db.get(Resource, link.resource_id)
        if not res:
            conflicts.append(Conflict("resource_missing", f"Ресурс #{link.resource_id} не найден", ev.id))
            continue
        used = get_resource_usage(db, res.id, start, end, exclude_event_id=ignore_event_id)
        if used + link.quantity > res.total_quantity:
            conflicts.append(Conflict("resource_overbook", f"Ресурс '{res.name}': нужно {link.quantity}, свободно {max(0, res.total_quantity - used)} из {res.total_quantity}", ev.id))
    return conflicts

def check_placement(db: Session, ev: Event, venue_id: int, start: datetime) -> list[Conflict]:
    end = start + timedelta(minutes=ev.duration_minutes)
    conflicts = []
    conflicts.extend(venue_conflicts(db, ev, venue_id, start, end, ignore_event_id=ev.id))
    conflicts.extend(resource_conflicts(db, ev, start, end, ignore_event_id=ev.id))
    # capacity vs registrations? not needed for placement but good rule
    return conflicts

def find_conflicts_for_schedule(db: Session) -> list[dict]:
    """Scan all scheduled events and report conflicts."""
    events = db.query(Event).filter(Event.status == "scheduled", Event.start_time.is_not(None), Event.venue_id.is_not(None)).all()
    report = []
    for ev in events:
        issues = check_placement(db, ev, ev.venue_id, ev.start_time)
        # check_placement compares against others including itself ignored; but we also want to detect mutual overlaps once
        # Also detect registrations over venue capacity
        if ev.venue and ev.required_capacity > ev.venue.capacity:
            pass # already included
        reg_count = active_registrations_count(db, ev.id)
        cap = ev.venue.capacity if ev.venue else 0
        if cap and reg_count > cap:
            issues.append(Conflict("registrations_over_capacity", f"Активных регистраций ({reg_count}) больше вместимости площадки ({cap})", ev.id))
        if issues:
            report.append({
                "event_id": ev.id,
                "title": ev.title,
                "issues": [{"kind": c.kind, "message": c.message, "related_event_id": c.related_event_id} for c in issues]
            })
    # also find duplicates/overlaps more explicitly (pairwise) for clarity
    # pairwise venue overlaps
    by_venue = {}
    for ev in events:
        by_venue.setdefault(ev.venue_id, []).append(ev)
    for venue_id, evs in by_venue.items():
        evs_sorted = sorted(evs, key=lambda x: x.start_time)
        for i in range(len(evs_sorted)):
            for j in range(i+1, len(evs_sorted)):
                a, b = evs_sorted[i], evs_sorted[j]
                a_s, a_e = event_block_start(a), event_end(a)
                b_s, b_e = event_block_start(b), event_end(b)
                if a_s and a_e and b_s and b_e and overlaps(a_s, a_e, b_s, b_e):
                    # ensure reported
                    msg = f"Пересечение на одной площадке: '{a.title}' и '{b.title}'"
                    _ensure_report(report, a, "venue_overlap_pair", msg, b.id)
                    _ensure_report(report, b, "venue_overlap_pair", msg, a.id)
    # resource overuse
    resources = db.query(Resource).all()
    for res in resources:
        # check each scheduled event interval
        for ev in events:
            links = [l for l in ev.resource_links if l.resource_id == res.id]
            if not links:
                continue
            qty = sum(l.quantity for l in links)
            used = get_resource_usage(db, res.id, event_block_start(ev), event_end(ev), exclude_event_id=None)
            # used includes ev itself and considers soundcheck blocks; compare to total
            if used > res.total_quantity:
                _ensure_report(report, ev, "resource_overbook_pair", f"Перегрузка ресурса '{res.name}': используется {used} из {res.total_quantity}", None)
    return report

def _ensure_report(report, ev, kind, message, related_id):
    for r in report:
        if r["event_id"] == ev.id:
            if not any(i["kind"] == kind and i["message"] == message for i in r["issues"]):
                r["issues"].append({"kind": kind, "message": message, "related_event_id": related_id})
            return
    report.append({"event_id": ev.id, "title": ev.title, "issues": [{"kind": kind, "message": message, "related_event_id": related_id}]})

def collect_unplaced(db: Session) -> list[dict]:
    # events not scheduled or cancelled? unplaced = status draft or explicitly marked? We'll use status != scheduled and != cancelled as unplaced candidates, but better: status == 'draft' or 'unplaced'
    rows = db.query(Event).filter(Event.status.in_(["draft", "unplaced"])).all()
    result = []
    for ev in rows:
        result.append({"event_id": ev.id, "title": ev.title, "reasons": ["Мероприятие не размещено в расписании"]})
    return result
