"""How well the reader does on real photos: 100 till receipts from CORD v2 (Park et al. 2019, CC BY 4.0).

    curl -LO https://huggingface.co/datasets/naver-clova-ix/cord-v2/resolve/main/data/test-00000-of-00001-9c204eb3f4e11791.parquet
    uv run --with pyarrow python evals/receipts.py test-*.parquet

Till receipts aren't invoices: they have no column headings and often no quantities. So this measures two things. How many of
the printed numbers and words the reader gets right on real, crumpled paper. And whether it stays honest, which means that it
asks a person instead of accepting a receipt that it understood wrongly.
"""

import json
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from difflib import SequenceMatcher

from clawback.reading.invoice import read_all
from clawback.reading.words import open_image, read_image


def digits(text: object) -> str:
    return re.sub(r"\D", "", str(text))


def listed(value: object) -> list:
    return value if isinstance(value, list) else [value] if value else []


def first(value: object) -> str:
    return str(value[0] if isinstance(value, list) else value or "")


def one(row: tuple[int, bytes, str]) -> dict:
    n, photo, truth = row
    items = [item for item in listed(json.loads(truth)["gt_parse"].get("menu")) if isinstance(item, dict)]
    prices = [digits(first(item.get("price"))) for item in items]
    names = [first(item.get("nm")).lower() for item in items if item.get("nm")]
    start = time.perf_counter()
    image = open_image(photo)
    page = read_image(image)
    reading, _ = read_all([(page, image)])
    seconds = time.perf_counter() - start
    seen = [word.text for word in page.words]
    numbers = {digits(part) for text in seen for part in [text, *text.split()]}
    whole = " ".join(seen).lower()
    found = [
        SequenceMatcher(None, name, whole, autojunk=False).find_longest_match().size >= 0.6 * len(name)
        for name in names
    ]
    totals = [digits(line.total) for line in reading.lines]
    lines = [
        any(got and (got == price or got.rstrip("0") == price.rstrip("0")) for got in totals)
        for price in prices
        if price
    ]
    return {
        "n": n, "prices": [price in numbers for price in prices if price], "names": found, "lines": lines, "extra": len(totals) - len(prices),
        "sure": reading.sure, "wrong": not all(lines) or len(totals) != len(prices), "seconds": seconds,
    }  # fmt: skip


def share(values: list[bool]) -> str:
    return f"{sum(values)}/{len(values)} = {sum(values) / max(len(values), 1):.1%}"


if __name__ == "__main__":
    import pyarrow.parquet as parquet

    table = parquet.read_table(sys.argv[1]).to_pylist()
    rows = [(n, row["image"]["bytes"], row["ground_truth"]) for n, row in enumerate(table)]
    with ProcessPoolExecutor(3) as pool:
        results = list(pool.map(one, rows))
    print(f"{len(results)} photos of real receipts")
    print("amounts read right             ", share([ok for r in results for ok in r["prices"]]))
    print("product names found            ", share([ok for r in results for ok in r["names"]]))
    print("turned into the right line     ", share([ok for r in results for ok in r["lines"]]))
    print("accepted without a person      ", share([r["sure"] for r in results]))
    print("accepted although it was wrong ", [r["n"] for r in results if r["sure"] and r["wrong"]])
    print(f"seconds per photo, median {sorted(r['seconds'] for r in results)[len(results) // 2]:.1f}")
