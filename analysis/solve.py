"""Reproduce the impact analysis and compare feasible A03 interventions."""

import csv
import sys
from collections import Counter
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "candidate"))

from engine import Action, BUDGET, load, replay

PREBUILD = ((12, "X006"), (12, "X007"), (13, "X006"), (13, "X007"))
OVERTIME = (14, 15)
REVERSE = ((), (14,), (15,), (14, 15))
COST = (1, 1, 1, 1, 3, 3)
ZERO = (0, 0, 0, 0, 0, 0)


def action_for(quantities, reverse):
    return Action(
        dict(zip(PREBUILD, quantities[:4])),
        dict(zip(OVERTIME, quantities[4:])),
        reverse,
    )


def quantities_cost(quantities):
    return sum(quantity * cost for quantity, cost in zip(quantities, COST))


def feasible(quantities, limits, weekly_slack):
    return (
        all(0 <= q <= limit for q, limit in zip(quantities, limits))
        and sum(quantities[:2]) <= weekly_slack[0]
        and sum(quantities[2:4]) <= weekly_slack[1]
        and quantities_cost(quantities) <= BUDGET
    )


def measure(normal, actual, orders):
    lost = Counter()
    missed = 0
    for key, normal_delivery in normal.items():
        week = key[0]
        if week >= 12:
            actual_delivery = actual[key]
            missed += max(0, orders[key] - actual_delivery)
            lost[week] += max(0, normal_delivery - actual_delivery)
    return sum(lost.values()), sum(lost[w] for w in range(16, 19)), missed


def spare_capacity(quantities, limits, weekly_slack):
    """Spare units in 12–13 week production and the four item shipping limits."""
    return (
        weekly_slack[0] - sum(quantities[:2]),
        weekly_slack[1] - sum(quantities[2:4]),
        *(limit - q for q, limit in zip(quantities[:4], limits[:4])),
    )


def split_prebuild(x006, x007, limits, weekly_slack):
    """Choose a feasible split that leaves headroom in both weeks."""
    best = None
    for early_x006 in range(max(0, x006 - limits[2]), min(x006, limits[0]) + 1):
        earliest = max(0, x007 - limits[3], x006 + x007 - early_x006 - weekly_slack[1])
        latest = min(x007, limits[1], weekly_slack[0] - early_x006)
        if earliest > latest:
            continue
        for early_x007 in range(earliest, latest + 1):
            split = (early_x006, early_x007, x006 - early_x006, x007 - early_x007)
            spare = spare_capacity(split, limits, weekly_slack)
            ranked = (-min(spare), -spare[1], split)
            if best is None or ranked < best:
                best = ranked
    return best[2] if best else None


def search(data, normal):
    a03_lanes = {r["item"]: r for r in data["bod"] if r["source"] == "A03"}
    limits = tuple(
        a03_lanes[item]["lane_limit"]
        - data["ship"][week, "A03", a03_lanes[item]["destination"], item]
        for week, item in PREBUILD
    ) + (30, 30)
    weekly_slack = tuple(
        data["capacity"]["A03"] - sum(data["make"][week, "A03", item] for item in a03_lanes)
        for week in (12, 13)
    )
    scores = {}

    def evaluate(quantities, reverse):
        key = quantities, reverse
        if key not in scores and feasible(quantities, limits, weekly_slack):
            trial = replay(data, shocked=True, action=action_for(*key))
            total, urgent, missed = measure(normal, trial["delivered"], data["orders"])
            scores[key] = (total, urgent, trial["cost"], missed)
        return key

    def rank(key):
        total, urgent, cost, _ = scores[key]
        quantities, _ = key
        spare = spare_capacity(quantities, limits, weekly_slack)
        return total, urgent, cost, -min(spare), -spare[1], key

    # Hold the schedule fixed and compare only extra capacity, prebuilt
    # inventory, or priority. Then combine stock and priority on both paths.
    for reverse in REVERSE:
        evaluate(ZERO, reverse)
        for first, second in product(range(0, 31, 5), repeat=2):
            evaluate((0, 0, 0, 0, first, second), reverse)
        for axis, limit in enumerate(limits[:4]):
            for quantity in sorted({*range(5, limit + 1, 5), limit}):
                trial = list(ZERO)
                trial[axis] = quantity
                evaluate(tuple(trial), reverse)
        # Extra shifts compete with prebuilding for the same budget.
        # Sample both one-week and two-week capacity shifts near zero and at
        # the limit while moving the stock budget between X006 and X007.
        overtime_profiles = (
            (0, 0), (0, 5), (5, 0), (0, 10), (10, 0), (5, 5), (10, 10),
            (0, 20), (20, 0), (0, 30), (30, 0), (10, 30), (30, 10), (20, 20),
        )
        for overtime in overtime_profiles:
            capacity_budget = 3 * sum(overtime)
            for stock_budget in sorted({BUDGET - capacity_budget, min(90, BUDGET - capacity_budget)}):
                for x006 in range(0, stock_budget + 1, 4):
                    split = split_prebuild(x006, stock_budget - x006, limits, weekly_slack)
                    if split is not None:
                        evaluate((*split, *overtime), reverse)

    def refine_group(keys, stay_in_group):
        current = min(keys, key=rank)
        for step in (4, 2, 1):
            for _ in range(5):
                quantities, reverse = current
                neighbors = [current]
                for axis in range(len(limits)):
                    for sign in (-1, 1):
                        trial = list(quantities)
                        trial[axis] += sign * step
                        if stay_in_group(trial):
                            neighbors.append(evaluate(tuple(trial), reverse))
                    for other in range(len(limits)):
                        if other == axis:
                            continue
                        trial = list(quantities)
                        # Compare shifts between levers at equal spend.
                        trial[axis] -= step * COST[other]
                        trial[other] += step * COST[axis]
                        if stay_in_group(trial):
                            neighbors.append(evaluate(tuple(trial), reverse))
                best = min((key for key in neighbors if key in scores), key=rank)
                if best == current:
                    break
                current = best

    baseline = (ZERO, ())
    for reverse in REVERSE:
        refine_group([key for key in scores if key[1] == reverse], lambda _: True)

    # Compare the single-lever families against the same baseline and refine
    # their best candidates separately before comparing with the mix.
    def stock_only(quantities):
        return any(quantities[:4]) and not any(quantities[4:])

    def shift_only(quantities):
        return not any(quantities[:4]) and any(quantities[4:])

    refine_group([key for key in scores if not key[1] and stock_only(key[0])], stock_only)
    refine_group([key for key in scores if not key[1] and shift_only(key[0])], shift_only)
    for reverse in REVERSE:
        candidates = [key for key in scores if key[1] == reverse and not any(key[0][4:])]
        refine_group(candidates, lambda q: not any(q[4:]))

    comparisons = {
        "no_action": baseline,
        "priority_only": min((key for key in scores if key[0] == ZERO and key[1]), key=rank),
        "overtime_only": min((key for key in scores if not key[1] and shift_only(key[0])), key=rank),
        "prebuild_only": min((key for key in scores if not key[1] and stock_only(key[0])), key=rank),
        "recommended": min(scores, key=rank),
    }
    return comparisons, scores


