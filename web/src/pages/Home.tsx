import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { api, type Card, type Claim, pageUrl, type Schemas, take } from "../api";
import { daysAgo, money, timeLeft } from "../format";
import { CouldNotLoad, Failed, Loading, Slip, useTitle } from "../parts/bits";
import { useAction, useCurrency, useDecision, useInbox, useMe } from "../parts/hooks";
import { useSample } from "../parts/samples";
import { AddInvoice } from "../parts/uploads";

type Inbox = Schemas["Inbox"];

export function Home() {
	useTitle("Home");
	const inbox = useInbox();
	const me = useMe().data;
	if (inbox.error) return <CouldNotLoad error={inbox.error} again={inbox.refetch} />;
	if (!inbox.data) return <Loading />;
	const { totals } = inbox.data;
	const quiet = inbox.data.waiting.filter((claim) => !claim.needs_push); // the others are among the things to do
	const isNew = totals.checked === 0 && inbox.data.review.length === 0 && inbox.data.reading.length === 0;
	return (
		<div className="stack wide">
			{isNew ? <FirstSteps /> : <ToDo inbox={inbox.data} />}
			{me?.is_demo && <Samples />}
			{quiet.length > 0 && <Waiting claims={quiet} />}
		</div>
	);
}

function ToDo({ inbox }: { inbox: Inbox }) {
	const currency = useCurrency();
	const failed = inbox.reading.filter((document) => document.status === "failed");
	const push = inbox.waiting.filter((claim) => claim.needs_push);
	const open =
		inbox.to_send.length +
		inbox.asking.length +
		inbox.review.length +
		inbox.unmatched.length +
		failed.length +
		push.length;
	const { recovered, waiting, to_send } = inbox.totals;
	return (
		<section className="stack">
			<header style={{ marginBottom: 10 }}>
				<h1>{open === 0 ? "Nothing to do" : open === 1 ? "One thing to do" : `${open} things to do`}</h1>
				<p className="soft" style={{ marginTop: 8, fontSize: 17 }}>
					{Number(to_send) > 0 && `${money(to_send, currency)} to claim. `}
					{Number(waiting) > 0 && `${money(waiting, currency)} owed by suppliers. `}
					{money(recovered, currency)} back so far.
				</p>
			</header>
			{inbox.to_send.map((claim) => (
				<ToSend key={claim.id} claim={claim} />
			))}
			{inbox.asking.map((question) => (
				<Question key={question.id} question={question} />
			))}
			{inbox.review.map((card) => (
				<ToReview key={card.id} card={card} />
			))}
			{push.map((claim) => (
				<ToChase key={claim.id} claim={claim} />
			))}
			{inbox.unmatched.map((card) => (
				<Slip
					key={card.id}
					colour="green"
					stub={money(card.goods ?? card.total, currency)}
					actions={<Go to={`/invoices/${card.id}`}>Choose the claim</Go>}
				>
					<strong>Which claim is this credit for?</strong>
					<p className="soft">
						{card.supplier}, credit note {card.number}
					</p>
				</Slip>
			))}
			{failed.map((document) => (
				<Unreadable key={document.id} document={document} />
			))}
		</section>
	);
}

function Go({ to, children }: { to: string; children: ReactNode }) {
	return (
		<Link className="button main" to={to}>
			{children}
		</Link>
	);
}

/** What is still missing. */
const rest = (claim: Claim) => String(Number(claim.amount) - Number(claim.credited));

function ToSend({ claim }: { claim: Claim }) {
	const left = timeLeft(claim.deadline);
	return (
		<Slip
			colour="pink"
			stub={money(rest(claim), useCurrency())}
			actions={<Go to={`/invoices/${claim.invoice_id}`}>See the claim</Go>}
		>
			<strong>{claim.supplier} charged too much</strong>
			<p>
				<span className="soft nowrap">Invoice {claim.number}.</span>{" "}
				<span className={left.urgency === "calm" ? "soft" : "soon"}>{left.text}</span>
			</p>
		</Slip>
	);
}

function ToChase({ claim }: { claim: Claim }) {
	const currency = useCurrency();
	return (
		<Slip
			colour="pink"
			stub={money(rest(claim), currency)}
			actions={<Go to={`/invoices/${claim.invoice_id}`}>Follow up</Go>}
		>
			<strong>
				{claim.answer === "disputed"
					? `${claim.supplier} doesn't agree with your claim`
					: `${claim.supplier} hasn't credited this yet`}
			</strong>
			<p className="soft">
				<span className="nowrap">Invoice {claim.number}</span>, claimed{" "}
				{claim.sent_at && daysAgo(claim.sent_at)}.{" "}
				{claim.answer === "accepted"
					? "They accepted it."
					: !claim.answer && !claim.opened_at && "They haven't opened it yet."}
			</p>
		</Slip>
	);
}

function ToReview({ card }: { card: Card }) {
	return (
		<Slip
			stub={<img src={pageUrl(card.document_id, 0)} alt="" loading="lazy" />}
			actions={<Go to={`/invoices/${card.id}`}>Check it</Go>}
		>
			<strong>Some numbers on this invoice need a look</strong>
			<p className="soft">
				{card.supplier ?? "Unknown supplier"}, {card.number ? `invoice ${card.number}` : "no number"}, added{" "}
				{daysAgo(card.created_at)}
			</p>
		</Slip>
	);
}

