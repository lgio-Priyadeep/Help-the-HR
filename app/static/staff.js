// A staff login is bound to this page. Never store a key or dashboard in browser storage.
const byId = id => document.getElementById(id);
const staff = byId("staff");
const keyField = byId("staff-key");
const staffLogin = byId("staff-login");
const logout = byId("logout");
const ledger = byId("ledger");
const requests = byId("requests");
const list = byId("request-list");
const recent = byId("past-tickets");
const ticketList = byId("ticket-list");
const message = byId("staff-message");
let staffTab = "";
let staffActor = "";
let revision = 0;

function tabHeaders() {
  return staffTab ? {"X-Staff-Tab": staffTab} : {};
}

function staffSession(employee, tab) {
  revision++;
  staffTab = tab;
  staffActor = employee;
  resetWorkplace();
  resetAttendance();
  staff.removeAttribute("aria-busy");
  byId("refresh").disabled = false;
  logout.hidden = !employee;
  staff.hidden = !tab || employee === "sample";
  byId("onboarding").hidden = Boolean(employee);
  byId("practice").hidden = employee !== "sample";
  resetPractice();
  recent.open = requests.open = false;
  keyField.value = "";
  byId("access-error").textContent = "";
  for (const panel of [message, ledger, list, ticketList, byId("management")]) panel.replaceChildren();
  if (tab && employee !== "sample") updateDesk();
}

