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
    add(card, "p", ["approved", "pending", "declined", "withdrawn", "expired"].map(k => row[k] + " " + k).join(" · "));
    if (data.hr) add(card, "p", "Manager " + (row.manager || "unassigned") + " · " +
      (row.allocated_days == null ? "No allocation" : row.used_days + " of " + row.allocated_days + " days used"));
  }
  if (!data.hr) return;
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
  add(box, "p", "Weekdays in UTC · Pending dates may change.", "source");
  const agenda = add(box, "div", "");
  month.onchange = () => {
    agenda.replaceChildren();
    const day = new Date(month.value + "-01T00:00:00Z");
    while (day.toISOString().startsWith(month.value)) {
      const iso = day.toISOString().slice(0, 10);
      if (day.getUTCDay() % 6) {
        const rows = data.calendar.filter(r => r.starts <= iso && r.ends >= iso);
        if (rows.length) {
          const line = add(agenda, "article", "", "agenda");
          add(line, "strong", day.toLocaleDateString("en", {weekday:"short", day:"numeric", month:"short", timeZone:"UTC"}));
          const people = add(line, "div", "");
          for (const row of rows) add(people, "span", row.employee_id + " · " + row.status, row.status);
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
    days.max = 366;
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
  const columns = ["employee_id", "approved_days", "pending_days", "approved", "pending", "declined", "withdrawn", "expired"];
  if (hr) columns.push("manager", "allocated_days", "used_days");
  // Only fixed-format employee codes and numeric fields enter the export.
  const lines = [["year", ...columns], ...rows.map(row => [year, ...columns.map(k => row[k])])];
  const blob = new Blob([lines.map(row => row.join(",")).join("\r\n") + "\r\n"], {type:"text/csv"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "leave-" + year + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
