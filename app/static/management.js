// Keep the report and its export bound to the current staff view.
function showManagement(data) {
  const root = byId("management");
  const open = new Set(Array.from(root.querySelectorAll("details[open]"), el => el.id));
  const selected = root.querySelector("#person")?.value;
  const month = root.querySelector("#month")?.value;
  root.replaceChildren();
  const year = Number(data.today.slice(0, 4));
  function panel(id, title) {
    const box = add(root, "details", "");
    box.id = id;
    box.open = open.has(id);
    add(box, "summary", title);
    return box;
  }
  const inbox = panel("inbox", "Notifications · " + data.unread + " unread");
  if (!data.notices.length) add(inbox, "p", "No updates yet. Refresh to check for changes.");
  if (data.notices.length === 50) add(inbox, "p", "Showing 50 updates, unread first.");
  for (const notice of data.notices) {
    const card = add(inbox, "article", "");
    add(card, notice.seen ? "p" : "strong", notice.message);
    add(card, "p", new Date(notice.created).toLocaleString(), "source");
    if (!notice.seen) button(card, "Mark as read", () => updateDesk({action: "read", notice: notice.id}), true);
  }
  drawHistory(panel("leave-events","Leave history"),data);
  if(data.notices.length===50) drawOlder(inbox);
  if (!data.report) return;
  const scope = data.hr ? "HR · All staff" : "Manager · Direct reports";
  const total = key => data.report.reduce((n, item) => n + item[key], 0);
  const summary = add(root, "section", "", "team-overview");
  add(summary, "h3", scope + " · " + year);
  const metrics = add(summary, "div", "", "metrics");
  for (const [value, label] of [[data.report.length, "People"], [total("pending"), "Pending requests"],
                                [total("approved_days"), "Approved days"]]) {
    const metric = add(metrics, "div", "");
    add(metric, "strong", String(value));
    add(metric, "span", label);
  }
  drawCalendar(panel("calendar", "Team calendar"), data, month);
  const report = panel("report", "Annual leave report");
  add(report, "p", "Current reporting lines · " + year + " UTC · Counts include all requests this year.");
  button(report, "Download CSV", () => exportReport(data.report, year, data.hr), true);
  for (const row of data.report) {
    const card = add(report, "article", "");
    add(card, "strong", row.employee_id + " · " + row.approved_days + " approved days · " + row.pending_days + " pending days");
    add(card, "p", ["approved", "pending", "declined", "withdrawn", "expired", "cancelled"].map(k => (row[k]||0) + " " + k).join(" · "));
    if (row.amendment_hold!=null) add(card,"p",row.amendment_hold+" additional days held for changes");
    if (data.hr) add(card, "p", "Manager " + (row.manager || "unassigned") + " · " +
      (row.allocated_days == null ? "No allocation" : row.used_days + " of " + row.allocated_days + " days used"));
  }
  if (!data.hr) return;
  drawRules(panel("rules","Leave settings"),data,year);
  drawEditor(panel("directory", "Manage staff"), data.report, selected, year);
  if (data.queue) {
    const queue = panel("queue", "Local staff tickets · " + data.queue.length + " active");
    if (!data.queue.length) add(queue, "p", "No open or working tickets.");
    for (const item of data.queue) {
      const card = add(queue, "article", "");
      add(card, "strong", item.actor + " · " + item.title);
      add(card, "p", item.progress + " · " + new Date(item.modified).toLocaleString());
      add(card, "p", item.reference, "source");
      const start = item.progress === "open";
      const label = start ? "Start work" : "Resolve ticket";
      button(card, label, () => {
        if (confirm(label + " for " + item.actor + " · " + item.reference + "?")) {
          updateDesk({action: start ? "start" : "resolve", reference: item.reference});
        }
      });
    }
  }
  const audit = panel("audit", "Recent HR changes");
  add(audit, "p", "Latest 30 staff edits and queue actions from this dashboard.");
  for (const event of data.audit) {
    const card = add(audit, "article", "");
    add(card, "strong", event.subject + " · " + event.message);
    add(card, "p", event.actor + " · " + new Date(event.created).toLocaleString(), "source");
  }
}

function choice(parent, label, id, options, initial) {
  const field = add(add(parent, "label", label), "select", "");
  field.id = id;
  for (const [value, title] of options) field.add(new Option(title, value));
  if (options.some(([value]) => value === initial)) field.value = initial;
  return field;
}