async function staffPost(path, body) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  const tab = staffTab;
  try {
    const response = await fetch(path, {
      method: "POST", cache: "no-store", signal: controller.signal,
      headers: {...tabHeaders(), "Content-Type": "application/json", "X-Staff-Action": "1"},
      body: JSON.stringify(body)
    });
    if (response.status === 401 && tab && tab === staffTab) setAccount(null);
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data.detail || "Service unavailable.");
      error.status = response.status;
      error.input = response.status === 422;
      throw error;
    }
    return {data, headers: response.headers};
  } catch (error) {
    if (error instanceof TypeError || error.name === "AbortError" || error instanceof SyntaxError) {
      throw new Error("Connection interrupted. Refresh your records before retrying.");
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

staffLogin.onclick = async () => {
  const key = keyField.value.trim();
  const error = byId("access-error");
  if (!/^[\w-]{43}$/.test(key)) {
    error.textContent = "Enter the 43-character key issued by your operator.";
    keyField.focus();
    return;
  }
  staffLogin.disabled = login.disabled = true;
  keyField.value = "";
  error.textContent = "Signing in…";
  try {
    const {data, headers} = await staffPost("/staff/login", {key});
    voiceNote.hidden = headers.get("X-Voice-Available") !== "0";
    setAccount(data.employee_id, headers.get("X-Staff-Tab"));
  } catch (e) {
    error.textContent = e.message;
  } finally {
    staffLogin.disabled = login.disabled = false;
  }
};
keyField.onkeydown = event => {
  if (event.key === "Enter") staffLogin.click();
};
logout.onclick = async () => {
  const done = staffPost("/logout", {});
  setAccount(null);
  output.textContent = "Signing out…";
  login.disabled = staffLogin.disabled = true;
  try {
    await done;
    output.textContent = "Signed out.";
  } catch {
    output.textContent = "Local view cleared. Server sign-out could not be confirmed.";
  } finally {
    login.disabled = staffLogin.disabled = false;
  }
};

function add(parent, tag, text, className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  parent.append(node);
  return node;
}

function showLedger(data) {
  ledger.replaceChildren();
  list.replaceChildren();
  const {today, remaining, manager, reserved} = data;
  if (remaining == null) {
    add(ledger, "p", "No allocation for this year. Contact your operator.");
  } else {
    const metrics = add(ledger, "div", "", "metrics");
    for (const [value, label] of [[remaining, "Balance"], [reserved, "Pending"], [remaining - reserved, "Available to request"]]) {
      const metric = add(metrics, "div", "");
      add(metric, "strong", String(value));
      add(metric, "span", label + " · days");
    }
  }
  if (data.pending_setup) { add(ledger,"p","Annual setup pending. Contact your operator."); return; }
  const types = ["annual","earned","casual","sick","unpaid"];
  const balances = add(ledger,"div","","metrics");
  for (const type of types) {
    const wallet = data.wallets[type];
    const card = add(balances,"div","");
    const carry = type === "annual" ? data.wallets.carry : null;
    const free = wallet.free + (carry?.free || 0);
    add(card,"strong",type === "unpaid" ? wallet.spent/2 + " used" :
      wallet.missing ? "Unassigned" : Math.floor(free)/2 + " available");
    add(card,"span",type + " · " + (wallet.held + (carry?.held || 0))/2 + " pending");
  }
  if (data.wallets.carry.expires)
    add(ledger,"p",data.wallets.carry.free/2 + " carry days available through " + data.wallets.carry.expires);
  add(ledger,"p","Dates use UTC. Earned leave has a separate allocation. Review charged halves before sending.","source");
  function form(parent,item) {
    const row = add(parent,"div","","dates");
    const options = [["AM","AM"],["PM","PM"]];
    const category = item ? null : choice(row,"Leave type","leave-type",types.map(k=>[k,k]),"annual");
    function field(label) {
      const input = add(add(row,"label",label),"input","");
      input.type="date";
      input.required=true;
      input.min=today;
      input.max=today.slice(0,4)+"-12-31";
      return input;
    }
    const start=field("First day"), end=field("Last day");
    const first=choice(row,"From","from-"+(item?.id || "new"),options,"AM");
    const last=choice(row,"Through","to-"+(item?.id || "new"),options,"PM");
    start.onchange=()=>{
      end.min=start.value || today;
      if(end.value<start.value) end.value=start.value;
    };
    button(row,item?"Propose new dates":"Request leave",()=>{
      if(!start.reportValidity() || !end.reportValidity()) return;
      updateDesk({manager,starts:start.value,ends:end.value,first:first.value,last:last.value,
        ...(item ? {action:"reschedule",id:item.id,revision:item.revision} :
                   {action:"submit",id:crypto.randomUUID(),category:category.value})});
    });
  }
  if(manager) form(ledger);
  else add(ledger,"p","No approving manager assigned. You can still review direct reports.","source");
  let waiting = 0;
  for (const item of data.requests) {
    const mine = item.employee_id === staffActor;
    const card = add(list, "article", "");
    const label = item.employee_id + " · " + item.starts + " to " + item.ends;
    add(card, "strong", label);
    add(card, "p", item.days + (item.days === 1 ? " day" : " days") + " · " + item.state + " · Manager " + item.manager);
    add(card, "p", "Submitted " + new Date(item.created).toLocaleString() +
      (item.decided ? " · Updated " + new Date(item.decided).toLocaleString() : ""), "source");
    add(card,"p",item.category+" · "+item.kind+" · "+item.slots.join(", "),"source");
    if (item.original && item.state==="pending")
      add(card,"p","Still approved · "+item.original.slots.join(", "));
    if (mine && manager && (item.state==="pending" || item.state==="approved") &&
        (!item.original || item.original.starts>today)) {
      const move=add(card,"details","");
      add(move,"summary","Reschedule");
      form(move,item);
      if(item.state==="approved") button(card,"Request cancellation",()=>updateDesk({
        action:"cancel",manager,id:item.id,revision:item.revision}),true);
    }
    if (item.state !== "pending") continue;
    if (!mine) waiting++;
    for (const action of mine ? ["Withdraw"] : ["Approve", "Decline"]) {
      button(card, action, () => {
        updateDesk({action: action.toLowerCase(), id: item.id, revision:item.revision});
      }, action !== "Approve");
    }
  }
  if (!list.childElementCount) add(list, "p", "No requests this year.");
  requests.querySelector("summary").textContent = "Requests and decisions" + (waiting ? " · " + waiting + " awaiting your review" : "");
  if (waiting) requests.open = true;
}

async function updateDesk(change) {
  if (!staffTab) return;
  const current = ++revision;
  staff.setAttribute("aria-busy", "true");
  staff.querySelectorAll("input,button,select").forEach(el => el.disabled = true);
  message.textContent = change ? "Saving…" : "Refreshing…";
  let saved = false;
  try {
    if (change) {
      if(!["read","start","resolve"].includes(change.action)){
        change.operation=crypto.randomUUID();
        const {data:preview}=await staffPost("/staff/preview",change);
        if(current!==revision) return;
        const s=preview.summary, p=s.proposal;
        const lines=[s.action.toUpperCase()+" · "+(s.employee || "Organization")];
        if(p){
          lines.push(s.category+" · "+s.result,"Approvers "+p.route.join(" → "),
            "Charged dates "+(p.slots.join(", ") || "none"),
            "Base "+p.base/2+" days · carry "+p.carry/2+" days");
          if(s.original) lines.push("Current approval "+s.original.slots.join(", "));
        } else {
          lines.push("Effective "+s.effective);
          for(const [k,v] of Object.entries(s.after)) lines.push(k+" · "+(typeof v==="object"?JSON.stringify(v):v));
        }
        if(!confirm(lines.join("\n")+"\nConfirm this change?")){
          message.textContent="No changes saved.";
          return;
        }
        change.review=preview.review;
      }
      await staffPost("/staff", change);
      if (current !== revision) return;
      saved = true;
      if (["submit", "withdraw", "approve", "decline"].includes(change.action)) requests.open = true;
      clearResult();
    }
    const {data} = await staffPost("/staff", {action: "dashboard"});
    if (current !== revision) return;
    showLedger(data);
    showManagement(data);
    if (byId("workplace").open) openWorkplace();
    message.textContent = saved ? "Saved. Your records are up to date." : "";
    if (recent.open) loadHistory();
  } catch (error) {
    if (current !== revision) return;
    message.textContent = (saved ? "Saved. Refresh to reload. " : "") + error.message;
    if (saved || !change || !error.input) {
      if (change && !saved) message.textContent += " Refresh to see the latest records.";
      ledger.replaceChildren();
      byId("management").replaceChildren();
      list.replaceChildren();
    }
  } finally {
    if (current === revision) {
      staff.removeAttribute("aria-busy");
      staff.querySelectorAll("input,button,select").forEach(el => el.disabled = false);
    }
  }
}

async function loadHistory() {
  const current = revision;
  if (!staffTab || !recent.open) return;
  ticketList.textContent = "Loading…";
  try {
    const {data} = await staffPost("/staff", {action: "history"});
    if (current !== revision || !recent.open) return;
    ticketList.textContent = data.length ? "" : "No recent tickets.";
    for (const row of data) {
      const card = add(ticketList, "article", "");
      add(card, "strong", row.title);
      add(card, "p", (row.progress || row.state) + " · " + new Date(row.changed).toLocaleString());
      if (row.item) add(card, "samp", row.item);
      button(card, "Check status", () => {
        recovery.open = true;
        lookup(row.receipt);
        recovery.scrollIntoView({block: "center"});
      }, true);
    }
  } catch (e) {
    if (current === revision) ticketList.textContent = e.message;
  }
}
byId("refresh").onclick = () => updateDesk();
recent.ontoggle = loadHistory;
window.addEventListener("pagehide", () => {
  keyField.value = "";
  if (staffTab) setAccount(null);
});
