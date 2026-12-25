import { useQuery } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import { api, type Invoice, take } from "../api";
import { count, money, multiplies, price, typed } from "../format";
import { Failed, useTitle } from "../parts/bits";
import { useAction, useCurrency } from "../parts/hooks";

type Row = {
	key: string;
	id: string | null;
	product: string | null;
	code: string;
	description: string;
	unit: string;
	quantity: string;
	price: string;
	discount: string;
	total: string;
	doubts: string[];
};

const NEW = "new";

/** A person compares the numbers with the paper. What the reader wasn't sure about is yellow. */
export function Review(props: {
	invoice: Invoice;
	active: string | null;
	choose: (id: string | null) => void;
	done: () => void;
}) {
	const { invoice, active, choose, done } = props;
	const currency = useCurrency();
	useTitle("Check an invoice");
	const suppliers = useQuery({ queryKey: ["suppliers"], queryFn: () => take(api.GET("/api/suppliers")) });
	const [supplier, setSupplier] = useState(invoice.supplier_id ?? NEW);
	const [supplierName, setSupplierName] = useState(invoice.supplier ?? "");
	const [number, setNumber] = useState(invoice.number ?? "");
	const [day, setDay] = useState(invoice.day ?? "");
	const [isCredit, setIsCredit] = useState(invoice.is_credit);
	const [goods, setGoods] = useState(price(invoice.goods));
	const [tax, setTax] = useState(price(invoice.tax));
	const [total, setTotal] = useState(price(invoice.total));
	const [rows, setRows] = useState<Row[]>(() => invoice.lines.map(asRow));
	const [tried, setTried] = useState(false);

	const save = useAction(
		(_: undefined) =>
			take(
				api.PUT("/api/invoices/{invoice}", {
					params: { path: { invoice: invoice.id } },
					body: {
						version: invoice.version,
						supplier_id: supplier === NEW ? null : supplier,
						supplier_name: supplier === NEW ? supplierName : null,
						number,
						day,
						is_credit: isCredit,
						goods: typed(goods),
						tax: typed(tax),
						total: typed(total) ?? "",
						lines: rows.map((row) => ({
							id: row.id,
							product_id: row.product,
							code: row.code || null,
							description: row.description,
							unit: row.unit || null,
							quantity: typed(row.quantity) ?? "",
							price: typed(row.price),
							discount: typed(row.discount),
							total: typed(row.total) ?? "",
						})),
					},
				}),
			),
		done,
	);

	const change = (key: string, values: Partial<Row>) =>
		setRows((all) => all.map((row) => (row.key === key ? { ...row, ...values } : row)));
	const added = rows.reduce((sum, row) => sum + Number(typed(row.total) ?? 0), 0);
	const printed =
		typed(goods) ?? (typed(total) ? String(Number(typed(total)) - Number(typed(tax) ?? 0)) : null);
	const difference = printed == null ? 0 : Number(printed) - added;
	const incomplete = rows.some(
		(row) => !row.description.trim() || typed(row.quantity) == null || typed(row.total) == null,
	);
	const invalid = incomplete || rows.length === 0 || typed(total) == null;
	const unsure = invoice.lines.some((line) => line.doubts.length > 0);
	const [hasDiscounts, showDiscounts] = useState(() => rows.some((row) => row.discount !== ""));

	return (
		<form
			className="stack"
			style={{ gap: 26 }}
			onSubmit={(event) => {
				event.preventDefault();
				setTried(true);
				if (!invalid) save.run(undefined);
			}}
		>
			<header className="stack" style={{ gap: 8 }}>
				<h1>Check the numbers</h1>
				<p className="soft">
					{unsure && "Look at the yellow boxes. "}Type what is printed on the invoice, even if the supplier
					got it wrong. We find the mistakes.
				</p>
				{invoice.doubts.length > 0 && (
					<ul>
						{invoice.doubts.map((doubt) => (
							<li key={doubt}>{doubt.charAt(0).toUpperCase() + doubt.slice(1)}.</li>
						))}
					</ul>
				)}
			</header>

			<div className="fields">
				<label className="field">
					Supplier
					<select value={supplier} onChange={(event) => setSupplier(event.target.value)}>
						{suppliers.data?.map((one) => (
							<option key={one.id} value={one.id}>
								{one.name}
							</option>
						))}
						{!suppliers.data && invoice.supplier_id && (
							<option value={invoice.supplier_id}>{invoice.supplier}</option>
						)}
						<option value={NEW}>A new supplier</option>
					</select>
				</label>
				{supplier === NEW && (
					<label className="field">
						Its name
						<input
							required
							maxLength={200}
							value={supplierName}
							onChange={(e) => setSupplierName(e.target.value)}
						/>
					</label>
				)}
				<label className="field">
					{isCredit ? "Credit note number" : "Invoice number"}
					<input
						required
						maxLength={200}
						value={number}
						onChange={(event) => setNumber(event.target.value)}
					/>
				</label>
				<label className="field">
					Date
					<input required type="date" value={day} onChange={(event) => setDay(event.target.value)} />
				</label>
			</div>
			<label className="row" style={{ gap: 9 }}>
				<input type="checkbox" checked={isCredit} onChange={(event) => setIsCredit(event.target.checked)} />
				This is a credit note
			</label>

			<table className="edit">
				<thead>
					<tr>
						<th>Product</th>
						<th style={{ width: "13%" }}>Quantity</th>
						<th style={{ width: "10%" }}>Unit</th>
						<th style={{ width: "14%" }}>Price</th>
						{hasDiscounts && <th style={{ width: "10%" }}>Less %</th>}
						<th style={{ width: "15%" }}>Total</th>
						<th style={{ width: 30 }}>
							<span className="hidden">Remove</span>
						</th>
					</tr>
				</thead>
				<tbody>
					{rows.map((row) => (
						<LineEditor
							key={row.key}
							row={row}
							active={active === row.id}
							tried={tried}
							hasDiscounts={hasDiscounts}
							choose={() => choose(row.id)}
							change={(values) => change(row.key, values)}
							remove={() => setRows((all) => all.filter((one) => one.key !== row.key))}
						/>
					))}
				</tbody>
			</table>
			<p className="row" style={{ gap: "6px 22px" }}>
				<button type="button" className="link" onClick={() => setRows((all) => [...all, emptyRow()])}>
					Add a line that was missed
				</button>
				{!hasDiscounts && (
					<button type="button" className="link" onClick={() => showDiscounts(true)}>
						Add discounts
					</button>
				)}
			</p>

			<div className="fields">
				<label className="field">
					Goods, before tax
					<input inputMode="decimal" value={goods} onChange={(event) => setGoods(event.target.value)} />
				</label>
				<label className="field">
					Tax
					<input inputMode="decimal" value={tax} onChange={(event) => setTax(event.target.value)} />
				</label>
				<label className="field">
					Total to pay
					<input
						inputMode="decimal"
						value={total}
						aria-invalid={tried && typed(total) == null}
						onChange={(event) => setTotal(event.target.value)}
					/>
				</label>
			</div>

			<div className="stack" aria-live="polite">
				<p>
					{Math.abs(difference) < 0.005
						? `The lines add up to ${money(added.toFixed(2), currency)}, like the invoice says.`
						: `The lines add up to ${money(added.toFixed(2), currency)}, but the invoice says ${money(printed, currency)}. ${
								difference > 0
									? "Is a line missing here? If the supplier added it up wrong, save it, and the difference is claimed."
									: "Is a number wrong?"
							}`}
				</p>
				{tried && invalid && (
					<p className="failed" role="alert">
						Every line needs a product, a quantity and a total, and the invoice needs a total to pay.
					</p>
				)}
				<Failed error={save.error} />
				<div className="row">
					<button type="submit" className="button main" disabled={save.busy}>
						{save.busy ? "Saving" : "Yes, this matches the invoice"}
					</button>
					{invoice.status !== "review" && (
						<button type="button" className="button" onClick={done}>
							Cancel
						</button>
					)}
				</div>
			</div>
		</form>
	);
}

