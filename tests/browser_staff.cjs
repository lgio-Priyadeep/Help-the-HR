// Run on a disposable local Compose project with playwright-core and Chromium installed.
const {chromium} = require("playwright-core");
const {execFileSync} = require("node:child_process");
const fs = require("node:fs");
const assert = require("node:assert/strict");

const url = new URL(process.argv[2]);
assert.equal(url.hostname, "127.0.0.1");
assert.equal(process.argv[3], "--disposable");
const compose = (...args) => execFileSync("docker", ["compose", ...args], {encoding: "utf8"});
const config = JSON.parse(compose("config", "--format", "json")).services.app;
assert.equal(config.environment.MODEL_PROVIDER, "local");
assert.equal(config.environment.TICKET_PROVIDER, "mock");
assert.equal(config.ports[0].published.toString(), url.port);
function create(id, ...args) {
  return compose("run", "--rm", "-T", "--no-deps", "-e","DISPOSABLE=yes","migrate", "python", "-m", "tests.fixture_account",
                 "create", id, ...args).trim().split(/\s+/).pop();
}

(async () => {
  const errors = [];
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH});
  try {
    const page = await browser.newPage({viewport: {width: 375, height: 740}});
    page.setDefaultTimeout(6000);
    page.on("pageerror", error => errors.push(error.message));
    page.on("dialog", dialog => dialog.accept());
    await page.goto(url.href);
    assert.match(await page.evaluate(fs.readFileSync("tests/browser_ui.js", "utf8")), /^PASS/);
    await page.reload();
    const manager = create("E811");
    const employee = create("E812", "--manager", "E811");
    async function signIn(key) {
      await page.fill("#staff-key", key);
      await page.click("#staff-login");
      await page.waitForSelector(".metrics");
      assert.equal(await page.evaluate(() => document.body.scrollWidth), 375);
    }
    async function signOut() {
      await page.click("#logout");
      await page.waitForFunction(() => !document.getElementById("staff-login").disabled);
      assert.equal(await page.innerText("#ledger"), "");
    }
    await signIn(employee);
    const first = page.getByLabel("First day");
    const day = new Date(await first.getAttribute("min") + "T00:00:00Z");
    while ([0, 6].includes(day.getUTCDay())) day.setUTCDate(day.getUTCDate() + 1);
    const date = day.toISOString().slice(0, 10);
    if (date <= await first.getAttribute("max")) {
      await page.fill("#question", "Request leave on " + date);
      await page.click("#ask");
      await page.getByRole("button", {name: "Review dates"}).click();
      assert.equal(await first.inputValue(), date);
      assert.equal(await page.getByLabel("Last day").inputValue(), date);
      // Lose the reply after the server commits, then recover without replay.
      let submits = 0;
      await page.route("**/staff", async route => {
        if (route.request().postDataJSON().action !== "submit") return route.continue();
        submits++;
        const response = await route.fetch();
        assert.equal(response.status(), 200);
        await route.abort();
      });
      await page.getByRole("button", {name: "Request leave"}).click();
      await page.getByText(/Connection interrupted/).waitFor();
      assert.equal(await page.locator(".dates").count(), 0);
      await page.click("#refresh");
      await page.waitForSelector(".metrics");
      await page.click("#requests summary");
      assert.equal(submits, 1);
      await page.getByText("Withdraw", {exact:true}).waitFor();
      await signOut();
      await signIn(manager);
      await page.getByText("Approve", {exact:true}).click();
      await page.locator("#request-list").getByText(/approved/).waitFor();
      await signOut();
      await signIn(employee);
      assert.equal(await page.locator(".metrics strong").first().innerText(), "19");
      await page.fill("#question", "What is my leave balance?");
      await page.click("#ask");
      await page.getByText(/You have 19 days/).waitFor();
      console.log("Browser submission, approval and updated balance passed");
    }
    await signOut();
    assert.deepEqual(errors, []);
    console.log("Browser regression, mobile width and staff sign-out passed");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
