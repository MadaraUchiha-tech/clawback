import { expect, openDemo, slip, test } from "./helpers";

const SAMPLES = "../api/src/clawback/samples";

test("from an overcharge to the money back", async ({ page, browser }) => {
	await openDemo(page);
	await expect(slip(page, "£16.15")).toContainText("Harbour & Vale Provisions charged too much");
	await slip(page, "£16.15").getByRole("link", { name: "See the claim" }).click();

	// One case of chicken arrived damaged. The claim grows by its price, and a photo shows why.
	await page.getByRole("button", { name: "Something was missing or damaged" }).click();
	await page.getByRole("button", { name: "One less CHICKEN BRST SKNLS 5KG" }).click();
	await expect(slip(page, "Ready to claim")).toContainText("£47.35");
	await expect(slip(page, "Ready to claim")).toContainText("Billed for 6 cases, but only 5 arrived");
	await page.getByLabel("Why, CHICKEN BRST SKNLS 5KG").selectOption("Damaged");
	await expect(slip(page, "Ready to claim")).toContainText("Billed for 6 cases, but 1 was damaged");
	await page.getByLabel("Photo of CHICKEN BRST SKNLS 5KG").setInputFiles(`${SAMPLES}/cn-4502.jpg`);
	await expect(page.getByAltText("What was wrong with CHICKEN BRST SKNLS 5KG")).toBeVisible();
	await page.getByRole("button", { name: "Done" }).click();

	// The surcharge was fine after all
	await page.getByRole("button", { name: "Don't claim FUEL SURCHARGE" }).click();
	await expect(slip(page, "Ready to claim")).toContainText("£42.85");
	await expect(page.getByText("You decided not to claim")).toBeVisible();

	// Sent by mistake, and taken back while nobody has seen it
	await page.getByRole("button", { name: "Send the claim" }).click();
	const dialog = page.getByRole("dialog");
	await expect(dialog).toContainText("Please send us a credit note for GBP 42.85 before tax.");
	await dialog.getByRole("button", { name: "Send the claim" }).click();
	await expect(dialog.getByRole("link", { name: "Answer as the supplier" })).toHaveAttribute("href", /\/c\//);
	const old = await dialog.getByRole("link", { name: "Answer as the supplier" }).getAttribute("href");
	await dialog.getByRole("button", { name: "Close" }).click();
	await expect(slip(page, "Claim sent today")).toContainText("hasn't opened it yet");
	await expect(page.getByRole("button", { name: "Correct the numbers" })).toBeHidden();
	await expect(page.getByRole("button", { name: "Change what arrived" })).toBeHidden();
	await page.getByRole("button", { name: "I didn't send it, take it back" }).click();
	await expect(slip(page, "Ready to claim")).toBeVisible();

	await page.getByRole("button", { name: "Send the claim" }).click();
	await dialog.getByRole("button", { name: "Send the claim" }).click();
	const link = dialog.getByRole("link", { name: "Answer as the supplier" });
	await expect(link).toHaveAttribute("href", /\/c\//);
	const address = await link.getAttribute("href");
	expect(address).not.toBe(old);

	// The supplier opens the link without an account
	const supplier = await (await browser.newContext()).newPage();
	await supplier.goto(old as string);
	await expect(supplier.getByRole("heading")).toContainText("This claim can't be shown");
	await supplier.goto(address as string);
	await expect(supplier.getByRole("heading")).toContainText("The Copper Pan asks for a credit of £42.85");
	await expect(supplier.locator("g.pink")).toHaveCount(4);
	const proof = supplier.getByAltText("What was wrong with CHICKEN BRST SKNLS 5KG");
	await expect
		.poll(() => proof.evaluate((image: HTMLImageElement) => image.naturalWidth))
		.toBeGreaterThan(100);
	await supplier.getByLabel("A few words, if you like").fill("Sorry, wrong list. Credit follows.");
	await supplier.getByRole("button", { name: "We'll send a credit note" }).click();
	await expect(supplier.getByRole("status")).toContainText("You accepted this claim");
	await supplier.goto("/invoices");
	await expect(supplier).toHaveURL(/sign-in/);

	await page.reload();
	await expect(slip(page, "accepted it.")).toContainText("Sorry, wrong list. Credit follows.");
	await expect(page.getByRole("button", { name: "I didn't send it, take it back" })).toBeHidden();
});

test("a letter leaves from one's own mailbox", async ({ page, context }) => {
	const mark = crypto.randomUUID().slice(0, 8);
	await context.request.post("/api/register", {
		data: {
			email: `sam-${mark}@example.com`,
			password: "a long password",
			name: "Sam",
			business: "Bay Leaf",
		},
		headers: { origin: new URL(test.info().project.use.baseURL as string).origin },
	});
	await page.goto("/suppliers");
	await page.getByRole("button", { name: "Add a supplier" }).click();
	await page.getByLabel("Name").fill("Harbour & Vale Provisions");
	await page.getByRole("button", { name: "Add", exact: true }).last().click();
	await page.getByRole("button", { name: "Enter a price list" }).click();
	await page
		.getByRole("textbox", { name: /Copy the rows/ })
		.fill("CHKBR5, CHICKEN BRST SKNLS 5KG, CS, 30.00");
	await page.getByLabel("Agreed from").fill("2026-11-01");
	await page.getByRole("button", { name: "Save these prices" }).click();
	await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
	await page.locator('input[type="file"]').first().setInputFiles(`${SAMPLES}/hv-207915.jpg`);
	await page.locator(".tray").getByRole("link", { name: "Open" }).click({ timeout: 45_000 });
	await expect(slip(page, "Ready to claim")).toContainText("£3.60");
	await page.getByRole("button", { name: "Send the claim" }).click();
	const dialog = page.getByRole("dialog");
	await dialog.getByRole("button", { name: "Copy the letter instead" }).click();
	const mail = await dialog.getByRole("link", { name: "Open in my email" }).getAttribute("href");
	const letter = decodeURIComponent(mail ?? "");
	expect(letter).toContain("agreed at 30.00 since 1 November 2026");
	expect(letter).toContain("Sam, Bay Leaf");
	await dialog.getByRole("button", { name: "Close" }).click();

	// Looking at one's own claim isn't the supplier opening it
	await page.goto(new URL(letter.match(/https?:\/\/\S+\/c\/\S+/)?.[0] ?? "").pathname);
	await expect(page.getByText("This is what your supplier sees.")).toBeVisible();
	await expect(page.getByRole("button", { name: "We don't agree" })).toBeHidden();
	await page.goBack();
	await expect(slip(page, "hasn't opened it yet")).toBeVisible();
});

test("the demo leads through a whole claim", async ({ page }) => {
	await openDemo(page);
	const guide = page.getByRole("complementary", { name: "About this demo" });
	await guide.getByRole("link", { name: "send this claim" }).click();
	await page.getByRole("button", { name: "Send the claim" }).click();
	await page.getByRole("dialog").getByRole("button", { name: "Send the claim" }).click();
	await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
	await guide.getByRole("link", { name: "answer it as the supplier" }).click();
	await page.getByRole("button", { name: "We'll send a credit note" }).click();
	await expect(page.getByRole("status")).toContainText("You accepted this claim");
	await page.getByRole("link", { name: "Back to the restaurant" }).click();
	await guide.getByRole("button", { name: "add the credit note" }).click();
	await expect(guide).toContainText("That was the whole round.", { timeout: 45_000 });
	await expect(page.getByText("£41.00 back so far.")).toBeVisible();
});

test("questions are answered on the first screen", async ({ page }) => {
	await openDemo(page);
	const question = slip(page, "Did you agree to pay more for this?");
	await expect(question).toContainText("charged at 8.75 per kg, up from 7.95 without notice");
	await question.getByRole("button", { name: "The new price is fine" }).click();
	await expect(question).toBeHidden();
	await expect(page.getByRole("heading", { name: "3 things to do" })).toBeVisible();
});

test("a person repairs what the camera couldn't see", async ({ page }) => {
	await openDemo(page);
	await page.getByRole("link", { name: "Check it" }).click();
	await expect(page.getByRole("heading", { name: "Check the numbers" })).toBeVisible();
	await page.getByLabel("Total, Baby spinach 1.5kg").fill("33.00");
	await page.getByRole("button", { name: "Add a line that was missed" }).click();
	await page.getByRole("button", { name: "Yes, this matches the invoice" }).click();
	await expect(page.getByRole("alert")).toContainText("Every line needs a product");
	await page.getByLabel("Product, new line").fill("Lemons 113ct");
	await page.getByLabel("Quantity, Lemons 113ct").fill("1");
	await page.getByLabel("Total, Lemons 113ct").fill("18.20");
	await expect(page.getByText("The lines add up to £98.70, like the invoice says.")).toBeVisible();
	await page.getByRole("button", { name: "Yes, this matches the invoice" }).click();
	await expect(page.getByRole("heading", { name: "Greenmarket Produce Co" })).toBeVisible();
});

test("what somebody types is never thrown away", async ({ page }) => {
	await openDemo(page);
	await slip(page, "£16.15").getByRole("link", { name: "See the claim" }).click();
	await page.getByRole("button", { name: "Something was missing or damaged" }).click();
	const salmon = page.getByLabel("Arrived: SALMON FILLET SIDE C/W");
	await salmon.fill("7,1");
	await salmon.press("Enter");
	await expect(slip(page, "Ready to claim")).toContainText("Billed for 7.385 kg, but only 7.1 arrived");
	await salmon.fill("seven");
	await salmon.press("Enter");
	await expect(salmon).toHaveValue("7.1");
	await expect(slip(page, "Ready to claim")).toContainText("only 7.1 arrived");

	await page.getByRole("button", { name: "Correct the numbers" }).click();
	await page.getByRole("button", { name: "Add discounts" }).click();
	const discount = page.getByLabel("Less %, OLIVE OIL EXT VIRGIN 5LTR");
	await discount.fill("5");
	await discount.fill("");
	await discount.fill("10");
	await expect(discount).toHaveValue("10");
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
