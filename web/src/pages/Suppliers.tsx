import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, type Schemas, take } from "../api";
import { day, money, price, today, typed, unitWord } from "../format";
import { CouldNotLoad, Dialog, Failed, Loading, useTitle } from "../parts/bits";
import { useAction, useCurrency, useIsOwner } from "../parts/hooks";
import { PriceChart } from "../parts/PriceChart";

type Detail = Schemas["SupplierDetail"];
type Row = Schemas["ProductRow"];

export function Suppliers() {
	useTitle("Suppliers");
	const currency = useCurrency();
	const owner = useIsOwner();
	const [adding, setAdding] = useState(false);
	const list = useQuery({ queryKey: ["suppliers"], queryFn: () => take(api.GET("/api/suppliers")) });
	if (list.error) return <CouldNotLoad error={list.error} again={list.refetch} />;
	if (!list.data) return <Loading />;
	return (
		<div className="stack list">
			<div className="row apart">
				<h1>Suppliers</h1>
				{owner && (
					<button type="button" className="button" onClick={() => setAdding(true)}>
						Add a supplier
					</button>
				)}
			</div>
			{list.data.length === 0 ? (
				<div className="empty">
					<strong>No suppliers yet</strong>
					<p>
						They appear here with their first invoice. Add one now if you want to enter agreed prices first.
					</p>
				</div>
			) : (
				<div className="scroll">
					<table className="table">
						<thead>
							<tr>
								<th>Supplier</th>
								<th className="right">Invoices</th>
								<th className="right">With a claim</th>
								<th className="right">To claim</th>
								<th className="right wide-only">Claimed</th>
								<th className="right wide-only">Back</th>
							</tr>
						</thead>
						<tbody>
							{list.data.map((one) => (
								<tr key={one.id}>
									<td>
										<Link className="cover" to={`/suppliers/${one.id}`}>
											{one.name}
										</Link>
									</td>
									<td className="right">{one.invoices}</td>
									<td className="right">{one.with_claims}</td>
									<td className="right">{Number(one.to_send) > 0 && money(one.to_send, currency)}</td>
									<td className="right wide-only">{money(one.claimed, currency)}</td>
									<td className="right wide-only">{money(one.credited, currency)}</td>
								</tr>
							))}
						</tbody>
					</table>
				</div>
			)}
			{adding && <AddSupplier close={() => setAdding(false)} />}
		</div>
	);
}

function AddSupplier({ close }: { close: () => void }) {
	const go = useNavigate();
	const [name, setName] = useState("");
	const add = useAction(
		(_: undefined) => take(api.POST("/api/suppliers", { body: { name } })),
		(made) => go(`/suppliers/${made.id}`),
	);
	return (
		<Dialog title="Add a supplier" close={close}>
			<form
				className="stack"
				onSubmit={(event) => {
					event.preventDefault();
					add.run(undefined);
				}}
			>
				<label className="field">
					Name
					<small>As it is printed on their invoices</small>
					<input required maxLength={200} value={name} onChange={(event) => setName(event.target.value)} />
				</label>
				<div className="row">
					<button type="submit" className="button main" disabled={add.busy}>
						Add
					</button>
				</div>
				<Failed error={add.error} />
			</form>
		</Dialog>
	);
}

