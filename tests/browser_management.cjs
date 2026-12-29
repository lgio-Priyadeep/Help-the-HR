// Run on a disposable local Compose project with playwright-core and Chromium installed.
const {chromium} = require("playwright-core");
const {execFileSync} = require("node:child_process");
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
    const hr = create("E831", "--hr");
    const manager = create("E832");
    const employee = create("E833", "--manager", "E832");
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
      assert.equal(await page.innerText("#management"), "");
    }
    const click = name => page.getByRole("button", {name, exact:true}).click();
    const open = id => page.click("#" + id + " summary");
    const saved = () => page.locator("#staff-message:has-text('Saved.')").waitFor();
    async function csv() {
      const download = page.waitForEvent("download");
      await click("Download CSV");
      const file = await download;
      let text = "";
      for await (const part of await file.createReadStream()) text += part;
      await file.delete();
      return text.trim().split(/\r?\n/);
    }
    await signIn(employee);
    assert.equal(await page.locator("#directory,#report,#queue").count(), 0);
    const first = page.getByLabel("First day");
    const day = new Date(await first.getAttribute("min") + "T00:00:00Z");
    while ([0, 6].includes(day.getUTCDay())) day.setUTCDate(day.getUTCDate() + 1);
    const date = day.toISOString().slice(0, 10);
    const available = date <= await first.getAttribute("max");
    if (available) {
      await first.fill(date);
      await page.getByLabel("Last day").fill(date);
      await click("Request leave");
      await saved();
    }
    await page.fill("#question", "How do I connect to the company VPN?");
    await page.click("#ask");
    await click("Review ticket");
    await click("Create ticket");
    await page.locator("#ticket:has-text('MOCK-')").waitFor();
    await signOut();
    await signIn(manager);
    await open("report");
    const limited = await csv();
    assert.equal(limited.length, 2);
    assert(!limited[0].includes("allocated_days"));
    assert.match(limited[1], /^\d{4},E833,/);
    if (available) {
      await open("calendar");
      await page.selectOption("#month", date.slice(0,7));
      await page.locator("#calendar .pending").waitFor();
      await click("Approve");
      await page.locator("#calendar .approved").waitFor();
    }
    await signOut();
    await signIn(hr);
    await open("directory");
    await page.selectOption("#person", "E833");
    await page.locator("#directory input").fill("24");
    // Commit once, lose the response, then recover from the stored record.
    let edits = 0;
    await page.route("**/staff", async route => {
      if (route.request().postDataJSON().action !== "edit") return route.continue();
      edits++;
      const result = await route.fetch();
      assert.equal(result.status(), 200);
      await route.abort();
    });
    await click("Save changes");
    await page.getByText(/Connection interrupted/).waitFor();
    assert.equal(await page.locator("#management article").count(), 0);
    await page.click("#refresh");
    await open("directory");
    await page.selectOption("#person", "E833");
    assert.equal(await page.locator("#directory input").inputValue(), "24");
    assert.equal(edits, 1);
    await open("report");
    const rows = await csv();
    assert(rows[0].includes("allocated_days"));
    assert(rows.some(r => r.includes(",E833,") && r.endsWith(",E832,24," + Number(available))));
    await open("queue");
    const item = page.locator("#queue article").filter({hasText:"E833"});
    await item.getByText("Start work").click();
    await item.getByText("Resolve ticket").click();
    await item.waitFor({state:"detached"});
    await open("audit");
    assert.equal(await page.locator("#audit article").filter({hasText:"E833"}).count(), 3);
    assert.equal(await page.evaluate(() => document.body.scrollWidth), 375);
    await signOut();
    await signIn(employee);
    assert.equal(await page.locator("#ledger strong").first().innerText(), available ? "23" : "24");
    await open("inbox");
    await page.locator("#inbox article").filter({hasText:"resolved"}).getByText("Mark as read").click();
    await saved();
    await signOut();
    await signIn(employee);
    await open("inbox");
    assert.equal(await page.locator("#inbox article").filter({hasText:"resolved"}).locator("button").count(), 0);
    await signOut();
    assert.deepEqual(errors, []);
    console.log("Mobile calendar, scoped CSVs, lost HR reply, audit, tickets, inbox and sign-out passed");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
