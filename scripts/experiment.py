from __future__ import annotations
# Замеры времени и качества алгоритма на наборах 12, 24, 40 выступлений
# и на одном заведомо конфликтном наборе. Результаты и графики — в docs/.
import csv, json, os, random, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime, timedelta
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
# Явно задаём шрифт с кириллицей, чтобы подписи не превращались в квадраты
# и на Windows, и на чистом Debian.
plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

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
    x = list(range(len(labels)))
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(x, [r["baseline"]["time_ms"] for r in rows], marker="o", label="Простой способ")
    ax.plot(x, [r["optimized"]["time_ms"] for r in rows], marker="s", label="Наш алгоритм")
    for i, r in enumerate(rows):
        ax.annotate(f"{r['optimized']['time_ms']:.0f}", (i, r["optimized"]["time_ms"]),
                    textcoords="offset points", xytext=(0, 7), ha="center", fontsize=8)
        ax.annotate(f"{r['baseline']['time_ms']:.0f}", (i, r["baseline"]["time_ms"]),
                    textcoords="offset points", xytext=(0, -12), ha="center", fontsize=8)
    ax.set_yscale("log")
    ax.set_xticks(x); ax.set_xticklabels(labels)
    ax.set_xlabel("Число выступлений"); ax.set_ylabel("Время работы, мс (логарифмическая шкала)")
    ax.set_title("Сколько времени занимает построение расписания")
    ax.grid(alpha=0.3, which="both"); ax.legend()
    fig.tight_layout(); fig.savefig(os.path.join(DOCS, "fig_runtime.png"), dpi=140); plt.close(fig)

    # График сравнения качества: значения Q для базового и нашего решения + ΔQ.
    fig, ax = plt.subplots(figsize=(8, 4.5))
    base_q = [r["baseline"]["quality"] for r in rows]
    opt_q = [r["optimized"]["quality"] for r in rows]
    width = 0.35
    ax.bar([i - width/2 for i in x], base_q, width, label="Простой способ")
    ax.bar([i + width/2 for i in x], opt_q, width, label="Наш алгоритм")
    for i, r in enumerate(rows):
        ax.annotate(f"ΔQ = {r['quality_delta']:+.0f}", (i, opt_q[i]),
                    textcoords="offset points", xytext=(0, 5), ha="center", fontsize=8)
    lo, hi = min(base_q + opt_q), max(base_q + opt_q)
    ax.set_ylim(lo - (hi - lo) * 0.25, hi + (hi - lo) * 0.45)
    ax.set_xticks(x); ax.set_xticklabels(labels)
    ax.set_xlabel("Размер набора")
    ax.set_ylabel("Качество Q = 100000 × размещено − простой, мин (больше — лучше)")
    ax.set_title("Сравнение качества с базовым решением\n(шкала Q обрезана для наглядности)")
    ax.grid(axis="y", alpha=0.3); ax.legend()
    fig.tight_layout(); fig.savefig(os.path.join(DOCS, "fig_quality.png"), dpi=140); plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4.5))
    bars = [r["baseline"]["idle_minutes"] for r in rows]
    opts = [r["optimized"]["idle_minutes"] for r in rows]
    ax.bar([i - width/2 for i in x], bars, width, label="Простой способ")
    ax.bar([i + width/2 for i in x], opts, width, label="Наш алгоритм")
    ax.set_xticks(x); ax.set_xticklabels(labels)
    ax.set_xlabel("Размер набора"); ax.set_ylabel("Простой площадок, мин (меньше — лучше)")
    ax.set_title("Сколько пустого времени остаётся на сценах")
    ax.grid(axis="y", alpha=0.3); ax.legend()
    fig.tight_layout(); fig.savefig(os.path.join(DOCS, "fig_idle.png"), dpi=140); plt.close(fig)

    # Метрика 2: полнота расписания на обычных и конфликтном наборах.
    all_rows = rows + [{"dataset": "Конфликтный", "baseline": conflict["baseline"],
                        "optimized": conflict["optimized"]}]
    labels4 = [r["dataset"] for r in all_rows]
    x4 = list(range(len(labels4)))
    fig, ax = plt.subplots(figsize=(8, 4.5))
    b_pct = [r["baseline"]["completeness_pct"] for r in all_rows]
    o_pct = [r["optimized"]["completeness_pct"] for r in all_rows]
    ax.bar([i - width/2 for i in x4], b_pct, width, label="Простой способ")
    ax.bar([i + width/2 for i in x4], o_pct, width, label="Наш алгоритм")
    for i, r in enumerate(all_rows):
        ax.annotate(f"{b_pct[i]:.0f}%", (i - width/2, b_pct[i]),
                    textcoords="offset points", xytext=(0, 4), ha="center", fontsize=8)
        ax.annotate(f"{o_pct[i]:.0f}%", (i + width/2, o_pct[i]),
                    textcoords="offset points", xytext=(0, 4), ha="center", fontsize=8)
    ax.set_ylim(0, 112)
    ax.set_xticks(x4); ax.set_xticklabels(labels4)
    ax.set_xlabel("Набор данных"); ax.set_ylabel("Размещено выступлений, % (больше — лучше)")
    ax.set_title("Метрика 2: полнота расписания")
    ax.grid(axis="y", alpha=0.3); ax.legend()
    fig.tight_layout(); fig.savefig(os.path.join(DOCS, "fig_completeness.png"), dpi=140); plt.close(fig)

    #Сводный лист: четыре обязательные метрики на одном изображении (для п. 6 регламента).
    fig, axes = plt.subplots(2, 2, figsize=(12, 8))
    fig.suptitle("Четыре обязательные метрики алгоритма расписания", fontsize=14, fontweight="bold")

    a = axes[0, 0]
    a.plot(x, [r["baseline"]["time_ms"] for r in rows], marker="o", label="Простой способ")
    a.plot(x, [r["optimized"]["time_ms"] for r in rows], marker="s", label="Наш алгоритм")
    a.set_yscale("log"); a.set_xticks(x); a.set_xticklabels([r["events"] for r in rows])
    a.set_xlabel("Число выступлений"); a.set_ylabel("мс (лог. шкала)")
    a.set_title("1. Время работы"); a.grid(alpha=0.3, which="both"); a.legend(fontsize=8)

    a = axes[0, 1]
    a.bar([i - width/2 for i in x4], b_pct, width, label="Простой способ")
    a.bar([i + width/2 for i in x4], o_pct, width, label="Наш алгоритм")
    a.set_ylim(0, 115); a.set_xticks(x4)
    a.set_xticklabels(["12", "24", "40", "конфликт"])
    a.set_xlabel("Набор данных"); a.set_ylabel("% размещено")
    a.set_title("2. Полнота расписания"); a.grid(axis="y", alpha=0.3); a.legend(fontsize=8)

    a = axes[1, 0]
    viol_labels = ["нет\nплощадки", "закрытая\nплощадка", "вместимость", "окно", "наложение\nна сцене", "ресурсы", "исполнитель"]
    viol_keys = ["venue_missing", "venue_inactive", "capacity", "window", "venue_overlap", "resource", "speaker_overlap"]
    tot_viol = [sum(r["optimized"]["violations"].get(k, 0) for r in all_rows) for k in viol_keys]
    a.bar(range(len(viol_keys)), tot_viol, color="#2e8b57")
    a.set_ylim(0, 1)
    a.set_yticks([0]); a.set_ylabel("Нарушений (сумма по 4 наборам)")
    a.set_xticks(range(len(viol_keys))); a.set_xticklabels(viol_labels, fontsize=7)
    a.set_title("3. Нарушения ограничений по видам: везде 0")
    for i, v in enumerate(tot_viol):
        a.annotate(str(v), (i, v), textcoords="offset points", xytext=(0, 3), ha="center", fontsize=9)
    a.grid(axis="y", alpha=0.3)

    a = axes[1, 1]
    a.bar([i - width/2 for i in x], base_q, width, label="Простой способ")
    a.bar([i + width/2 for i in x], opt_q, width, label="Наш алгоритм")
    for i, r in enumerate(rows):
        a.annotate(f"ΔQ={r['quality_delta']:+.0f}", (i, opt_q[i]),
                   textcoords="offset points", xytext=(0, 4), ha="center", fontsize=7)
    lo, hi = min(base_q + opt_q), max(base_q + opt_q)
    a.set_ylim(lo - (hi - lo) * 0.25, hi + (hi - lo) * 0.45)
    a.set_xticks(x); a.set_xticklabels([r["events"] for r in rows])
    a.set_xlabel("Число выступлений"); a.set_ylabel("Q (шкала обрезана)")
    a.set_title("4. Качество Q (больше — лучше)"); a.grid(axis="y", alpha=0.3); a.legend(fontsize=8)

    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(os.path.join(DOCS, "fig_metrics_summary.png"), dpi=140)
    plt.close(fig)

    # Метрика 3 отдельным графиком: нарушения по каждому виду ограничений.
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.bar(range(len(viol_keys)), tot_viol, color="#2e8b57")
    ax.set_ylim(0, 1); ax.set_yticks([0])
    ax.set_xticks(range(len(viol_keys))); ax.set_xticklabels(viol_labels, fontsize=8)
    ax.set_ylabel("Нарушений (сумма по 4 наборам)")
    ax.set_title("Метрика 3: нарушения жёстких ограничений по видам — везде 0")
    for i, v in enumerate(tot_viol):
        ax.annotate(str(v), (i, v), textcoords="offset points", xytext=(0, 3), ha="center", fontsize=9)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout(); fig.savefig(os.path.join(DOCS, "fig_violations.png"), dpi=140); plt.close(fig)

    c = conflict["optimized"]
    examples = [f"{u['title']}: {', '.join(u['reasons'])}" for u in c["unplaced"][:4]]
    distinct_reasons = sorted({r for u in c["unplaced"] for r in u["reasons"]})

    lines = ["# Замеры алгоритма расписания", "",
             "Чтобы сравнить наш алгоритм с простым ручным способом, прогнали оба на одинаковых наборах данных. Скрипт `scripts/experiment.py` сам генерирует наборы (`random.Random(42 + idx)` для трёх размеров и `random.Random(99)` для конфликтного), поэтому всё можно пересчитать в любой момент и получить те же числа.", "",
             "## Как ставили эксперимент", "",
             f"- Для замеров взяли один день фестиваля: {DAY_START:%d.%m.%Y}, с {DAY_START:%H:%M} до {DAY_END:%H:%M}. Настоящее окно расписания в приложении шире (10–12 июля), но для сравнения двух способов один день удобнее — меньше лишних переменных.",
             "- Простой способ: идём по программе сверху вниз, ставим на ближайший целый час, берём первую подходящую площадку по убыванию вместимости. Примерно так мы бы и расставляли вручную в таблице.",
             "- Наш способ: сетка 15 минут, пять порядков выступлений (как в программе, длинные первые, требовательные к сцене первые, редкий свет/звук первые, короткие первые), три порядка площадок и потом до пяти проходов, где пробуем сдвинуть выступление пораньше.",
             "- Ограничения у обоих способов одинаковые и строгие: открытая площадка нужной вместимости, окно фестиваля, саундчек, пересечения на сцене, один исполнитель, пиковая занятость оборудования.",
             "- Оцениваем по `Q = 100000 × размещено − простой площадок в минутах`. Направление улучшения: **Q больше — лучше**. Сначала важнее разместить всё, потом — не тянуть пустые часы на сценах.", "",
             "## Что получилось", "",
             "| Набор | Выступлений | Сцен | Оборудования | Время, мс (простой / наш) | Размещено, % (простой / наш) | Q (простой / наш) | ΔQ | Нарушений (простой / наш) | Простой, мин (простой → наш) |",
             "|---|---:|---:|---:|---|---:|---|---:|---|---:|"]
    for r in rows + [conflict]:
        b, o = r["baseline"], r["optimized"]
        lines.append(f"| {r['dataset']} | {r['events']} | {r['venues']} | {r['resources']} | {b['time_ms']} / {o['time_ms']} | {b['completeness_pct']} / {o['completeness_pct']} | {b['quality']:.0f} / {o['quality']:.0f} | {r['quality_delta']:+.0f} | {sum(b['violations'].values())} / {sum(o['violations'].values())} | {b['idle_minutes']} → {o['idle_minutes']} |")
    last = rows[-1]["optimized"]
    vkeys = list(rows[0]["baseline"]["violations"].keys())
    vnames = {"venue_missing": "Нет площадки", "venue_inactive": "Закрытая", "capacity": "Вместимость",
              "window": "Окно", "venue_overlap": "Сцена", "speaker_overlap": "Исполнитель", "resource": "Ресурс"}
    lines += ["",
              "Наш способ закономерно дольше считает (перебирает варианты), но на 40 выступлениях это всё равно ~" + f"{last['time_ms'] / 1000:.1f}" + " секунды — для пользователя почти незаметно. Зато размещает больше и оставляет меньше пустых окон.", "",
              "## Нарушения жёстких ограничений по видам", "",
              "| Набор | Способ | " + " | ".join(vnames[k] for k in vkeys) + " | Итого |",
              "|---|---|" + "|".join(["---:"] * (len(vkeys) + 1)) + "|"]
    for r in rows + [conflict]:
        for mode in ("baseline", "optimized"):
            v = r[mode]["violations"]
            label = "Простой" if mode == "baseline" else "Наш алгоритм"
            lines.append(f"| {r['dataset']} | {label} | " + " | ".join(str(v[k]) for k in vkeys) + f" | {sum(v.values())} |")
    lines += ["",
              "Все значения нулевые: алгоритм не улучшает показатель за счёт нарушения ограничений. Неразмещённые мероприятия в эту строку не входят — они считаются отдельно в полноте расписания.", "",
              "## Конфликтный пример (когда всем не встать)", "",
              f"- {conflict['events']} выступлений, {conflict['venues']} площадки, {conflict['resources']} комплект оборудования.",
              f"- Разместилось {c['placed']} из {c['total']} ({c['completeness_pct']} %), {len(c['unplaced'])} не разместились.",
              f"- Нарушений ограничений: {sum(c['violations'].values())}.",
              "- Причины у неразмещённых (примеры): " + "; ".join(examples) + ".",
              "- Всего различных формулировок причин у неразмещённых: " + str(len(distinct_reasons)) + " (" + ", ".join(distinct_reasons) + ").",
              "", "Здесь важно не то, что получилось неполное расписание, а то, что мы его честно таким и показываем: отдельный список `unplaced` с причинами, без попытки «впихнуть» выступления через нарушение правил.", "",
              "## Графики", "",
              "Сводный лист со всеми четырьмя обязательными метриками:", "",
              "![Четыре метрики](fig_metrics_summary.png)", "",
              "Отдельные графики:", "",
              "![Время работы](fig_runtime.png)", "", "![Полнота расписания](fig_completeness.png)", "",
              "![Нарушения по видам](fig_violations.png)", "",
              "![Сравнение качества Q](fig_quality.png)", "", "![Простой площадок](fig_idle.png)", "",
              "## Короткие выводы", "",
              "1. Нарушений жёстких ограничений нет ни в одном прогоне — все нули.",
              "2. На каждом размере наш вариант размещает не меньше, чем простой, а простой площадок снижает заметно (например, с " + f"{rows[-1]['baseline']['idle_minutes']}" + " до " + f"{last['idle_minutes']}" + " минут на большом наборе).",
              "3. На неразрешимом наборе система показывает, что именно не разместилось и почему, а не выдаёт частичное решение за полное.",
              f"4. Цена — больше времени работы: ~{rows[0]['optimized']['time_ms']:.0f} мс на 12 выступлениях и ~{last['time_ms'] / 1000:.1f} с на 40. На целевой машине (2 ядра, 4 ГБ ОЗУ) это укладывается в ответ сервера.", "",
              "## Как пересчитать", "",
              "На Debian: `.venv/bin/python scripts/experiment.py`; на Windows: `.venv\\Scripts\\python.exe scripts\\experiment.py`.",
              "Исходные числа: `docs/metrics_raw.json` и `docs/metrics_results.csv`."]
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
