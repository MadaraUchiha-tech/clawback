import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.PORT ?? 8124);

/** Runs against the real thing: the built website, the API, a worker and PostgreSQL, all started by api/dev.py. */
export default defineConfig({
	testDir: "tests",
	timeout: 60_000,
	expect: { timeout: 15_000 },
	forbidOnly: Boolean(process.env.CI),
	retries: process.env.CI ? 1 : 0,
	workers: process.env.CI ? 2 : 3,
	reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
	use: {
		baseURL: `http://127.0.0.1:${PORT}`,
		trace: "retain-on-failure",
		channel: process.env.BROWSER_CHANNEL,
	},
	projects: [
		{ name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1360, height: 860 } } },
		{ name: "phone", use: { ...devices["Pixel 7"] }, testMatch: /(screens|upload)\.spec\.ts/ },
	],
	webServer: {
		command: "uv run python dev.py --built",
		cwd: "../api",
		url: `http://127.0.0.1:${PORT}/api/health`,
		env: { PORT: String(PORT), TRUST_PROXY: "1", DEV_DATA: process.env.DEV_DATA ?? ".dev/e2e" },
		reuseExistingServer: !process.env.CI,
		gracefulShutdown: { signal: "SIGTERM", timeout: 15_000 },
	},
});
