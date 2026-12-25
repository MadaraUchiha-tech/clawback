import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, type Invoice, type Line, type Problem, pageUrl, take } from "../api";
import { amountOf, count, day, daysAgo, moment, money, price } from "../format";
import { CouldNotLoad, Failed, Loading, Slip, useTitle } from "../parts/bits";
import { useAction, useCurrency, useDecision, useIsOwner } from "../parts/hooks";
import { type Mark, Paper } from "../parts/Paper";
import { ClaimPanel, CreditPanel, subject } from "./ClaimPanel";
import { Choices } from "./Home";
import { Review } from "./Review";

export function InvoicePage() {
	const { id = "" } = useParams();
	const invoice = useQuery({
		queryKey: ["invoice", id],
		queryFn: () => take(api.GET("/api/invoices/{invoice}", { params: { path: { invoice: id } } })),
	});
	const [editing, setEditing] = useState(false);
	const [active, setActive] = useState<string | null>(null);
	useTitle(invoice.data ? `${invoice.data.supplier ?? "Invoice"} ${invoice.data.number ?? ""}` : "Invoice");
	if (invoice.error) return <CouldNotLoad error={invoice.error} again={invoice.refetch} />;
	if (!invoice.data) return <Loading />;
	const one = invoice.data;
	const reviewing = editing || one.status === "review";
	return (
		<div className="desk">
			<Paper
				pages={one.pages}
				url={(page) => pageUrl(one.document_id, page)}
				marks={marksOf(one, reviewing)}
				active={active}
				choose={setActive}
				label={`Photo of ${one.is_credit ? "credit note" : "invoice"} ${one.number ?? ""}`}
			/>
			{reviewing ? (
				// The key starts the form again when somebody else has changed the invoice.
				<Review
					key={one.version}
					invoice={one}
					active={active}
					choose={setActive}
					done={() => setEditing(false)}
				/>
			) : (
				<Checked invoice={one} active={active} choose={setActive} edit={() => setEditing(true)} />
			)}
		</div>
	);
}

function marksOf(invoice: Invoice, reviewing: boolean): Mark[] {
	const colour = (line: Line): Mark["colour"] => {
		if (reviewing) return line.doubts.length > 0 ? "yellow" : null;
		const problems = invoice.problems.filter((problem) => problem.line_id === line.id);
		if (problems.some((problem) => problem.state === "claimed")) return "pink";
		return problems.some((problem) => problem.state === "asking") ? "yellow" : null;
	};
	return invoice.lines.map((line) => ({ id: line.id, page: line.page, box: line.box, colour: colour(line) }));
}

type Shared = { invoice: Invoice; active: string | null; choose: (id: string | null) => void };

function Checked({ invoice, active, choose, edit }: Shared & { edit: () => void }) {
	const currency = useCurrency();
	const owner = useIsOwner();
	const locked = invoice.claim != null && invoice.claim.status !== "open";
	return (
		<div className="stack wide">
			<header className="stack" style={{ gap: 8 }}>
				<h1>{invoice.supplier}</h1>
				<p className="soft">
					{invoice.is_credit ? "Credit note" : "Invoice"} {invoice.number}, {day(invoice.day)},{" "}
					{money(invoice.total, currency)} with tax
				</p>
				{!locked && (
					<div className="row">
						<button type="button" className="link" onClick={edit}>
							Correct the numbers
						</button>
						{owner && <Delete invoice={invoice} />}
					</div>
				)}
			</header>

			{invoice.status === "copy" && (
				<Slip
					actions={
						<Link className="button main" to={`/invoices/${invoice.copy_of}`}>
							Open the first one
						</Link>
					}
				>
					<strong>You already have this invoice</strong>
					<p className="soft">This is another photo of {invoice.copy_number}, so it isn't counted again.</p>
				</Slip>
			)}
			{invoice.is_credit && <CreditPanel invoice={invoice} />}
			{invoice.claim && <ClaimPanel invoice={invoice} claim={invoice.claim} />}
			{!invoice.is_credit && invoice.status === "checked" && <Problems invoice={invoice} locked={locked} />}
			<Lines
				invoice={invoice}
				active={active}
				choose={choose}
				locked={locked || invoice.is_credit || invoice.status === "copy"}
			/>
			<History invoice={invoice} />
		</div>
	);
}