def write_csv(name, rows):
    with (ROOT / name).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerows(rows)


def main():
    data = load()
    normal = replay(data)["delivered"]
    cases, scores = search(data, normal)
    baseline_loss = scores[cases["no_action"]][0]
    summary = [[
        "scenario", "w12_x006", "w12_x007", "w13_x006", "w13_x007",
        "w14_overtime", "w15_overtime", "priority_reversal_weeks",
        "extra_missed_w12_52", "extra_missed_w16_18", "cost", "order_missed_w12_52",
        "recovered", "recovery_pct",
    ]]
    normal_missed = measure(normal, normal, data["orders"])[2]
    summary.append(["normal", *ZERO, "", 0, 0, 0, normal_missed, "", ""])
    deliveries = {"normal": normal}
    for name, key in cases.items():
        quantities, reverse = key
        annual, urgent, cost, missed = scores[key]
        recovered = baseline_loss - annual
        summary.append([
            name, *quantities, " ".join(map(str, reverse)), annual, urgent, cost,
            missed, recovered, round(100 * recovered / baseline_loss, 2),
        ])
        deliveries[name] = replay(data, shocked=True, action=action_for(*key))["delivered"]

    write_csv("scenario_comparison.csv", summary)
    evaluated = [[
        "w12_x006", "w12_x007", "w13_x006", "w13_x007",
        "w14_overtime", "w15_overtime", "priority_reversal_weeks",
        "extra_missed_w12_52", "extra_missed_w16_18", "cost",
        "order_missed_w12_52", "recovered", "recommended",
    ]]
    for key, score in sorted(scores.items()):
        quantities, reverse = key
        annual, urgent, cost, missed = score
        evaluated.append([
            *quantities, " ".join(map(str, reverse)), annual, urgent, cost,
            missed, baseline_loss - annual, int(key == cases["recommended"]),
        ])
    write_csv("evaluated_scenarios.csv", evaluated)
    header = ["week", "site", "item", "order", *deliveries]
    weekly = [header]
    changed = [header + ["extra_missed_no_action", "extra_missed_recommended", "change_from_no_action"]]
    for key, order in sorted(data["orders"].items()):
        row = [*key, order, *(series[key] for series in deliveries.values())]
        weekly.append(row)
        n, b, r = (deliveries[name][key] for name in ("normal", "no_action", "recommended"))
        if key[0] >= 12 and (n != b or n != r or b != r):
            changed.append(row + [max(0, n - b), max(0, n - r), r - b])
    write_csv("weekly_deliveries.csv", weekly)
    write_csv("affected_orders.csv", changed)
    print(f"Evaluated {len(scores):,} feasible scenarios including no action.")
    for row in summary:
        print(*row, sep=" | ")


if __name__ == "__main__":
    main()
