"""How long the screens take with a lot of data: ten businesses with 4,000 invoices each. At six deliveries a day that is two years.

    uv run python evals/speed.py

Uses a PostgreSQL of its own, talks to the API over HTTP and prints the median and the slowest of 30 requests.
"""

import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pixeltable_pgserver
import psycopg
from psycopg.conninfo import make_conninfo

BUSINESSES, INVOICES, LINES = 10, 4_000, 8

FILL = """
INSERT INTO suppliers (business_id, name) SELECT b.id, 'Supplier ' || n FROM businesses b, generate_series(1, 12) n;
INSERT INTO products (business_id, supplier_id, name, unit)
  SELECT business_id, id, 'PRODUCT ' || n || ' OF ' || name, 'CS' FROM suppliers, generate_series(1, 60) n;
INSERT INTO prices (business_id, product_id, starts, amount, agreed)
  SELECT business_id, id, '2024-01-01', 10, true FROM products;
INSERT INTO documents (business_id, sha256, media_type, content, created_at)
  SELECT id, sha256((id::text || n)::bytea), 'image/jpeg', '', now() - n * interval '4 hours'
  FROM businesses, generate_series(1, %(invoices)s) n;
INSERT INTO jobs (document_id, business_id, status) SELECT id, business_id, 'done' FROM documents;
INSERT INTO pages (business_id, document_id, number, width, height, jpeg) SELECT business_id, id, 0, 900, 1200, '' FROM documents;
INSERT INTO invoices (business_id, document_id, supplier_id, supplier_text, number, day, goods, tax, total, status,
                      is_credit, created_at)
  SELECT d.business_id, d.id, s.id, s.name, 'INV-' || d.n, d.created_at::date, 100, 0, 100, 'checked', false, d.created_at
  FROM (SELECT *, row_number() OVER (PARTITION BY business_id ORDER BY created_at) AS n FROM documents) d
  JOIN (SELECT *, row_number() OVER (PARTITION BY business_id ORDER BY id) AS n FROM suppliers) s
    ON s.business_id = d.business_id AND s.n = d.n %% 12 + 1;
INSERT INTO lines (business_id, invoice_id, position, product_id, description, unit, quantity, price, total, page)
  SELECT i.business_id, i.id, p.n, p.id, p.name, 'CS', 1, 12.5, 12.5, 0
  FROM (SELECT *, row_number() OVER (PARTITION BY supplier_id ORDER BY id) AS n FROM invoices) i
  JOIN (SELECT *, row_number() OVER (PARTITION BY supplier_id ORDER BY id) AS n FROM products) p
    ON p.supplier_id = i.supplier_id AND (p.n + i.n) %% 60 < %(lines)s;
INSERT INTO claims (business_id, supplier_id, invoice_id, status, amount, deadline, sent_at, created_at)
  SELECT business_id, supplier_id, id, CASE WHEN number LIKE '%%7' THEN 'sent' ELSE 'settled' END, 2.5, created_at,
         created_at, created_at
  FROM invoices WHERE number LIKE '%%3' OR number LIKE '%%7';
INSERT INTO events (business_id, actor, kind, invoice_id) SELECT business_id, 'Clawback', 'added', id FROM invoices;
"""


def main() -> None:
    with tempfile.TemporaryDirectory() as folder, socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
        free.close()
        admin = pixeltable_pgserver.get_server(Path(folder), cleanup_mode="stop").get_uri()
        with psycopg.connect(admin, autocommit=True) as db:
            db.execute("CREATE ROLE clawback_app LOGIN PASSWORD 'app'")
            db.execute("CREATE DATABASE clawback")
        app = make_conninfo(admin, dbname="clawback", user="clawback_app", password="app")  # noqa: S106
        owner = make_conninfo(admin, dbname="clawback")
        site = f"http://127.0.0.1:{port}"
        settings = {**os.environ, "DATABASE_URL": app, "ADMIN_DATABASE_URL": owner}
        settings |= {"ORIGIN": site, "PORT": str(port)}
        subprocess.run([sys.executable, "-m", "clawback", "migrate"], env=settings, check=True)
        server = subprocess.Popen([sys.executable, "-m", "clawback", "serve"], env=settings, stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(base_url=site, headers={"origin": site}, timeout=60) as web:
                measure(web, owner)
        finally:
            server.terminate()
            server.wait()


def measure(web: httpx.Client, owner: str) -> None:
    for _ in range(100):
        try:
            web.get("/api/health")
            break
        except httpx.TransportError:
            time.sleep(0.1)
    person = {"email": "speed@example.com", "password": "a long password", "name": "Asha", "business": "Speed"}
    assert web.post("/api/register", json=person).status_code == 204
    with psycopg.connect(owner, autocommit=True) as db:
        db.execute("INSERT INTO businesses (name) SELECT 'Other ' || n FROM generate_series(2, %s) n", [BUSINESSES])
        db.execute("SET session_replication_role = replica")  # doesn't check every link of the generated rows
        start = time.perf_counter()
        for step in FILL.split(";\n"):
            if step.strip():
                values = {"invoices": INVOICES, "lines": LINES} if "%" in step else None
                db.execute(step, values)
        db.execute("ANALYZE")
        counts = db.execute("SELECT (SELECT count(*) FROM invoices), (SELECT count(*) FROM lines)").fetchone()
        print(f"{counts[0]:,} invoices with {counts[1]:,} lines, filled in {time.perf_counter() - start:.0f} s")
    invoice = web.get("/api/invoices").json()[0]["id"]
    supplier = web.get("/api/suppliers").json()[0]["id"]
    results = {}
    for name, path in {
        "home": "/api/inbox",
        "invoices": "/api/invoices",
        "search for a product": "/api/invoices?search=PRODUCT 17 OF",
        "search without a result": "/api/invoices?search=lobster",
        "one invoice": f"/api/invoices/{invoice}",
        "claims": "/api/claims",
        "suppliers": "/api/suppliers",
        "one supplier": f"/api/suppliers/{supplier}",
    }.items():
        times = []
        for _ in range(30):
            start = time.perf_counter()
            web.get(path).raise_for_status()
            times.append((time.perf_counter() - start) * 1000)
        results[name] = (statistics.median(times), max(times))
        print(f"{name:<24} median {results[name][0]:6.1f} ms   slowest {results[name][1]:6.1f} ms", flush=True)
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(results))


if __name__ == "__main__":
    main()
