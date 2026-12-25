import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useDeferredValue, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, type Card, type Claim, take } from "../api";
import { day, money } from "../format";
import { CouldNotLoad, Loading, useTitle } from "../parts/bits";
import { useCurrency } from "../parts/hooks";
import { AddInvoice } from "../parts/uploads";

const PAGE = 40;
const KINDS = [
	["", "All"],
	["review", "To check"],
	["claimed", "With a claim"],
	["credit", "Credit notes"],
	["copy", "Copies"],
] as const;
type Kind = Exclude<(typeof KINDS)[number][0], "">;

export function Invoices() {
	useTitle("Invoices");
	const currency = useCurrency();
	const [filter, setFilter] = useSearchParams();
	const [search, setSearch] = useState(filter.get("search") ?? "");
	const words = useDeferredValue(search);
	const status = (filter.get("show") ?? "") as Kind | "";
	const list = useInfiniteQuery({
		queryKey: ["invoices", words, status],
		queryFn: ({ pageParam }) =>
			take(
				api.GET("/api/invoices", {
					params: { query: { search: words, status: status || null, before: pageParam, size: PAGE } },
				}),
			),
		initialPageParam: null as string | null,
		getNextPageParam: (last) => (last.length === PAGE ? (last.at(-1)?.id ?? null) : null),
		placeholderData: keepPreviousData,
	});
	const cards = list.data?.pages.flat() ?? [];
	return (
		<div className="stack list">
			<h1>Invoices</h1>
			<div className="row apart">
				<input
					type="search"
					aria-label="Search"
					placeholder="Number, supplier or product"
					style={{ maxWidth: 340 }}
					value={search}
					onChange={(event) => {
						setSearch(event.target.value);
						setFilter(
							(old) => {
								old.set("search", event.target.value);
								return old;
							},
							{ replace: true },
						);
					}}
				/>
				<select
					aria-label="Show"
					style={{ width: "auto" }}
					value={status}
					onChange={(event) =>
						setFilter((old) => {
							old.set("show", event.target.value);
							return old;
						})
					}
				>
					{KINDS.map(([value, name]) => (
						<option key={value} value={value}>
							{name}
						</option>
					))}
				</select>
			</div>
			{list.error ? (
				<CouldNotLoad error={list.error} again={list.refetch} />
			) : !list.data ? (
				<Loading />
			) : cards.length === 0 ? (
				<div className="empty">
					<strong>{words || status ? "Nothing fits" : "No invoices yet"}</strong>
					{words || status ? (
						<p>Try another word, or show all invoices.</p>
					) : (
						<p>
							<AddInvoice className="link">Add the first one</AddInvoice> or drop a file on this page.
						</p>
					)}
				</div>
			) : (
				<>
					<div className="scroll">
						<table className="table">
							<thead>
								<tr>
									<th>Supplier</th>
									<th>Number</th>
									<th className="wide-only">Date</th>
									<th>Result</th>
									<th className="right">Total</th>
								</tr>
							</thead>
							<tbody>
								{cards.map((card) => (
									<tr key={card.id}>
										<td>
											<Link className="cover" to={`/invoices/${card.id}`}>
												{card.supplier ?? "Unknown supplier"}
											</Link>
										</td>
										<td>{card.number}</td>
										<td className="wide-only">{day(card.day)}</td>
										<td>
											<Result card={card} currency={currency} />
										</td>
										<td className="right">
											{card.is_credit && "−"}
											{money(card.total, currency)}
										</td>
									</tr>
								))}
							</tbody>
						</table>
					</div>
					{list.hasNextPage && (
						<p>
							<button
								type="button"
								className="button"
								disabled={list.isFetchingNextPage}
								onClick={() => list.fetchNextPage()}
							>
								Show older invoices
							</button>
						</p>
					)}
				</>
			)}
		</div>
	);
}

function Result({ card, currency }: { card: Card; currency: string }) {
	if (card.status === "review") return <span className="mark">To check</span>;
	if (card.status === "copy") return <span className="mark none">Copy</span>;
	if (card.is_credit) return <span className="mark outline green">Credit note</span>;
	if (card.claim_status === "settled")
		return <span className="mark outline green">{money(card.claim_amount, currency)} back</span>;
	if (card.claim_status === "closed") return <span className="mark none">Claim stopped</span>;
	if (card.claim_status === "sent")
		return <span className="mark outline pink">{money(card.claim_amount, currency)} claimed</span>;
	if (card.claim_amount)
		return <span className="mark pink">{money(card.claim_amount, currency)} to claim</span>;
	if (card.problems > 0) return <span className="mark yellow">Your decision</span>;
	return <span className="mark none">Fine</span>;
}

/** Filled if a person has something to do, outlined if not. */
function State({ claim }: { claim: Claim }) {
	if (claim.status === "open") return <span className="mark pink">To send</span>;
	if (claim.status === "settled") return <span className="mark outline green">Money back</span>;
	if (claim.status === "closed") return <span className="mark none">Stopped</span>;
	if (claim.answer === "disputed") return <span className="mark pink">Not agreed</span>;
	const news = claim.answer === "accepted" ? "Accepted" : claim.opened_at ? "Opened" : "Sent";
	return <span className="mark outline pink">{news}</span>;
}

export function Claims() {
	useTitle("Claims");
	const currency = useCurrency();
	const claims = useQuery({ queryKey: ["claims", "all"], queryFn: () => take(api.GET("/api/claims")) });
	if (claims.error) return <CouldNotLoad error={claims.error} again={claims.refetch} />;
	if (!claims.data) return <Loading />;
	const sum = (pick: (claim: Claim) => number) =>
		money(claims.data.reduce((total, claim) => total + pick(claim), 0).toFixed(2), currency);
	return (
		<div className="stack list">
			<h1>Claims</h1>
			{claims.data.length === 0 ? (
				<div className="empty">
					<strong>No claims yet</strong>
					<p>
						When a supplier charges more than you agreed, or something is missing, the claim appears here.
					</p>
				</div>
			) : (
				<>
					<p className="soft" style={{ fontSize: 17 }}>
						{claims.data.length === 1 ? "One claim" : `${claims.data.length} claims`} for{" "}
						{sum((claim) => Number(claim.amount))}. {sum((claim) => Number(claim.credited))} back so far.
					</p>
					<div className="scroll">
						<table className="table">
							<thead>
								<tr>
									<th>Supplier</th>
									<th>Invoice</th>
									<th className="wide-only">Date</th>
									<th>State</th>
									<th className="right">Back</th>
									<th className="right">Amount</th>
								</tr>
							</thead>
							<tbody>
								{claims.data.map((claim) => (
									<tr key={claim.id}>
										<td>
											<Link className="cover" to={`/invoices/${claim.invoice_id}`}>
												{claim.supplier}
											</Link>
										</td>
										<td>{claim.number}</td>
										<td className="wide-only">{day(claim.day)}</td>
										<td>
											<State claim={claim} />
										</td>
										<td className="right">{Number(claim.credited) > 0 && money(claim.credited, currency)}</td>
										<td className="right">{money(claim.amount, currency)}</td>
									</tr>
								))}
							</tbody>
						</table>
					</div>
				</>
			)}
		</div>
	);
}