function Delete({ invoice }: { invoice: Invoice }) {
	const [sure, setSure] = useState(false);
	const go = useNavigate();
	const remove = useAction(
		(_: undefined) =>
			take(api.DELETE("/api/invoices/{invoice}", { params: { path: { invoice: invoice.id } } })),
		() => go("/invoices", { replace: true }),
	);
	if (!sure) {
		return (
			<button type="button" className="link soft" onClick={() => setSure(true)}>
				Delete
			</button>
		);
	}
	return (
		<>
			<button
				type="button"
				className="link failed"
				disabled={remove.busy}
				onClick={() => remove.run(undefined)}
			>
				Yes, delete it for good
			</button>
			<button type="button" className="link soft" onClick={() => setSure(false)}>
				Keep it
			</button>
			<Failed error={remove.error} />
		</>
	);
}

/** What needs a decision, and what was let go. The claim above has the rest. */
function Problems({ invoice, locked }: { invoice: Invoice; locked: boolean }) {
	const asking = invoice.problems.filter((problem) => problem.state === "asking");
	const dropped = invoice.problems.filter((problem) => problem.state === "dropped");
	if (invoice.problems.length === 0) {
		return (
			<p style={{ fontSize: 17 }}>
				Every price is what you'd expect, and the sums are right. If something was missing or damaged, change
				what arrived below.
			</p>
		);
	}
	return (
		<>
			{asking.map((problem) => (
				<Asking key={problem.id} problem={problem} invoice={invoice} locked={locked} />
			))}
			{dropped.length > 0 && (
				<section className="stack" style={{ gap: 8 }}>
					<h2>You decided not to claim</h2>
					<ul className="stack" style={{ gap: 8 }}>
						{dropped.map((problem) => (
							<Dropped key={problem.id} problem={problem} invoice={invoice} locked={locked} />
						))}
					</ul>
				</section>
			)}
		</>
	);
}

type OneProblem = { problem: Problem; invoice: Invoice; locked: boolean };

function Asking({ problem, invoice, locked }: OneProblem) {
	const decide = useDecision();
	return (
		<Slip
			colour="yellow"
			stub={money(problem.amount, useCurrency())}
			actions={!locked && <Choices problem={problem} decide={decide} />}
		>
			<strong>
				{problem.kind === "twice" ? "Is this a second bill for one delivery?" : "Did you agree to pay more?"}
			</strong>
			<p className="soft">
				{subject(problem, invoice)}: {problem.text}
			</p>
			<Failed error={decide.error} />
		</Slip>
	);
}

function Dropped({ problem, invoice, locked }: OneProblem) {
	const decide = useDecision();
	return (
		<li>
			{money(problem.amount, useCurrency())}, {subject(problem, invoice)}: {problem.text}{" "}
			{!locked && (
				<button
					type="button"
					className="link"
					disabled={decide.busy}
					onClick={() => decide.run({ id: problem.id, state: "claimed" })}
				>
					Claim it after all
				</button>
			)}
			<Failed error={decide.error} />
		</li>
	);
}

