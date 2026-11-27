"""Profile the generated synthetic data. Run the generator first."""
import csv
import json
from collections import Counter, defaultdict
from statistics import mean, median

from ingestion.sources.synthetic.generator import DEFAULT_OUT

manifest = json.loads((DEFAULT_OUT / "manifest.json").read_text())
with (DEFAULT_OUT / "customers.csv").open(newline="", encoding="utf-8") as f:
    customers = {r["customer_id"]: r for r in csv.DictReader(f)}

by_segment = defaultdict(list)
for e in manifest["files"]:
    by_segment[customers[e["customer_id"]]["segment"]].append(e)

print(f"{'segment':<15}{'customers':>10}{'median income':>15}{'rows/stmt':>11}{'net/month':>12}{'closing<R0':>12}")
for segment, files in sorted(by_segment.items()):
    ids = {e["customer_id"] for e in files}
    incomes = [float(customers[i]["monthly_income"]) for i in ids]  # display only
    net = mean((e["credits_cents"] - e["debits_cents"]) / 100 for e in files)
    negative = sum(1 for i in ids if any(e["closing_balance_cents"] < 0 for e in files if e["customer_id"] == i))
    rows = mean(e["transactions"] for e in files)
    print(f"{segment:<15}{len(ids):>10}{median(incomes):>15,.0f}{rows:>11.1f}{net:>12,.0f}{negative:>12}")

print("\nformats:", dict(Counter(c["statement_format"] for c in customers.values())))
print("issues: ", dict(Counter(i["type"] for e in manifest["files"] for i in e["issues"])))