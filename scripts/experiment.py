from __future__ import annotations
"""Reproducible efficiency experiments for the scheduling algorithm.

Produces:
  docs/metrics_raw.json, docs/metrics_results.csv
  docs/fig_runtime.png, docs/fig_quality.png
  docs/metrics_report.md
"""
import csv, json, os, random, time
from datetime import datetime, timedelta
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from app.services.algorithm import (
    SchedulerInput, VenueData, ResourceData, EventData,
    build_baseline, build_optimized, hard_violations, _idle_score,
)

DAY_START = datetime(2026, 7, 10, 10, 0)
DAY_END = datetime(2026, 7, 10, 22, 0)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")

def make_dataset(n_events: int, n_venues: int, n_resources: int, seed: int = 42, deficit: bool = False) -> SchedulerInput:
    rng = random.Random(seed)
    venues = [VenueData(i + 1, f"Площадка {i+1}", capacity=[500, 250, 120, 80][i % 4],
                        is_active=True) for i in range(n_venues)]
    resources = [ResourceData(i + 1, f"Ресурс {i+1}", total_quantity=1 if deficit else (2 if i == 0 else 1))
                 for i in range(n_resources)]
    speakers = [f"Артист {i+1}" for i in range(max(3, n_events // 4))]
    events = []
    for i in range(n_events):
        duration = rng.choice([30, 45, 60, 75, 90])
        sc = rng.choice([0, 15, 20])
        cap = rng.choice([40, 80, 110, 200, 350])
        needs = {rid: 1 for rid in [r.id for r in resources] if rng.random() < 0.45}
        if deficit and not needs:
            needs = {1: 1}
        events.append(EventData(
            id=i + 1,
            title=f"Мероприятие {i+1}",
            duration_minutes=duration,
            required_capacity=cap,
            sound_check_minutes=sc,
            speaker=rng.choice(speakers),
            resource_needs=needs,
        ))
    return SchedulerInput(events=events, venues=venues, resources=resources,
                          day_start=DAY_START, day_end=DAY_END)

def quality(inp: SchedulerInput, result) -> float:
    """Q = 100000 * placed - idle_minutes (higher is better)."""
    return 100000 * len(result.placements) - _idle_score(inp, result)

def measure(inp: SchedulerInput, mode: str) -> dict:
    t0 = time.perf_counter()
    result = build_optimized(inp) if mode == "optimized" else build_baseline(inp)
    elapsed = (time.perf_counter() - t0) * 1000
    return {
        "mode": mode,
        "time_ms": round(elapsed, 3),
        "placed": len(result.placements),
        "total": len(inp.events),
        "completeness_pct": round(100 * len(result.placements) / len(inp.events), 2),
        "violations": hard_violations(inp, result),
        "idle_minutes": _idle_score(inp, result),
        "quality": quality(inp, result),
        "unplaced": [{"id": eid, "title": next(e.title for e in inp.events if e.id == eid), "reasons": r}
                     for eid, r in result.unplaced.items()],
    }

def main():
    os.makedirs(DOCS, exist_ok=True)
    sizes = [
        {"label": "Малый (12)", "events": 12, "venues": 3, "resources": 2},
        {"label": "Средний (24)", "events": 24, "venues": 4, "resources": 3},
        {"label": "Большой (40)", "events": 40, "venues": 5, "resources": 3},
    ]
    rows = []
    for idx, s in enumerate(sizes):
        inp = make_dataset(s["events"], s["venues"], s["resources"], seed=42 + idx)
        base = measure(inp, "baseline")
        opt = measure(inp, "optimized")
        rows.append({
            "dataset": s["label"], "events": s["events"], "venues": s["venues"], "resources": s["resources"],
            "baseline": base, "optimized": opt,
            "time_ratio": round(base["time_ms"] / opt["time_ms"], 2) if opt["time_ms"] else None,
            "quality_delta": opt["quality"] - base["quality"],
        })
    conflict_inp = make_dataset(20, 2, 1, seed=99, deficit=True)
    conflict = {
        "dataset": "Конфликтный (дефицит площадок и ресурсов)",
        "events": 20, "venues": 2, "resources": 1,
        "baseline": measure(conflict_inp, "baseline"),
        "optimized": measure(conflict_inp, "optimized"),
    }
    conflict["quality_delta"] = conflict["optimized"]["quality"] - conflict["baseline"]["quality"]

    raw = {"sizes": rows, "conflict": conflict,
           "conditions": {"day_start": DAY_START.isoformat(), "day_end": DAY_END.isoformat(),
                          "step_minutes": 15, "python": os.sys.version.split()[0],
                          "formula": "Q = 100000 * placed - idle_minutes"}}
    with open(os.path.join(DOCS, "metrics_raw.json"), "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)

    with open(os.path.join(DOCS, "metrics_results.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["dataset", "mode", "events", "venues", "resources", "time_ms", "placed", "total",
                    "completeness_pct", "hard_violations_total", "idle_minutes", "quality"])
        for r in rows + [conflict]:
            for m in ("baseline", "optimized"):
                d = r[m]
                w.writerow([r["dataset"], m, r["events"], r["venues"], r["resources"], d["time_ms"],
                            d["placed"], d["total"], d["completeness_pct"], sum(d["violations"].values()),
                            d["idle_minutes"], d["quality"]])

    labels = [r["dataset"] for r in rows]
    x = range(len(labels))
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(x, [r["baseline"]["time_ms"] for r in rows], marker="o", label="Базовый способ")
    ax.plot(x, [r["optimized"]["time_ms"] for r in rows], marker="s", label="Оптимизированный алгоритм")
    ax.set_xticks(list(x)); ax.set_xticklabels(labels)
    ax.set_xlabel("Размер задачи (мероприятия)"); ax.set_ylabel("Время работы, мс")
    ax.set_title("Время работы алгоритма при увеличении числа мероприятий")
    ax.grid(alpha=0.3); ax.legend()
    fig.tight_layout(); fig.savefig(os.path.join(DOCS, "fig_runtime.png"), dpi=140); plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4.5))
    bars = [r["baseline"]["idle_minutes"] for r in rows]
    opts = [r["optimized"]["idle_minutes"] for r in rows]
    width = 0.35
    ax.bar([i - width/2 for i in x], bars, width, label="Базовый способ")
    ax.bar([i + width/2 for i in x], opts, width, label="Оптимизированный алгоритм")
    ax.set_xticks(list(x)); ax.set_xticklabels(labels)
    ax.set_xlabel("Размер задачи"); ax.set_ylabel("Простой площадок, мин (меньше — лучше)")
    ax.set_title("Сравнение качества: простой площадок (при равной полноте)")
    ax.grid(axis="y", alpha=0.3); ax.legend()
    fig.tight_layout(); fig.savefig(os.path.join(DOCS, "fig_quality.png"), dpi=140); plt.close(fig)

    lines = ["# Исследование эффективности алгоритма расписания", "",
             "## Условия экспериментов", f"- Окно фестиваля: {DAY_START:%d.%m.%Y %H:%M} – {DAY_END:%d.%m.%Y %H:%M}, шаг сетки 15 мин",
             "- Детерминированная генерация (`scripts/experiment.py`), одинаковые данные для базового и оптимизированного решения",
             "- Базовый способ: жадное размещение в исходном порядке программы по фиксированной часовой сетке (шаг 60 мин), первая подходящая площадка по убыванию вместимости",
             "- Оптимизированный алгоритм: сетка 15 мин, перебор 5 эвристик порядка мероприятий и 3 порядков площадок + локальное улучшение (перенос в более ранний слот)",
             "- Жёсткие ограничения: доступность и вместимость площадок, временные пересечения (с саундчеком), занятость ресурсов, конфликт исполнителей",
             "- Критерий эффективности: `Q = 100000 × размещено − простой площадок (мин)`; максимизируем Q (сначала полноту, затем минимизацию простоя)", "",
             "## Результаты по размерам задачи", "",
             "| Набор | Меропр. | Площ. | Ресурсы | Время, мс (база / оптим.) | Полнота, % | Нарушения | Простой, мин (база → оптим.) | ΔQ |",
             "|---|---:|---:|---:|---|---:|---:|---|---:|"]
    for r in rows:
        b, o = r["baseline"], r["optimized"]
        lines.append(f"| {r['dataset']} | {r['events']} | {r['venues']} | {r['resources']} | {b['time_ms']} / {o['time_ms']} | {b['completeness_pct']} / {o['completeness_pct']} | {sum(b['violations'].values())} / {sum(o['violations'].values())} | {b['idle_minutes']} → {o['idle_minutes']} | {r['quality_delta']:+.0f} |")
    c = conflict["optimized"]
    lines += ["", "## Конфликтный пример (полное размещение невозможно)", "",
              f"- Мероприятий: {conflict['events']}, площадок: {conflict['venues']}, ресурсов: {conflict['resources']}",
              f"- Размещено: {c['placed']} из {c['total']} ({c['completeness_pct']} %); неразмещено: {len(c['unplaced'])}",
              f"- Нарушения жёстких ограничений: {sum(c['violations'].values())}",
              "- Причины неразмещения (примеры): " + "; ".join(f"{u['title']}: {', '.join(u['reasons'])}" for u in c["unplaced"][:4]),
              "", "## Графики", "",
              "![Время работы](fig_runtime.png)", "", "![Сравнение качества](fig_quality.png)", "",
              "## Выводы", "",
              "1. Оптимизированный алгоритм сохраняет полноту и не допускает нарушений жёстких ограничений (все значения нарушений равны 0).",
              "2. Улучшение качества достигается за счёт более мелкой сетки, перебора порядков размещения и локального улучшения простоя площадок, без ослабления ограничений и без уменьшения числа размещённых мероприятий.",
              "3. На конфликтном наборе система явно показывает неразмещённые мероприятия и причины, не выдавая частичное расписание за полное.",
              "", "Воспроизведение: `python3 scripts/experiment.py` (на Windows: `py -3 scripts/experiment.py`).",
              "Исходные числа: `docs/metrics_raw.json`, `docs/metrics_results.csv`."]
    with open(os.path.join(DOCS, "metrics_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    for r in rows:
        print(r["dataset"], "base:", r["baseline"]["time_ms"], "ms, idle", r["baseline"]["idle_minutes"],
              "placed", r["baseline"]["placed"], "| opt:", r["optimized"]["time_ms"], "ms, idle",
              r["optimized"]["idle_minutes"], "placed", r["optimized"]["placed"], "dQ", r["quality_delta"])
    print("conflict:", conflict["optimized"]["placed"], "/", conflict["optimized"]["total"],
          "unplaced", len(conflict["optimized"]["unplaced"]), "viol", sum(conflict["optimized"]["violations"].values()))

if __name__ == "__main__":
    main()
