"""Generate the synthetic store: 50,000 customers, 200,000 orders, items, shipments, refunds.

Deterministic for a given --seed. Run through `python manage.py setup`.
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.db import connect, run_sql_file  # noqa: E402

FIRST = ["Asha", "Ravi", "Meera", "Arjun", "Divya", "Karthik", "Nisha", "Vikram", "Lakshmi",
         "Sanjay", "Priya", "Imran"]
LAST = ["Nair", "Iyer", "Reddy", "Menon", "Sharma", "Das", "Khan", "Pillai", "Rao", "Gupta"]
CITIES = ["Coimbatore 641001", "Kochi 682001", "Madurai 625001", "Mysuru 570001",
          "Salem 636001", "Port Blair 744101"]
PRODUCTS = {
    "electronics": ["wireless earbuds", "bluetooth speaker", "smart watch", "power bank"],
    "apparel": ["denim jacket", "running shoes", "cotton kurta", "rain coat"],
    "home": ["table lamp", "mixer grinder", "bed sheet set", "wall clock"],
    "books": ["cookery book", "atlas", "novel box set"],
    "grocery": ["basmati rice", "coffee beans", "olive oil"],
    "personal_care": ["face serum", "hair trimmer", "sunscreen"],
}


def copy(conn, table: str, columns: str, rows) -> int:
    count = 0
    with conn.cursor().copy(f"COPY {table} ({columns}) FROM STDIN") as stream:
        for row in rows:
            stream.write_row(row)
            count += 1
    return count


def seed(customers: int, orders: int, random_seed: int) -> dict[str, int]:
    rng = random.Random(random_seed)
    as_of = settings().as_of
    people = [
        (n, f"{rng.choice(FIRST)} {rng.choice(LAST)}", f"user{n}@example.invalid",
         rng.choices(["standard", "silver", "gold"], [70, 20, 10])[0],
         rng.choices(["north", "south", "east", "west", "remote"], [24, 32, 20, 20, 4])[0])
        for n in range(1, customers + 1)
    ]
    order_rows, item_rows, shipment_rows, refund_rows = [], [], [], []
    item_id = 0
    for order_id in range(1, orders + 1):
        customer = rng.randint(1, customers)
        status = rng.choices(["delivered", "dispatched", "placed", "lost", "cancelled"],
                             [88, 6, 3, 1, 2])[0]
        recent = status in ("dispatched", "placed")
        placed = as_of - timedelta(days=rng.randint(1, 14) if recent else rng.randint(8, 365))
        promised = placed + timedelta(days=rng.randint(3, 7))
        order_rows.append((order_id, customer, status, placed, promised,
                           rng.choice([0, 40, 60, 80, 99]),
                           f"{rng.randint(1, 99)} Main Road, {rng.choice(CITIES)}"))
        items = []
        for _ in range(rng.choices([1, 2, 3], [60, 30, 10])[0]):
            item_id += 1
            category = rng.choice(list(PRODUCTS))
            price = rng.randrange(150, 9000, 10)
            items.append((item_id, order_id, rng.choice(PRODUCTS[category]), category, price,
                          1, rng.random() < 0.05, rng.randint(0, 40)))
        item_rows.extend(items)
        if status in ("delivered", "dispatched", "lost"):
            shipped = placed + timedelta(days=1)
            delivered = None
            if status == "delivered":
                delay = rng.choices([-1, 0, 1, 2, 5, 9], [15, 50, 15, 8, 8, 4])[0]
                delivered = min(max(shipped, promised + timedelta(days=delay)), as_of)
            shipment_rows.append((len(shipment_rows) + 1, order_id,
                                  "in_transit" if status == "dispatched" else status,
                                  shipped, delivered))
        if status == "delivered" and rng.random() < 0.045:
            first = items[0]
            refund_rows.append((
                len(refund_rows) + 1, order_id, first[0], customer, "item", first[4], "R9",
                f"refund:{order_id}:{first[0]}:item",
                min(placed + timedelta(days=rng.randint(6, 20)), as_of),
            ))

    with connect() as conn:
        run_sql_file(conn, "db/schema.sql")
        with conn.transaction():
            conn.execute("TRUNCATE customers, orders, order_items, shipments, refunds, "
                         "replacements, sessions, agent_actions, tool_calls, escalations "
                         "RESTART IDENTITY CASCADE")
            # Amounts are copied from the items, so the per-row check is skipped for the bulk load.
            conn.execute("ALTER TABLE refunds DISABLE TRIGGER refunds_total_check")
            counts = {
                "customers": copy(conn, "customers", "id, name, email, tier, region", people),
                "orders": copy(conn, "orders", "id, customer_id, status, placed_on, promised_on, "
                               "shipping_fee, address", order_rows),
                "order_items": copy(conn, "order_items", "id, order_id, product, category, "
                                    "unit_price, qty, final_sale, stock", item_rows),
                "shipments": copy(conn, "shipments", "id, order_id, status, shipped_on, "
                                  "delivered_on", shipment_rows),
                "refunds": copy(conn, "refunds", "id, order_id, order_item_id, customer_id, kind, "
                                "amount, rule_id, idempotency_key, created_on", refund_rows),
            }
            conn.execute("ALTER TABLE refunds ENABLE TRIGGER refunds_total_check")
            for table, count in counts.items():
                conn.execute("SELECT setval(pg_get_serial_sequence(%s, 'id'), %s)",
                             (table, max(count, 1)))
        run_sql_file(conn, "db/indexes.sql")
        conn.execute("ANALYZE")
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--customers", type=int, default=50_000)
    parser.add_argument("--orders", type=int, default=200_000)
    parser.add_argument("--seed", type=int, default=20261214)
    args = parser.parse_args()
    print(seed(args.customers, args.orders, args.seed))
