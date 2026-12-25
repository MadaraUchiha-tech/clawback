import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from "react-router";
import { ApiError } from "./api";
import { Forgot, Join, Register, Reset, SignIn } from "./pages/Gate";
import { Home } from "./pages/Home";
import { InvoicePage } from "./pages/InvoicePage";
import { Landing } from "./pages/Landing";
import { Claims, Invoices } from "./pages/Lists";
import { SharedClaim } from "./pages/SharedClaim";
import { SupplierPage, Suppliers } from "./pages/Suppliers";
import { Team } from "./pages/Team";
import { CouldNotLoad, Loading } from "./parts/bits";
import { useMe } from "./parts/hooks";
import { Shell } from "./parts/Shell";
import "./style.css";

const queries = new QueryClient({
	defaultOptions: {
		queries: {
			staleTime: 10_000,
			// Trying again helps against a bad connection, not against a "no".
			retry: (times, error) =>
				times < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
		},
	},
});

function Inside() {
	const me = useMe();
	const { pathname } = useLocation();
	if (me.error) {
		return (
			<main className="gate">
				<CouldNotLoad error={me.error} again={me.refetch} />
			</main>
		);
	}
	if (me.isPending) {
		return (
			<main className="gate">
				<Loading rows={2} />
			</main>
		);
	}
	if (!me.data) return pathname === "/" ? <Landing /> : <Navigate to="/sign-in" replace />;
	return <Shell me={me.data} />;
}

function Nowhere() {
	return (
		<div className="empty">
			<strong>There is nothing at this address</strong>
			<p>
				<Link to="/">Go to the home page</Link>
			</p>
		</div>
	);
}

const root = document.getElementById("root");
if (root) {
	createRoot(root).render(
		<StrictMode>
			<QueryClientProvider client={queries}>
				<BrowserRouter>
					<Routes>
						<Route path="/sign-in" element={<SignIn />} />
						<Route path="/register" element={<Register />} />
						<Route path="/forgot" element={<Forgot />} />
						<Route path="/reset/:token" element={<Reset />} />
						<Route path="/join/:token" element={<Join />} />
						<Route path="/c/:token" element={<SharedClaim />} />
						<Route element={<Inside />}>
							<Route path="/" element={<Home />} />
							<Route path="/invoices" element={<Invoices />} />
							<Route path="/invoices/:id" element={<InvoicePage />} />
							<Route path="/claims" element={<Claims />} />
							<Route path="/suppliers" element={<Suppliers />} />
							<Route path="/suppliers/:id" element={<SupplierPage />} />
							<Route path="/team" element={<Team />} />
							<Route path="*" element={<Nowhere />} />
						</Route>
					</Routes>
				</BrowserRouter>
			</QueryClientProvider>
		</StrictMode>,
	);
}
