// Keep each selection scoped to the current staff session.
const attendancePanel = byId("attendance-panel");
const attendanceSection = byId("attendance");
let attendanceVersion = 0;

function resetAttendance() {
  attendanceVersion++;
  attendanceSection.open = false;
  attendancePanel.replaceChildren();
}

function attendanceNode(parent, tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  parent.append(node);
  return node;
}

function attendanceButton(parent, label, handler) {
  const button = attendanceNode(parent, "button", label);
  button.type = "button";
  button.onclick = handler;
  return button;
}

function attendanceDescription(row) {
  const current = row.covered ? "Leave" : row.accepted ? "Worked" : "No work recorded";
  const conflict = row.conflict ? " · Conflict with accepted work" : "";
  const pending = row.pending === null ? "" : row.pending ? " · Work pending" : " · Removal pending";
  return current + conflict + pending;
}

async function openAttendance() {
  const version = ++attendanceVersion;
  const valid = () => version === attendanceVersion && staffTab && attendanceSection.open;
  attendancePanel.replaceChildren();
  const controls = attendanceNode(attendancePanel, "div", "");
  const status = attendanceNode(attendancePanel, "p", "Loading attendance…");
  status.setAttribute("role", "status");
  const results = attendanceNode(attendancePanel, "div", "");
  const subject = attendanceNode(controls, "select", "");
  subject.setAttribute("aria-label", "Attendance employee");
  const now = new Date();
  const iso = day => day.toISOString().slice(0, 10);
  function field(label, value) {
    const input = attendanceNode(attendanceNode(controls, "label", label), "input", "");
    input.type = "date";
    input.value = value;
    return input;
  }
  const start = field("From", iso(new Date(now.getTime() - 6 * 86400000)));
  const end = field("Through", iso(now));
  let request = 0;
  let queue = false;
  let queueButton;
  async function load(cursor = null) {
    const current = ++request;
    const live = () => valid() && current === request;
    results.replaceChildren();
    status.textContent = "Loading attendance…";
    const query = queue ? {action: "attendance_queue"} :
      {action: "attendance_view", subject: subject.value, start: start.value, end: end.value};
    if (cursor) query.cursor = cursor;
    try {
      const {data} = await staffPost("/staff", query);
      if (!live()) return;
      status.textContent = queue ? "Pending reviews" : data.worked + " worked halves";
      const rows = queue ? data.items : data.halves;
      if (!rows.length) {
        attendanceNode(results, "p", queue ? "No requests to review." : "No completed working halves in this range.");
      }
      for (const row of rows) {
        const employee = row.subject || query.subject;
        const card = attendanceNode(results, "div", "");
        const title = employee + " · " + row.date + " " + row.half;
        attendanceNode(card, "strong", title);
        attendanceNode(card, "p", attendanceDescription(row));
        const labels = {submit: "Submit work", correct: "Request removal", withdraw: "Withdraw",
          approve: "Approve", reject: "Reject", clear: "Clear work", record: "Record work"};
        for (const command of row.commands) {
          const button = attendanceButton(card, labels[command], async () => {
            const reviewRequest = ++request;
            const active = () => valid() && reviewRequest === request;
            const body = {action: "attendance", subject: employee, date: row.date,
              half: row.half, revision: row.revision, operation: crypto.randomUUID(), command};
            results.replaceChildren();
            status.textContent = "Checking work and leave…";
            try {
              const {data: preview} = await staffPost("/staff/preview", body);
              if (!active()) return;
              status.textContent = title + " · " + labels[command];
              attendanceNode(results, "p", attendanceDescription(preview.summary.before) +
                " → " + attendanceDescription(preview.summary.after));
              const confirm = attendanceButton(results, "Confirm", async () => {
                confirm.disabled = true;
                try {
                  await staffPost("/staff", {...body, review: preview.review});
                  if (active()) await load();
                } catch (error) {
                  if (active()) await refreshError(error);
                }
              });
              attendanceButton(results, "Cancel", () => load());
              confirm.focus();
            } catch (error) {
              if (active()) await refreshError(error);
            }
          });
          button.setAttribute("aria-label", labels[command] + " " + title);
        }
      }
      if (!queue) {
        const history = attendanceNode(results, "details", "");
        attendanceNode(history, "summary", "Attendance history");
        for (const event of data.history) {
          attendanceNode(history, "p", [event.service_day, event.half, event.command,
            event.actor, event.created].join(" · "));
        }
      }
      if (data.cursor) attendanceButton(results, "Next page", () => load(data.cursor));
      if (cursor) attendanceButton(results, "First page", () => load());
    } catch (error) {
      if (live()) {
        results.replaceChildren();
        if (query.action === "attendance_view" && error.status === 404 && query.subject !== staffActor) {
          subject.selectedOptions[0]?.remove();
          subject.value = staffActor;
        }
        if (query.action === "attendance_queue" && error.status === 403) {
          queue = false;
          queueButton?.remove();
        }
        status.textContent = error.message;
      }
    }
  }
  async function refreshError(error) {
    const next = request + 1;
    await load();
    if (valid() && request === next) status.textContent = error.message + " " + status.textContent;
  }
  try {
    let after = "";
    let reviewer = false;
    do {
      const {data} = await staffPost("/staff", {action: "people", page: "people", after});
      if (!valid()) return;
      reviewer ||= data.hr;
      for (const row of data.rows) {
        if (!["active", "scheduled", "blocked", "closed"].includes(row.status)) continue;
        const option = attendanceNode(subject, "option", row.id);
        option.value = row.id;
        reviewer ||= row.id !== staffActor;
      }
      after = data.next;
    } while (after);
    subject.value = staffActor;
    attendanceNode(controls, "p", "UTC · AM midnight to noon · PM noon to midnight");
    const show = () => { queue = false; load(); };
    for (const input of [start, end, subject]) input.onchange = show;
    attendanceButton(controls, "Show attendance", show);
    if (reviewer) queueButton = attendanceButton(controls, "Pending reviews", () => { queue = true; load(); });
    await load();
  } catch (error) {
    if (valid()) {
      controls.replaceChildren();
      status.textContent = error.message;
      attendanceButton(controls, "Reload attendance", openAttendance);
    }
  }
}

attendanceSection.ontoggle = () => {
  if (attendanceSection.open && staffTab) openAttendance();
  else resetAttendance();
};
