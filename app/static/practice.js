const practice = byId("practice");
const stage = byId("workspace-view");
const practiceError = byId("practice-error");
const switcher = byId("switcher");
const roleNames = {employee: "Employee", manager: "Manager", hr: "HR"};
let view;
let busy = false;

function resetPractice() {
  practice.inert = false;
  view = null;
  busy = false;
  practiceError.textContent = "";
  stage.replaceChildren();
  switcher.replaceChildren();
}

async function enterPractice(role) {
  if (login.disabled || !form.hidden) return;
  login.disabled = staffLogin.disabled = true;
  const error = byId("access-error");
  error.textContent = "Starting practice…";
  try {
    const {data, headers} = await staffPost("/practice/login", {role});
    voiceNote.hidden = headers.get("X-Voice-Available") !== "0";
    setAccount(data.employee_id, headers.get("X-Staff-Tab"));
    drawPractice(data.view);
    window.scrollTo(0, 0);
  } catch (e) {
    error.textContent = e.message;
  } finally {
    login.disabled = staffLogin.disabled = false;
  }
}

async function act(action, fields = {}) {
  if (!view || busy) return;
  const tab = staffTab;
  busy = true;
  practiceError.textContent = "";
  clearResult();
  question.value = "";
  practice.inert = true;
  try {
    const {data} = await staffPost("/practice", {action, revision: view.revision, role: view.role, ...fields});
    if (tab !== staffTab) return;
    clearResult();
    drawPractice(data);
  } catch (e) {
    if (tab !== staffTab) return;
    practiceError.textContent = e.message + " Refresh to check the latest state.";
  } finally {
    if (tab === staffTab) busy = practice.inert = false;
  }
}

function reviewDates(source) {
  if (!staffTab) return;
  const fields = document.querySelectorAll(view ? "#practice .dates input" : "#ledger .dates input");
  if (fields.length !== 2) {
    nextStep.textContent = "Refresh your dashboard to check these dates.";
    return;
  }
  const [start, end] = fields;
  if (!view) {
    byId("leave-type").value=source.category || "annual";
    byId("from-new").value=source.first || "AM";
    byId("to-new").value=source.last || "PM";
  }
  start.value = source.starts;
  start.dispatchEvent(new Event("change"));
  end.value = source.ends;
  start.scrollIntoView({block: "center"});
  start.focus();
}

function askExample(text) {
  question.value = text;
  question.setCustomValidity("");
  form.requestSubmit();
  form.scrollIntoView({block: "start"});
}

