import { useState } from "react";
import { api, take } from "../api";
import { Failed, useTitle } from "../parts/bits";
import { useAction, useIsOwner, useMe } from "../parts/hooks";
import { useSignOut } from "../parts/Shell";

export function Team() {
	useTitle("Team");
	const me = useMe().data;
	const owner = useIsOwner();
	const signOut = useSignOut();
	const [role, setRole] = useState<"staff" | "owner">("staff");
	const [copied, setCopied] = useState(false);
	const [link, setLink] = useState("");
	const invite = useAction(
		(_: undefined) => take(api.POST("/api/invites", { body: { role } })),
		(made) => {
			setLink(made.link);
			setCopied(false);
		},
	);
	return (
		<div className="stack wide" style={{ maxWidth: 640 }}>
			<header className="stack">
				<h1>{me?.business}</h1>
				<p className="soft">
					You're signed in as {me?.name}, {me?.role === "owner" ? "an owner" : "staff"}.
				</p>
			</header>
			{owner ? (
				<section className="stack">
					<h2>Invite somebody</h2>
					<label className="field">
						What may they do?
						<select value={role} onChange={(event) => setRole(event.target.value as typeof role)}>
							<option value="staff">Staff: add invoices, check them and count deliveries</option>
							<option value="owner">Owner: also send claims, agree prices and invite people</option>
						</select>
					</label>
					<div className="row">
						<button
							type="button"
							className="button main"
							disabled={invite.busy}
							onClick={() => invite.run(undefined)}
						>
							Make an invitation link
						</button>
					</div>
					{link && (
						<div className="stack" style={{ gap: 8 }}>
							<label className="field">
								Send them this link. It works once, within seven days.
								<input readOnly value={link} onFocus={(event) => event.target.select()} />
							</label>
							<div className="row">
								<button
									type="button"
									className="button"
									onClick={() => navigator.clipboard.writeText(link).then(() => setCopied(true))}
								>
									{copied ? "Copied" : "Copy the link"}
								</button>
							</div>
						</div>
					)}
					<Failed error={invite.error} />
				</section>
			) : (
				<p>Only an owner can invite people.</p>
			)}
			<p>
				<button
					type="button"
					className="button"
					disabled={signOut.busy}
					onClick={() => signOut.run(undefined)}
				>
					{me?.is_demo ? "Leave the demo" : "Sign out"}
				</button>
			</p>
		</div>
	);
}
