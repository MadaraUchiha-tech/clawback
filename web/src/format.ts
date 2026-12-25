import { now } from "./clock";

/** Money and numbers arrive as text, so that no cent is lost on the way. They only become numbers to be shown. */

export type Amount = string | null | undefined;

export function money(value: Amount, currency: string): string {
	if (value == null) return "";
	return new Intl.NumberFormat("en-GB", {
		style: "currency",
		currency,
		currencyDisplay: "narrowSymbol",
	}).format(Number(value));
}

/** What hasn't come back yet of a claim. */
export function missing(claim: { amount: string; credited: string }): string {
	return (Number(claim.amount) - Number(claim.credited)).toFixed(2);
}

/** "4.000" as "4", "7.385" as "7.385" */
export function count(value: Amount): string {
	if (value == null) return "";
	return value.includes(".") ? value.replace(/\.?0+$/, "") : value;
}

const UNITS: Record<string, [string, string]> = {
	bg: ["bag", "bags"],
	bt: ["bottle", "bottles"],
	bx: ["box", "boxes"],
	cs: ["case", "cases"],
	ct: ["carton", "cartons"],
	dz: ["dozen", "dozen"],
	ea: ["", ""],
	each: ["", ""],
	lt: ["litre", "litres"],
	pc: ["piece", "pieces"],
	pk: ["pack", "packs"],
	sk: ["sack", "sacks"],
	tn: ["tin", "tins"],
};

/** "box" for BX, "each" for EA */
export function unitWord(unit: string | null): string {
	const printed = unit?.toLowerCase().replace(/\.$/, "") ?? "";
	return printed === "ea" ? "each" : UNITS[printed]?.[0] || printed;
}

/** "4 boxes" for 4.000 and BX. Units that we don't know stay as they are printed. */
export function amountOf(value: Amount, unit: string | null): string {
	const printed = unit?.toLowerCase().replace(/\.$/, "") ?? "";
	const word = UNITS[printed]?.[Number(value) === 1 ? 0 : 1] ?? printed;
	return `${count(value)} ${word}`.trim();
}

/** "11.4000" as "11.40", "0.1234" as "0.1234" */
export function price(value: Amount): string {
	if (value == null) return "";
	const [whole = "0", part = ""] = value.split(".");
	return `${whole}.${part.replace(/0+$/, "").padEnd(2, "0")}`;
}

export function day(value: string | null | undefined): string {
	if (!value) return "no date";
	const date = new Date(value.length === 10 ? `${value}T12:00:00` : value);
	const sameYear = date.getFullYear() === new Date(now()).getFullYear();
	return date.toLocaleDateString("en-GB", {
		day: "numeric",
		month: "short",
		...(sameYear ? {} : { year: "numeric" }),
	});
}

export function moment(value: string): string {
	return new Date(value).toLocaleString("en-GB", {
		day: "numeric",
		month: "short",
		hour: "2-digit",
		minute: "2-digit",
	});
}

export type Left = { text: string; urgency: "late" | "soon" | "calm" };

export function timeLeft(deadline: string, at = now()): Left {
	const hours = (new Date(deadline).getTime() - at) / 3_600_000;
	if (hours <= 0)
		return { text: `The time to claim ended on ${day(deadline)}. You can still ask.`, urgency: "late" };
	if (hours < 1)
		return { text: `${Math.max(1, Math.round(hours * 60))} minutes left to claim`, urgency: "soon" };
	if (hours < 48) {
		const whole = Math.floor(hours);
		return {
			text: `${whole} ${whole === 1 ? "hour" : "hours"} left to claim`,
			urgency: hours < 24 ? "soon" : "calm",
		};
	}
	return { text: `${Math.floor(hours / 24)} days left to claim`, urgency: "calm" };
}

export function daysAgo(value: string, at = now()): string {
	const days = Math.floor((at - new Date(value).getTime()) / 86_400_000);
	if (days <= 0) return "today";
	return days === 1 ? "yesterday" : `${days} days ago`;
}

export const today = (): string => new Date(now()).toLocaleDateString("en-CA");

/** What a person types: "1,234.50" and "1234,5" are both fine. Null if it isn't a number. */
export function typed(text: string): string | null {
	let clean = text.replace(/[\s£€$₹]/g, "");
	if (/,\d{1,2}$/.test(clean) && !clean.includes(".")) clean = clean.replace(",", ".");
	clean = clean.replace(/,/g, "");
	return /^-?(\d+\.?\d*|\.\d+)$/.test(clean) ? clean : null;
}

/** Whether quantity times price gives the total, to the cent, like the server checks it. */
export function multiplies(quantity: string, unitPrice: string, discount: string, total: string): boolean {
	const exact = Number(quantity) * Number(unitPrice) * (1 - Number(discount || 0) / 100);
	return Math.abs(exact - Number(total)) < 0.00501 + Number(quantity) * 0.00005;
}
