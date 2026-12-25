import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { api, take } from "../api";
import { day, missing, money } from "../format";
import { Failed, Loading, Slip, useTitle } from "../parts/bits";
import { Paper, tabFor } from "../parts/Paper";

/** What a supplier sees behind the link in the letter. No account, and nothing but this claim. */
export function SharedClaim() {
	const { token = "" } = useParams();
	const path = { params: { path: { token } } };
	const queries = useQueryClient();
	const [active, setActive] = useState<string | null>(null);
	const [text, setText] = useState("");
	useTitle("A claim for you");
	const found = useQuery({
		queryKey: ["shared", token],
		queryFn: () => take(api.GET("/api/shared/{token}", path)),
		retry: false,
	});
	const answer = useMutation({
		mutationFn: (said: "accepted" | "disputed") =>
			take(api.POST("/api/shared/{token}/answer", { ...path, body: { answer: said, text } })),
		onSuccess: (claim) => queries.setQueryData(["shared", token], claim),
	});
	if (found.error) {
		return (
			<main className="gate">
				<h1>This claim can't be shown</h1>
				<p>{found.error.message}</p>
			</main>
		);
	}
	if (!found.data) {
		return (
			<main className="public">
				<Loading />
			</main>
		);
	}
	const claim = found.data;
	return (
		<main className="public">
			{claim.is_demo ? (
				<aside className="note" aria-label="About this demo">
					You're looking at the supplier's side now. <Link to="/">Back to the restaurant</Link>
				</aside>
			) : (
				claim.is_yours && (
					<aside className="note" aria-label="About this page">
						This is what your supplier sees. Only they can answer here, so your look doesn't count as opened.
					</aside>
				)
			)}
			<div className="desk checked" style={{ paddingTop: 18 }}>
				<Paper
					pages={claim.pages}
					url={(page) => `/api/shared/${token}/pages/${page}`}
					marks={claim.problems.map((problem, n) => ({
						id: String(n),
						page: problem.page ?? 0,
						box: problem.box,
						colour: "pink",
						tab: tabFor([problem], claim.currency),
					}))}
					active={active}
					choose={setActive}
					label={`Photo of invoice ${claim.number}`}
				/>
				<div className="stack wide">
					<header className="stack">
						<h1>
							{claim.business} asks for a credit of{" "}
							{money(claim.status === "sent" ? missing(claim) : claim.amount, claim.currency)}
						</h1>
						{claim.status === "sent" && Number(claim.credited) > 0 && (
							<p>
								You have already credited {money(claim.credited, claim.currency)} of the{" "}
								{money(claim.amount, claim.currency)} below.
							</p>
						)}
						<p className="soft">
							For your invoice {claim.number} of {day(claim.day)}, before tax. The lines are marked on the
							photo.
						</p>
					</header>
					<div className="stack">
						{claim.problems.map((problem, n) => (
							// biome-ignore lint/a11y/noStaticElementInteractions: only points at the photo
							<div
								key={String(n)}
								onMouseEnter={() => setActive(String(n))}
								onMouseLeave={() => setActive(null)}
							>
								<Slip colour="pink" stub={money(problem.amount, claim.currency)}>
									<strong>{problem.description ?? "The whole invoice"}</strong>
									<p className="soft">{problem.text.charAt(0).toUpperCase() + problem.text.slice(1)}</p>
									{problem.photo && (
										<a href={`/api/shared/${token}/photos/${problem.photo}`} target="_blank" rel="noreferrer">
											<img
												className="proof large"
												src={`/api/shared/${token}/photos/${problem.photo}`}
												alt={`What was wrong with ${problem.description}`}
											/>
										</a>
									)}
								</Slip>
							</div>
						))}
					</div>
					{claim.status !== "sent" ? (
						<Slip colour="green">
							<strong>
								{claim.status === "settled"
									? `${claim.business} received your credit. Thank you.`
									: `${claim.business} has closed this claim. There is nothing left to do.`}
							</strong>
						</Slip>
					) : claim.is_yours ? null : (
						<section className="stack">
							{claim.answer && (
								<p role="status">
									{claim.answer === "accepted"
										? `You accepted this claim. ${claim.business} is waiting for your credit note.`
										: `You didn't agree with this claim. ${claim.business} can see that.`}{" "}
									You can still change your answer.
								</p>
							)}
							<label className="field">
								A few words, if you like
								<textarea
									rows={3}
									maxLength={2000}
									value={text}
									onChange={(event) => setText(event.target.value)}
								/>
							</label>
							<div className="row">
								<button
									type="button"
									className="button main"
									disabled={answer.isPending}
									onClick={() => answer.mutate("accepted")}
								>
									We'll send a credit note
								</button>
								<button
									type="button"
									className="button"
									disabled={answer.isPending}
									onClick={() => answer.mutate("disputed")}
								>
									We don't agree
								</button>
							</div>
							<Failed error={answer.error} />
						</section>
					)}
				</div>
			</div>
		</main>
	);
}