function drawCalendar(box, data, selected) {
  const year = data.today.slice(0, 4);
  const months = Array.from({length: 12}, (_, i) => [year + "-" + String(i+1).padStart(2, "0"),
    new Date(Date.UTC(Number(year), i, 1)).toLocaleDateString("en", {month:"long", year:"numeric", timeZone:"UTC"})]);
  const month = choice(box, "Month", "month", months, selected?.startsWith(year) ? selected : data.today.slice(0, 7));
  add(box, "p", "Charged slots in UTC · Pending dates may change.", "source");
  const agenda = add(box, "div", "");
  month.onchange = () => {
    agenda.replaceChildren();
    const day = new Date(month.value + "-01T00:00:00Z");
    while (day.toISOString().startsWith(month.value)) {
      const iso = day.toISOString().slice(0, 10);
      {
        const rows = data.calendar.filter(r => r.slots.some(s=>s.startsWith(iso)));
        if (rows.length) {
          const line = add(agenda, "article", "", "agenda");
          add(line, "strong", day.toLocaleDateString("en", {weekday:"short", day:"numeric", month:"short", timeZone:"UTC"}));
          const people = add(line, "div", "");
          for (const row of rows) add(people, "span", row.employee_id + " · " + row.status+(row.change?" · "+row.change:"")+(row.prior_calendar?" · previous calendar":"")+" · "+row.slots.filter(s=>s.startsWith(iso)).map(s=>s.slice(-2)).join("/"), row.status);
        }
      }
      day.setUTCDate(day.getUTCDate() + 1);
    }
    if (!agenda.childElementCount) add(agenda, "p", "No approved or pending leave this month.");
  };
  month.onchange();
}

function drawEditor(box, rows, selected, year) {
  const others = rows.filter(r => r.employee_id !== staffActor);
  if (!others.length) return add(box, "p", "No other staff accounts. Ask the operator to create an account.");
  const options = items => items.map(r => [r.employee_id, r.employee_id + (r.is_hr ? " · HR" : "")]);
  const target = choice(box, "Staff account", "person", options(others), selected);
  const editor = add(box, "div", "");
  target.onchange = () => {
    editor.replaceChildren();
    const row = others.find(r => r.employee_id === target.value);
    const manager = choice(editor, "Approving manager", "manager",
      [["", "Unassigned"], ...options(rows.filter(r => r !== row))], row.manager || "");
    const days = add(add(editor, "label", year + " allocation in days"), "input", "");
    days.type = "number";
    days.required = true;
    days.min = 0;
    days.step = "any";
    days.max = Math.max(366,row.allocated_days || 0);
    days.value = row.allocated_days ?? "";
    add(editor, "p", (row.used_days ?? 0) + " used · " + row.pending_days + " pending. Settle pending requests before moving staff.", "source");
    button(editor, "Save changes", () => {
      if (!days.reportValidity()) return;
      if (confirm("Update " + row.employee_id + " to " + days.value + " days for " + year +
                  " with manager " + (manager.value || "unassigned") + "?")) {
        updateDesk({action:"edit", employee:row.employee_id, revision:row.revision, year,
          previous:row.allocated_days, manager:manager.value || null, days:Number(days.value)});
      }
    });
  };
  target.onchange();
}

