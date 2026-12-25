import { Link, useNavigate } from "react-router";
import { api, take } from "../api";
import { Failed, Slip, useTitle } from "../parts/bits";
import { useAction } from "../parts/hooks";
import { grown } from "../parts/Paper";
import photo from "./hero.jpg";
import hero from "./hero.json";

const CODE = "https://github.com/MadaraUchiha-tech/clawback";
const STUDY = "https://www.fsrmagazine.com/finance/overcharges-continue-show-restaurant-invoices";

export function useDemo() {
	const go = useNavigate();
	return useAction(
		(_: undefined) => take(api.POST("/api/demo")),
		() => go("/"),
	);
}

export function Landing() {
	useTitle("Get back what suppliers overcharge");
	const demo = useDemo();
	return (
		<div className="public">
			<header className="row apart">
				<Link to="/" className="brand">
					<img src="/icon.svg" alt="" />
					Clawback
				</Link>
				<Link to="/sign-in" className="button">
					Sign in
				</Link>
			</header>
			<main style={{ padding: 0 }}>
				<section className="hero">
					<div className="stack" style={{ gap: 24 }}>
						<h1>This invoice charges £16.15 too much</h1>
						<p>
							Three prices are higher than agreed, and nobody agreed to a fuel surcharge. Clawback found that
							in a phone photo, wrote to the supplier, and keeps track until the money is back.
						</p>
						<div className="row">
							<button
								type="button"
								className="button main"
								disabled={demo.busy}
								onClick={() => demo.run(undefined)}
							>
								{demo.busy ? "Opening the restaurant" : "Try it with a sample restaurant"}
							</button>
							<Link to="/register" className="button">
								Create an account
							</Link>
						</div>
						<Failed error={demo.error} />
					</div>
					<Marked />
				</section>

				<section>
					<ol className="steps">
						<li>
							<h2>Photograph the invoice at the door</h2>
							<p className="soft">
								Crumpled, tilted or badly lit is fine. If a number can't be read for certain, you're asked
								about that one number.
							</p>
						</li>
						<li>
							<h2>Say what didn't arrive</h2>
							<p className="soft">
								Every price is compared with what you agreed. You only add what a photo can't know, like a
								missing case of chicken.
							</p>
						</li>
						<li>
							<h2>Send the claim before time runs out</h2>
							<p className="soft">
								Suppliers often give you a day or two. The letter is written for you, with the marked invoice
								as proof, and their credit note is matched when it comes.
							</p>
						</li>
					</ol>
				</section>

				<section className="stack" style={{ gap: 20 }}>
					<div className="prose">
						<h2>Then you only see what needs you</h2>
						<p className="soft" style={{ marginTop: 6 }}>
							Pink is money to claim, yellow is a question that only you can answer, green is money that came
							back.
						</p>
					</div>
					<div className="stack">
						<Slip colour="pink" stub="£16.15">
							<strong>Harbour &amp; Vale Provisions charged too much</strong>
							<p className="soft">Three prices and a surcharge. 17 hours left to claim.</p>
						</Slip>
						<Slip colour="yellow" stub="£9.48">
							<strong>Did you agree to pay more for beef mince?</strong>
							<p className="soft">Bell &amp; Sons charged 8.75 per kg. It was 7.95 until last week.</p>
						</Slip>
						<Slip colour="green" stub="£9.80">
							<strong>The money came back</strong>
							<p className="soft">Credit note CN-4471 covers the claim on invoice HV-208102.</p>
						</Slip>
					</div>
				</section>

				<div className="pair">
					<section className="prose">
						<h2>Is it worth the trouble?</h2>
						<p style={{ marginTop: 10 }}>
							In 2015 a purchasing company looked at more than 11,000 invoices from 400 restaurants. About one
							in three charged too much, <a href={STUDY}>usually by around 1%</a>, and mostly by mistake: old
							price lists and typing errors. For a kitchen that buys for £30,000 a month that would be around
							£300. It's real money, but only if getting it back takes no work.
						</p>
					</section>

					<section className="prose">
						<h2>How well does it read?</h2>
						<p style={{ marginTop: 10 }}>
							In our last test it read 411 of 414 lines exactly right, on 50 invoices it had never seen. It
							checks its own work with the sums on the paper, and it flagged the other three lines for a
							person. Those invoices were computer-made and then blurred, tilted and shaded like bad phone
							photos. Your suppliers' paper may be harder.
						</p>
					</section>
				</div>
			</main>
			<footer className="row apart">
				<span>All suppliers and restaurants shown here are made up.</span>
				<span className="row">
					<a href={CODE}>Source code</a>
					<a href="/api/docs">API</a>
				</span>
			</footer>
		</div>
	);
}

/** The real photo with the lines that the real reader found. */
function Marked() {
	return (
		<figure className="paper" style={{ position: "static" }}>
			<svg
				viewBox={`40 20 980 830`}
				role="img"
				aria-label="Photo of an invoice with four marked lines"
				style={{ borderRadius: 6 }}
			>
				<image href={photo} width={hero.width} height={hero.height} />
				{hero.marks.map((mark, n) => (
					<polygon
						key={mark.code}
						className="pink swipe"
						style={{ animationDelay: `${0.35 + n * 0.28}s` }}
						points={grown(mark.box, 4)}
					/>
				))}
			</svg>
		</figure>
	);
}
