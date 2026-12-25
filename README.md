# Clawback

Clawback finds what suppliers overcharge, and gets the money back.

A restaurant photographs each supplier invoice when it arrives. Clawback reads every line and compares it with the agreed
prices and with what was really delivered. If something is wrong, it writes the claim, gives the supplier a page to answer on, and
keeps track until the credit note is there.

**[Try the live demo](https://useclawback.vercel.app)**. It opens a made-up restaurant, and no account is needed.

![An invoice with four marked lines, and the claim for £16.15 next to it](docs/images/invoice.webp)

## Why

Suppliers bill by hundreds of lines a week, and nobody in a kitchen has time to compare them with a price list. In 2015
Consolidated Concepts, a US purchasing company, checked more than 11,000 invoices from 400 restaurants. About one in three charged
too much, [usually by around 1%](https://www.fsrmagazine.com/finance/overcharges-continue-show-restaurant-invoices). For a kitchen
that buys for £30,000 a month that is about £100 a month, and many suppliers only accept claims for a day or two.

It's made for owners and kitchen managers of independent restaurants, cafés and shops: people with five to twenty suppliers and no
purchasing department.

## What it does

- **Reads photos and PDFs** on your own server, without sending them to an AI company. It checks itself with the sums on the
  invoice, and asks about a number that it can't read for certain.
- **Finds six kinds of mistakes:** prices above the agreed ones, missing or damaged goods, wrong line totals, wrong invoice totals,
  surcharges that nobody agreed to, and deliveries that were billed twice.
- **Only accuses when it knows.** A price that went up without an agreement is a question to you, not a claim to the supplier.
- **Writes the letter** with the exact reasons, for you to send from your own mailbox before the time to claim runs out.
- **Gives the supplier a page** with the marked photo and two buttons. They don't need an account.
- **Matches the credit note** when it comes, so you see what is still owed.

| The supplier's page | On a phone |
| --- | --- |
| ![The supplier sees the marked photo and every reason](docs/images/supplier.webp) | <img src="docs/images/phone.webp" width="300" alt="The same claim on a phone, with the claim first"> |

## Try it

The [live demo](https://useclawback.vercel.app) gives you a sample restaurant that disappears after three hours. It runs on free
hosting, so please don't put real invoices there.

To run it yourself, you need [uv](https://docs.astral.sh/uv/) and Node.js 22 or newer. A PostgreSQL of its own is started for you.

```sh
cd web && npm ci && npm run build
cd ../api && uv run python dev.py --built
```

Open http://127.0.0.1:8000 and choose the sample restaurant. With Docker, `docker compose up --build` does the same on
http://localhost:8000. For a real server, see [Running it](docs/running.md).

## How well it works

| Measured | Result |
| --- | --- |
| Lines read exactly right on 50 generated invoices it had never seen, blurred, tilted and shaded like bad phone photos | 430 of 433 |
| Of those invoices, accepted although something was wrong | 0 of 50 |
| Amounts read right on photos of 100 real till receipts | 239 of 246 |
| Of those receipts, accepted although something was wrong | 0 of 100 |
| Every screen with 40,000 invoices in the database, median | under 40 ms |

Till receipts have no column headings, so Clawback asks a person about each of them. It hasn't been tested on a large set of real
supplier invoices, because no public one exists. [Testing](docs/testing.md) explains how to repeat all of this.

## How it is built

Python with FastAPI, PostgreSQL, and React with TypeScript. There is no queue server, no object storage and no paid service.
The parts that took the most thought:

- **Reading:** open-source text recognition gives words with places. The rest is geometry and arithmetic: straighten the page, find
  the columns, and accept only a reading in which the numbers prove each other.
- **Money:** every cent is claimed at most once, even if a line is overpriced, short and added up wrong at the same time. Every
  test run checks this on 2,000 random lines.
- **Many people and machines at once:** workers can die, two people can correct the same invoice, and the same photo can arrive
  twenty times in one second. Each case has a rule and a test.
- **Separate businesses:** PostgreSQL itself hides other businesses' rows, so a forgotten filter in a query shows nothing.

More in [Architecture](docs/architecture.md) and [Decisions](docs/decisions.md). A running server describes its API at `/api/docs`.

## What it can't do

- It needs a table with headings such as quantity, price and total. Handwritten notes and till receipts end up with a person.
- It understands headings in English and dates in the day-first order. Other languages need new words in `reading/invoice.py`.
- One account belongs to one business. There are no groups of restaurants yet.
- It can't see whether you really sent a letter. It shows when the supplier opened the page.
- No restaurant uses it yet. It is a finished product without customers, so expect surprises with real suppliers.

## Licence

[MIT](LICENSE)
