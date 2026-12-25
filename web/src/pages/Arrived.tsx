import { useRef, useState } from "react";
import { api, type Invoice, type Line, type Schemas, take } from "../api";
import { amountOf, count, money, price, typed } from "../format";
import { Failed } from "../parts/bits";
import { useAction, useCurrency } from "../parts/hooks";
import { shrink } from "../parts/shrink";

type Shortage = NonNullable<Schemas["Count"]["shortage"]>;
const REASONS: [Shortage, string][] = [
	["missing", "Missing"],
	["damaged", "Damaged"],
	["wrong", "Wrong product"],
	["poor", "Poor quality"],
];

/** The lines of an invoice. On request, a person says what didn't arrive, why, and shows it. */
export function Lines(props: {
	invoice: Invoice;
	active: string | null;
	choose: (id: string | null) => void;
	locked: boolean;
}) {
	const { invoice, active, choose, locked } = props;
	const currency = useCurrency();
	const [counting, setCounting] = useState(false);
	const short = invoice.lines.some((line) => line.received != null);
	return (
		<section className="stack later">
			<div className="row apart">
				<h2>{counting ? "What arrived?" : "All lines"}</h2>
				{!locked && (
					<button type="button" className="button" onClick={() => setCounting(!counting)}>
						{counting ? "Done" : short ? "Change what arrived" : "Something was missing or damaged"}
					</button>
				)}
			</div>
			{counting && <p className="soft">Lower the number for anything that was missing or damaged.</p>}
			<div className="scroll">
				<table className="table lines">
					<thead>
						<tr>
							<th>Product</th>
							<th>{counting ? "Arrived" : "Quantity"}</th>
							{!counting && <th className="right wide-only">Price</th>}
							{!counting && <th className="right">Total</th>}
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
									{counting && !line.is_charge ? (
										<Counter key={line.received} invoice={invoice.id} line={line} />
									) : (
										<Quantity line={line} />
									)}
								</td>
								{!counting && (
									<td className="right wide-only">
										{price(line.price)}
										{line.discount && <div className="soft">less {count(line.discount)}%</div>}
										{line.agreed && line.known_price && Number(line.known_price) !== Number(line.price) && (
											<div className="soft nowrap">agreed {price(line.known_price)}</div>
										)}
									</td>
								)}
								{!counting && <td className="right">{money(line.total, currency)}</td>}
							</tr>
						))}
					</tbody>
				</table>
			</div>
		</section>
	);
}

function Quantity({ line }: { line: Line }) {
	return (
		<>
			<span className="nowrap">{amountOf(line.quantity, line.unit)}</span>
			{line.received != null && (
				<div>
					<span className="mark pink">{count(line.received)} arrived</span>
				</div>
			)}
		</>
	);
}

function Counter({ invoice, line }: { invoice: string; line: Line }) {
	const billed = Number(line.quantity);
	const saved = count(line.received ?? line.quantity);
	const [value, setValue] = useState(saved);
	const save = useAction((next: { received: number; shortage: Shortage | null }) =>
		take(
			api.POST("/api/invoices/{invoice}/count", {
				params: { path: { invoice } },
				body: {
					counts: [
						{
							line_id: line.id,
							received: next.received >= billed ? null : next.received.toFixed(3),
							shortage: next.shortage,
						},
					],
				},
			}),
		),
	);
	const reason = line.shortage ?? "missing";
	const set = (next: number) => {
		const inside = Math.min(Math.max(next, 0), billed);
		setValue(count(inside.toFixed(3)));
		if (inside !== Number(line.received ?? line.quantity)) save.run({ received: inside, shortage: reason });
	};
	const now = Number(typed(value) ?? saved);
	const pieces = Number.isInteger(billed); // 7.385 kg can't be counted down one by one
	const name = line.description;
	const step = (by: 1 | -1) => (
		<button
			type="button"
			aria-label={`One ${by < 0 ? "less" : "more"} ${name}`}
			disabled={save.busy || (by < 0 ? now <= 0 : now >= billed)}
			onClick={() => set(now + by)}
		>
			{by < 0 ? "−" : "+"}
		</button>
	);
	return (
		<div className="counter">
			<span className="nowrap">
				<span className={now < billed ? "stepper less" : "stepper"}>
					{pieces && step(-1)}
					<input
						inputMode="decimal"
						aria-label={`Arrived: ${name}`}
						value={value}
						onChange={(event) => setValue(event.target.value)}
						onBlur={() => set(Number(typed(value) ?? saved))}
						onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
					/>
					{pieces && step(1)}
				</span>{" "}
				<span className="soft">of {amountOf(line.quantity, line.unit)}</span>
			</span>
			{line.received != null && (
				<span className="row" style={{ gap: 10 }}>
					<select
						aria-label={`Why, ${name}`}
						value={reason}
						disabled={save.busy}
						onChange={(event) =>
							save.run({ received: Number(saved), shortage: event.target.value as Shortage })
						}
					>
						{REASONS.map(([key, text]) => (
							<option key={key} value={key}>
								{text}
							</option>
						))}
					</select>
					<Proof invoice={invoice} line={line} />
				</span>
			)}
			<Failed error={save.error} />
		</div>
	);
}

function Proof({ invoice, line }: { invoice: string; line: Line }) {
	const input = useRef<HTMLInputElement>(null);
	const add = useAction(async (file: File) => {
		const body = new FormData();
		body.append("file", await shrink(file), "photo");
		return take(
			api.POST("/api/invoices/{invoice}/lines/{line}/photo", {
				params: { path: { invoice, line: line.id } },
				body: body as never,
				bodySerializer: (form: unknown) => form as FormData,
			}),
		);
	});
	return (
		<>
			{line.has_photo && (
				<a href={`/api/invoices/${invoice}/lines/${line.id}/photo`} target="_blank" rel="noreferrer">
					<img
						className="proof"
						src={`/api/invoices/${invoice}/lines/${line.id}/photo?${add.count}`}
						alt={`What was wrong with ${line.description}`}
					/>
				</a>
			)}
			<button type="button" className="link" disabled={add.busy} onClick={() => input.current?.click()}>
				{add.busy ? "Saving" : line.has_photo ? "Change" : "Add a photo"}
			</button>
			<input
				ref={input}
				type="file"
				hidden
				accept="image/jpeg,image/png,image/webp"
				aria-label={`Photo of ${line.description}`}
				onChange={(event) => {
					const [file] = event.target.files ?? [];
					if (file) add.run(file);
					event.target.value = "";
				}}
			/>
			<Failed error={add.error} />
		</>
	);
}
