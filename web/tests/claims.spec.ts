import { expect, openDemo, slip, test } from "./helpers";

test("from an overcharge to the money back", async ({ page, browser }) => {
	await openDemo(page);
	await expect(slip(page, "£16.15")).toContainText("Harbour & Vale Provisions charged too much");
	await slip(page, "£16.15").getByRole("link", { name: "See the claim" }).click();

	// One case of chicken didn't arrive. The claim grows by its price.
	await page.getByRole("button", { name: "One less CHICKEN BRST SKNLS 5KG" }).click();
	await expect(slip(page, "Ready to claim")).toContainText("£47.35");
	await expect(slip(page, "Ready to claim")).toContainText(
		"Billed for 6 cases, but only 5 arrived in good condition",
	);

	// The surcharge was fine after all
	await page.getByRole("button", { name: "Don't claim FUEL SURCHARGE" }).click();
	await expect(slip(page, "Ready to claim")).toContainText("£42.85");
	await expect(page.getByText("You decided not to claim")).toBeVisible();

	await page.getByRole("button", { name: "Write to the supplier" }).click();
	const dialog = page.getByRole("dialog");
	await expect(dialog).toContainText("Please send us a credit note for GBP 42.85 before tax.");
	await dialog.getByRole("button", { name: "Finish the claim" }).click();
	await expect(dialog).toContainText("send it from your own mailbox");
	const mail = await dialog.getByRole("link", { name: "Open in my email" }).getAttribute("href");
	const address = decodeURIComponent(mail ?? "").match(/https?:\/\/\S+\/c\/\S+/)?.[0];
	expect(mail).toContain("mailto:accounts@harbourvale.example");
	expect(address).toBeTruthy();
	await dialog.getByRole("button", { name: "Close" }).click();

	// Sent numbers stay as they are
	await expect(slip(page, "got your claim today")).toBeVisible();
	await expect(page.getByRole("button", { name: "Correct the numbers" })).toBeHidden();
	await expect(page.getByRole("button", { name: /One less/ })).toHaveCount(0);

	// The supplier opens the link without an account
	const supplier = await (await browser.newContext()).newPage();
	await supplier.goto(address as string);
	await expect(supplier.getByRole("heading")).toContainText("The Copper Pan asks for a credit of £42.85");
	await expect(supplier.locator("polygon.pink")).toHaveCount(4);
	await supplier.getByLabel("A few words, if you like").fill("Sorry, wrong list. Credit follows.");
	await supplier.getByRole("button", { name: "We'll send a credit note" }).click();
	await expect(supplier.getByRole("status")).toContainText("You accepted this claim");
	await supplier.goto("/invoices");
	await expect(supplier).toHaveURL(/sign-in/);

	await page.reload();
	await expect(slip(page, "They accepted it.")).toContainText("Sorry, wrong list. Credit follows.");
});

test("questions are answered on the first screen", async ({ page }) => {
	await openDemo(page);
	const question = slip(page, "Did you agree to pay more for this?");
	await expect(question).toContainText("charged at 8.75 per kg, up from 7.95 without notice");
	await question.getByRole("button", { name: "The new price is fine" }).click();
	await expect(question).toBeHidden();
	await expect(page.getByRole("heading", { name: "3 things need you" })).toBeVisible();
});

test("a person repairs what the camera couldn't see", async ({ page }) => {
	await openDemo(page);
	await page.getByRole("link", { name: "Check it" }).click();
	await expect(page.getByRole("heading", { name: "Does this match the paper?" })).toBeVisible();
	await page.getByLabel("Total, Baby spinach 1.5kg").fill("33.00");
	await page.getByRole("button", { name: "Add a line that was missed" }).click();
	await page.getByRole("button", { name: "This is what the paper says" }).click();
	await expect(page.getByRole("alert")).toContainText("Every line needs a product");
	await page.getByLabel("Product, new line").fill("Lemons 113ct");
	await page.getByLabel("Quantity, Lemons 113ct").fill("1");
	await page.getByLabel("Total, Lemons 113ct").fill("18.20");
	await expect(page.getByText("The lines add up to £98.70, like the paper says.")).toBeVisible();
	await page.getByRole("button", { name: "This is what the paper says" }).click();
	await expect(page.getByRole("heading", { name: "Greenmarket Produce Co" })).toBeVisible();
});

test("a new agreed price checks older invoices again", async ({ page }) => {
	await openDemo(page);
	await page.getByRole("link", { name: "Suppliers" }).click();
	await page.getByRole("link", { name: "Bell & Sons Butchers" }).click();
	await page.getByRole("button", { name: "Enter a price list" }).click();
	const dialog = page.getByRole("dialog");
	await dialog.getByRole("textbox", { name: /Copy the rows/ }).fill(", OXTAIL, KG, nine");
	await dialog.getByRole("button", { name: "Save these prices" }).click();
	await expect(dialog.getByRole("alert")).toContainText("Please check row 1");
	await dialog.getByRole("textbox", { name: /Copy the rows/ }).fill(", OXTAIL, KG, 9.00");
	await dialog.getByLabel("Agreed from").fill("2026-01-01");
	await dialog.getByRole("button", { name: "Save these prices" }).click();
	await expect(dialog).toContainText("1 price is saved.");
	await expect(dialog).toContainText("checked again");
	await dialog.getByRole("button", { name: "Close" }).click();
	await page.getByRole("button", { name: "OXTAIL" }).click();
	await expect(page.getByRole("dialog").getByRole("img")).toHaveAccessibleName(
		/Price of OXTAIL on \d invoices?/,
	);
});
