from __future__ import annotations
# Алгоритм расписания. Здесь нет обращений к БД — только списки/словари,
# чтобы можно было гонять эксперименты на сгенерированных наборах.
#
# Идея простая: сначала пробуем расставить по нескольким разумным порядкам
# (длинные первые, сложные по вместимости, дефицитные по оборудованию),
# потом пытаемся подвинуть уже размещённые выступления пораньше.
# Каждый кандидат прогоняется через _reason_check, поэтому нарушений не бывает.
# Если ничего не подходит — событие падает в unplaced с текстом причины.
#
# База для сравнения: самая простая расстановка «по порядку, по часам,
# первая свободная площадка» — примерно так мы и делали бы вручную в Excel.
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Iterable

SLOT_MINUTES = 15

@dataclass
class VenueData:
    id: int
    name: str
    capacity: int
    is_active: bool = True
    cost: float = 1.0

@dataclass
class ResourceData:
    id: int
    name: str
    total_quantity: int

@dataclass
class EventData:
    id: int
    title: str
    duration_minutes: int
    required_capacity: int
    sound_check_minutes: int
    speaker: str
    resource_needs: dict[int, int] = field(default_factory=dict)  # resource_id -> quantity
    locked_venue_id: int | None = None
    locked_start: datetime | None = None
    locked: bool = False

@dataclass
class SchedulerInput:
    events: list[EventData]
    venues: list[VenueData]
    resources: list[ResourceData]
    day_start: datetime
    day_end: datetime

@dataclass
class Placement:
    event_id: int
    venue_id: int
    start: datetime
    end: datetime
    block_start: datetime

@dataclass
class ScheduleResult:
    placements: dict[int, Placement] = field(default_factory=dict)
    unplaced: dict[int, list[str]] = field(default_factory=dict)
    iterations: int = 0

def _slots(day_start: datetime, day_end: datetime, step: int = SLOT_MINUTES) -> list[datetime]:
    out = []
    t = day_start
    while t + timedelta(minutes=step) <= day_end + timedelta(minutes=step):
        out.append(t)
        t += timedelta(minutes=step)
    return out

def _block_start(ev: EventData, start: datetime) -> datetime:
    return start - timedelta(minutes=max(0, ev.sound_check_minutes))

def _end(ev: EventData, start: datetime) -> datetime:
    return start + timedelta(minutes=ev.duration_minutes)

def _overlaps(a0, a1, b0, b1) -> bool:
    return a0 < b1 and b0 < a1

def _reason_check(inp: SchedulerInput, ev: EventData, venue: VenueData, start: datetime, placements: dict[int, Placement], by_id: dict[int, EventData]) -> list[str]:
    reasons = []
    block0 = _block_start(ev, start)
    end = _end(ev, start)
    if not venue.is_active:
        reasons.append(f"площадка «{venue.name}» недоступна")
    if ev.required_capacity > venue.capacity:
        reasons.append(f"вместимость «{venue.name}» ({venue.capacity}) < требуемой ({ev.required_capacity})")
    if block0 < inp.day_start or end > inp.day_end:
        reasons.append("выход за временные рамки фестиваля / саундчек до открытия")
    if ev.locked_venue_id and ev.locked_venue_id != venue.id:
        reasons.append("закреплена за другой площадкой")
    # Занятость сцены с учётом саундчеков
    for pid, p in placements.items():
        other = by_id[pid]
        if p.venue_id == venue.id:
            if _overlaps(block0, end, p.block_start, p.end):
                reasons.append(f"пересечение на площадке «{venue.name}» с «{other.title}»")
                break
    # Один исполнитель не может совпасть сам с собой по времени
    if ev.speaker:
        for pid, p in placements.items():
            other = by_id[pid]
            if other.speaker == ev.speaker and _overlaps(block0, end, p.block_start, p.end):
                reasons.append(f"исполнитель «{ev.speaker}» занят в «{other.title}»")
                break
    # Проверка оборудования: смотрим пик на границах интервалов
    for rid, need in ev.resource_needs.items():
        res = next((r for r in inp.resources if r.id == rid), None)
        if res is None:
            reasons.append(f"ресурс #{rid} отсутствует")
            continue
        peak = 0
        # Собираем все границы интервалов и ищем максимум одновременного использования
        points = {block0, end}
        for pid, p in placements.items():
            other = by_id[pid]
            if p.block_start < end and block0 < p.end:
                points.add(max(block0, p.block_start))
                points.add(min(end, p.end))
        for pt in sorted(points):
            used = 0
            for pid, p in placements.items():
                other = by_id[pid]
                if _overlaps(block0, end, p.block_start, p.end) and p.block_start <= pt < p.end:
                    used += other.resource_needs.get(rid, 0)
            peak = max(peak, used)
        if peak + need > res.total_quantity:
            reasons.append(f"ресурс «{res.name}»: требуется {need}, занято {peak} из {res.total_quantity}")
    return reasons

