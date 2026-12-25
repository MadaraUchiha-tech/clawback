import { useQueryClient } from "@tanstack/react-query";
import {
	createContext,
	type ReactNode,
	useCallback,
	useContext,
	useEffect,
	useMemo,
	useRef,
	useState,
} from "react";
import { Link } from "react-router";
import { api, type Schemas, take } from "../api";
import { useInbox } from "./hooks";
import { shrink } from "./shrink";

type Status = "sending" | "reading" | "done" | "failed";
type Upload = {
	key: string;
	name: string;
	status: Status;
	invoice?: string | null;
	message?: string;
};
type Uploads = { add: (files: Iterable<File>) => void };

const Context = createContext<Uploads>({ add: () => {} });
export const useUploads = () => useContext(Context);

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
export function UploadProvider({ children }: { children: ReactNode }) {
	const queries = useQueryClient();
	const [uploads, setUploads] = useState<Upload[]>([]);
	const [dragging, setDragging] = useState(false);
	const followed = useRef(new Set<string>());
	const inbox = useInbox();

	const change = useCallback((key: string, values: Partial<Upload>) => {
		setUploads((all) => all.map((one) => (one.key === key ? { ...one, ...values } : one)));
	}, []);

	/** Waits until a document has been read. On a host without workers, asking is also what gets it read. */
	const follow = useCallback(
		async (document: string): Promise<Schemas["Document"]> => {
			followed.current.add(document);
			for (let pause = 500; ; pause = Math.min(pause * 1.4, 4000)) {
				const found = await take(
					api.POST("/api/documents/{document}/read", { params: { path: { document } } }),
				);
				if (found.status === "done" || found.status === "failed") {
					await queries.invalidateQueries();
					return found;
				}
				await wait(pause);
			}
		},
		[queries],
	);

	const send = useCallback(
		async (file: File) => {
			const key = crypto.randomUUID();
			setUploads((all) => [...all, { key, name: file.name, status: "sending" }]);
			try {
				const body = new FormData();
				body.append("file", await shrink(file), "invoice");
				const sent = await take(
					api.POST("/api/documents", {
						body: body as never,
						bodySerializer: (form: unknown) => form as FormData,
					}),
				);
				if (!sent.new && sent.document.invoice_id) {
					change(key, {
						status: "done",
						invoice: sent.document.invoice_id,
						message: "You already have this one",
					});
					return;
				}
				change(key, { status: "reading" });
				const read = await follow(sent.document.id);
				if (read.status === "failed") change(key, { status: "failed", message: read.error ?? undefined });
				else change(key, { status: "done", invoice: read.invoice_id, message: summary(read) });
			} catch (error) {
				change(key, { status: "failed", message: (error as Error).message });
			}
		},
		[change, follow],
	);

	const add = useCallback(
		(files: Iterable<File>) => {
			for (const file of files) void send(file);
		},
		[send],
	);

	// Files that were left waiting, for example because the page was closed too early
	useEffect(() => {
		for (const document of inbox.data?.reading ?? []) {
			if (document.status !== "failed" && !followed.current.has(document.id)) {
				follow(document.id).catch(() => followed.current.delete(document.id));
			}
		}
	}, [inbox.data, follow]);

	useEffect(() => {
		const hasFiles = (event: DragEvent) => event.dataTransfer?.types.includes("Files") ?? false;
		const over = (event: DragEvent) => {
			if (!hasFiles(event)) return;
			event.preventDefault();
			setDragging(true);
		};
		const leave = (event: DragEvent) => {
			if (event.relatedTarget === null) setDragging(false);
		};
		const drop = (event: DragEvent) => {
			if (!hasFiles(event)) return;
			event.preventDefault();
			setDragging(false);
			add(event.dataTransfer?.files ?? []);
		};
		const paste = (event: ClipboardEvent) => {
			if (event.clipboardData?.files.length) add(event.clipboardData.files);
		};
		window.addEventListener("dragover", over);
		window.addEventListener("dragleave", leave);
		window.addEventListener("drop", drop);
		window.addEventListener("paste", paste);
		return () => {
			window.removeEventListener("dragover", over);
			window.removeEventListener("dragleave", leave);
			window.removeEventListener("drop", drop);
			window.removeEventListener("paste", paste);
		};
	}, [add]);

	const value = useMemo(() => ({ add }), [add]);
	const dismiss = (key: string) => setUploads((all) => all.filter((one) => one.key !== key));
	return (
		<Context value={value}>
			{children}
			{dragging && <div className="drop">Drop the invoice here</div>}
			<ul className="tray" aria-live="polite">
				{uploads.map((upload) => (
					<li key={upload.key}>
						<TrayItem upload={upload} dismiss={() => dismiss(upload.key)} />
					</li>
				))}
			</ul>
		</Context>
	);
}

function summary(read: Schemas["Document"]): string {
	if (read.invoice_status === "review") return "It has something for you to check";
	if (read.invoice_status === "copy") return "You already have this invoice";
	return "Read and checked";
}

function TrayItem({ upload, dismiss }: { upload: Upload; dismiss: () => void }) {
	const busy = upload.status === "sending" || upload.status === "reading";
	return (
		<>
			<div style={{ flex: 1, minWidth: 0 }}>
				{busy ? (
					<>
						<strong>{upload.status === "sending" ? "Sending the photo" : "Reading every line"}</strong>
						<div className="reading" />
					</>
				) : (
					<strong>{upload.message ?? "This file couldn't be read"}</strong>
				)}
			</div>
			{upload.status === "done" && upload.invoice && (
				<Link to={`/invoices/${upload.invoice}`} onClick={dismiss}>
					Open
				</Link>
			)}
			{!busy && (
				<button type="button" className="link" onClick={dismiss}>
					Hide
				</button>
			)}
		</>
	);
}

/** Opens the camera on phones and the file picker on computers. */
export function AddInvoice({ children, className }: { children: ReactNode; className: string }) {
	const { add } = useUploads();
	const input = useRef<HTMLInputElement>(null);
	return (
		<>
			<button type="button" className={className} onClick={() => input.current?.click()}>
				{children}
			</button>
			<input
				ref={input}
				type="file"
				hidden
				multiple
				accept="image/jpeg,image/png,image/webp,application/pdf"
				aria-label="Photo or PDF of an invoice"
				onChange={(event) => {
					add([...(event.target.files ?? [])]);
					event.target.value = "";
				}}
			/>
		</>
	);
}
