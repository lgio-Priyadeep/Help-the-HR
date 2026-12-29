// New staff accounts, one browser context per person. Only run on disposable projects.
const {chromium}=require("playwright-core");
const assert=require("node:assert/strict");
const {execFileSync}=require("node:child_process");
const url=new URL(process.argv[2]);
assert.equal(url.hostname,"127.0.0.1");
assert.equal(process.argv[3],"--disposable");
const compose=(...args)=>execFileSync("docker",["compose",...args],{encoding:"utf8"});
const service=JSON.parse(compose("config","--format","json")).services.app;
assert.equal(service.ports[0].published.toString(),url.port);
assert.equal(service.environment.MODEL_PROVIDER,"local");
assert.equal(service.environment.TICKET_PROVIDER,"mock");
(async()=>{
 const browser=await chromium.launch();
 const errors=[];
 try {
  async function login(id,...args){
    const key=compose("run","--rm","-T","--no-deps","-e","DISPOSABLE=yes","migrate","python","-m","tests.fixture_account","create",id,...args).trim().split(/\s+/).pop();
    const p=await browser.newPage({viewport:{width:375,height:740}});
    p.setDefaultTimeout(9000);
    p.on("pageerror",e=>errors.push(e.message));
    p.on("dialog",d=>d.accept());
    await p.goto(url.href);
    await p.fill("#staff-key",key);
    await p.click("#staff-login");
    await p.locator("#ledger .metrics").first().waitFor();
    return p;
  }
  const manager=await login("E862"), staff=await login("E863","--manager","E862"), hr=await login("E861","--hr");
  const click=(p,name)=>p.getByRole("button",{name,exact:true}).click();
  async function save(p,name){
    const reply=p.waitForResponse(r=>r.url().endsWith("/staff") && r.request().postDataJSON().action==="dashboard");
    await click(p,name);
    await reply;
    await p.locator("#staff-message:has-text('Saved.')").waitFor();
  }
  await hr.click("#rules summary");
  await hr.selectOption("#rule-person","E863");
  await hr.selectOption("#rule-type","sick");
  await hr.getByLabel("Allocation in days",{exact:true}).fill("2.5");
  await save(hr,"Review settings");
  async function ask(text){
    await staff.fill("#question",text);
    const reply=staff.waitForResponse(r=>r.url().endsWith("/ask"));
    await staff.click("#ask");
    return (await reply).json();
  }
  assert.match((await ask("My sick leave balance")).text,/2.5 available/);
  assert.ok(["blocked","clarify"].includes((await ask("My sick leave balance and E862's leave")).status));
  const iso=await staff.getByLabel("First day").getAttribute("min");
  const day=new Date(iso+"T00:00:00Z");
  while([0,6].includes(day.getUTCDay())) day.setUTCDate(day.getUTCDate()+1);
  const when=day.toISOString().slice(0,10);
  if(when.slice(0,4)===iso.slice(0,4)){
    const plan=await ask("Can I take sick leave on "+when+" AM?");
    assert.match(plan.text,/0.5 working/);
    assert.match((await ask("Make it PM")).text,/PM/);
    await click(staff,"Review dates");
    assert.equal(await staff.inputValue("#leave-type"),"sick");
    assert.equal(await staff.inputValue("#from-new"),"PM");
    await save(staff,"Request leave");
    await click(manager,"Refresh");
    await save(manager,"Approve");
    assert.match((await ask("My sick leave balance")).text,/2 available/);
    await staff.click("#leave-events summary");
    await click(staff,"Search history");
    await staff.locator("#leave-events article").filter({hasText:"approve"}).first().waitFor();
  }
  for(const p of [hr,staff,manager]) assert.equal(await p.evaluate(()=>document.body.scrollWidth),375);
  assert.deepEqual(errors,[]);
  console.log("PASS staff HR allocation, privacy, typed planning, review, approval and history",when);
 } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
