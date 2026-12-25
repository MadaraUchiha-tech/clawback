import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, type Claim, type Invoice, type Letter, type Problem, take } from "../api";
import { daysAgo, money, timeLeft } from "../format";
import { Dialog, Failed, Loading, Slip } from "../parts/bits";
import { useAction, useCurrency, useDecision, useIsOwner } from "../parts/hooks";

export function ClaimPanel({ invoice, claim }: { invoice: Invoice; claim: Claim }) {
	const currency = useCurrency();
	const owner = useIsOwner();
	const [writing, setWriting] = useState(false);
	const [stopping, setStopping] = useState(false);
	const [letter, setLetter] = useState<Letter | null>(null);
	const path = { params: { path: { claim: claim.id } } };
	const chase = useAction((_: undefined) => take(api.POST("/api/claims/{claim}/chase", path)), setLetter);
	const open = Number(claim.amount) - Number(claim.credited);
	const left = timeLeft(claim.deadline);
	const settled = claim.status === "settled";

	const words = {
		open: (
			<>
				<strong>Ready to claim from {claim.supplier}</strong>
				<p className={left.urgency === "calm" ? "soft" : "soon"}>{left.text}</p>
			</>
		),
		sent: (
			<>
				<strong>
					{claim.supplier} got your claim {claim.sent_at && daysAgo(claim.sent_at)}
				</strong>
				<p className="soft">
					{Number(claim.credited) > 0 && `${money(claim.credited, currency)} of it has come back. `}
					{claim.answer === "accepted" && "They accepted it. "}
					{claim.answer === "disputed" && "They don't agree. "}
					{!claim.answer && Number(claim.credited) === 0 && "No answer yet. "}
				</p>
				{claim.answer_text && <p>“{claim.answer_text}”</p>}
			</>
		),
		settled: (
			<>
				<strong>The money came back</strong>
				<Credits invoice={invoice} />
			</>
		),
		closed: (
			<>
				<strong>You stopped claiming this</strong>
				<p className="soft">
					{claim.closed_reason}
					{Number(claim.credited) > 0 && `. ${money(claim.credited, currency)} had come back`}
				</p>
			</>
		),
	}[claim.status];

	const stop = (
		<button type="button" className="button" onClick={() => setStopping(true)}>
			Stop claiming
		</button>
	);
	const actions = !owner ? undefined : claim.status === "open" ? (
		<button type="button" className="button main" onClick={() => setWriting(true)}>
			Write to the supplier
		</button>
	) : claim.status === "sent" ? (
		<>
			<button
				type="button"
				className="button main"
				disabled={chase.busy}
				onClick={() => chase.run(undefined)}
			>
				Write a reminder
			</button>
			{stop}
		</>
	) : undefined;

	return (
		<section>
			<Slip
				colour={settled ? "green" : claim.status === "closed" ? "white" : "pink"}
				stub={money(claim.status === "sent" ? String(open) : claim.amount, currency)}
				actions={actions}
				items={invoice.problems
					.filter((problem) => problem.state === "claimed")
					.map((problem) => (
						<Claimed key={problem.id} problem={problem} invoice={invoice} locked={claim.status !== "open"} />
					))}
			>
				{words}
				{!owner && claim.status === "open" && <p>An owner has to send it.</p>}
				<Failed error={chase.error} />
			</Slip>
			{writing && (
				<Send
					claim={claim}
					close={() => setWriting(false)}
					sent={(finished) => {
						setWriting(false);
						setLetter(finished);
					}}
				/>
			)}
			{letter && (
				<Dialog title="Your letter" close={() => setLetter(null)}>
					<Deliver letter={letter} />
				</Dialog>
			)}
			{stopping && <Stop claim={claim} close={() => setStopping(false)} />}
		</section>
	);
}

export function subject(problem: Problem, invoice: Invoice): string {
	const line = invoice.lines.find((one) => one.id === problem.line_id);
	return line?.description ?? (problem.kind === "twice" ? "The whole invoice" : "The sums at the bottom");
}

function Claimed({ problem, invoice, locked }: { problem: Problem; invoice: Invoice; locked: boolean }) {
	const decide = useDecision();
	const name = subject(problem, invoice);
	return (
		<li>
			<span className="amount">{money(problem.amount, useCurrency())}</span>
			<span>
				{name}
				<span className="soft">{problem.text.charAt(0).toUpperCase() + problem.text.slice(1)}</span>
				<Failed error={decide.error} />
			</span>
			{!locked && (
				<button
					type="button"
					className="link"
					aria-label={`Don't claim ${name}`}
					disabled={decide.busy}
					onClick={() => decide.run({ id: problem.id, state: "dropped" })}
				>
					Don't claim
				</button>
			)}
		</li>
	);
}

function Send({ claim, close, sent }: { claim: Claim; close: () => void; sent: (letter: Letter) => void }) {
	const path = { params: { path: { claim: claim.id } } };
	const draft = useQuery({
		queryKey: ["letter", claim.id],
		queryFn: () => take(api.GET("/api/claims/{claim}/letter", path)),
		staleTime: 0,
	});
	const send = useAction((_: undefined) => take(api.POST("/api/claims/{claim}/send", path)), sent);
	return (
		<Dialog title={`Claim from ${claim.supplier}`} close={close}>
			{draft.data ? (
				<>
					<p className="soft">
						This is what {claim.supplier} will read. We add a link where they see the marked invoice and can
						answer. After this step the numbers can't change any more.
					</p>
					<Text letter={draft.data} />
					<div className="row">
						<button
							type="button"
							className="button main"
							disabled={send.busy}
							onClick={() => send.run(undefined)}
						>
							Finish the claim
						</button>
					</div>
					<Failed error={send.error} />
				</>
			) : draft.error ? (
				<Failed error={draft.error} />
			) : (
				<Loading rows={2} />
			)}
		</Dialog>
	);
}

