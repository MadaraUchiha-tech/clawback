import { useEffect, useRef, useState } from "react";

export type Mark = { id: string; page: number; box: number[] | null; colour: "yellow" | "pink" | null };

/** The photo of an invoice with a marker over the lines that matter. */
export function Paper(props: {
	pages: { number: number; width: number; height: number }[];
	url: (page: number) => string;
	marks: Mark[];
	active?: string | null;
	choose?: (id: string | null) => void;
	label: string;
}) {
	const { pages, marks, active, choose } = props;
	const [large, setLarge] = useState(false);
	const sheet = useRef<HTMLDivElement>(null);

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
					<svg
						key={page.number}
						viewBox={`0 0 ${page.width} ${page.height}`}
						role="img"
						aria-label={props.label}
					>
						<image href={props.url(page.number)} width={page.width} height={page.height} />
						{marks
							.filter((mark) => mark.page === page.number && mark.box)
							.map((mark) => (
								// biome-ignore lint/a11y/noStaticElementInteractions: the table next to it does the same for keyboards
								<polygon
									key={mark.id}
									points={grown(mark.box as number[])}
									className={`${mark.colour ?? ""} ${active === mark.id ? "active" : ""}`}
									onMouseEnter={() => choose?.(mark.id)}
									onMouseLeave={() => choose?.(null)}
								/>
							))}
					</svg>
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

/** A little larger than the print, like a marker. */
export function grown(box: number[], by = 6): string {
	const signs = [-1, -1, 1, -1, 1, 1, -1, 1];
	return box.map((value, n) => (value + (signs[n] ?? 0) * by).toFixed(1)).join(" ");
}
