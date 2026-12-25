import { type CSSProperties, useEffect, useRef, useState } from "react";
import { money } from "../format";

export type Mark = {
	id: string;
	page: number;
	box: number[] | null;
	colour: "yellow" | "pink" | null;
	/** What was found, on a tab at the end of the line */
	tab?: string;
};
type Size = { number: number; width: number; height: number };

/** The photo of an invoice with a marker over the lines that matter. */
export function Paper(props: {
	pages: Size[];
	url: (page: number) => string;
	marks: Mark[];
	active?: string | null;
	choose?: (id: string | null) => void;
	label: string;
}) {
	const { pages, marks, active, choose } = props;
	const [large, setLarge] = useState(false);
	const sheet = useRef<HTMLElement>(null);

	useEffect(() => {
		if (!active || !large) return;
		sheet.current?.querySelector(".active")?.scrollIntoView({ block: "center", inline: "center" });
	}, [active, large]);

	return (
		<figure className="paper">
			<section
				ref={sheet}
				className={large ? "sheet large" : "sheet"}
				// biome-ignore lint/a11y/noNoninteractiveTabindex: a scrolling area has to be reachable by keyboard
				tabIndex={0}
				aria-label={props.label}
			>
				{pages.map((page) => (
					<Marked
						key={page.number}
						page={page}
						url={props.url(page.number)}
						label={props.label}
						marks={marks.filter((mark) => mark.page === page.number)}
						active={active}
						choose={choose}
					/>
				))}
			</section>
			<button
				type="button"
				className="link soft"
				style={{ justifySelf: "start" }}
				onClick={() => setLarge(!large)}
			>
				{large ? "Show the whole page" : "Enlarge"}
			</button>
		</figure>
	);
}

/** One picture. ``crop`` shows a part of it: left, top, width and height. */
export function Marked(props: {
	page: Size;
	url: string;
	label: string;
	marks: Mark[];
	active?: string | null;
	choose?: (id: string | null) => void;
	crop?: string;
	swipe?: boolean;
}) {
	const { page, marks, active, choose } = props;
	return (
		<svg viewBox={props.crop ?? `0 0 ${page.width} ${page.height}`} role="img" aria-label={props.label}>
			<image href={props.url} width={page.width} height={page.height} />
			{marks.map(
				(mark, n) =>
					mark.box && (
						// biome-ignore lint/a11y/noStaticElementInteractions: the table next to it does the same for keyboards
						<g
							key={mark.id}
							className={`${mark.colour ?? ""} ${active === mark.id ? "active" : ""} ${props.swipe ? "swipe" : ""}`}
							style={{ "--delay": `${0.35 + n * 0.28}s` } as CSSProperties}
							onMouseEnter={() => choose?.(mark.id)}
							onMouseLeave={() => choose?.(null)}
						>
							<polygon points={grown(mark.box)} />
							{mark.tab && <Tab box={mark.box} text={mark.tab} width={page.width} />}
						</g>
					),
			)}
		</svg>
	);
}

function Tab({ box, text, width }: { box: number[]; text: string; width: number }) {
	const [, , right = 0, top = 0, , bottom = 0] = box;
	const height = Math.max(bottom - top, 24) + 1;
	const size = height * 0.62;
	const wide = text.length * size * 0.54 + size * 0.9;
	const x = Math.min(right + 7, width - wide - 4);
	const y = (top + bottom) / 2 - height / 2;
	return (
		<>
			<rect x={x} y={y} width={wide} height={height} rx={4} />
			<text x={x + wide / 2} y={y + height / 2 + size * 0.35} fontSize={size} textAnchor="middle">
				{text}
			</text>
		</>
	);
}

/** "+£7.35", the money that this line cost too much */
export function tabFor(problems: { amount: string }[], currency: string): string {
	return `+${money(problems.reduce((sum, one) => sum + Number(one.amount), 0).toFixed(2), currency)}`;
}

/** A little larger than the print, like a marker. */
export function grown(box: number[], by = 4): string {
	const signs = [-1, -1, 1, -1, 1, 1, -1, 1];
	return box.map((value, n) => (value + (signs[n] ?? 0) * by).toFixed(1)).join(" ");
}
