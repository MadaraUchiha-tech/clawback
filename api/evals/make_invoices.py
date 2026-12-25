"""Makes invoices in many layouts, and turns them into bad phone photos. We know the right answer for each."""

import json
import os
import random
import subprocess
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
GOODS = [
    ("TOM025", "TOMS PLUM ITAL 6KG BX", "BX", 11.4), ("OILEV5", "OLIVE OIL EXT VIRGIN 5LTR", "EA", 38.95),
    ("CHKBR5", "CHICKEN BRST SKNLS 5KG", "CS", 31.2), ("BUT250", "BUTTER UNSLTD 40X250G", "CS", 74),
    ("SALMFS", "SALMON FILLET SIDE C/W", "KG", 17.9), ("FLR16T", "FLOUR 00 CAPUTO 15KG", "SK", 21.75),
    ("NAPK2W", "NAPKIN 2PLY WHT 40CM X2000", "CS", 28.6), ("40221", "Red onions net 10kg", "BAG", 6.35),
    ("40876", "Mozzarella fior di latte 1kg", "EA", 7.85), ("51002", "San Marzano tinned 6x2.5kg", "CS", 27.4),
    ("51440", "Basmati rice 20kg", "SK", 33.1), ("60031", "Double cream 2ltr", "EA", 6.15),
    ("60118", "Free range eggs tray 30", "TRAY", 5.9), ("70002", "Beef mince 80/20", "KG", 8.45),
    ("70210", "Lamb shoulder boneless", "KG", 12.6), ("80015", "Lemons 113ct", "BX", 18.2),
    ("80041", "Coriander bunch", "BUNCH", 0.85), ("90007", "Sparkling water 24x330ml", "CS", 9.99),
]  # fmt: skip
SUPPLIERS = [
    "Harbour & Vale Provisions",
    "Northgate Foodservice Ltd",
    "Bell & Sons Butchers",
    "Fresco Imports",
    "Greenmarket Produce Co",
]
STYLES = [
    {"font": "Arial", "size": 13.5, "columns": ["Code", "Description", "Qty", "UOM", "Unit", "Total", "VAT"], "line": True},
    {"font": "Times New Roman", "size": 15, "columns": ["Qty", "Unit", "Product", "Price", "Amount"], "line": False},
    {"font": "Courier New", "size": 13, "columns": ["Item#", "Ordered", "Shipped", "U/M", "Description", "Price", "Extension"], "line": False},
    {"font": "Verdana", "size": 12, "columns": ["Description", "Quantity", "Rate", "Disc%", "Net"], "line": True},
    {"font": "Georgia", "size": 14, "columns": ["Ref", "Details", "Delivered", "Unit price", "Value"], "line": True},
]  # fmt: skip


# Layouts for the blind runs, from seed 1000 on. The reader's rules were first written without them.
MORE_STYLES = [
    {
        "font": "Trebuchet MS",
        "size": 13,
        "columns": ["SKU", "Particulars", "Rate", "Qty", "Amount"],
        "line": True,
    },
    {
        "font": "Helvetica",
        "size": 11.5,
        "columns": ["Product", "Ord", "Del", "UOM", "Cost", "Disc%", "Net", "VAT"],
        "line": False,
    },
    {"font": "Georgia", "size": 16, "columns": ["Qty", "Details", "Amount"], "line": False},
    {
        "font": "Courier New",
        "size": 14,
        "columns": ["Qty", "Item#", "Description", "Each", "Total"],
        "line": True,
    },
    {"font": "Palatino", "size": 14.5, "columns": ["Goods", "Quantity", "Price", "Value"], "line": False},
]


def cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), ROUND_HALF_UP)