export function SupplierPage() {
	const { id = "" } = useParams();
	const currency = useCurrency();
	const owner = useIsOwner();
	const [open, setOpen] = useState<"settings" | "list" | Row | null>(null);
	const found = useQuery({
		queryKey: ["supplier", id],
		queryFn: () => take(api.GET("/api/suppliers/{supplier}", { params: { path: { supplier: id } } })),
	});
	useTitle(found.data?.name ?? "Supplier");
	if (found.error) return <CouldNotLoad error={found.error} again={found.refetch} />;
	if (!found.data) return <Loading />;
	const one = found.data;
	return (
		<div className="stack wide list">
			<header className="stack">
				<div className="row apart">
					<h1>{one.name}</h1>
					{owner && (
						<div className="row">
							<button type="button" className="button" onClick={() => setOpen("settings")}>
								Settings
							</button>
							<button type="button" className="button main" onClick={() => setOpen("list")}>
								Enter a price list
							</button>
						</div>
					)}
				</div>
				<p className="soft" style={{ fontSize: 17, maxWidth: "70ch" }}>
					{record(one)} {Number(one.to_send) > 0 && `${money(one.to_send, currency)} is ready to claim. `}
					{Number(one.claimed) > 0 &&
						`You claimed ${money(one.claimed, currency)}, and ${money(one.credited, currency)} came back. `}
					You have {one.claim_hours} hours after a delivery to claim.
				</p>
			</header>
			<section className="stack">
				<h2>Products and prices</h2>
				{one.products.length === 0 ? (
					<div className="empty">
						<strong>Nothing here yet</strong>
						<p>Products appear with the first invoice, or when you enter a price list.</p>
					</div>
				) : (
					<div className="scroll">
						<table className="table">
							<thead>
								<tr>
									<th>Product</th>
									<th className="wide-only">Unit</th>
									<th className="right">Should cost</th>
									<th className="right">Last charged</th>
									<th className="right wide-only">On</th>
								</tr>
							</thead>
							<tbody>
								{one.products.map((product) => (
									<tr key={product.id}>
										<td>
											<button
												type="button"
												className="link"
												style={{ textAlign: "left" }}
												onClick={() => setOpen(product)}
											>
												{product.name}
											</button>
										</td>
										<td className="wide-only">{unitWord(product.unit)}</td>
										<td className="right">
											{product.known_price
												? price(product.known_price)
												: product.is_charge
													? "Not agreed"
													: ""}
											{product.known_price && (
												<div className="soft">{product.agreed ? "agreed" : "first seen"}</div>
											)}
										</td>
										<td className="right">
											{product.last_price && (
												<span className={isHigher(product) ? "mark pink" : ""}>
													{price(product.last_price)}
												</span>
											)}
										</td>
										<td className="right wide-only">{product.last_day && day(product.last_day)}</td>
									</tr>
								))}
							</tbody>
						</table>
					</div>
				)}
			</section>
			{open === "settings" && <Settings supplier={one} close={() => setOpen(null)} />}
			{open === "list" && <PriceList supplier={one} close={() => setOpen(null)} />}
			{open && typeof open === "object" && <ProductDialog row={open} close={() => setOpen(null)} />}
		</div>
	);
}

/** How often something was wrong. A percentage of three invoices would say more than anybody knows. */
function record({ invoices, with_claims }: Detail): string {
	if (invoices === 0) return "No invoices yet.";
	const some = invoices === 1 ? "one invoice" : `${invoices} invoices`;
	if (with_claims === 0) return `Nothing to claim on ${some} so far.`;
	if (invoices === 1) return "The only invoice so far had something to claim.";
	if (with_claims === invoices) return `All ${invoices} invoices had something to claim.`;
	const share = invoices >= 10 ? ` (${Math.round((with_claims / invoices) * 100)}%)` : "";
	return `${with_claims} of ${invoices} invoices had something to claim${share}.`;
}

const perUnit = (unit: string | null) => {
	const word = unitWord(unit);
	return word === "each" ? " each" : word && ` per ${word}`;
};

const isHigher = (product: Row) =>
	product.last_price != null &&
	product.known_price != null &&
	Number(product.last_price) > Number(product.known_price);

function Settings({ supplier, close }: { supplier: Detail; close: () => void }) {
	const [name, setName] = useState(supplier.name);
	const [email, setEmail] = useState(supplier.email ?? "");
	const [hours, setHours] = useState(String(supplier.claim_hours));
	const save = useAction(
		(_: undefined) =>
			take(
				api.PUT("/api/suppliers/{supplier}", {
					params: { path: { supplier: supplier.id } },
					body: { name, email: email || null, claim_hours: Number(hours) },
				}),
			),
		close,
	);
	return (
		<Dialog title="Supplier settings" close={close}>
			<form
				className="stack"
				onSubmit={(event) => {
					event.preventDefault();
					save.run(undefined);
				}}
			>
				<label className="field">
					Name
					<input required maxLength={200} value={name} onChange={(event) => setName(event.target.value)} />
				</label>
				<label className="field">
					Email for claims
					<input type="email" value={email} onChange={(event) => setEmail(event.target.value)} />
				</label>
				<label className="field">
					Hours to claim after a delivery
					<small>Usually in small print at the bottom of their invoices</small>
					<input
						required
						type="number"
						min={1}
						max={2160}
						value={hours}
						onChange={(event) => setHours(event.target.value)}
					/>
				</label>
				<div className="row">
					<button type="submit" className="button main" disabled={save.busy}>
						Save
					</button>
				</div>
				<Failed error={save.error} />
			</form>
		</Dialog>
	);
}