def _why_unplaceable(inp: SchedulerInput, ev: EventData) -> list[str]:
    reasons = []
    venues = [v for v in inp.venues if v.is_active and v.capacity >= ev.required_capacity]
    if not venues:
        reasons.append(f"нет доступной площадки вместимостью ≥ {ev.required_capacity}")
    if ev.duration_minutes + max(0, ev.sound_check_minutes) > int((inp.day_end - inp.day_start).total_seconds() // 60):
        reasons.append("длительность с саундчеком превышает окно фестиваля")
    for rid, need in ev.resource_needs.items():
        res = next((r for r in inp.resources if r.id == rid), None)
        if res is None:
            reasons.append(f"ресурс #{rid} отсутствует")
        elif need > res.total_quantity:
            reasons.append(f"ресурс «{res.name}»: требуется {need} > всего {res.total_quantity}")
    if ev.locked_venue_id:
        v = next((x for x in inp.venues if x.id == ev.locked_venue_id), None)
        if not v:
            reasons.append("закреплённая площадка не найдена")
    return reasons or ["нет свободного временного интервала с учётом всех ограничений"]

def _run_greedy(inp: SchedulerInput, ordered_events: list[EventData], slots: list[datetime], venue_order: list[VenueData]) -> ScheduleResult:
    res = ScheduleResult()
    by_id = {e.id: e for e in inp.events}
    for ev in ordered_events:
        candidate_venues = venue_order if ev.locked_venue_id is None else [v for v in venue_order if v.id == ev.locked_venue_id]
        if ev.locked_start is not None and ev.locked:
            for v in candidate_venues:
                r = _reason_check(inp, ev, v, ev.locked_start, res.placements, by_id)
                if not r:
                    res.placements[ev.id] = Placement(ev.id, v.id, ev.locked_start, _end(ev, ev.locked_start), _block_start(ev, ev.locked_start))
                    break
            else:
                res.unplaced[ev.id] = _why_unplaceable(inp, ev)
            continue
        best = None
        for start in slots:
            if ev.locked_start is not None and start != ev.locked_start:
                continue
            for v in candidate_venues:
                r = _reason_check(inp, ev, v, start, res.placements, by_id)
                if not r:
                    best = Placement(ev.id, v.id, start, _end(ev, start), _block_start(ev, start))
                    break
            if best:
                break
        if best:
            res.placements[ev.id] = best
        else:
            res.unplaced[ev.id] = _why_unplaceable(inp, ev)
    res.iterations = len(ordered_events)
    return res

def _idle_score(inp: SchedulerInput, result: ScheduleResult) -> float:
    # Простой площадок: от начала фестиваля до конца последнего выступления
    # минус время, когда площадка реально занята (саундчек тоже считаем занятым).
    by_id = {e.id: e for e in inp.events}
    used_venues = {p.venue_id for p in result.placements.values()}
    idle = 0.0
    for vid in used_venues:
        ps = sorted([p for p in result.placements.values() if p.venue_id == vid], key=lambda x: x.block_start)
        if not ps:
            continue
        first = ps[0].block_start
        last = max(p.end for p in ps)
        occupied = sum(int((p.end - p.block_start).total_seconds() // 60) for p in ps)
        idle += int((last - inp.day_start).total_seconds() // 60) - occupied
    return idle

def _quality(inp: SchedulerInput, result: ScheduleResult) -> tuple[int, float]:
    # Чем больше, тем лучше: сначала количество размещенных, потом меньше простой.
    return (len(result.placements), -_idle_score(inp, result))

def _is_better(inp, a: ScheduleResult, b: ScheduleResult) -> bool:
    return _quality(inp, a) > _quality(inp, b)

def _orders(inp: SchedulerInput) -> list[list[EventData]]:
    scarce = {rid: sum(1 for e in inp.events if rid in e.resource_needs) for rid in [r.id for r in inp.resources]}
    def key_scarce(e):
        return (-sum(scarce.get(r, 0) for r in e.resource_needs), -e.duration_minutes, -e.required_capacity)
    return [
        list(inp.events),  # как записано в программе
        sorted(inp.events, key=lambda e: (-e.duration_minutes, -e.required_capacity)),  # сначала длинные
        sorted(inp.events, key=lambda e: (-e.required_capacity, -e.duration_minutes)),  # сначала требовательные к сцене
        sorted(inp.events, key=key_scarce),  # сначала те, кому нужен редкий свет/звук
        sorted(inp.events, key=lambda e: (e.duration_minutes, e.required_capacity)),  # сначала короткие
    ]

def build_baseline(inp: SchedulerInput) -> ScheduleResult:
    # Простой способ для сравнения: шаг 1 час, порядок как в программе, первая подходящая сцена.
    slots = _slots(inp.day_start, inp.day_end, step=60)
    venues = sorted(inp.venues, key=lambda v: (-v.capacity, v.id))
    return _run_greedy(inp, list(inp.events), slots, venues)

def build_optimized(inp: SchedulerInput) -> ScheduleResult:
    slots = _slots(inp.day_start, inp.day_end)
    venue_orders = [
        sorted(inp.venues, key=lambda v: (-v.capacity, v.id)),
        sorted(inp.venues, key=lambda v: (v.capacity, v.id)),
        list(inp.venues),
    ]
    best = build_baseline(inp)
    for venues in venue_orders:
        for ordered in _orders(inp):
            cand = _run_greedy(inp, ordered, slots, venues)
            if _is_better(inp, cand, best):
                best = cand
    # Локальное улучшение: пробуем сдвинуть каждое выступление на более раннее время / другую сцену
    by_id = {e.id: e for e in inp.events}
    improved = True
    rounds = 0
    while improved and rounds < 5:
        improved = False
        rounds += 1
        for eid in list(best.placements.keys()):
            ev = by_id[eid]
            current = best.placements[eid]
            trial = ScheduleResult(
                placements={k: v for k, v in best.placements.items() if k != eid},
                unplaced=dict(best.unplaced),
            )
            for start in [s for s in slots if s < current.start]:
                for v in inp.venues:
                    r = _reason_check(inp, ev, v, start, trial.placements, by_id)
                    if not r:
                        trial.placements[eid] = Placement(eid, v.id, start, _end(ev, start), _block_start(ev, start))
                        if _is_better(inp, trial, best):
                            best = ScheduleResult(placements=dict(trial.placements), unplaced=dict(trial.unplaced))
                            improved = True
                        del trial.placements[eid]
                        break
                if improved:
                    break
            if improved:
                break
    best.iterations = len(venue_orders) * sum(1 for _ in _orders(inp)) + rounds * len(best.placements)
    return best

def hard_violations(inp: SchedulerInput, result: ScheduleResult) -> dict[str, int]:
    # Считаем нарушения жёстких ограничений по видам; у корректного расписания везде 0.
    by_id = {e.id: e for e in inp.events}
    counts = {"venue_missing": 0, "venue_inactive": 0, "capacity": 0, "window": 0, "venue_overlap": 0, "speaker_overlap": 0, "resource": 0}
    venue_map = {v.id: v for v in inp.venues}
    for eid, p in result.placements.items():
        ev = by_id[eid]
        v = venue_map.get(p.venue_id)
        if v is None:
            counts["venue_missing"] += 1
            continue
        if not v.is_active:
            counts["venue_inactive"] += 1
        if ev.required_capacity > v.capacity:
            counts["capacity"] += 1
        if p.block_start < inp.day_start or p.end > inp.day_end:
            counts["window"] += 1
        for oid, op in result.placements.items():
            if oid <= eid:
                continue
            if op.venue_id == p.venue_id and _overlaps(p.block_start, p.end, op.block_start, op.end):
                counts["venue_overlap"] += 1
            if ev.speaker and ev.speaker == by_id[oid].speaker and _overlaps(p.block_start, p.end, op.block_start, op.end):
                counts["speaker_overlap"] += 1
        for rid, need in ev.resource_needs.items():
            res = next((r for r in inp.resources if r.id == rid), None)
            if res is None:
                counts["resource"] += 1
                continue
            # Пиковая занятость внутри блока этого выступления
            points = {p.block_start, p.end}
            for oid, op in result.placements.items():
                if _overlaps(p.block_start, p.end, op.block_start, op.end):
                    points.add(max(p.block_start, op.block_start))
                    points.add(min(p.end, op.end))
            peak = 0
            for pt in sorted(points):
                used = sum(by_id[oid].resource_needs.get(rid, 0)
                           for oid, op in result.placements.items()
                           if op.block_start <= pt < op.end)
                peak = max(peak, used)
            if peak > res.total_quantity:
                counts["resource"] += 1
    return counts