def invoice(seed: int) -> tuple[str, dict]:
    rng = random.Random(seed)
    styles = MORE_STYLES if seed >= 1000 else STYLES
    style = styles[seed % len(styles)]
    columns, supplier = style["columns"], rng.choice(SUPPLIERS)
    day = date(2026, 1, 5) + timedelta(days=rng.randrange(340))
    number = rng.choice(["HV-{}", "{}", "INV{}", "N/{}"]).format(rng.randrange(10000, 999999))
    lines, body = [], ""
    printed = bool({"Unit price", "Price", "Rate", "Cost", "Each", "Total"} & set(columns)) and columns != [
        "Qty",
        "Details",
        "Amount",
    ]
    for code, name, unit, price in rng.sample(GOODS, rng.randrange(3, 14)):
        price = cents(Decimal(str(price)) * Decimal(rng.randrange(92, 112)) / 100)
        quantity = Decimal(rng.randrange(900, 14000)) / 1000 if unit == "KG" else Decimal(rng.randrange(1, 13))
        discount = Decimal(rng.choice([0, 0, 5, 10])) if "Disc%" in columns else Decimal(0)
        total = cents(quantity * price * (1 - discount / 100))
        lines.append(
            {
                "description": name,
                "quantity": str(quantity),
                "price": str(price) if printed else None,
                "total": str(total),
            }
        )
        ordered = quantity if unit == "KG" or rng.random() < 0.7 else quantity + 1
        cells = {
            "Code": code, "Item#": code, "Ref": code, "SKU": code, "Particulars": name, "Goods": name, "Ord": ordered, "Del": quantity, "Cost": price, "Each": price, "Description": name, "Product": name, "Details": name, "Qty": quantity,
            "Quantity": quantity, "Shipped": quantity, "Delivered": f"{quantity} {unit}" if "Ref" in columns else quantity,
            "Ordered": ordered, "UOM": unit, "U/M": unit, "Unit": unit if "Price" in columns else price, "Unit price": price,
            "Price": price, "Rate": price, "Disc%": f"{discount}%" if discount else "", "VAT": "Z",
        }  # fmt: skip
        cells |= dict.fromkeys(("Total", "Amount", "Extension", "Net", "Value"), f"{total:,}")
        body += "<tr>" + "".join(
            f"<td{' class=r' if isinstance(cells[c], Decimal) or c in ('Total', 'Amount', 'Extension', 'Net', 'Value') else ''}>{cells[c]}"
            for c in columns
        )
    goods = sum((Decimal(line["total"]) for line in lines), Decimal(0))
    tax = cents(goods * rng.choice([0, 0, 20, 5]) / 100)
    symbol = rng.choice(["", "£", "€", "$"])
    words = rng.choice(
        [
            ("Goods", "VAT", "TOTAL"),
            ("Subtotal", "Tax", "Amount due"),
            ("Net total", "VAT @", "Invoice total"),
        ]
    )
    dated = rng.choice([day.strftime("%d/%m/%Y"), day.strftime("%d %b %Y"), day.isoformat()])
    border = "td,th{border-bottom:1px solid #bbb}" if style["line"] else "th{border-bottom:2px solid #222}"
    html = f"""<!doctype html><meta charset=utf-8><style>body{{font:{style["size"]}px "{style["font"]}";width:860px;margin:0;padding:34px;background:#fdfdfb}}
    h1{{font-size:24px;margin:0}}table{{width:100%;border-collapse:collapse;margin-top:18px}}th{{text-align:left}}td,th{{padding:5px 6px}}.r{{text-align:right}}{border}
    .top{{display:flex;justify-content:space-between}}</style><div class=top><div><h1>{supplier}</h1>Unit {rng.randrange(1, 40)}, Dockside Trading Estate</div>
    <div class=r><b>INVOICE</b><br>Invoice no: {number}<br>Date: {dated}<br>Account 40117</div></div><p>Deliver to: The Copper Pan, 18 Mill Lane</p>
    <table><tr>{"".join(f"<th{' class=r' if c not in ('Code', 'Ref', 'Item#', 'SKU', 'Goods', 'Particulars', 'Description', 'Product', 'Details', 'UOM', 'U/M', 'VAT') else ''}>{c}" for c in columns)}{body}</table>
    <p class=r style="line-height:1.7">{words[0]} {symbol}{goods:,}<br>{words[1]} {symbol}{tax:,}<br><b>{words[2]} {symbol}{goods + tax:,}</b></p>
    <p style="font-size:11px">Shortages must be notified within 24 hours of delivery.</p>"""
    return html, {
        "supplier": supplier,
        "number": number,
        "day": day.isoformat(),
        "lines": lines,
        "goods": str(goods),
        "total": str(goods + tax),
    }


def photograph(clean: Path, seed: int, on: tuple[int, int, int] | None = None) -> Image.Image:
    """A sheet on a table, from an angle, in uneven light, out of focus and compressed."""
    rng = np.random.default_rng(seed)
    sheet = Image.open(clean).convert("RGB")
    table = on or tuple(int(v) for v in rng.integers(40, 130, 3))
    width, height = sheet.width + 160, sheet.height + 160
    scene = Image.new("RGB", (width, height), table)
    scene.paste(sheet, (80, 80))
    corners = [(0, 0), (width, 0), (width, height), (0, height)]
    moved = [(x + float(rng.uniform(-1, 1)) * 45, y + float(rng.uniform(-1, 1)) * 45) for x, y in corners]
    rows, sides = [], []
    for (x, y), (u, v) in zip(corners, moved, strict=True):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        sides += [u, v]
    warp = np.linalg.solve(np.array(rows, float), np.array(sides, float))
    scene = scene.transform(
        (width, height), Image.Transform.PERSPECTIVE, tuple(warp), Image.Resampling.BICUBIC, fillcolor=table
    )
    scene = scene.rotate(float(rng.uniform(-3, 3)), fillcolor=table, resample=Image.Resampling.BICUBIC)
    pixels = np.asarray(scene).astype(float)
    y, x = np.mgrid[0:height, 0:width]
    pixels *= (
        float(rng.uniform(0.55, 0.8))
        + 0.45 * (x / width if rng.random() < 0.5 else 1 - x / width) * (1 - 0.4 * y / height)
    )[..., None]
    pixels += rng.normal(0, float(rng.uniform(3, 12)), pixels.shape)
    photo = Image.fromarray(pixels.clip(0, 255).astype("uint8"))
    return photo.filter(ImageFilter.GaussianBlur(float(rng.uniform(0.3, 1.1))))


def main(folder: Path, count: int, first: int = 0) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for seed in range(first, first + count):
        html, truth = invoice(seed)
        page, clean = folder / f"{seed}.html", folder / f"{seed}.png"
        page.write_text(html)
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder}/chrome{first}", "--hide-scrollbars",
                        "--window-size=930,820", f"--screenshot={clean}", page.as_uri()], check=True, capture_output=True)  # fmt: skip
        photograph(clean, seed).save(folder / f"{seed}.jpg", quality=random.Random(seed).randrange(35, 80))
        (folder / f"{seed}.json").write_text(json.dumps(truth))


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 0)
