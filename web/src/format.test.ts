import { expect, test } from "vitest";
import { amountOf, count, day, missing, money, multiplies, price, timeLeft, typed } from "./format";

test("money and numbers", () => {
	expect(money("1234.5", "GBP")).toBe("£1,234.50");
	expect(money(null, "GBP")).toBe("");
	expect([count("4.000"), count("7.385"), count("120"), count("0.850")]).toEqual([
		"4",
		"7.385",
		"120",
		"0.85",
	]);
	expect([price("11.4000"), price("0.1234"), price("8"), price("11.9500")]).toEqual([
		"11.40",
		"0.1234",
		"8.00",
		"11.95",
	]);
});

test("what people type", () => {
	expect(["1,234.50", "12,5", "£ 3.20", "7.", ".5"].map(typed)).toEqual([
		"1234.50",
		"12.5",
		"3.20",
		"7.",
		".5",
	]);
	expect(["", "abc", "1.2.3", "12kg", "1e5"].map(typed)).toEqual([null, null, null, null, null]);
});

test("time left to claim", () => {
	const now = Date.UTC(2026, 11, 14, 12);
	const at = (hours: number) => timeLeft(new Date(now + hours * 3_600_000).toISOString(), now);
	expect(at(18.5)).toEqual({ text: "18 hours left to claim", urgency: "soon" });
	expect(at(1.2).text).toBe("1 hour left to claim");
	expect(at(0.5).text).toBe("30 minutes left to claim");
	expect(at(72).text).toBe("3 days left to claim");
	expect(at(-1).urgency).toBe("late");
});

test("a line's sum", () => {
	expect(multiplies("7.385", "17.90", "", "132.19")).toBe(true);
	expect(multiplies("3", "18.20", "", "64.60")).toBe(false);
	expect(multiplies("10", "10", "10", "90")).toBe(true);
});

test("days don't move with the time zone", () => {
	expect(day("2020-12-01")).toBe("1 Dec 2020");
});

test("units are written out when we know them", () => {
	expect(amountOf("4.000", "BX")).toBe("4 boxes");
	expect(amountOf("1.000", "Cs.")).toBe("1 case");
	expect(amountOf("7.385", "KG")).toBe("7.385 kg");
	expect(amountOf("3.000", "EA")).toBe("3");
	expect(amountOf("2.000", null)).toBe("2");
});

test("what is still missing of a claim", () => {
	expect(missing({ amount: "16.15", credited: "5.00" })).toBe("11.15");
	expect(missing({ amount: "0.30", credited: "0.10" })).toBe("0.20");
});
