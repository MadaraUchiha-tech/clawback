# Testing

```sh
cd api
uv run pytest -m "not slow" -n auto   # rules, API and database, about ten seconds
uv run pytest -m slow -n 2            # reads real pictures, about a minute
uv run mypy && uv run ruff check .

cd ../web
npm run check && npm test             # types, style and small functions
npm run build && npm run e2e          # a real browser, desktop and phone
```

The tests need no setup. They start a PostgreSQL of their own, because the most important rules live in the database and a fake
one would prove nothing. Set `TEST_DATABASE_URL` to use another server. The browser tests start the whole product. Add
`BROWSER_CHANNEL=chrome` to use an installed Chrome.

## What is tested where

| Question | Test |
| --- | --- |
| Is a cent ever claimed twice, or more claimed than billed? | `test_checking.py`, with random invoices |
| What do two people or twenty uploads at the same moment do? | `test_invoices.py`, `test_intake.py`, with threads |
| What if a worker dies, or comes back after it was given up? | `test_intake.py` |
| Can another business, a stranger or a staff member reach something they shouldn't? | `test_api.py`, which goes through every address the API has |
| Are photos read right, and is a doubt raised if not? | `test_reading.py`, `test_samples.py` |
| Does email arrive, once, also after the mail server was down? | `test_mail.py`, with a small mail server |
| Does a whole claim work, from the photo to the credit note? | `web/tests/claims.spec.ts` |
| Can everybody use every screen, also with a keyboard, a screen reader or a phone? | `web/tests/screens.spec.ts`, with axe |

## Measuring the reader

The numbers in the README come from these scripts, not from the tests.

**Generated invoices.** `evals/make_invoices.py` makes invoices in many layouts and turns them into bad phone photos: tilted, bent,
blurred, noisy and unevenly lit. `evals/score.py` compares what was read with the truth.

```sh
uv run --with pillow python evals/make_invoices.py /tmp/invoices 50 11000   # folder, how many, seed
uv run python evals/score.py /tmp/invoices
```

It needs Chrome to draw the invoices. Set `CHROME` if it's not where macOS puts it.

A set is blind only once. As soon as I've looked at its mistakes and corrected the reader, its score says nothing about the next
invoice. So here are the last five sets, each scored before anybody looked at it:

| 50 new invoices | Lines read exactly right | Accepted without a person | Accepted although wrong |
| --- | --- | --- | --- |
| Seed 7000 | 358 of 370 (96.8%) | 41 | 0 |
| Seed 8000, after a correction | 388 of 390 (99.5%) | 46 | 0 |
| Seed 9000, with a second look at missing numbers | 388 of 389 (99.7%) | 46 | 0 |
| Seed 10000, believing only a clear second look | 421 of 430 (97.9%) | 43 | 0 |
| Seed 11000, after another correction. **This is the reader as it is now** | 430 of 433 (99.3%) | 41 | 0 |

Set 7000 showed that a decimal point in old-style figures is easily read as a hyphen, so 165.35 became 165-35 and the line was
lost. The reader now takes the likely number, and keeps it in doubt until the whole invoice adds up.

Set 10000 showed that the second look didn't follow the tilt of the page. On one invoice it saw the rows above and below, and
missed five quantities. All sets use the same five layouts, so an unusual one can do worse. The last column matters most: what
isn't certain has to end up with a person.

In set 11000, 415 of 433 product names were recognised. That number isn't blind: 13 of them were lost at first, because "bunch" in
"Coriander bunch" was taken for the unit. Most of the rest have one wrong letter. When a name is close to a known product, a person
is asked whether it's the same.

**Real photos.** `evals/receipts.py` uses 100 real till receipts from [CORD](https://github.com/clovaai/cord) (Park et al. 2019,
CC BY 4.0). They aren't invoices, but they are real, crumpled paper photographed by real people. 239 of 246 amounts and 240 of 251
product names were read right. None was turned into the right line, because till receipts have no column headings, and none was
accepted by mistake.

What is missing is a large set of real supplier invoices. No public one exists, so the truth about messy suppliers will only come
from use.

## Measuring speed

`uv run python evals/speed.py` fills a database with 40,000 invoices for ten businesses and measures each screen's request. On an
Apple laptop that was busy with other work:

| Screen | Median | Slowest of 30 |
| --- | --- | --- |
| Home | 21 ms | 26 ms |
| Invoices | 9 ms | 12 ms |
| Search for a product | 30 ms | 50 ms |
| One invoice | 12 ms | 17 ms |
| Claims | 19 ms | 55 ms |
| Suppliers | 19 ms | 24 ms |
| One supplier with 60 products | 37 ms | 66 ms |

On the same laptop, reading a photo took three to six seconds and a scan with ten pages 50 seconds. A worker needs up to 760 MB of
memory for that, and doesn't grow when it reads one photo after another.
