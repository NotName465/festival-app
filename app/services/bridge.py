from __future__ import annotations
"""Bridge between DB models and the pure scheduling algorithm."""
from datetime import datetime
from sqlalchemy.orm import Session
from .algorithm import (
    SchedulerInput, VenueData, ResourceData, EventData,
    ScheduleResult, build_baseline, build_optimized,
)
from ..models import Event, Venue, Resource, EventResource

FESTIVAL_START = datetime(2026, 7, 10, 10, 0)
FESTIVAL_END = datetime(2026, 7, 12, 23, 0)

def to_input(db: Session) -> SchedulerInput:
    venues = [VenueData(v.id, v.name, v.capacity, v.is_active) for v in db.query(Venue).all()]
    resources = [ResourceData(r.id, r.name, r.total_quantity) for r in db.query(Resource).all()]
    events = []
    for e in db.query(Event).all():
        if e.status in ("cancelled", "completed"):
            continue
        needs = {l.resource_id: l.quantity for l in db.query(EventResource).filter(EventResource.event_id == e.id).all()}
        sc = e.tech_rider.sound_check_minutes if e.tech_rider else 0
        events.append(EventData(
            id=e.id, title=e.title, duration_minutes=e.duration_minutes,
            required_capacity=e.required_capacity,
            sound_check_minutes=sc if (e.tech_rider and e.tech_rider.needs_sound) else 0,
            speaker=e.speaker or "", resource_needs=needs,
            locked_venue_id=e.venue_id if e.status == "scheduled" else None,
            locked_start=e.start_time if e.status == "scheduled" else None,
            locked=(e.status == "scheduled"),
        ))
    return SchedulerInput(events=events, venues=venues, resources=resources,
                          day_start=FESTIVAL_START, day_end=FESTIVAL_END)

def apply_schedule(db: Session, result: ScheduleResult) -> None:
    """Persist placements, unplaced reasons, registrations cleanup and resource usage.""" 
    from ..services.scheduling import active_registrations_count
    for e in db.query(Event).all():
        if e.status in ("cancelled", "completed"):
            continue
        p = result.placements.get(e.id)
        if p:
            e.venue_id = p.venue_id
            e.start_time = p.start
            e.end_time = p.end
            e.status = "scheduled"
        else:
            e.venue_id = None
            e.start_time = None
            e.end_time = None
            e.status = "unplaced"
            # cancel registrations for unplaced events
            for reg in e.registrations:
                if reg.status == "active":
                    reg.status = "cancelled"
    db.commit()
