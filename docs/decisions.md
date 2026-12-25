# Decisions

Each entry says what was chosen, what it costs, and when to think again.

## 1. Read invoices with OCR and arithmetic, not with a language model

A language model reads messy paper well, but when it is wrong it sounds just as sure, and a wrong number here means accusing a
supplier. OCR gives every word a place and a score, and an invoice contains its own proof: quantities times prices are totals, and
totals add up. The reader uses that proof to choose between readings and to know when it doesn't know.

It costs: unusual layouts without headings are read worse than a large model would. *Think again* if real invoices often end
up with a person. A model could then suggest a reading for those, and the same arithmetic would judge it.

## 2. PostgreSQL is the queue

One system to run, and the file and its queue entry can't get separated. `SKIP LOCKED` handles many workers. It costs a query per
second and idle worker. *Think again* at hundreds of files per second, which no group of restaurants will ever send.

## 3. Row-level security instead of careful queries

Every query in every future change would need the right `WHERE`. The database checks instead, once. It costs a setting in
each transaction and an ordinary database user, which some hosts don't give you by default. The app checks that at the start.

## 4. A price rise without an agreed price is a question

Without a price list, the only thing we know is what was charged last time. Claiming the difference automatically would often
be wrong, and one wrong claim makes a supplier ignore the next ten. So the person decides, and the answer becomes the agreed price.

## 5. Letters leave from the person's own mailbox

The supplier knows the address, answers go to the right place, and no letter ends up as spam from an unknown sender. It costs one
more click, and Clawback can't see whether the letter really left. So it says what it knows, which is whether the supplier has
opened the page, and a claim that never left can be taken back. *Think again* when somebody has too many claims to click.

## 6. The supplier answers without an account

A sales office won't register anywhere to give back £16. The link in the letter opens one claim with the marked photo and two
buttons. Whoever has the link can answer, which is acceptable because an answer never moves money. Only a credit note does.

## 7. Money is text between server and browser

JavaScript only has floating-point numbers. The browser gets `"16.15"`, shows it, and sends back what a person typed. All sums that
count are made on the server with `Decimal`.

## 8. Everything on the screen is loaded again after each change

One count can change a claim, a deadline, a total and three lists. Instead of describing these connections a second time in the
browser, it asks the server again. It costs a few small requests per click, and it removes a whole class of stale numbers.

## 9. The demo is the product

Visitors get a restaurant of their own for three hours, made by the same code that runs for everybody: its photos were read by the
reader, and its claims were found by the checks. It costs a few hundred kilobytes per visitor and a limit on how many can be open.
In return, nothing in the demo can be nicer than the product.