function Text({ letter }: { letter: Letter }) {
	return (
		<div className="letter">
			<strong>{letter.subject}</strong>
			{"\n\n"}
			{letter.text}
		</div>
	);
}

/** Letters go out from the person's own mailbox, where suppliers know the sender and can reply. */
function Deliver({ letter }: { letter: Letter }) {
	const [copied, setCopied] = useState(false);
	const mail = `mailto:${letter.to ?? ""}?subject=${encodeURIComponent(letter.subject)}&body=${encodeURIComponent(letter.text)}`;
	const copy = async () => {
		await navigator.clipboard.writeText(`${letter.subject}\n\n${letter.text}`);
		setCopied(true);
	};
	return (
		<>
			<p>
				<strong>One step left: send it from your own mailbox.</strong>{" "}
				<span className="soft">
					{letter.to
						? `It goes to ${letter.to}.`
						: "You haven't saved an email address for this supplier yet."}
				</span>
			</p>
			<div className="row">
				<a className="button main" href={mail}>
					Open in my email
				</a>
				<button type="button" className="button" onClick={copy}>
					{copied ? "Copied" : "Copy the letter"}
				</button>
				{typeof navigator.share === "function" && (
					<button
						type="button"
						className="button"
						onClick={() => navigator.share({ title: letter.subject, text: letter.text }).catch(() => {})}
					>
						Share
					</button>
				)}
			</div>
			<Text letter={letter} />
		</>
	);
}

function Stop({ claim, close }: { claim: Claim; close: () => void }) {
	const [reason, setReason] = useState("");
	const stop = useAction(
		(_: undefined) =>
			take(
				api.POST("/api/claims/{claim}/close", { params: { path: { claim: claim.id } }, body: { reason } }),
			),
		close,
	);
	return (
		<Dialog title="Stop claiming" close={close}>
			<form
				className="stack"
				onSubmit={(event) => {
					event.preventDefault();
					stop.run(undefined);
				}}
			>
				<label className="field">
					Why?
					<input
						required
						maxLength={200}
						value={reason}
						placeholder="We agreed on a discount next time"
						onChange={(event) => setReason(event.target.value)}
					/>
				</label>
				<div className="row">
					<button type="submit" className="button main" disabled={stop.busy}>
						Stop claiming
					</button>
				</div>
				<Failed error={stop.error} />
			</form>
		</Dialog>
	);
}

function Credits({ invoice }: { invoice: Invoice }) {
	const currency = useCurrency();
	return (
		<>
			{invoice.credits.map((credit) => (
				<p key={credit.note_id + credit.claim_id} className="soft">
					{invoice.is_credit ? (
						<>
							{money(credit.amount, currency)} for{" "}
							<Link to={`/invoices/${credit.invoice_id}`}>invoice {credit.invoice_number}</Link>
						</>
					) : (
						<>
							{money(credit.amount, currency)} on{" "}
							<Link to={`/invoices/${credit.note_id}`}>credit note {credit.note_number}</Link>
						</>
					)}
				</p>
			))}
		</>
	);
}

/** For credit notes: what they were counted towards. */
export function CreditPanel({ invoice }: { invoice: Invoice }) {
	const currency = useCurrency();
	const worth = Number(invoice.goods ?? invoice.total ?? 0);
	const used = invoice.credits.reduce((sum, credit) => sum + Number(credit.amount), 0);
	const rest = worth - used;
	if (invoice.status !== "checked") return null;
	return (
		<div className="stack">
			{used > 0 && (
				<Slip colour="green" stub={money(String(used), currency)}>
					<strong>Counted towards your claims</strong>
					<Credits invoice={invoice} />
				</Slip>
			)}
			{rest > 0.004 && <Assign invoice={invoice} rest={rest} />}
		</div>
	);
}

function Assign({ invoice, rest }: { invoice: Invoice; rest: number }) {
	const currency = useCurrency();
	const waiting = useQuery({
		queryKey: ["claims", "sent"],
		queryFn: () => take(api.GET("/api/claims", { params: { query: { status: "sent" } } })),
	});
	const assign = useAction((claim: string) =>
		take(
			api.POST("/api/invoices/{note}/credit", {
				params: { path: { note: invoice.id } },
				body: { claim_id: claim },
			}),
		),
	);
	const fitting = waiting.data?.filter((claim) => claim.supplier === invoice.supplier) ?? [];
	return (
		<Slip colour="yellow" stub={money(String(rest), currency)}>
			<strong>{fitting.length > 0 ? "Which claim is this for?" : "This isn't linked to a claim"}</strong>
			{fitting.length === 0 && (
				<p className="soft">You have no claim with {invoice.supplier} that is waiting for a credit.</p>
			)}
			<ul className="stack" style={{ gap: 6, marginTop: 8 }}>
				{fitting.map((claim) => (
					<li key={claim.id} className="row apart">
						<span>
							Invoice {claim.number}, {money(String(Number(claim.amount) - Number(claim.credited)), currency)}{" "}
							open
						</span>
						<button
							type="button"
							className="button"
							disabled={assign.busy}
							onClick={() => assign.run(claim.id)}
						>
							This one
						</button>
					</li>
				))}
			</ul>
			<Failed error={assign.error} />
		</Slip>
	);
}
