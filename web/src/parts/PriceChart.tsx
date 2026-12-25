import { useEffect, useRef, useState } from "react";
import type { Schemas } from "../api";
import { day, money, price } from "../format";

const HEIGHT = 230;
const EDGE = { left: 46, right: 100, top: 16, bottom: 28 };

type Product = Schemas["Product"];

/** What one product cost on every invoice, against the price that was agreed. */
export function PriceChart({ product, currency }: { product: Product; currency: string }) {
	const [hovered, setHovered] = useState<number | null>(null);
	const [width, setWidth] = useState(560);
	const figure = useRef<HTMLElement>(null);
	useEffect(() => {
		// As wide as it is shown, so that the text stays readable on phones
		const watcher = new ResizeObserver(
			([entry]) => entry && setWidth(Math.max(280, entry.contentRect.width)),
		);
		if (figure.current) watcher.observe(figure.current);
		return () => watcher.disconnect();
	}, []);
	const points = product.charged.map((one) => ({ ...one, at: time(one.day), value: Number(one.price) }));
	const first = points[0];
	const last = points.at(-1);
	if (!first || !last) return null;

	const start = first.at;
	const end = Math.max(last.at, start + 86_400_000);
	const agreed = stepsBetween(product.agreed, start, end);
	const values = [...points.map((one) => one.value), ...agreed.map((one) => one.value)];
	const { low, high, ticks } = scale(Math.min(...values), Math.max(...values));
	const x = (at: number) => EDGE.left + ((at - start) / (end - start)) * (width - EDGE.left - EDGE.right);
	const y = (value: number) => EDGE.top + ((high - value) / (high - low)) * (HEIGHT - EDGE.top - EDGE.bottom);
	const agreedNow = agreed.at(-1);
	const near = agreedNow ? Math.abs(y(agreedNow.value) - y(last.value)) < 16 : false;
	const steps = agreed
		.map((one, n) => `${n ? `H${x(one.from)}V` : `M${x(one.from)} `}${y(one.value)}`)
		.join("");
	const shown = hovered == null ? undefined : points[hovered];

	const pick = (clientX: number, target: SVGSVGElement) => {
		const area = target.getBoundingClientRect();
		const at = ((clientX - area.left) / area.width) * width;
		const distances = points.map((one) => Math.abs(x(one.at) - at));
		setHovered(distances.indexOf(Math.min(...distances)));
	};

	return (
		<figure className="chart" ref={figure}>
			<svg
				viewBox={`0 0 ${width} ${HEIGHT}`}
				role="img"
				aria-label={`Price of ${product.name} on ${points.length} invoices, last ${price(last.price)}`}
				onPointerMove={(event) => pick(event.clientX, event.currentTarget)}
				onPointerLeave={() => setHovered(null)}
			>
				{ticks.map((tick) => (
					<g key={tick}>
						<line className="grid" x1={EDGE.left} x2={width - EDGE.right} y1={y(tick)} y2={y(tick)} />
						<text x={EDGE.left - 8} y={y(tick) + 4} textAnchor="end">
							{tick.toFixed(2)}
						</text>
					</g>
				))}
				<text x={EDGE.left} y={HEIGHT - 6}>
					{day(first.day)}
				</text>
				{last.at > first.at && (
					<text x={x(last.at)} y={HEIGHT - 6} textAnchor="end">
						{day(last.day)}
					</text>
				)}
				{agreedNow && (
					<>
						<path
							d={`${steps}H${width - EDGE.right}`}
							fill="none"
							stroke="var(--soft)"
							strokeWidth="1.5"
							strokeDasharray="6 4"
						/>
						<text
							x={width - EDGE.right + 10}
							y={y(agreedNow.value) + (near ? (agreedNow.value <= last.value ? 14 : -6) : 4)}
						>
							agreed {agreedNow.value.toFixed(2)}
						</text>
					</>
				)}
				{shown && (
					<line className="grid" x1={x(shown.at)} x2={x(shown.at)} y1={EDGE.top} y2={HEIGHT - EDGE.bottom} />
				)}
				<path
					d={points.map((one, n) => `${n ? "L" : "M"}${x(one.at)} ${y(one.value)}`).join("")}
					fill="none"
					stroke="#d95f87"
					strokeWidth="2"
					strokeLinejoin="round"
				/>
				{points.map((one, n) => (
					<circle
						key={one.invoice_id + String(n)}
						cx={x(one.at)}
						cy={y(one.value)}
						r={hovered === n ? 6 : 4.5}
						fill="#d95f87"
						stroke="var(--carbon)"
						strokeWidth="2"
					/>
				))}
				<text
					x={width - EDGE.right + 10}
					y={y(last.value) + (near && agreedNow && agreedNow.value > last.value ? 14 : near ? -4 : 4)}
				>
					charged {last.value.toFixed(2)}
				</text>
			</svg>
			{shown && (
				<div
					className="tip"
					style={{ left: `${(x(shown.at) / width) * 100}%`, top: `${(y(shown.value) / HEIGHT) * 100}%` }}
				>
					<strong>{money(shown.price, currency)}</strong> on {day(shown.day)}
					<br />
					Invoice {shown.number}
				</div>
			)}
		</figure>
	);
}

const time = (value: string) => new Date(`${value}T12:00:00`).getTime();

/** The agreed prices that counted between two days. The first starts at the left edge if it is older. */
export function stepsBetween(agreed: Product["agreed"], start: number, end: number) {
	const all = agreed
		.map((one) => ({ from: time(one.starts), value: Number(one.amount) }))
		.filter((one) => one.from <= end);
	const before = all.filter((one) => one.from <= start).at(-1);
	const during = all.filter((one) => one.from > start);
	return before ? [{ ...before, from: start }, ...during] : during;
}

/** Round numbers around the values, with some air. */
export function scale(lowest: number, highest: number) {
	const span = Math.max(highest - lowest, highest * 0.04, 0.05);
	const rough = span / 3;
	const power = 10 ** Math.floor(Math.log10(rough));
	const step = ([1, 2, 5, 10].find((one) => one * power >= rough) ?? 10) * power;
	const low = Math.max(0, Math.floor((lowest - span * 0.15) / step) * step);
	const high = Math.ceil((highest + span * 0.15) / step) * step;
	const ticks = Array.from({ length: Math.round((high - low) / step) + 1 }, (_, n) => low + n * step);
	return { low, high, ticks };
}