function exportReport(rows, year, hr) {
  const columns = ["employee_id", "approved_days", "pending_days", "approved", "pending", "declined", "withdrawn", "expired", "cancelled"];
  if (hr) columns.push("manager", "allocated_days", "used_days");
  // Only fixed-format employee codes and numeric fields enter the export.
  const lines = [["year", ...columns], ...rows.map(row => [year, ...columns.map(k => row[k] ?? (k==="cancelled"?0:""))])];
  const blob = new Blob([lines.map(row => row.join(",")).join("\r\n") + "\r\n"], {type:"text/csv"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "leave-" + year + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function control(root,label,type="text",value="") {
  const input=add(add(root,"label",label),"input","");
  input.type=type;
  input.value=value;
  return input;
}

function drawOlder(root) {
  let offset=50;
  const more=button(root,"Load older notices",async()=>{
    try {
      const {data}=await staffPost("/staff",{action:"inbox",offset});
      if(!root.isConnected) return;
      for(const n of data.items) {
        const box=add(root,"article",n.message);
        if(!n.seen) button(box,"Mark as read",()=>updateDesk({action:"read",notice:n.id}));
      }
      offset+=50;
      if(data.items.length<50) more.hidden=true;
    } catch(e) { if(root.isConnected) message.textContent=e.message; }
  });
}

function drawHistory(root,data) {
  const employee=data.hr?control(root,"Employee ID") : null;
  const day=control(root,"UTC date","date");
  const kind=control(root,"Event type");
  const output=add(root,"div","");
  async function load(offset) {
    try {
      const result=await staffPost("/staff",{action:"events",offset,subject:employee?.value||null,
        day:day.value||null,kind:kind.value||null});
      if(!root.isConnected) return;
      output.replaceChildren();
      if(!result.data.items.length) add(output,"p","No matching events.");
      for(const row of result.data.items){
        const box=add(output,"article","");
        add(box,"strong",(row.subject||"Organization")+" · "+row.kind);
        add(box,"p",row.created+" · "+(row.actor||"System / import"),"source");
        if(row.case_id) add(box,"p","Request "+row.case_id,"source");
        for(const [k,v] of Object.entries(row.details)) if(v!=null)
          add(box,"p",k+" · "+(typeof v==="object"?JSON.stringify(v):v));
      }
      if(offset) button(output,"Previous",()=>load(offset-50));
      if(result.data.items.length===50) button(output,"Next",()=>load(offset+50));
    } catch(e) { if(root.isConnected) message.textContent=e.message; }
  }
  button(root,"Search history",()=>load(0));
}

function drawRules(root,data,year) {
  const people=data.report.map(r=>[r.employee_id,r.employee_id]);
  const others=people.filter(([id])=>id!==staffActor);
  const form=add(root,"form","");
  const action=choice(form,"Setting","setting",[
    ["allocate","Paid allocation"],["calendar","Working calendar"],["route","Second reviewer"],
    ["delegate","Delegation"],["policy","Next year"]],"allocate");
  const body=add(form,"div","");
  action.onchange=()=>{
    body.replaceChildren();
    const fields={};
    const mode=action.value;
    const employee=mode==="calendar"?null:choice(body,"For","rule-person",
      mode==="policy"?[["","Organization"],...others]:others);
    function amount(k,label,initial=0) {
      const n=control(body,label,"number",initial);
      n.min=0;n.max=366;n.step=0.5;n.required=true;
      fields[k]=()=>Number(n.value)*2;
    }
    if(mode==="allocate") {
      const category=choice(body,"Category","rule-type",["annual","casual","earned","sick"].map(k=>[k,k]));
      fields.category=()=>category.value;
      amount("units","Allocation in days");
      const reason=choice(body,"Reason","rule-reason",["correction","onboarding","entitlement"].map(k=>[k,k]));
      fields.reason=()=>reason.value;
    } else if(mode==="calendar") {
      add(body,"p","Replace the weekly schedule and future exceptions starting tomorrow. Dates use UTC.");
      const calendar=data.calendar_rule;
      const checks=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"].map((day,i)=>{
        const input=control(body,day,"checkbox");
        input.checked=(calendar.weekdays||[0,1,2,3,4]).includes(i);
        return input;
      });
      fields.weekdays=()=>checks.flatMap((v,i)=>v.checked?[i]:[]);
      for(const open of [false,true]) {
        const dates=control(body,(open?"Extra working days":"Holidays")+" · YYYY-MM-DD separated by commas","text",
          Object.entries(calendar.overrides||{}).filter(([d,v])=>d>data.today && v===open).map(([d])=>d).join(", "));
        const prev=fields.overrides;
        fields.overrides=()=>({...prev?.(),...Object.fromEntries(dates.value.split(",").map(x=>x.trim()).filter(Boolean).map(d=>[d,open]))});
      }
    } else if(mode==="policy") {
      fields.year=()=>year+1;
      for(const k of ["annual","casual","earned","sick","cap"]) amount(k,k+" days",k==="annual"?20:k==="cap"?5:0);
      const until=control(body,"Last carry day · MM-DD","text","03-31");
      fields.expiry=()=>until.value;
    } else {
      const k=mode==="route"?"second":"delegate";
      const target=choice(body,k,"rule-target",[["","Remove"],...people]);
      fields[k]=()=>target.value||null;
      if(mode==="delegate") for(const key of ["starts","ends"]){
        const field=control(body,key,"date",data.today);
        fields[key]=()=>field.value;
      }
    }
    const submit=add(body,"button","Review settings");
    submit.type="submit";
    form.onsubmit=e=>{
      e.preventDefault();
      updateDesk({action:mode,...(employee?{employee:employee.value||null}:{}),
        ...Object.fromEntries(Object.entries(fields).map(([k,f])=>[k,f()]))});
    };
  };
  action.onchange();
}