function drawPractice(data) {
  view = data;
  account.textContent = data.name;
  switcher.replaceChildren();
  for (const [role, title] of Object.entries(roleNames)) {
    const control = button(switcher, title, () => act("switch", {role}), data.role !== role);
    control.setAttribute("aria-pressed", String(data.role === role));
  }
  stage.replaceChildren();
  const pending = data.waiting;
  const employee = data.role === "employee";
  const manager = data.role === "manager";
  const card = add(stage, "div", "", "lesson");
  add(card, "small", data.name + " · " + data.job);
  function promptStep(title, hint, label, callback) {
    add(card, "h2", title);
    add(card, "p", hint);
    if (label) button(card, label, callback);
  }
  if (data.resolved && data.approved) {
    promptStep("Walkthrough complete", "Approved leave is reflected in Mira’s balance and her support ticket is resolved. Try a two-part policy question.", "Ask about pay", () => askExample("When is payday and how do I download my payslip?"));
  } else if (!data.approved && (!data.submitted || (employee && !pending) || (manager && !pending))) {
    promptStep("1 of 4 · Plan time off", "Ask the assistant for a date, then review the dates and confirm the request as Mira.",
      employee ? "Plan a day off" : "Switch to employee", () => employee ? askExample("Request leave on " + data.suggested) : act("switch", {role:"employee"}));
  } else if (!data.approved) {
    promptStep("2 of 4 · Review the request", "As Jon, check the dates in Team requests and approve Mira’s request.",
      manager ? null : "Switch to manager", () => act("switch", {role:"manager"}));
  } else if (!data.opened) {
    promptStep("3 of 4 · Request equipment", "Check Mira’s updated balance, then open a local support ticket for a second monitor.",
      employee ? null : "Switch to employee", () => act("switch", {role:"employee"}));
  } else {
    promptStep("4 of 4 · Resolve the ticket", "As Ava, start work on the open monitor request and mark it resolved.",
      data.role === "hr" ? null : "Switch to HR", () => act("switch", {role:"hr"}));
  }
  if (employee) {
    const metrics = add(stage, "div", "", "metrics");
    for (const [value, label] of [[data.remaining,"Balance"], [data.reserved,"Pending"], [data.remaining-data.reserved,"Available"]]) {
      const metric = add(metrics, "div", "");
      add(metric, "strong", String(value));
      add(metric, "span", label + " · days");
    }
    add(stage, "p", "Practice calendar · Next 90 days, weekdays only · UTC", "source");
    const row = add(stage, "div", "", "dates");
    function field(label) {
      const input = add(add(row, "label", label), "input", "");
      input.type = "date";
      input.min = data.today;
      input.max = new Date(Date.parse(data.today) + 90 * 86400000).toISOString().slice(0, 10);
      input.required = true;
      input.value = data.suggested;
      return input;
    }
    const from = field("First day");
    const to = field("Last day");
    from.onchange = () => {
      to.min = from.value || data.today;
      if (to.value < from.value) to.value = from.value;
    };
    button(row, "Request leave", () => {
      if (!from.reportValidity() || !to.reportValidity()) return;
      if (confirm("Send " + from.value + " through " + to.value + " to Jon for approval?")) {
        act("submit", {starts:from.value, ends:to.value});
      }
    });
  }
  if (employee || manager) {
    add(stage, "h3", manager ? "Team requests" : "My requests");
    if (!data.requests.length) add(stage, "p", "Your confirmed requests will appear here.", "source");
    for (const item of [...data.requests].reverse()) {
      const row = add(stage, "article", "");
      add(row, "strong", item.name + " · " + item.state);
      add(row, "p", item.starts + " – " + item.ends + " · " + item.days + (item.days === 1 ? " day" : " days"));
      if (item.state === "pending") {
        for (const label of employee ? ["Withdraw"] : ["Approve","Decline"]) {
          button(row, label, () => {
            if (confirm(label + " " + item.name + "’s request for " + item.starts + " to " + item.ends + "?")) {
              act(label.toLowerCase(), {id:item.id});
            }
          }, label !== "Approve");
        }
      }
    }
  }
  if (!manager) {
    add(stage, "h3", employee ? "My support tickets" : "Support queue");
    if (employee && data.issues.every(i => i.state === "resolved")) {
      button(stage, "Request a second monitor", () => {
        if (confirm("Create a practice ticket for HR to review a second monitor request?")) act("open");
      });
    }
    for (const item of [...data.issues].reverse()) {
      const row = add(stage, "article", "");
      add(row, "strong", item.title);
      add(row, "p", [item.id, item.name, item.state].join(" · "), "source");
      if (!employee && item.state !== "resolved") {
        const label = item.state === "open" ? "Start work" : "Resolve ticket";
        button(row, label, () => {
          if (confirm(label + " · " + item.id + "?")) act(item.state === "open" ? "start" : "resolve", {id:item.id});
        });
      }
    }
  }
  add(stage, "p", "Practice only. Signing out or reloading ends the walkthrough.", "source");
}

byId("begin").onclick = () => enterPractice("employee");
byId("sync").onclick = () => act("view");
for (const role of document.querySelectorAll("[data-role]")) role.onclick = () => enterPractice(role.dataset.role);

async function diagnose() {
  const panel = byId("checks");
  const run = byId("recheck");
  if (run.disabled) return;
  run.disabled = true;
  panel.textContent = "Checking services…";
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    const get = path => fetch(path, {signal:controller.signal, cache:"no-store"}).then(r => r.json());
    const [setup, health] = await Promise.all([get("/setup"),get("/health")]);
    panel.replaceChildren();
    add(panel, "strong", health.status === "ready" ? "Services ready" : (health.detail || "Check the running services"));
    add(panel, "p", setup.policies + " policies · " + setup.provider + " answers · " + setup.tickets + " tickets");
    add(panel, "p", (setup.voice ? "Speech installed" : "Speech optional · type questions without Whisper") +
      (setup.staff ? " · Staff accounts enabled" : " · Staff accounts disabled"));
    if (health.status !== "ready") add(panel, "p", "Restart with start.py, then check again.");
  } catch {
    panel.textContent = "No response. Check that Docker is running and restart with start.py.";
  } finally {
    run.disabled = false;
    clearTimeout(timeout);
  }
}
byId("diagnostics").ontoggle = () => { if (byId("diagnostics").open) diagnose(); };
byId("recheck").onclick = diagnose;
