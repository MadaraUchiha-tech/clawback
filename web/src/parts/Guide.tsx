import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api, type Claim, take } from "../api";
import { useSample } from "./samples";

const SHOWN = "HV-208841"; // the invoice on the landing page
const PAID = "HV-208515"; // the claim that the credit note in the samples is for

/** The path through the demo, one step at a time. What is done is worked out from the claims themselves. */
export function Guide() {
	const claims = useQuery({ queryKey: ["claims", "all"], queryFn: () => take(api.GET("/api/claims")) });
	const claim = claims.data?.find((one) => one.number === SHOWN);
	const paid = claims.data?.find((one) => one.number === PAID)?.status === "settled";
	if (!claims.data) return <aside className="guide" aria-label="About this demo" />;
	return (
		<aside className="guide" aria-label="About this demo">
			<span className="soft">The Copper Pan is made up, and it's always 15 December there.</span>
			<span>
				{claim?.status === "open" ? (
					<>
						<strong>Step 1 of 3:</strong> <Link to={`/invoices/${claim.invoice_id}`}>send this claim</Link>.
					</>
				) : claim?.status === "sent" && !claim.answer ? (
					<Answer claim={claim} />
				) : !paid ? (
					<CreditNote />
				) : (
					<>
						That was the whole round. <Link to="/register">Create an account</Link> to use your own invoices.
					</>
				)}
			</span>
		</aside>
	);
}

function Answer({ claim }: { claim: Claim }) {
	const page = useSupplierPage(claim);
	return (
		<>
			<strong>Step 2 of 3:</strong>{" "}
			{page ? <a href={page}>answer it as the supplier</a> : "answer it as the supplier"}.
		</>
	);
}

function CreditNote() {
	const { pick, busy } = useSample();
	return (
		<>
			<strong>Step 3 of 3:</strong>{" "}
			<button type="button" className="link" disabled={busy} onClick={() => pick("cn-4502")}>
				add the credit note
			</button>{" "}
			that came for the missing chicken.
		</>
	);
}

/** The address that is in the letter. */
export function useSupplierPage(claim: Claim): string | undefined {
	const letter = useQuery({
		queryKey: ["letter", claim.id, "sent"],
		queryFn: () => take(api.GET("/api/claims/{claim}/letter", { params: { path: { claim: claim.id } } })),
		enabled: claim.status === "sent",
	});
	return letter.data?.text.match(/https?:\/\/\S+(\/c\/\S+)/)?.[1];
}
