import { expect, test } from "./helpers";

test("an owner and an invited colleague", async ({ page, browser }) => {
	const mark = crypto.randomUUID().slice(0, 8);
	await page.goto("/register");
	await page.getByLabel("Your restaurant or shop").fill("Olive & Thyme");
	await page.getByLabel("Your name").fill("Asha");
	await page.getByLabel("Email").fill(`asha-${mark}@example.com`);
	await page.getByLabel("Password").fill("a long password");
	await page.getByRole("button", { name: "Create account" }).click();
	await expect(
		page.getByRole("heading", { name: "Start with an invoice you have in front of you" }),
	).toBeVisible();

	await page.getByRole("link", { name: "Team" }).click();
	await page.getByRole("button", { name: "Create invite link" }).click();
	const link = await page.getByLabel(/Send them this link/).inputValue();

	const colleague = await (await browser.newContext()).newPage();
	await colleague.goto(link);
	await expect(colleague.getByRole("heading", { name: "Join Olive & Thyme" })).toBeVisible();
	await colleague.getByLabel("Your name").fill("Ben");
	await colleague.getByLabel("Email").fill(`ben-${mark}@example.com`);
	await colleague.getByLabel("Password").fill("another long password");
	await colleague.getByRole("button", { name: "Join" }).click();
	await colleague.getByRole("link", { name: "Team" }).click();
	await expect(colleague.getByText("Only an owner can invite people.")).toBeVisible();

	await page.reload();
	await expect(page.getByRole("listitem").filter({ hasText: "Ben" })).toContainText(
		`Staff, ben-${mark}@example.com`,
	);

	const late = await (await browser.newContext()).newPage();
	await late.goto(link);
	await expect(late.getByRole("heading", { name: "This invitation doesn't work" })).toBeVisible();

	// A link that ended up in the wrong hands
	await page.getByRole("button", { name: "Create invite link" }).click();
	const lost = await page.getByLabel(/Send them this link/).inputValue();
	await page.getByRole("button", { name: "Cancel this link" }).click();
	await expect(page.getByText("Links that nobody has used yet")).toHaveCount(0);
	await expect(page.getByLabel(/Send them this link/)).toHaveCount(0);
	await late.goto(lost);
	await expect(late.getByRole("heading", { name: "This invitation doesn't work" })).toBeVisible();

	// Ben leaves. That ends the session on Ben's phone too.
	await page.getByRole("button", { name: "Remove Ben" }).click();
	await page.getByRole("button", { name: "Yes, remove Ben" }).click();
	await expect(page.getByRole("listitem").filter({ hasText: "Ben" })).toHaveCount(0);
	await colleague.goto("/invoices");
	await expect(colleague).toHaveURL(/sign-in/);

	await page.getByRole("button", { name: "Sign out" }).first().click();
	await page.goto("/sign-in");
	await page.getByLabel("Email").fill(`asha-${mark}@example.com`);
	await page.getByLabel("Password").fill("wrong password");
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page.getByRole("alert")).toBeVisible();
});
