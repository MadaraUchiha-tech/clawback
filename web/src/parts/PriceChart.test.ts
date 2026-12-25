import { expect, test } from "vitest";
import { scale, stepsBetween } from "./PriceChart";

const noon = (day: string) => new Date(`${day}T12:00:00`).getTime();

test("agreed prices before, during and after the period", () => {
	const agreed = [
		{ starts: "2026-01-01", amount: "10" },
		{ starts: "2026-02-01", amount: "11" },
		{ starts: "2026-03-10", amount: "12" },
		{ starts: "2027-01-01", amount: "13" },
	];
	expect(stepsBetween(agreed, noon("2026-03-01"), noon("2026-03-31"))).toEqual([
		{ from: noon("2026-03-01"), value: 11 },
		{ from: noon("2026-03-10"), value: 12 },
	]);
	expect(stepsBetween([], 0, 1)).toEqual([]);
});

test("the scale contains every value and has few round steps", () => {
	for (const [low, high] of [
		[11.4, 11.4],
		[0.85, 0.9],
		[31, 74],
		[0, 0],
	] as const) {
		const found = scale(low, high);
		expect(found.low).toBeLessThanOrEqual(low);
		expect(found.high).toBeGreaterThanOrEqual(high);
		expect(found.ticks.length).toBeGreaterThan(1);
		expect(found.ticks.length).toBeLessThan(9);
	}
});
