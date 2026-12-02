"""Arayüz için salt okunur kurtarma metrikleri; karar backend'e aittir."""

from .detection import find_deadlocked
from .recovery import (HELD_WEIGHT, PRIORITY_WEIGHT, VICTIM_COUNT_WEIGHT,
                       choose_victim, victim_cost)


def recovery_metrics(system):
    deadlocked = find_deadlocked(system)
    rows = []
    for p in system.processes.values():
        held = sum(p.held.values())
        rows.append({
            "name": p.name, "priority": p.priority, "held_total": held,
            "victim_count": p.victim_count,
            "priority_part": p.priority * PRIORITY_WEIGHT,
            "held_part": held * HELD_WEIGHT,
            "history_part": p.victim_count * VICTIM_COUNT_WEIGHT,
            "cost": victim_cost(p), "eligible": p.name in deadlocked,
            "terminated": p.state == "TERMINATED",
        })
    candidate = choose_victim(system, deadlocked) if deadlocked else None
    selected = next((row for row in rows if row["name"] == candidate), None)
    tied = sorted(row["name"] for row in rows
                  if selected and row["eligible"] and row["cost"] == selected["cost"])
    return {"rows": rows, "candidate": candidate, "tied": tied}


def decision_reason(metrics):
    candidate = metrics["candidate"]
    if candidate is None:
        return "Deadlock yok; şu anda kurban seçilmiyor. Maliyetler güncel durumu gösteriyor."
    row = next(row for row in metrics["rows"] if row["name"] == candidate)
    if len(metrics["tied"]) > 1:
        return (f"{', '.join(metrics['tied'])}: {row['cost']} puan. "
                f"Maliyet eşit; alfabetik sırada {candidate} seçilir.")
    return f"{candidate}, deadlock'taki adaylar arasında en düşük maliyete sahip: {row['cost']} puan."
