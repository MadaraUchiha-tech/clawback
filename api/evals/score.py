"""How much of a set of invoices is read right, and how often the reader is wrong without saying so."""

import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from pathlib import Path

from clawback.matching import key_of
from clawback.reading.invoice import read_all
from clawback.reading.words import open_image, read_image


def one(path: Path) -> dict:
    truth = json.loads(path.with_suffix(".json").read_text())
    start = time.perf_counter()
    image = open_image(path.read_bytes())
    reading, _ = read_all([(read_image(image), image)])
    seconds = time.perf_counter() - start
    has_price = [line["price"] is not None for line in truth["lines"]]  # some layouts don't print one
    keys = ("quantity", "price", "total") if all(has_price) else ("quantity", "total")
    wanted = [tuple(Decimal(line[k]) for k in keys) for line in truth["lines"]]
    got = [tuple(getattr(line, k) for k in keys) for line in reading.lines]
    right = sum(line in got for line in wanted)
    silent = (
        0
        if reading.doubts
        else sum(1 for line, values in zip(reading.lines, got, strict=True) if not line.doubts and values not in wanted)
    )
    details = (
        reading.number == truth["number"],
        str(reading.day) == truth["day"],
        str(reading.total) == truth["total"],
        reading.supplier == truth["supplier"],
    )
    names = {key_of(None, line["description"]) for line in truth["lines"]}
    named = sum(key_of(None, line.description) in names for line in reading.lines)
    perfect = right == len(wanted) == len(got) and all(details[:3])
    return {"name": path.stem, "lines": len(wanted), "right": right, "named": named, "silent": silent, "details": details, "perfect": perfect,
            "sure": reading.sure, "seconds": seconds, "doubts": reading.doubts + [d for line in reading.lines for d in line.doubts]}  # fmt: skip


if __name__ == "__main__":
    files = sorted(Path(sys.argv[1]).glob("*.jpg"), key=lambda p: int(p.stem))
    with ProcessPoolExecutor(3) as pool:
        results = list(pool.map(one, files))
    lines, n = sum(r["lines"] for r in results), len(results)
    print(f"{n} photos, {lines} lines")
    print(
        f"lines read exactly right     {sum(r['right'] for r in results)}/{lines} = {sum(r['right'] for r in results) / lines:.1%}"
    )
    print(f"product names recognised     {sum(r['named'] for r in results)}/{lines}")
    print(f"whole invoice right          {sum(r['perfect'] for r in results)}/{n}")
    print(f"accepted without a person    {sum(r['sure'] for r in results)}/{n}")
    print(
        f"accepted but wrong           {sum(r['sure'] and not r['perfect'] for r in results)}   wrong lines not flagged: {sum(r['silent'] for r in results)}"
    )
    for at, name in enumerate(("number", "date", "total", "supplier")):
        print(f"{name:<9}{sum(r['details'][at] for r in results)}/{n}", end="   ")
    print(f"\nseconds per photo, median {sorted(r['seconds'] for r in results)[n // 2]:.1f}")
    for r in results:
        if not r["perfect"]:
            print("  ", r["name"], f"{r['right']}/{r['lines']}", r["details"], "; ".join(r["doubts"])[:150])
