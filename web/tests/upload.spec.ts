import { expect, openDemo, slip, test } from "./helpers";

const SAMPLES = "../api/src/clawback/samples";

test("papers are read by the real reader while you wait", async ({ page }) => {
	await openDemo(page);
	await page.getByRole("button", { name: /A credit note from Harbour/ }).click();
	await page.getByRole("button", { name: /An invoice from Bell/ }).click();
	await expect(page.getByText("Reading every line").first()).toBeVisible();
	await expect(slip(page, "Did Bell & Sons Butchers bill this delivery twice?")).toBeVisible({
		timeout: 45_000,
	});
	await expect(page.getByText("£41.00 has come back so far")).toBeVisible({ timeout: 45_000 });
});

test("the same photo is only read once, and other files are refused politely", async ({ page }) => {
	await openDemo(page);
	const input = page.locator('input[type="file"]').first();
	await input.setInputFiles(`${SAMPLES}/gp-33254.jpg`);
	await expect(page.locator(".tray")).toContainText("It has something for you to check", { timeout: 45_000 });
	await input.setInputFiles({ name: "notes.pdf", mimeType: "application/pdf", buffer: Buffer.from("hello") });
	await expect(page.locator(".tray")).toContainText(/photo|PDF/);
	await input.setInputFiles(`${SAMPLES}/gp-33254.jpg`);
	await expect(page.locator(".tray")).toContainText("You already have this one");
});
