"""Makes the papers of the sample restaurant: prints them, photographs them badly, and reads them with the real reader.

The suppliers and the restaurant don't exist. The readings are saved so that a demo can start at once, and
tests/test_samples.py reads the photos again to prove that nobody has improved them by hand.

    uv run --with playwright python samples/make.py [name ...]

Delete a photo to have it made again, which needs Google Chrome.
"""

import json
import random
import sys
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).parent.parent / "evals"))
from make_invoices import photograph

from clawback.demo import FOLDER, dump
from clawback.intake import read_file

Row = tuple[str, str, str, str, str, str | None]  # code, name, quantity, unit, price, a wrong total or None

HV: dict[str, object] = {
    "name": "Harbour & Vale Provisions",
    "lines": ["Unit 7, Dockside Trading Estate", "accounts@harbourvale.example"],
    "foot": "Shortages must be notified within 24 hours of delivery.",
    "css": "body{font:16px Arial}h1{font-size:29px}th{background:#dfe5ea}td,th{border-bottom:1px solid #bbb}",
    "columns": ["Code", "Description", "Qty", "UOM", "Unit", "Total"],
}
GP: dict[str, object] = {
    "name": "Greenmarket Produce Co",
    "lines": ["Stand 14, New Wholesale Market", "Fresh every morning since 1987"],
    "foot": "Please check your goods on arrival. Claims within 2 days.",
    "css": "body{font:17px Georgia}h1{font-size:33px;color:#1d5c37}th{border-bottom:2px solid #1d5c37}td{border-bottom:1px dotted #9a9}",
    "columns": ["Product", "Qty", "Unit", "Price", "Amount"],
}
BS: dict[str, object] = {
    "name": "BELL & SONS BUTCHERS",
    "lines": ["18 Abattoir Road", "Tel 0113 496 0123"],
    "foot": "All weights are net. Goods remain our property until paid.",
    "css": "body{font:16px 'Courier New';color:#2b2f55}h1{font-size:27px}th{border-bottom:2px dashed #2b2f55}",
    "columns": ["Description", "Weight", "UOM", "Price", "Value"],
}
STEEL = (112, 118, 124)  # the table they lie on
PAPER = {"white": "#fdfdfb", "yellow": "#fbf0bd", "pink": "#f9d9df"}

