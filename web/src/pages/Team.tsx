import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, take } from "../api";
import { day } from "../format";
import { CouldNotLoad, Failed, Loading, useTitle } from "../parts/bits";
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
			<h1>{me?.business}</h1>
			<Members owner={owner} />
			{owner ? (
				<section className="stack">
					<h2>Invite someone</h2>
					<label className="field">
						What can they do?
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
							Create invite link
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
					<Invitations cancelled={() => setLink("")} />
				</section>
			) : (
				<p>Only an owner can invite people.</p>
			)}
			{me?.reminders != null && <Reminders on={me.reminders} />}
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

function Reminders({ on }: { on: boolean }) {
	const change = useAction((next: boolean) => take(api.PUT("/api/me/reminders", { body: { on: next } })));
	return (
		<section className="stack">
			<h2>Email</h2>
			<label className="row" style={{ gap: 9 }}>
				<input
					type="checkbox"
					checked={on}
					disabled={change.busy}
					onChange={(event) => change.run(event.target.checked)}
				/>
				Email me before a claim runs out
			</label>
			<Failed error={change.error} />
		</section>
	);
}

/** Links that still work. Whoever has one can join, so an owner can switch it off again. */
function Invitations({ cancelled }: { cancelled: () => void }) {
	const open = useQuery({ queryKey: ["invites"], queryFn: () => take(api.GET("/api/invites")) });
	const cancel = useAction(
		(invite: string) => take(api.DELETE("/api/invites/{invite}", { params: { path: { invite } } })),
		cancelled,
	);
	if (open.error) return <CouldNotLoad error={open.error} again={open.refetch} />;
	if (!open.data?.length) return null;
	return (
		<>
			<h3>Links that nobody has used yet</h3>
			<ul className="people">
				{open.data.map((one) => (
					<li key={one.id} className="row apart">
						<span>
							For {one.role === "owner" ? "an owner" : "staff"}
							<span className="soft">
								Made by {one.created_by}, works until {day(one.expires_at)}
							</span>
						</span>
						<button type="button" className="link" disabled={cancel.busy} onClick={() => cancel.run(one.id)}>
							Cancel this link
						</button>
					</li>
				))}
			</ul>
			<Failed error={cancel.error} />
		</>
	);
}

function Members({ owner }: { owner: boolean }) {
	const team = useQuery({ queryKey: ["team"], queryFn: () => take(api.GET("/api/team")) });
	const [sure, setSure] = useState<string | null>(null);
	const remove = useAction((user: string) =>
		take(api.DELETE("/api/team/{user}", { params: { path: { user } } })),
	);
	if (team.error) return <CouldNotLoad error={team.error} again={team.refetch} />;
	if (!team.data) return <Loading rows={1} />;
	return (
		<section className="stack">
			<h2>Team</h2>
			<ul className="people">
				{team.data.map((one) => (
					<li key={one.id} className="row apart">
						<span>
							{one.name}
							{one.is_you && " (you)"}
							<span className="soft">
								{one.role === "owner" ? "Owner" : "Staff"}, {one.email}
							</span>
						</span>
						{owner &&
							!one.is_you &&
							(sure === one.id ? (
								<span className="row">
									<button
										type="button"
										className="link failed"
										disabled={remove.busy}
										onClick={() => remove.run(one.id)}
									>
										Yes, remove {one.name}
									</button>
									<button type="button" className="link soft" onClick={() => setSure(null)}>
										Keep
									</button>
								</span>
							) : (
								<button
									type="button"
									className="link"
									aria-label={`Remove ${one.name}`}
									onClick={() => setSure(one.id)}
								>
									Remove
								</button>
							))}
					</li>
				))}
			</ul>
			<Failed error={remove.error} />
		</section>
	);
}
