import { randomInt } from "node:crypto";
import { test as base, expect, type Page } from "@playwright/test";

/** Every test is another visitor, because one address may only open a few demos an hour. */
export const test = base.extend({
	extraHTTPHeaders: async ({ baseURL: _ }, use) => {
		await use({ "x-real-ip": `10.${randomInt(256)}.${randomInt(256)}.${randomInt(256)}` });
	},
});
export { expect };

export async function openDemo(page: Page) {
	await page.goto("/");
	await page.getByRole("button", { name: "Try it with a sample restaurant" }).click();
	await expect(page.getByRole("heading", { name: "4 things need you" })).toBeVisible();
}

export const slip = (page: Page, text: string | RegExp) => page.locator(".slip").filter({ hasText: text });