PAPERS: dict[str, tuple[dict[str, object], str, str, str, list[Row], str]] = {
    "bs-7661": (BS, "7661", "03 Dec 2026", "yellow", [
        ("", "BEEF MINCE 80/20", "12.400", "KG", "7.95", None),
        ("", "LAMB SHLDR BONELESS", "6.250", "KG", "12.60", None),
        ("", "CHICKEN WINGS", "10.000", "KG", "3.10", None)], ""),
    "hv-207915": (HV, "HV-207915", "25/11/2026", "white", [
        ("CHKBR5", "CHICKEN BRST SKNLS 5KG", "3", "CS", "31.20", None),
        ("TOM025", "TOMS PLUM ITAL 6KG BX", "3", "BX", "10.95", None),
        ("FLR16T", "FLOUR 00 CAPUTO 15KG", "2", "SK", "21.75", None),
        ("SALMFS", "SALMON FILLET SIDE C/W", "5.940", "KG", "17.90", None)], ""),
    "hv-208102": (HV, "HV-208102", "02/12/2026", "white", [
        ("TOM025", "TOMS PLUM ITAL 6KG BX", "5", "BX", "10.95", None),
        ("OILEV5", "OLIVE OIL EXT VIRGIN 5LTR", "4", "EA", "38.95", None),
        ("FLR16T", "FLOUR 00 CAPUTO 15KG", "3", "SK", "21.75", None),
        ("BUT250", "BUTTER UNSLTD 40X250G", "2", "CS", "71.50", None)], ""),
    "cn-4471": (HV, "CN-4471", "08/12/2026", "pink", [
        ("OILEV5", "OLIVE OIL EXT VIRGIN 5LTR", "4", "EA", "2.45", None)], "Credit against invoice HV-208102, price corrected"),
    "hv-208515": (HV, "HV-208515", "09/12/2026", "white", [
        ("CHKBR5", "CHICKEN BRST SKNLS 5KG", "4", "CS", "31.20", None),
        ("TOM025", "TOMS PLUM ITAL 6KG BX", "4", "BX", "10.95", None),
        ("SALMFS", "SALMON FILLET SIDE C/W", "6.120", "KG", "17.90", None),
        ("NAPK2W", "NAPKIN 2PLY WHT 40CM X2000", "2", "CS", "28.60", None)], ""),
    "gp-33120": (GP, "33120", "10 Dec 2026", "white", [
        ("", "Red onions net 10kg", "3", "BAG", "6.35", None),
        ("", "Coriander bunch", "12", "EA", "0.85", None),
        ("", "Lemons 113ct", "2", "BX", "18.20", None),
        ("", "Vine tomatoes 5kg", "4", "BX", "9.80", None)], ""),
    "bs-7714": (BS, "7714", "10 Dec 2026", "yellow", [
        ("", "BEEF MINCE 80/20", "11.850", "KG", "8.75", None),
        ("", "LAMB SHLDR BONELESS", "5.900", "KG", "12.60", None),
        ("", "OXTAIL", "4.200", "KG", "9.40", None)], ""),
    "gp-33198": (GP, "33198", "14 Dec 2026", "white", [
        ("", "Red onions net 10kg", "2", "BAG", "6.35", None),
        ("", "Aubergines 5kg", "3", "BX", "11.60", None),
        ("", "Lemons 113ct", "1", "BX", "18.20", None),
        ("", "Baby spinach 1.5kg", "4", "BX", "8.25", None)], "stain"),
    "hv-208841": (HV, "HV-208841", "14/12/2026", "white", [
        ("TOM025", "TOMS PLUM ITAL 6KG BX", "4", "BX", "11.40", None),
        ("OILEV5", "OLIVE OIL EXT VIRGIN 5LTR", "3", "EA", "38.95", None),
        ("CHKBR5", "CHICKEN BRST SKNLS 5KG", "6", "CS", "31.20", None),
        ("BUT250", "BUTTER UNSLTD 40X250G", "1", "CS", "74.00", None),
        ("SALMFS", "SALMON FILLET SIDE C/W", "7.385", "KG", "17.90", None),
        ("FLR16T", "FLOUR 00 CAPUTO 15KG", "2", "SK", "21.75", None),
        ("NAPK2W", "NAPKIN 2PLY WHT 40CM X2000", "1", "CS", "28.60", None),
        ("DELCHG", "FUEL SURCHARGE", "1", "EA", "4.50", None)], ""),
    "gp-33254": (GP, "33254", "15 Dec 2026", "white", [
        ("", "Vine tomatoes 5kg", "5", "BX", "9.80", None),
        ("", "Lemons 113ct", "3", "BX", "18.20", "64.60"),
        ("", "Coriander bunch", "10", "EA", "0.85", None),
        ("", "Baby spinach 1.5kg", "2", "BX", "8.25", None)], ""),
    "bs-7741": (BS, "7741", "15 Dec 2026", "yellow", [
        ("", "BEEF MINCE 80/20", "11.850", "KG", "8.75", None),
        ("", "LAMB SHLDR BONELESS", "5.900", "KG", "12.60", None),
        ("", "OXTAIL", "4.200", "KG", "9.40", None)], ""),
    "cn-4502": (HV, "CN-4502", "15/12/2026", "pink", [
        ("CHKBR5", "CHICKEN BRST SKNLS 5KG", "1", "CS", "31.20", None)], "Credit against invoice HV-208515, 1 case not delivered"),
}  # fmt: skip


def cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), ROUND_HALF_UP)