function PriceList({ supplier, close }: { supplier: Detail; close: () => void }) {
	const [text, setText] = useState("");
	const [starts, setStarts] = useState(today());
	const [result, setResult] = useState<Schemas["PriceListResult"] | null>(null);
	const save = useAction(
		(_: undefined) =>
			take(
				api.POST("/api/suppliers/{supplier}/prices", {
					params: { path: { supplier: supplier.id } },
					body: { text, starts },
				}),
			),
		setResult,
	);
	return (
		<Dialog title={`Prices agreed with ${supplier.name}`} close={close}>
			{result ? (
				<p>
					{result.prices} {result.prices === 1 ? "price is" : "prices are"} saved.{" "}
					{result.rechecked > 0 &&
						`${result.rechecked} ${result.rechecked === 1 ? "invoice was" : "invoices were"} checked again with them.`}
				</p>
			) : (
				<form
					className="stack"
					onSubmit={(event) => {
						event.preventDefault();
						save.run(undefined);
					}}
				>
					<label className="field">
						Copy the rows from a spreadsheet and paste them here
						<small>Code, name, unit, price. Leave code or unit empty if there is none.</small>
						<textarea
							required
							rows={9}
							spellCheck={false}
							placeholder={"TOM025, Plum tomatoes 6kg, BX, 10.95\nOILEV5, Olive oil 5ltr, EA, 36.50"}
							value={text}
							onChange={(event) => setText(event.target.value)}
						/>
					</label>
					<label className="field">
						Agreed from
						<small>Invoices from this day on are checked again</small>
						<input required type="date" value={starts} onChange={(event) => setStarts(event.target.value)} />
					</label>
					<div className="row">
						<button type="submit" className="button main" disabled={save.busy}>
							Save these prices
						</button>
					</div>
					<Failed error={save.error} />
				</form>
			)}
		</Dialog>
	);
}

function ProductDialog({ row, close }: { row: Row; close: () => void }) {
	const currency = useCurrency();
	const owner = useIsOwner();
	const product = useQuery({
		queryKey: ["product", row.id],
		queryFn: () => take(api.GET("/api/products/{product}", { params: { path: { product: row.id } } })),
	});
	return (
		<Dialog title={row.name} close={close}>
			{product.error ? (
				<Failed error={product.error} />
			) : !product.data ? (
				<Loading rows={2} />
			) : (
				<>
					<PriceChart product={product.data} currency={currency} />
					{product.data.charged.length > 0 && (
						<details>
							<summary>Every invoice with it</summary>
							<table className="table" style={{ marginTop: 10 }}>
								<thead>
									<tr>
										<th>Date</th>
										<th>Invoice</th>
										<th className="right">Price</th>
									</tr>
								</thead>
								<tbody>
									{product.data.charged.toReversed().map((one) => (
										<tr key={`${one.invoice_id} ${one.price} ${one.quantity}`}>
											<td>{day(one.day)}</td>
											<td>
												<Link to={`/invoices/${one.invoice_id}`}>{one.number}</Link>
											</td>
											<td className="right">{price(one.price)}</td>
										</tr>
									))}
								</tbody>
							</table>
						</details>
					)}
					{owner && <Agree row={row} />}
				</>
			)}
		</Dialog>
	);
}

function Agree({ row }: { row: Row }) {
	const [amount, setAmount] = useState(row.agreed ? price(row.known_price) : "");
	const [starts, setStarts] = useState(today());
	const [saved, setSaved] = useState<number | null>(null);
	const value = typed(amount);
	const agree = useAction(
		(_: undefined) =>
			take(
				api.POST("/api/products/{product}/price", {
					params: { path: { product: row.id } },
					body: { price: value ?? "", starts },
				}),
			),
		(result) => setSaved(result.rechecked),
	);
	return (
		<form
			className="stack"
			onSubmit={(event) => {
				event.preventDefault();
				if (value != null) agree.run(undefined);
			}}
		>
			<div className="fields">
				<label className="field">
					Agreed price{perUnit(row.unit)}
					<input
						required
						inputMode="decimal"
						value={amount}
						aria-invalid={amount !== "" && value == null}
						onChange={(event) => setAmount(event.target.value)}
					/>
				</label>
				<label className="field">
					From
					<input required type="date" value={starts} onChange={(event) => setStarts(event.target.value)} />
				</label>
			</div>
			<div className="row">
				<button type="submit" className="button main" disabled={agree.busy || value == null}>
					Save this price
				</button>
				{saved != null && (
					<span role="status">
						Saved. {saved > 0 && `${saved} ${saved === 1 ? "invoice was" : "invoices were"} checked again.`}
					</span>
				)}
			</div>
			<Failed error={agree.error} />
		</form>
	);
}
