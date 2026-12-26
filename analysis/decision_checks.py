"""Recheck the recommendation by changing one decision at a time."""

import csv
from collections import Counter
from dataclasses import replace

from solve import Action, ROOT, load, measure, replay, write_csv


def load_recommendation():
    with (ROOT / "scenario_comparison.csv").open(encoding="utf-8-sig", newline="") as file:
        row = next(row for row in csv.DictReader(file) if row["scenario"] == "recommended")
    prebuild = {
        (week, item): int(row[f"w{week}_{item.lower()}"])
        for week in (12, 13)
        for item in ("X006", "X007")
    }
    overtime = {week: int(row[f"w{week}_overtime"]) for week in (14, 15)}
    reverse = tuple(map(int, row["priority_reversal_weeks"].split()))
    return Action(prebuild=prebuild, overtime=overtime, reverse=reverse)


def adjust_prebuild(action, changes):
    prebuild = dict(action.prebuild)
    for key, change in changes.items():
        prebuild[key] += change
    return replace(action, prebuild=prebuild)


def save_f046_trace(runs):
    steps = [
        ("a03_x007_open", "closing", (13, "A03", "X007")),
        ("a03_x007_made", "made", (14, "A03", "X007")),
        ("a03_x007_to_b04", "sent", (14, "A03", "B04", "X007")),
        ("b04_x007_open", "closing", (15, "B04", "X007")),
        ("b04_x007_received", "received", (16, "B04", "X007")),
        ("b04_m008_made", "made", (16, "B04", "M008")),
        ("b04_m009_made", "made", (16, "B04", "M009")),
        ("b04_m009_open", "closing", (15, "B04", "M009")),
        ("b04_m009_to_c01", "sent", (16, "B04", "C01", "M009")),
        ("b04_m009_to_c02", "sent", (16, "B04", "C02", "M009")),
        ("c02_m009_open", "closing", (16, "C02", "M009")),
        ("c02_m009_received", "received", (17, "C02", "M009")),
        ("c02_f018_made", "made", (17, "C02", "F018")),
        ("c02_f046_delivered", "delivered", (17, "C02", "F046")),
    ]
    rows = [["step", *runs]]
    for name, ledger, key in steps:
        rows.append([name, *(run[ledger][key] for run in runs.values())])
    write_csv("f046_trace.csv", rows)


def save_loss_by_path(data, extra_deliveries):
    """Trace a finished order back to its intermediate and its raw input."""
    recipes = {(r["site"], r["item"]): r["input_item"] for r in data["bom"]}
    sources = {(r["destination"], r["item"]): r["source"] for r in data["bod"]}
    names = ("no_action", "priority_only", "overtime_only", "prebuild_only", "recommended")
    losses = Counter()
    with (ROOT / "weekly_deliveries.csv").open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            week = int(row["week"])
            if week < 12:
                continue
            site, finished = row["site"], row["item"]
            delivered = {name: int(row[name]) for name in names}
            delivered.update({name: orders[week, site, finished] for name, orders in extra_deliveries.items()})
            normal_delivery = int(row["normal"])
            for name, quantity in delivered.items():
                lost = normal_delivery - quantity
                if lost <= 0:
                    continue
                intermediate = recipes[site, finished]
                processor = sources[site, intermediate]
                raw = recipes[processor, intermediate]
                producer = sources[processor, raw]
                losses[(name, week, producer, raw, processor, site)] += lost
    write_csv("loss_by_path.csv", [
        ["scenario", "week", "producer", "raw_material", "processor", "final_site", "extra_missed"],
        *([*key, qty] for key, qty in sorted(losses.items())),
    ])


def main():
    data = load()
    normal_run = replay(data)
    normal = normal_run["delivered"]
    trace_runs = {"normal": normal_run}
    selected = load_recommendation()
    checks = {
        "no_action": Action(),
        "priority_only_w14": Action(reverse=(14,)),
        "priority_only_w15": Action(reverse=(15,)),
        "priority_only_w14_w15": Action(reverse=(14, 15)),
        "priority_with_x006_buffer": replace(
            selected, prebuild={key: qty for key, qty in selected.prebuild.items() if key[1] == "X006"}
        ),
        "priority_with_x007_buffer": replace(
            selected, prebuild={key: qty for key, qty in selected.prebuild.items() if key[1] == "X007"}
        ),
        "same_stock_priority_unchanged": replace(selected, reverse=()),
        "same_stock_priority_w14": replace(selected, reverse=(14,)),
        "recommended": selected,
        "same_stock_priority_w14_w15": replace(selected, reverse=(14, 15)),
        "w12_x006_minus_one": adjust_prebuild(selected, {(12, "X006"): -1}),
        "w12_x007_minus_one": adjust_prebuild(selected, {(12, "X007"): -1}),
        "shift_10_to_x007": adjust_prebuild(selected, {(13, "X006"): -10, (12, "X007"): 10}),
        "earlier_32_83": Action(prebuild={(12, "X006"): 32, (12, "X007"): 2, (13, "X006"): 83}, reverse=(15,)),
        "earlier_42_73": Action(prebuild={(12, "X006"): 42, (12, "X007"): 2, (13, "X006"): 73}, reverse=(15,)),
        "w14_overtime_plus_one": replace(selected, overtime={**selected.overtime, 14: 1}),
        "w15_overtime_plus_one": replace(selected, overtime={**selected.overtime, 15: 1}),
    }
    fields = [
        "check", "extra_missed_w12_52", "extra_missed_w16_18", "cost",
        "w18_c02_f098_delivered", "w18_c01_f017_delivered",
        "w14_b03_x006_closing", "w15_a03_x006_made", "w15_a03_x007_made",
        "w14_a03_x006_made", "w14_a03_x007_made",
        "w12_a03_total_made", "w13_a03_total_made", "w17_c01_extra_missed",
        "w12_x006_lane_spare", "w13_x006_lane_spare", "w12_x007_lane_spare", "w13_x007_lane_spare",
    ]
    lanes = {(r["source"], r["destination"], r["item"]): r["lane_limit"] for r in data["bod"]}
    rows = [fields]
    extra_deliveries = {}
    for label, action in checks.items():
        result = replay(data, shocked=True, action=action)
        if label in ("no_action", "recommended"):
            trace_runs[label] = result
        delivered = result["delivered"]
        if label == "shift_10_to_x007":
            extra_deliveries[label] = delivered
        lost, urgent, _ = measure(normal, delivered, data["orders"])
        rows.append([
            label, lost, urgent, result["cost"],
            delivered[18, "C02", "F098"], delivered[18, "C01", "F017"],
            result["closing"][14, "B03", "X006"],
            result["made"][15, "A03", "X006"], result["made"][15, "A03", "X007"],
            result["made"][14, "A03", "X006"], result["made"][14, "A03", "X007"],
            sum(result["made"][12, "A03", i] for i in ("X006", "X007")),
            sum(result["made"][13, "A03", i] for i in ("X006", "X007")),
            sum(max(0, qty - delivered[key]) for key, qty in normal.items() if key[:2] == (17, "C01")),
            *(lanes["A03", site, item] - result["sent"][week, "A03", site, item]
              for site, item in (("B03", "X006"), ("B04", "X007")) for week in (12, 13)),
        ])
    write_csv("decision_checks.csv", rows)
    save_f046_trace(trace_runs)
    save_loss_by_path(data, extra_deliveries)


if __name__ == "__main__":
    main()
