# How Clawback works

One PostgreSQL database, one Python package that runs as a web server and as a worker, and a website that only talks to the API.

```mermaid
flowchart LR
  phone[Phone or computer] -->|photo or PDF| api[API]
  supplier[Supplier] -->|link in the letter| api
  api --> db[(PostgreSQL)]
  worker[Worker] -->|takes a waiting file| db
  worker --> reader[Reader: OCR, rows, sums]
  reader --> checks[Checks: prices, counts, sums, copies]
  checks --> db
```

There is no Redis, no message broker and no object storage. Files, queue and rate limits are tables, so a file, its place in the
queue and everything that follows from it are saved together or not at all, and a backup of the database is a backup of
everything.

## From photo to money

```mermaid
sequenceDiagram
  participant P as Person
  participant A as API
  participant D as PostgreSQL
  participant W as Worker
  participant S as Supplier
  P->>A: photo
  A->>D: file and queue entry in one transaction
  W->>D: take it, with a lease
  W->>W: read, check own sums
  W->>D: invoice, lines, problems, claim
  P->>A: what didn't arrive
  A->>D: check again
  P->>A: finish the claim
  A->>D: lock the invoice, make the supplier's link
  P->>S: letter from the person's own mailbox
  S->>A: accepts or objects, without an account
  P->>A: photo of the credit note
  W->>D: match it with the claim
```

## Reading (`reading/`)

1. `words.py` turns a picture into words with places and scores. It uses PP-OCRv6 through RapidOCR on the processor. Nothing is
   sent to another company.
2. `rows.py` straightens the page. It follows each printed row, even if the paper is tilted or bent.
3. `invoice.py` finds the headings, puts words into columns, and looks for a reading in which quantity × price gives the line
   total and the lines give the invoice total. An invoice proves itself this way, which a language model can't promise.
4. What doesn't add up becomes a *doubt*. An invoice with a doubt waits for a person and can't start a claim.

A doubt can mean that the camera or the supplier made the mistake. The software can't know which, so it asks.

## Checking (`checking.py`)

A pure function from lines and prices to problems. It has no database and no clock, so it is tested with thousands of random
invoices. The rule behind it: **every cent is claimed at most once**. If six cases are billed at too high a price and one is
missing, the missing case is claimed in full, and the higher price only for the other five.

| Kind | Found when | Claimed without asking |
| --- | --- | --- |
| `price` | The price is higher than agreed | yes |
| `short` | A person counted less than was billed | yes |
| `sum` | Quantity × price is less than the line total | yes |
| `footing` | The lines add up to less than the invoice says | yes |
| `charge` | A surcharge that nobody agreed to, or more than agreed | yes |
| `rise` | The price went up, but no price was ever agreed | no, it's a question |
| `twice` | The same delivery was already billed under another number | no, it's a question |

## Data

```mermaid
erDiagram
  businesses ||--o{ members : has
  users ||--o{ members : "belongs to"
  businesses ||--o{ suppliers : "buys from"
  suppliers ||--o{ products : sells
  products ||--o{ product_keys : "is written as"
  products ||--o{ prices : costs
  documents ||--|| jobs : "waits in"
  documents ||--o{ pages : shows
  documents ||--o| invoices : "is read as"
  invoices ||--o{ lines : lists
  lines }o--o| products : "is for"
  invoices ||--o{ problems : has
  invoices ||--o| claims : "leads to"
  claims ||--o| claim_links : "is shared by"
  claims ||--o{ credits : "is settled by"
  invoices ||--o{ credits : "a credit note pays"
```

The tables are in [`001_init.sql`](../api/src/clawback/migrations/001_init.sql), with comments. Three rules live there and not
only in Python:

- **One business can't see another.** Row-level security is on for every table that belongs to a business, also for the owner of
  the tables. Each transaction says for whom it works. A forgotten `WHERE` returns nothing instead of a stranger's invoices.
- **Links stay inside a business.** Foreign keys include the business, so a line can't point to somebody else's product.
- **Money is `numeric`,** travels as text and is never a floating-point number on the server.

## People and machines at the same time

| What can go wrong | What prevents it |
| --- | --- |
| Two workers take the same file | `FOR UPDATE SKIP LOCKED`, and a lease with its own id |
| A worker dies while reading | The lease ends after four minutes and another worker takes over. After three tries the file is marked as unreadable |
| A worker that was thought dead comes back | It no longer holds the lease, so its result is thrown away |
| The same photo is sent twice | One document per file content and business |
| The same paper is photographed twice | Same supplier, number and total: saved as a copy, never as double billing |
| Two people correct one invoice | Each change names the version it is based on. The second gets a message instead of overwriting |
| Two invoices of one supplier arrive together | The supplier is locked first, then the invoice, always in this order |
| A claim changes after it was sent | Sending locks the numbers. The letter, the supplier's page and the claim always say the same |

## Security

- Passwords are hashed with Argon2id. Session, invitation and claim links are 32 random bytes. The database keeps only hashes of
  the first two. A claim link is stored as it is, because the letter shows it again, and it opens one claim only.
- The session cookie is `__Host-`, `HttpOnly`, `Secure` and `SameSite=Lax`. Changes from another website are refused by their
  `Origin`.
- The app's database user can't change tables or rewrite the history, and the app refuses to start as a user who could skip
  row-level security.
- Uploads are recognised by their content, limited in bytes, pixels and pages, and always decoded before anyone sees them.
- Sign-ins, registrations, demos, uploads, invitations and answers have limits that all servers share.
- Logs contain the pattern of an address, never the address itself, so no link or name ends up in them.

## Growing

Web servers and workers keep nothing in memory, so there can be any number of each. The first limit is the processor: a reader
needs a few seconds per page. `GET /api/health` gives the age of the oldest waiting file, which is the number to scale workers by.
The second limit would be files inside PostgreSQL. They're only touched in `intake.py` and `queries.picture`, so moving them to
object storage is a small change, and worth it from around a hundred gigabytes.
