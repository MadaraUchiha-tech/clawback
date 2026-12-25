import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, type Claim, type Invoice, type Letter, type Problem, take } from "../api";
import { day, daysAgo, money, timeLeft } from "../format";
import { Dialog, Failed, Loading, Slip } from "../parts/bits";
import { useSupplierPage } from "../parts/Guide";
import { useAction, useCurrency, useDecision, useIsOwner, useMe } from "../parts/hooks";

/** Once a claim has been sent, what it says can't change any more. */
export const isFixed = (claim: Claim) => claim.sent_at != null || claim.status === "closed";

export function ClaimPanel({ invoice, claim }: { invoice: Invoice; claim: Claim }) {
	const currency = useCurrency();
	const owner = useIsOwner();
	const [writing, setWriting] = useState(false);
	const [stopping, setStopping] = useState(false);
	const [reminder, setReminder] = useState<Letter | null>(null);
	const page = useSupplierPage(claim);
	const path = { params: { path: { claim: claim.id } } };
	const chase = useAction((_: undefined) => take(api.POST("/api/claims/{claim}/chase", path)), setReminder);
	const takeBack = useAction((_: undefined) => take(api.POST("/api/claims/{claim}/take-back", path)));
	const open = Number(claim.amount) - Number(claim.credited);
	const left = timeLeft(claim.deadline);
	const settled = claim.status === "settled";
	const some = Number(claim.credited) > 0;

	const words = {
		open: (
			<>
				<strong>Ready to claim from {claim.supplier}</strong>
				<p className={left.urgency === "calm" ? "soft" : "soon"}>{left.text}</p>
				{some && (
					<>
						<p>You already have a part of the {money(claim.amount, currency)} back:</p>
						<Credits invoice={invoice} />
					</>
				)}
			</>
		),
		sent: (
			<>
				<strong>Claim sent {claim.sent_at && daysAgo(claim.sent_at)}</strong>
				<p className="soft">
					{some && `${money(claim.credited, currency)} of it has come back. `}
					{claim.answer === "accepted"
						? `${claim.supplier} accepted it.`
						: claim.answer === "disputed"
							? `${claim.supplier} doesn't agree.`
							: claim.opened_at
								? `${claim.supplier} opened it on ${day(claim.opened_at)} and hasn't answered yet.`
								: `${claim.supplier} hasn't opened it yet.`}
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
					{some && `. ${money(claim.credited, currency)} had come back`}
				</p>
			</>
		),
	}[claim.status];

	const unseen = !claim.opened_at && !claim.answer;
	const actions = !owner ? undefined : claim.status === "open" ? (
		<button type="button" className="button main" onClick={() => setWriting(true)}>
			Send the claim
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
			<button type="button" className="button" onClick={() => setStopping(true)}>
				Stop claiming
			</button>
		</>
	) : undefined;

	return (
		<section>
			<Slip
				colour={settled ? "green" : claim.status === "closed" ? "white" : "pink"}
				stub={money(
					claim.status === "sent" || claim.status === "open" ? String(open) : claim.amount,
					currency,
				)}
				actions={actions}
				items={invoice.problems
					.filter((problem) => problem.state === "claimed")
					.map((problem) => (
						<Claimed key={problem.id} problem={problem} invoice={invoice} locked={isFixed(claim)} />
					))}
			>
				{words}
				{!owner && claim.status === "open" && <p>An owner has to send it.</p>}
				{claim.status === "sent" && page && (
					<p className="row" style={{ gap: "4px 18px", marginTop: 6 }}>
						<a href={page} target="_blank" rel="noreferrer">
							See the supplier's page
						</a>
						{owner && unseen && (
							<button
								type="button"
								className="link"
								disabled={takeBack.busy}
								onClick={() => takeBack.run(undefined)}
							>
								I didn't send it, take it back
							</button>
						)}
					</p>
				)}
				<Failed error={chase.error ?? takeBack.error} />
			</Slip>
			{writing && <Send claim={claim} close={() => setWriting(false)} />}
			{reminder && (
				<Dialog title={`Reminder for ${claim.supplier}`} close={() => setReminder(null)}>
					<Deliver letter={reminder} />
					<Text letter={reminder} />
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

/** The letter before and after it's finished. It leaves from the person's own mailbox, where suppliers know the sender
 *  and can reply. */
function Send({ claim, close }: { claim: Claim; close: () => void }) {
	const isDemo = useMe().data?.is_demo;
	const path = { params: { path: { claim: claim.id } } };
	const [finished, setFinished] = useState<Letter | null>(null);
	const draft = useQuery({
		queryKey: ["letter", claim.id, "draft"],
		queryFn: () => take(api.GET("/api/claims/{claim}/letter", path)),
		enabled: !finished,
		staleTime: 0,
	});
	const send = useAction(async (how: "mail" | "copy" | "demo") => {
		const letter = await take(api.POST("/api/claims/{claim}/send", path));
		setFinished(letter);
		if (how === "mail") window.location.href = mailto(letter);
		// Some browsers don't allow this so long after the click. The dialog still has its own button for it.
		if (how === "copy") await copy(letter).catch(() => {});
	});
	const letter = finished ?? draft.data;
	const button = (how: "mail" | "copy" | "demo", text: string, look: string) => (
		<button type="button" className={look} disabled={send.busy} onClick={() => send.run(how)}>
			{text}
		</button>
	);
	return (
		<Dialog title={`Claim from ${claim.supplier}`} close={close}>
			{draft.error && !finished && <Failed error={draft.error} />}
			{!letter && !draft.error && <Loading rows={2} />}
			{letter && finished && (isDemo ? <DemoDelivery claim={claim} /> : <Deliver letter={finished} />)}
			{letter && !finished && (
				<>
					<p className="soft">
						Once you send it, the amounts are fixed. We add a link where {claim.supplier} sees the marked
						invoice and can answer.
					</p>
					<div className="row">
						{isDemo ? (
							button("demo", "Send the claim", "button main")
						) : (
							<>
								{button("mail", "Send with my email", "button main")}
								{button("copy", "Copy the letter instead", "button")}
							</>
						)}
					</div>
					<Failed error={send.error} />
				</>
			)}
			{letter && <Text letter={letter} />}
		</Dialog>
	);
}

function DemoDelivery({ claim }: { claim: Claim }) {
	const page = useSupplierPage({ ...claim, status: "sent" });
	return (
		<>
			<p>
				The claim counts as sent now. {claim.supplier} is made up, so no email leaves the demo. You can play
				their part instead.
			</p>
			<div className="row">
				<a className="button main" href={page}>
					Answer as the supplier
				</a>
			</div>
		</>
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

const mailto = (letter: Letter) =>
	`mailto:${letter.to ?? ""}?subject=${encodeURIComponent(letter.subject)}&body=${encodeURIComponent(letter.text)}`;

const copy = (letter: Letter) => navigator.clipboard.writeText(`${letter.subject}\n\n${letter.text}`);

function Deliver({ letter }: { letter: Letter }) {
	const [copied, setCopied] = useState(false);
	return (
		<>
			<p>
				<strong>Now send this letter from your own mailbox.</strong>{" "}
				<span className="soft">
					{letter.to
						? `It goes to ${letter.to}.`
						: "There is no email address for this supplier yet. You can save one under Suppliers."}
				</span>
			</p>
			<div className="row">
				<a className="button main" href={mailto(letter)}>
					Open in my email
				</a>
				<button
					type="button"
					className="button"
					onClick={() =>
						copy(letter).then(
							() => setCopied(true),
							() => setCopied(false),
						)
					}
				>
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
