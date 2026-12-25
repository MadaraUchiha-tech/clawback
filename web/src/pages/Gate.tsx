import { useQuery } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, take } from "../api";
import { Failed, Loading, useTitle } from "../parts/bits";
import { useAction } from "../parts/hooks";
import { useDemo } from "./Landing";

function Gate({ title, children }: { title: string; children: ReactNode }) {
	useTitle(title);
	return (
		<main className="gate">
			<Link to="/" className="brand">
				<img src="/icon.svg" alt="" />
				Clawback
			</Link>
			<h1>{title}</h1>
			{children}
		</main>
	);
}

function Field(props: {
	label: string;
	hint?: string;
	value: string;
	change: (value: string) => void;
	type?: string;
	complete?: string;
	min?: number;
}) {
	return (
		<label className="field">
			{props.label}
			{props.hint && <small>{props.hint}</small>}
			<input
				required
				type={props.type ?? "text"}
				maxLength={200}
				minLength={props.min}
				autoComplete={props.complete}
				value={props.value}
				onChange={(event) => props.change(event.target.value)}
			/>
		</label>
	);
}

const submit = (work: () => void) => (event: FormEvent) => {
	event.preventDefault();
	work();
};

export function SignIn() {
	const go = useNavigate();
	const [email, setEmail] = useState("");
	const [password, setPassword] = useState("");
	const demo = useDemo();
	const signIn = useAction(
		(_: undefined) => take(api.POST("/api/session", { body: { email, password } })),
		() => go("/"),
	);
	return (
		<Gate title="Sign in">
			<form className="stack" onSubmit={submit(() => signIn.run(undefined))}>
				<Field label="Email" type="email" complete="username" value={email} change={setEmail} />
				<Field
					label="Password"
					type="password"
					complete="current-password"
					value={password}
					change={setPassword}
				/>
				<button type="submit" className="button main" disabled={signIn.busy}>
					Sign in
				</button>
				<Failed error={signIn.error} />
			</form>
			<p className="soft">
				New here? <Link to="/register">Create an account</Link> or{" "}
				<button type="button" className="link" disabled={demo.busy} onClick={() => demo.run(undefined)}>
					try a sample restaurant
				</button>
				.
			</p>
			<Failed error={demo.error} />
		</Gate>
	);
}

const CURRENCIES = ["GBP", "EUR", "USD", "INR", "AUD", "CAD", "AED", "SGD", "ZAR", "NZD"];

export function Register() {
	const go = useNavigate();
	const [business, setBusiness] = useState("");
	const [currency, setCurrency] = useState("GBP");
	const [name, setName] = useState("");
	const [email, setEmail] = useState("");
	const [password, setPassword] = useState("");
	const register = useAction(
		(_: undefined) =>
			take(api.POST("/api/register", { body: { business, currency, name, email, password } })),
		() => go("/"),
	);
	return (
		<Gate title="Create an account">
			<form className="stack" onSubmit={submit(() => register.run(undefined))}>
				<Field
					label="Your restaurant or shop"
					complete="organization"
					value={business}
					change={setBusiness}
				/>
				<label className="field">
					Currency of your invoices
					<select value={currency} onChange={(event) => setCurrency(event.target.value)}>
						{CURRENCIES.map((one) => (
							<option key={one}>{one}</option>
						))}
					</select>
				</label>
				<Field
					label="Your name"
					hint="Colleagues see it next to what you did"
					complete="name"
					value={name}
					change={setName}
				/>
				<Field label="Email" type="email" complete="username" value={email} change={setEmail} />
				<Field
					label="Password"
					hint="At least 10 characters"
					type="password"
					complete="new-password"
					min={10}
					value={password}
					change={setPassword}
				/>
				<button type="submit" className="button main" disabled={register.busy}>
					Create account
				</button>
				<Failed error={register.error} />
			</form>
			<p className="soft">
				Already have one? <Link to="/sign-in">Sign in</Link>
			</p>
		</Gate>
	);
}

export function Join() {
	const { token = "" } = useParams();
	const path = { params: { path: { token } } };
	const go = useNavigate();
	const invited = useQuery({
		queryKey: ["invite", token],
		queryFn: () => take(api.GET("/api/invites/{token}", path)),
		retry: false,
	});
	const [name, setName] = useState("");
	const [email, setEmail] = useState("");
	const [password, setPassword] = useState("");
	const join = useAction(
		(_: undefined) => take(api.POST("/api/invites/{token}", { ...path, body: { name, email, password } })),
		() => go("/"),
	);
	if (invited.error) {
		return (
			<Gate title="This invitation doesn't work">
				<p>{invited.error.message}</p>
			</Gate>
		);
	}
	if (!invited.data) return <Loading rows={1} />;
	return (
		<Gate title={`Join ${invited.data.business}`}>
			<form className="stack" onSubmit={submit(() => join.run(undefined))}>
				<Field label="Your name" complete="name" value={name} change={setName} />
				<Field label="Email" type="email" complete="username" value={email} change={setEmail} />
				<Field
					label="Password"
					hint="At least 10 characters"
					type="password"
					complete="new-password"
					min={10}
					value={password}
					change={setPassword}
				/>
				<button type="submit" className="button main" disabled={join.busy}>
					Join
				</button>
				<Failed error={join.error} />
			</form>
		</Gate>
	);
}