/** Claim it or let it go, with the words that fit the question. */
export function Choices({
	problem,
	decide,
}: {
	problem: { id: string; kind: string };
	decide: ReturnType<typeof useDecision>;
}) {
	const button = (state: "claimed" | "dropped", text: string, look: string) => (
		<button
			type="button"
			className={look}
			disabled={decide.busy}
			onClick={() => decide.run({ id: problem.id, state })}
		>
			{text}
		</button>
	);
	return (
		<>
			{button("claimed", "Claim it", "button main")}
			{button(
				"dropped",
				problem.kind === "twice" ? "They're two deliveries" : "The new price is fine",
				"button",
			)}
		</>
	);
}

function Question({ question }: { question: Schemas["Question"] }) {
	const decide = useDecision();
	const twice = question.kind === "twice";
	return (
		<Slip
			colour="yellow"
			stub={money(question.amount, useCurrency())}
			actions={<Choices problem={question} decide={decide} />}
		>
			<strong>
				{twice ? `Did ${question.supplier} bill this delivery twice?` : `Did you agree to pay more for this?`}
			</strong>
			<p className="soft">
				{question.description ? `${question.description}: ` : ""}
				{question.text}.{" "}
				<Link className="nowrap" to={`/invoices/${question.invoice_id}`}>
					Invoice {question.number}
				</Link>
			</p>
			<Failed error={decide.error} />
		</Slip>
	);
}

function Unreadable({ document }: { document: Schemas["Document"] }) {
	const path = { params: { path: { document: document.id } } };
	const again = useAction((_: undefined) => take(api.POST("/api/documents/{document}/retry", path)));
	const away = useAction((_: undefined) => take(api.DELETE("/api/documents/{document}", path)));
	return (
		<Slip
			actions={
				<>
					<button
						type="button"
						className="button main"
						disabled={again.busy}
						onClick={() => again.run(undefined)}
					>
						Try again
					</button>
					<button type="button" className="button" disabled={away.busy} onClick={() => away.run(undefined)}>
						Throw it away
					</button>
				</>
			}
		>
			<strong>A file couldn't be read</strong>
			<p className="soft">
				{document.error} Added {daysAgo(document.created_at)}.
			</p>
			<Failed error={again.error ?? away.error} />
		</Slip>
	);
}

function Waiting({ claims }: { claims: Claim[] }) {
	const currency = useCurrency();
	return (
		<section className="stack">
			<h2>Waiting for suppliers</h2>
			<div className="scroll">
				<table className="table">
					<thead>
						<tr>
							<th>Supplier</th>
							<th>Invoice</th>
							<th>Claimed</th>
							<th className="wide-only">Their answer</th>
							<th className="right">Amount</th>
						</tr>
					</thead>
					<tbody>
						{claims.map((claim) => (
							<tr key={claim.id}>
								<td>
									<Link className="cover" to={`/invoices/${claim.invoice_id}`}>
										{claim.supplier}
									</Link>
								</td>
								<td>{claim.number}</td>
								<td>{claim.sent_at && daysAgo(claim.sent_at)}</td>
								<td className="wide-only">
									{claim.answer_text ??
										(claim.answer === "accepted"
											? "Accepted"
											: claim.opened_at
												? "None yet, but they opened it"
												: "Not opened yet")}
								</td>
								<td className="right">{money(claim.amount, currency)}</td>
							</tr>
						))}
					</tbody>
				</table>
			</div>
		</section>
	);
}

function FirstSteps() {
	return (
		<section className="stack">
			<h1>Start with an invoice you have in front of you</h1>
			<p className="soft" style={{ maxWidth: "60ch" }}>
				Take a photo of it, or drop a PDF anywhere on this page. Clawback reads every line and remembers what
				things cost. From the second invoice on, it tells you when a price goes up.
			</p>
			<div className="row">
				<AddInvoice className="button main">Add an invoice</AddInvoice>
				<Link className="button" to="/suppliers">
					Enter agreed prices first
				</Link>
			</div>
		</section>
	);
}

function Samples() {
	const samples = useQuery({
		queryKey: ["samples"],
		queryFn: () => take(api.GET("/api/samples")),
		staleTime: Number.POSITIVE_INFINITY,
	});
	const { pick, busy, error } = useSample();
	if (!samples.data?.length) return null;
	return (
		<section className="stack">
			<div>
				<h2>Try it on a new invoice</h2>
				<p className="soft">Pick one. It is read now, in a few seconds.</p>
			</div>
			<ul className="samples">
				{samples.data.map((sample) => (
					<li key={sample.name}>
						<button type="button" onClick={() => pick(sample.name)} disabled={busy}>
							<img src={`/api/samples/${sample.name}`} alt="" width="84" height="98" loading="lazy" />
							<span>
								<strong>{sample.title}</strong>
								<span className="soft">{sample.hint}</span>
							</span>
						</button>
					</li>
				))}
			</ul>
			<Failed error={error} />
		</section>
	);
}