function LineEditor(props: {
	row: Row;
	active: boolean;
	tried: boolean;
	hasDiscounts: boolean;
	choose: () => void;
	change: (values: Partial<Row>) => void;
	remove: () => void;
}) {
	const { row, tried, hasDiscounts, change } = props;
	const [quantity, unitPrice, total] = [typed(row.quantity), typed(row.price), typed(row.total)];
	const wrong =
		quantity != null &&
		unitPrice != null &&
		total != null &&
		!multiplies(quantity, unitPrice, typed(row.discount) ?? "", total);
	const same = row.doubts.find((doubt) => doubt.startsWith("is this the same"));
	const unread = row.doubts.length > 0 && !same;
	const name = row.description || "new line";
	const numeric = (field: "quantity" | "price" | "discount" | "total", label: string, required = false) => (
		<input
			inputMode="decimal"
			aria-label={`${label}, ${name}`}
			placeholder={label}
			value={row[field]}
			aria-invalid={
				tried && ((required && typed(row[field]) == null) || (row[field] !== "" && typed(row[field]) == null))
			}
			onChange={(event) => change({ [field]: event.target.value })}
		/>
	);
	return (
		<Fragment>
			<tr className={`item ${unread ? "doubt" : ""}`} onFocus={props.choose} onMouseEnter={props.choose}>
				<td className="name">
					<input
						aria-label={`Product, ${name}`}
						placeholder="Product"
						maxLength={200}
						value={row.description}
						onChange={(event) => change({ description: event.target.value, product: null })}
					/>
				</td>
				<td>{numeric("quantity", "Quantity", true)}</td>
				<td>
					<input
						aria-label={`Unit, ${name}`}
						placeholder="Unit"
						maxLength={20}
						value={row.unit}
						onChange={(event) => change({ unit: event.target.value })}
					/>
				</td>
				<td>{numeric("price", "Price")}</td>
				{hasDiscounts && <td>{numeric("discount", "Less %")}</td>}
				<td>{numeric("total", "Total", true)}</td>
				<td className="remove">
					<button
						type="button"
						className="link soft"
						style={{ minHeight: 36 }}
						aria-label={`Remove ${name}`}
						onClick={props.remove}
					>
						✕
					</button>
				</td>
			</tr>
			{(wrong || same) && (
				<tr className="why">
					<td colSpan={7}>
						{wrong &&
							`${count(quantity)} × ${price(unitPrice)} is ${(Number(quantity) * Number(unitPrice) * (1 - Number(typed(row.discount) ?? 0) / 100)).toFixed(2)}, not ${price(total)}. Is one of them different on the invoice? If not, leave it. `}
						{same && row.product && (
							<>
								{same.charAt(0).toUpperCase() + same.slice(1)}{" "}
								<button type="button" className="link" onClick={() => change({ product: null, doubts: [] })}>
									No, it's another product
								</button>
							</>
						)}
					</td>
				</tr>
			)}
		</Fragment>
	);
}

function asRow(line: Invoice["lines"][number]): Row {
	return {
		key: line.id,
		id: line.id,
		product: line.product_id,
		code: line.code ?? "",
		description: line.description,
		unit: line.unit ?? "",
		quantity: count(line.quantity),
		price: price(line.price),
		discount: count(line.discount),
		total: price(line.total),
		doubts: line.doubts,
	};
}

function emptyRow(): Row {
	return {
		key: crypto.randomUUID(),
		id: null,
		product: null,
		code: "",
		description: "",
		unit: "",
		quantity: "",
		price: "",
		discount: "",
		total: "",
		doubts: [],
	};
}
