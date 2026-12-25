import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, openDemo, test } from "./helpers";

async function inspect(page: Page, name: string) {
	await page.waitForTimeout(400); // pictures and the arriving animation
	if (process.env.SHOTS) {
		await page.screenshot({
			path: `${process.env.SHOTS}/${test.info().project.name}-${name}.png`,
			fullPage: true,
		});
	}
	const { violations } = await new AxeBuilder({ page }).analyze();
	expect.soft(violations.map((one) => `${name}: ${one.id} ${one.nodes[0]?.html.slice(0, 160)}`)).toEqual([]);
	const sideways = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
	expect.soft(sideways, `${name} scrolls sideways`).toBeLessThanOrEqual(0);
}

test("every screen is accessible and fits", async ({ page }) => {
	const errors: string[] = [];
	page.on("pageerror", (error) => errors.push(error.message));
	page.on("console", (message) => {
		if (message.type() === "error" && !/401|404/.test(message.text())) errors.push(message.text());
	});
	await page.goto("/");
	await expect(page.locator("g.pink")).toHaveCount(4);
	await page.waitForTimeout(1600);
	await inspect(page, "landing");
	await page.goto("/sign-in");
	await inspect(page, "sign-in");
	await page.goto("/register");
	await inspect(page, "register");
	await page.goto("/forgot");
	await expect(page.getByText("This server can't send email.")).toBeVisible();
	await page.goto("/reset/an-old-link");
	await page.getByLabel("New password").fill("a long password");
	await page.getByRole("button", { name: "Save and sign in" }).click();
	await expect(page.getByRole("alert")).toContainText("This link has been used or is too old.");
	await inspect(page, "reset");
	await openDemo(page);
	await inspect(page, "home");
	await page.getByRole("link", { name: "See the claim" }).click();
	await expect(page.getByRole("heading", { name: "All lines" })).toBeVisible();
	await inspect(page, "invoice");
	await page.getByRole("button", { name: "Something was missing or damaged" }).click();
	await page.getByRole("button", { name: "One less CHICKEN BRST SKNLS 5KG" }).click();
	await expect(page.getByLabel("Why, CHICKEN BRST SKNLS 5KG")).toBeVisible();
	await inspect(page, "counting");
	await page.getByRole("button", { name: "Send the claim" }).click();
	await page.getByRole("dialog").getByRole("button", { name: "Send the claim" }).waitFor();
	await inspect(page, "letter");
	await page.getByRole("dialog").getByRole("button", { name: "Send the claim" }).click();
	await page.getByRole("link", { name: "Answer as the supplier" }).click();
	await expect(page.getByRole("button", { name: "We don't agree" })).toBeVisible();
	await inspect(page, "supplier-side");
	for (const place of ["invoices", "claims", "suppliers"]) {
		await page.goto(`/${place}`);
		await expect(page.getByRole("table")).toBeVisible();
		await inspect(page, place);
	}
	await page.getByRole("link", { name: "Harbour & Vale Provisions" }).click();
	await page.getByRole("button", { name: "OLIVE OIL EXT VIRGIN 5LTR" }).click();
	await expect(page.locator(".chart svg")).toBeVisible();
	await inspect(page, "product");
	await page.goto("/");
	await page.getByRole("link", { name: "Check it" }).click();
	await expect(page.getByRole("heading", { name: "Check the numbers" })).toBeVisible();
	await inspect(page, "review");
	await page.goto("/team");
	await expect(page.getByRole("heading", { name: "The Copper Pan" })).toBeVisible();
	await inspect(page, "team");
	await page.goto("/nothing-here");
	await expect(page.getByText("There is nothing at this address")).toBeVisible();
	expect(errors).toEqual([]);
});
