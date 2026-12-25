import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, type Invoice, type Problem, pageUrl, take } from "../api";
import { day, moment, money } from "../format";
import { CouldNotLoad, Failed, Loading, Slip, useTitle } from "../parts/bits";
import { useAction, useCurrency, useDecision, useIsOwner } from "../parts/hooks";
import { type Mark, Paper, tabFor } from "../parts/Paper";
import { Lines } from "./Arrived";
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
	const currency = useCurrency();
	useTitle(invoice.data ? `${invoice.data.supplier ?? "Invoice"} ${invoice.data.number ?? ""}` : "Invoice");
	if (invoice.error) return <CouldNotLoad error={invoice.error} again={invoice.refetch} />;
	if (!invoice.data) return <Loading />;
	const one = invoice.data;
	const reviewing = editing || one.status === "review";
	return (
		<div className={reviewing ? "desk" : "desk checked"}>
			<Paper
				pages={one.pages}
				url={(page) => pageUrl(one.document_id, page)}
				marks={marksOf(one, reviewing, currency)}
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

function marksOf(invoice: Invoice, reviewing: boolean, currency: string): Mark[] {
	return invoice.lines.map((line) => {
		const mark = { id: line.id, page: line.page, box: line.box };
		if (reviewing) return { ...mark, colour: line.doubts.length > 0 ? "yellow" : null };
		const problems = invoice.problems.filter((one) => one.line_id === line.id && one.state !== "dropped");
		if (problems.length === 0) return { ...mark, colour: null };
		return {
			...mark,
			colour: problems.some((one) => one.state === "claimed") ? "pink" : "yellow",
			tab: tabFor(problems, currency),
		};
	});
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
					{money(invoice.total, currency)} including tax
				</p>
				{!locked && (
					<p>
						<button type="button" className="link" onClick={edit}>
							Correct the numbers
						</button>
					</p>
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
			{owner && !locked && <Delete invoice={invoice} />}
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
			<p className="later">
				<button type="button" className="link soft" onClick={() => setSure(true)}>
					Delete this {invoice.is_credit ? "credit note" : "invoice"} and its photo
				</button>
			</p>
		);
	}
	return (
		<div className="row later">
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
		</div>
	);
}

/** What needs a decision, and what was let go. The claim above has the rest. */
function Problems({ invoice, locked }: { invoice: Invoice; locked: boolean }) {
	const asking = invoice.problems.filter((problem) => problem.state === "asking");
	const dropped = invoice.problems.filter((problem) => problem.state === "dropped");
	if (invoice.problems.length === 0) {
		return <p style={{ fontSize: 17 }}>Every price is what you'd expect, and the sums are right.</p>;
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
	opened: "opened the claim",
	taken_back: "took the claim back",
	photographed: "added a photo of what was wrong",
};

function History({ invoice }: { invoice: Invoice }) {
	return (
		<details className="later">
			<summary>History</summary>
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
