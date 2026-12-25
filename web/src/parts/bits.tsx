import { type ReactNode, useEffect, useRef } from "react";

export function Failed({ error }: { error: Error | null }) {
	return error ? (
		<p className="failed" role="alert">
			{error.message}
		</p>
	) : null;
}

export function Loading({ rows = 3 }: { rows?: number }) {
	return (
		<div className="stack" aria-busy="true">
			<span className="hidden">Loading</span>
			{Array.from({ length: rows }, (_, n) => (
				// biome-ignore lint/suspicious/noArrayIndexKey: they never change
				<div key={n} className="skeleton" />
			))}
		</div>
	);
}

export function CouldNotLoad({ error, again }: { error: Error; again: () => void }) {
	return (
		<div className="empty" role="alert">
			<strong>This couldn't be loaded</strong>
			<p>{error.message}</p>
			<p style={{ marginTop: 14 }}>
				<button type="button" className="button" onClick={again}>
					Try again
				</button>
			</p>
		</div>
	);
}

/** A piece of coloured paper. The stub on its left carries the amount. */
export function Slip(props: {
	colour?: "white" | "yellow" | "pink" | "green";
	stub?: ReactNode;
	children: ReactNode;
	actions?: ReactNode;
	items?: ReactNode;
}) {
	return (
		<div className={`slip ${props.colour ?? "white"}${props.stub ? "" : " plain"}`}>
			{props.stub && <div className="stub">{props.stub}</div>}
			<div className="body">
				<div className="words">{props.children}</div>
				{props.actions && <div className="row">{props.actions}</div>}
			</div>
			{props.items && <ul className="items">{props.items}</ul>}
		</div>
	);
}

export function Dialog({
	title,
	close,
	children,
}: {
	title: string;
	close: () => void;
	children: ReactNode;
}) {
	const ref = useRef<HTMLDialogElement>(null);
	useEffect(() => {
		ref.current?.showModal();
	}, []);
	return (
		<dialog ref={ref} aria-label={title} onClose={close}>
			<div className="stack">
				<div className="row apart">
					<h2>{title}</h2>
					<button type="button" className="link" onClick={() => ref.current?.close()}>
						Close
					</button>
				</div>
				{children}
			</div>
		</dialog>
	);
}

export function useTitle(title: string) {
	useEffect(() => {
		document.title = `${title} | Clawback`;
	}, [title]);
}
