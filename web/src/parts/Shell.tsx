import { Link, NavLink, Outlet, useNavigate } from "react-router";
import { api, type Me, take } from "../api";
import { useAction, useInbox } from "./hooks";
import { AddInvoice, UploadProvider } from "./uploads";

const PLACES = [
	["/", "Home"],
	["/invoices", "Invoices"],
	["/claims", "Claims"],
	["/suppliers", "Suppliers"],
	["/team", "Team"],
] as const;

export function Shell({ me }: { me: Me }) {
	return (
		<UploadProvider>
			<a className="hidden" href="#content">
				Skip to the content
			</a>
			<div className="shell">
				<Rail me={me} />
				<div>
					{me.is_demo && <DemoNote />}
					<main id="content">
						<Outlet />
					</main>
				</div>
				<Tabs />
			</div>
		</UploadProvider>
	);
}

function useOpenCount(): number {
	const inbox = useInbox().data;
	if (!inbox) return 0;
	const failed = inbox.reading.filter((document) => document.status === "failed").length;
	const push = inbox.waiting.filter((claim) => claim.needs_push).length;
	return (
		inbox.review.length + inbox.asking.length + inbox.to_send.length + inbox.unmatched.length + failed + push
	);
}

function Rail({ me }: { me: Me }) {
	const open = useOpenCount();
	const signOut = useSignOut();
	return (
		<header className="rail">
			<Link to="/" className="brand">
				<img src="/icon.svg" alt="" />
				Clawback
			</Link>
			<nav aria-label="Main" className="stack" style={{ gap: 3 }}>
				{PLACES.map(([to, name]) => (
					<NavLink key={to} to={to} end={to === "/"}>
						{name}
						{to === "/" && open > 0 && (
							<span className="badge">
								{open}
								<span className="hidden"> open</span>
							</span>
						)}
					</NavLink>
				))}
			</nav>
			<div style={{ marginTop: 18, display: "grid" }}>
				<AddInvoice className="button main">Add an invoice</AddInvoice>
			</div>
			<div className="who">
				<span>{me.business}</span>
				<button type="button" className="link" onClick={() => signOut.run(undefined)} disabled={signOut.busy}>
					{me.is_demo ? "Leave the demo" : "Sign out"}
				</button>
			</div>
		</header>
	);
}

export function useSignOut() {
	const go = useNavigate();
	return useAction(
		async (_: undefined) => take(api.DELETE("/api/session")),
		() => go("/"),
	);
}

function Tabs() {
	return (
		<nav className="tabs" aria-label="Main">
			{PLACES.slice(0, 2).map(([to, name]) => (
				<NavLink key={to} to={to} end>
					{name}
				</NavLink>
			))}
			<AddInvoice className="button main">Add</AddInvoice>
			{PLACES.slice(2, 4).map(([to, name]) => (
				<NavLink key={to} to={to}>
					{name}
				</NavLink>
			))}
		</nav>
	);
}

function DemoNote() {
	return (
		<aside className="demo-note" aria-label="About this demo">
			You're trying a made-up restaurant. Do whatever you like, it disappears after three hours.{" "}
			<Link to="/register">Create your own account</Link>
		</aside>
	);
}
