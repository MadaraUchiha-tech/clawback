import { Link, useNavigate } from "react-router";
import { api, take } from "../api";
import { Failed, Slip, useTitle } from "../parts/bits";
import { useAction, useSite } from "../parts/hooks";
import { Marked } from "../parts/Paper";
import photo from "./hero.jpg";
import hero from "./hero.json";

const AUTHOR = "https://github.com/MadaraUchiha-tech";
const CODE = `${AUTHOR}/clawback`;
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
	const hasDemo = useSite().data?.demo ?? true; // nearly always, and the button shouldn't jump into place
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
							in a phone photo and wrote the claim letter. It keeps track until the credit note arrives.
						</p>
						<div className="row">
							{hasDemo && (
								<button
									type="button"
									className="button main"
									disabled={demo.busy}
									onClick={() => demo.run(undefined)}
								>
									{demo.busy ? "Opening the restaurant" : "Try it with a sample restaurant"}
								</button>
							)}
							<Link to="/register" className={hasDemo ? "button" : "button main"}>
								Create an account
							</Link>
						</div>
						<Failed error={demo.error} />
					</div>
					<Example />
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
								Many suppliers only accept claims for a day or two. The letter is written for you, with the
								marked invoice as proof, and their credit note is matched when it comes.
							</p>
						</li>
					</ol>
				</section>

				<section className="stack" style={{ gap: 20 }}>
					<div className="prose">
						<h2>After that, you only see what needs a decision</h2>
						<p className="soft" style={{ marginTop: 6 }}>
							Pink is money to claim, yellow is a question that only you can answer, green is money that came
							back.
						</p>
					</div>
					<div className="stack">
						<Slip colour="pink" stub="£16.15">
							<strong>Harbour &amp; Vale Provisions charged too much</strong>
							<p className="soft">Three prices and a surcharge. 7 hours left to claim.</p>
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
							In 2015 Consolidated Concepts, a US purchasing company, looked at more than 11,000 invoices from
							400 restaurants. About one in three charged too much, <a href={STUDY}>usually by around 1%</a>,
							mostly because agreed prices reached the supplier's system late or not at all. For a kitchen
							that buys for £30,000 a month that's about £100 a month. It's real money, but only if getting it
							back takes no work.
						</p>
					</section>

					<section className="prose">
						<h2>How well does it read?</h2>
						<p style={{ marginTop: 10 }}>
							On 50 invoices it had never seen it read 411 of 414 lines exactly right. It checks itself with
							the sums on the invoice, and it asked about the other three. Those invoices were computer-made,
							then blurred, tilted and shaded like bad phone photos.
						</p>
						<p>
							On photos of 100 real till receipts it got 239 of 246 amounts right. But it needs the columns of
							an invoice to know what a number means, so it asked a person about every receipt.
						</p>
					</section>
				</div>
			</main>
			<footer className="row apart">
				<span>
					Free and open source, by <a href={AUTHOR}>MadaraUchiha-tech</a>. The restaurant and suppliers shown
					here are made up. When you delete an invoice, its photo is deleted too.
				</span>
				<span className="row">
					<a href={CODE}>Source code</a>
					<a href="/api/docs">API</a>
				</span>
			</footer>
		</div>
	);
}

/** The real photo with the lines that the real reader found. */
function Example() {
	return (
		<figure className="paper example">
			<Marked
				page={{ number: 0, width: hero.width, height: hero.height }}
				url={photo}
				label="Photo of an invoice. Four lines are marked with what they cost too much."
				crop="96 120 964 550"
				swipe
				marks={hero.marks.map((mark) => ({
					id: mark.code,
					page: 0,
					box: mark.box,
					colour: "pink",
					tab: `+£${mark.amount}`,
				}))}
			/>
		</figure>
	);
}