function Lines({ invoice, active, choose, locked }: Shared & { locked: boolean }) {
	const currency = useCurrency();
	return (
		<section className="stack">
			<div className="row apart">
				<h2>{invoice.is_credit ? "Lines" : "What arrived"}</h2>
				{!locked && <span className="soft">Count only what came in good condition.</span>}
			</div>
			<div className="scroll">
				<table className="table lines">
					<thead>
						<tr>
							<th>Product</th>
							<th>{locked ? "Quantity" : "Arrived"}</th>
							<th className="right wide-only">Price</th>
							<th className="right">Total</th>
						</tr>
					</thead>
					<tbody>
						{invoice.lines.map((line) => (
							<tr
								key={line.id}
								className={active === line.id ? "active" : ""}
								onMouseEnter={() => choose(line.id)}
								onMouseLeave={() => choose(null)}
							>
								<td>
									{line.description}
									{line.code && <div className="soft narrow">{line.code}</div>}
								</td>
								<td>
									{locked ? (
										<>
											{line.received != null && `${count(line.received)} of `}
											{amountOf(line.quantity, line.unit)}
										</>
									) : (
										<Counter key={line.received} invoice={invoice.id} line={line} />
									)}
								</td>
								<td className="right wide-only">
									{price(line.price)}
									{line.discount && <div className="soft">less {count(line.discount)}%</div>}
									{line.agreed && line.known_price && Number(line.known_price) !== Number(line.price) && (
										<div className="soft nowrap">agreed {price(line.known_price)}</div>
									)}
								</td>
								<td className="right">{money(line.total, currency)}</td>
							</tr>
						))}
					</tbody>
				</table>
			</div>
		</section>
	);
}

function Counter({ invoice, line }: { invoice: string; line: Line }) {
	const billed = Number(line.quantity);
	const [value, setValue] = useState(count(line.received ?? line.quantity));
	const save = useAction((received: number) =>
		take(
			api.POST("/api/invoices/{invoice}/count", {
				params: { path: { invoice } },
				body: { counts: [{ line_id: line.id, received: received >= billed ? null : received.toFixed(3) }] },
			}),
		),
	);
	const set = (next: number) => {
		const inside = Math.min(Math.max(next, 0), billed);
		setValue(count(inside.toFixed(3)));
		if (inside !== Number(line.received ?? line.quantity)) save.run(inside);
	};
	const now = Number(value);
	const name = line.description;
	return (
		<>
			<div className={now < billed ? "stepper less" : "stepper"}>
				<button
					type="button"
					aria-label={`One less ${name}`}
					disabled={now <= 0 || save.busy}
					onClick={() => set(now - 1)}
				>
					−
				</button>
				<input
					inputMode="decimal"
					aria-label={`Arrived: ${name}`}
					value={value}
					onChange={(event) => setValue(event.target.value)}
					onBlur={() => set(Number.isFinite(now) && value !== "" ? now : billed)}
					onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
				/>
				<button
					type="button"
					aria-label={`One more ${name}`}
					disabled={now >= billed || save.busy}
					onClick={() => set(now + 1)}
				>
					+
				</button>
			</div>{" "}
			<span className="soft">of {amountOf(line.quantity, line.unit)}</span>
			<Failed error={save.error} />
		</>
	);
}

const DID: Record<string, string> = {
	added: "read the photo",
	confirmed: "checked the numbers",
	corrected: "corrected the numbers",
	counted: "counted the delivery",
	claimed: "decided to claim",
	dropped: "decided not to claim",
	sent: "sent the claim",
	chased: "sent a reminder",
	closed: "stopped claiming",
	accepted: "accepted the claim",
	disputed: "didn't agree with the claim",
	credited: "matched a credit note",
};

function History({ invoice }: { invoice: Invoice }) {
	return (
		<details>
			<summary>
				What happened, since{" "}
				{daysAgo(invoice.created_at) === "today" ? "today" : day(invoice.created_at.slice(0, 10))}
			</summary>
			<ul className="history" style={{ marginTop: 10 }}>
				{invoice.events.map((event) => (
					<li key={event.at + event.kind}>
						<time dateTime={event.at}>{moment(event.at)}</time>
						<span>
							{event.actor} {DID[event.kind] ?? event.kind}
						</span>
					</li>
				))}
			</ul>
		</details>
	);
}
