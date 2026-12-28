// No staff provisioning. All writes target one session of the practice workspace.
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");
const url = new URL(process.argv[2]);
assert.equal(url.hostname, "127.0.0.1");
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  const page = await browser.newPage({viewport:{width:375,height:810}});
  const errors = [];
  page.setDefaultTimeout(6000);
  page.on("pageerror", e => errors.push(e.message));
  page.on("request", r => {
    if (["/staff","/tickets","/login"].includes(new URL(r.url()).pathname)) errors.push(r.url());
  });
  let accept = true;
  page.on("dialog", d => accept ? d.accept() : d.dismiss());
  const click = name => page.getByRole("button", {name, exact:true}).click();
  const check = async selector => page.locator(selector).first().waitFor();
  const narrow = async () => assert.equal(await page.evaluate(() => document.body.scrollWidth),375);
  try {
    await page.goto(url.href);
    await narrow();
    await page.click("#diagnostics summary");
    await check("#checks:has-text('Services ready')");
    await page.click("#begin");
    await check(".lesson:has-text('Plan time off')");
    await narrow();
    await click("Plan a day off");
    await click("Review dates");
    accept = false;
    await click("Request leave");
    assert.equal(await page.locator("#practice article:has-text('pending')").count(), 0);
    accept = true;
    await click("Request leave");
    await click("Switch to manager");
    await click("Approve");
    await click("Switch to employee");
    await check(".metrics strong:has-text('11')");
    await click("Request a second monitor");
    await click("Switch to HR");
    await click("Start work");
    await click("Resolve ticket");
    await check(".lesson:has-text('Walkthrough complete')");
    await click("Ask about pay");
    await check("[role=status] a:nth-of-type(2)");
    await narrow();
    await page.fill("#question","How do I submit an expense claim?");
    await page.click("#ask");
    await check("[role=status]:has-text('30 days')");
    await page.fill("#question","Who approves it?");
    await page.click("#ask");
    await check("[role=status]:has-text('Your manager reviews')");
    await page.click("#library summary");
    await page.fill("#filter","payroll");
    await check("#documents a");
    await page.click("#logout");
    await check("#begin");
    assert.equal(await page.innerText("#workspace-view"),"");
    await page.click("[data-role=employee]");
    await check(".metrics strong:has-text('12')");
    // Hold an employee reply until after the manager view has rendered.
    let unblock;
    const held = new Promise(resolve => { unblock = resolve; });
    let ready;
    const received = new Promise(resolve => { ready = resolve; });
    await page.route("**/ask", async route => {
      const response = await route.fetch();
      ready();
      await held;
      await route.fulfill({response}).catch(() => {});
    }, {times:1});
    await page.fill("#question","What is my leave balance?");
    await page.click("#ask");
    await received;
    await page.click("#switcher button:has-text('Manager')");
    await check("#account:has-text('Jon Bell')");
    unblock();
    await page.waitForFunction(() => !document.querySelector("#ask").disabled);
    assert.equal(await page.innerText("[role=status]"), "");
    await page.click("#logout");
    await check("#begin");
    await page.click("[data-role=hr]");
    await check("#practice button:has-text('Start work')");
    assert.deepEqual(errors, []);
    console.log("Practice roles, cancel, leave, tickets, follow-up, citations, mobile width and clean restart passed");
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode=1; });