def paper(style: dict[str, object], number: str, day: str, colour: str, rows: list[Row], remark: str) -> str:
    title = "CREDIT NOTE" if number.startswith("CN") else "INVOICE"
    columns = style["columns"]
    assert isinstance(columns, list)
    assert isinstance(style["lines"], list)
    goods, taxed, body = Decimal(0), Decimal(0), ""
    for code, name, quantity, unit, price, wrong in rows:
        total = Decimal(wrong) if wrong else cents(Decimal(quantity) * Decimal(price))
        goods += total
        taxed += total if name.startswith(("NAPKIN", "FUEL")) else 0
        cells = {"Code": code, "Description": name, "Product": name, "Qty": quantity, "Weight": quantity, "UOM": unit,
                 "Unit": price if "UOM" in columns else unit, "Price": price, "Total": total, "Amount": total, "Value": total}  # fmt: skip
        numeric = {"Qty", "Weight", "Price", "Total", "Amount", "Value"} | ({"Unit"} if "UOM" in columns else set())
        body += "<tr>" + "".join(f"<td{' class=r' if c in numeric else ''}>{cells[c]}" for c in columns)
    tax = cents(taxed / 5)
    note = f"<p>{remark}</p>" if remark and remark != "stain" else ""
    heads = "".join(
        f"<th{' class=r' if c not in ('Code', 'Description', 'Product', 'UOM') else ''}>{c}" for c in columns
    )
    return f"""<!doctype html><meta charset=utf-8><style>*{{box-sizing:border-box}}body{{width:900px;height:1080px;margin:0;
    padding:48px 44px;background:{PAPER[colour]};color:#222}}{style["css"]}h1{{margin:0 0 4px}}table{{width:100%;border-collapse:collapse;
    margin-top:22px}}th{{text-align:left}}td,th{{padding:9px 7px}}.r{{text-align:right}}.top{{display:flex;justify-content:space-between}}
    .foot{{position:absolute;bottom:60px;font-size:13px}}</style><div class=top><div><h1>{style["name"]}</h1>{"<br>".join(style["lines"])}</div>
    <div class=r><b>{title}</b><br>{"Credit note" if title != "INVOICE" else "Invoice"} no. {number}<br>Date {day}<br>Account 40117</div></div>
    <p>Deliver to: The Copper Pan, 18 Mill Lane</p><table><tr>{heads}{body}</table>{note}
    <p class=r style="line-height:1.8">Goods {goods:,}<br>VAT {tax:,}<br><b>TOTAL GBP {goods + tax:,}</b></p><div class=foot>{style["foot"]}</div>"""


def stain(clean: Path) -> None:
    """Coffee, right on the numbers."""
    sheet = Image.open(clean).convert("RGBA")
    drop = Image.new("RGBA", sheet.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(drop)
    draw.ellipse((596, 268, 838, 402), fill=(92, 54, 22, 236))
    draw.ellipse((560, 382, 640, 440), fill=(92, 54, 22, 150))
    Image.alpha_composite(sheet, drop.filter(ImageFilter.GaussianBlur(2.2))).convert("RGB").save(clean)


def make_photos(names: list[str]) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright, tempfile.TemporaryDirectory() as scratch:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 900, "height": 1080})
        for name in names:
            clean = Path(scratch) / f"{name}.png"
            page.set_content(paper(*PAPERS[name]))
            page.screenshot(path=clean)
            if PAPERS[name][-1] == "stain":
                stain(clean)
            photo = photograph(clean, random.Random(name).randrange(10_000), on=STEEL)
            photo.save(FOLDER / f"{name}.jpg", quality=62)
        browser.close()


def main(names: list[str]) -> None:
    names = names or list(PAPERS)
    FOLDER.mkdir(exist_ok=True)
    if missing := [name for name in names if not (FOLDER / f"{name}.jpg").exists()]:
        make_photos(missing)
    for name in names:
        photo = FOLDER / f"{name}.jpg"
        reading, places, _ = read_file(photo.read_bytes(), "image/jpeg")
        saved = json.dumps(dump(reading, places), indent=1, ensure_ascii=False)
        photo.with_suffix(".json").write_text(saved + "\n")
        doubts = reading.doubts + [doubt for line in reading.lines for doubt in line.doubts]
        print(name, reading.supplier, reading.number, reading.total, "; ".join(doubts) or "sure")


if __name__ == "__main__":
    main(sys.argv[1:])
