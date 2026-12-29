const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { randomUUID } = require("node:crypto");

const url = new URL(process.argv[2]);
assert.equal(url.hostname, "127.0.0.1");
assert.equal(process.argv[3], "--disposable");
const compose = (...args) => execFileSync("docker", ["compose", ...args], {encoding:"utf8"}).trim();
assert.equal(compose("port", "app", "8000"), url.host);
const sql = query => compose("exec","-T","db","psql","-U","postgres","-d","helpdesk","-XqAt",
  "-v","ON_ERROR_STOP=1","-c",query);
assert.equal(sql("SELECT count(*) FROM attendance_fixture"), "1");
const clock = value => sql("UPDATE attendance_fixture SET instant='"+value+"+00'");
const create = (...args) => compose("run","--rm","-T","--no-deps","-e","DISPOSABLE=yes","migrate",
  "python","-m","tests.fixture_account","create",...args).split(/\s+/).pop();
const mon = "2030-01-07", tue = "2030-01-08", wed = "2030-01-09";
const panel = page => page.locator("#attendance-panel");
const button = (page, name) => panel(page).getByRole("button",{name:name.replace("E923 ", "E923 · "), exact:true});
const header = page => panel(page).getByRole("status");

async function login(browser, key) {
  const page = await browser.newPage({viewport:{width:375,height:780}});
  page.setDefaultTimeout(12000);
  await page.goto(url.href);
  await page.fill("#staff-key",key);
  await page.click("#staff-login");
  await page.waitForSelector("#ledger .metrics");
  await page.click("#attendance summary");
  await button(page,"Show attendance").waitFor();
  return page;
}

async function range(page, employee) {
  const area = panel(page);
  await area.locator("select").selectOption(employee);
  await area.locator("input").first().fill(mon);
  await area.locator("input").last().fill(wed);
  await button(page,"Show attendance").click();
  await header(page).filter({hasText:"worked halves"}).waitFor();
}

async function edit(page, name, cancel=false) {
  await button(page,name).click();
  await button(page,"Confirm").waitFor();
  assert(await button(page,"Confirm").evaluate(el=>el===document.activeElement));
  if (cancel) await button(page,"Cancel").click();
  else await page.keyboard.press("Enter");
  await button(page,"Confirm").waitFor({state:"hidden"});
  await header(page).filter({hasText:/worked halves|Pending reviews/}).waitFor();
}

async function send(page, payload, expected=200) {
  const status = await page.evaluate(async ({payload})=>{
    const headers = {"Content-Type":"application/json","X-Staff-Action":"1","X-Staff-Tab":staffTab};
    const post = (path, data) => fetch(path,{method:"POST",headers,body:JSON.stringify(data)});
    const preview = await post("/staff/preview",payload);
    if (!preview.ok) return preview.status;
    const result = await post("/staff",{...payload,review:(await preview.json()).review});
    return result.status;
  }, {payload});
  assert.equal(status,expected);
}

async function run() {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || undefined});
  try {
    clock(mon+" 09:00:00");
    const hrKey = create("E920","--hr");
    const firstKey = create("E921");
    const secondKey = create("E922");
    const employeeKey = create("E923","--manager","E921");
    sql("UPDATE life_person SET activated=public.attendance_clock(),start_day='2030-01-07' WHERE employee_id='E923'");
    clock(tue+" 09:00:00");
    const hr = await login(browser,hrKey);
    const employee = await login(browser,employeeKey);
    const first = await login(browser,firstKey);
    await range(employee,"E923");
    const work = "Submit work E923 "+mon+" PM";
    await edit(employee,work,true);
    assert.equal(sql("SELECT count(*) FROM attendance_event WHERE subject='E923'"),"0");
    await edit(employee,work);
    await button(first,"Pending reviews").click();
    await button(first,"Approve E923 "+mon+" PM").click();
    await button(first,"Confirm").waitFor();
    await send(hr,{action:"lifecycle",command:"transfer",operation:randomUUID(),
      fields:{employee:"E923",manager:"E922",department:"OPS",designation:"OPS"}});
    await button(first,"Confirm").click();
    await first.locator("#staff-key").waitFor();
    const second = await login(browser,secondKey);
    await button(second,"Pending reviews").click();
    await edit(second,"Approve E923 "+mon+" PM");
    const id = randomUUID();
    await send(employee,{action:"submit",operation:randomUUID(),id,manager:"E922",starts:tue,ends:tue,
      first:"AM",last:"AM",category:"annual"});
    clock(tue+" 12:00:00");
    await range(employee,"E923");
    await edit(employee,"Submit work E923 "+tue+" AM");
    await button(second,"Pending reviews").click();
    await button(second,"Approve E923 "+tue+" AM").click();
    await button(second,"Confirm").waitFor();
    await send(second,{action:"approve",id,revision:1,operation:randomUUID()});
    await button(second,"Confirm").click();
    await button(second,"Reject E923 "+tue+" AM").waitFor();
    await edit(second,"Reject E923 "+tue+" AM");
    await range(employee,"E923");
    await edit(employee,"Request removal E923 "+mon+" PM");
    await range(second,"E923");
    clock(wed+" 10:00:00");
    await send(hr,{action:"lifecycle",command:"disable",operation:randomUUID(),
      fields:{employee:"E923",reason:"departure"}});
    await button(second,"Show attendance").click();
    await header(second).filter({hasText:"Record unavailable"}).waitFor();
    const remainingSubjects = panel(second).getByRole("combobox",{name:"Attendance employee"});
    await remainingSubjects.waitFor();
    assert.equal(await remainingSubjects.locator("option[value=E923]").count(),0);
    await button(second,"Show attendance").click();
    await header(second).filter({hasText:"worked halves"}).waitFor();
    await button(hr,"Pending reviews").click();
    await button(hr,"Next page").click();
    await edit(hr,"Approve E923 "+mon+" PM");
    await range(hr,"E923");
    await header(hr).filter({hasText:"0 worked halves"}).waitFor();
    assert.equal(sql("SELECT count(*) FROM attendance_event WHERE subject='E923'"),"6");
    assert.equal(await panel(hr).getByText("Leave",{exact:true}).count(),1);
    assert.equal(await panel(hr).getByText(/2030-01-09 AM/).count(),0);
    assert(await hr.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    let release, received;
    const wait = new Promise(resolve=>{release=resolve;});
    const ready = new Promise(resolve=>{received=resolve;});
    await hr.route("**/staff", async route=>{
      const body = route.request().postDataJSON();
      if (body.action==="attendance_view" && body.subject==="E923") {
        const old = await route.fetch();
        received();
        await wait;
        await route.fulfill({response:old});
      } else await route.continue();
    });
    await button(hr,"Show attendance").click();
    await ready;
    await panel(hr).locator("select").selectOption("E920");
    await header(hr).filter({hasText:"worked halves"}).waitFor();
    const delivered = hr.waitForResponse(r=>r.url().endsWith("/staff") && r.request().postDataJSON().subject==="E923");
    release();
    await delivered;
    assert.equal(await panel(hr).getByText(/E923 ·/).count(),0);
    await hr.click("#logout");
    await hr.locator("#staff-key").waitFor();
    assert.equal(await panel(hr).innerText(),"");
    console.log("PASS browser journey, cancellation, keyboard, transfer, leave race, departure and logout");
  } finally {
    await browser.close();
  }
}

run().catch(error=>{console.error(error.message);process.exitCode=1;});
