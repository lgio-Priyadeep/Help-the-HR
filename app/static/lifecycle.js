// Records and file handles live only in this tab. Render server data as text.
const workplace = byId("workplace");
const lifePanel = byId("life-panel");
let lifeVersion = 0,
  lifePage = "tasks",
  lifeFilter = "",
  lateOnly = false;
const sections = {
  tasks: "Tasks",
  people: "People",
  cases: "Reviews & onboarding",
  documents: "Documents",
  assets: "Equipment",
  organization: "Organization",
  history: "History",
};
const options = {
  kind: ["department", "designation"],
  choice: ["accept", "reject"],
  mode: ["issue", "submit"],
  audience: ["staff", "hr"],
  condition: ["good", "damaged"],
  advice: ["confirm", "extend"],
  outcome: ["confirm", "extend", "revise"],
  reason: [
    "verified",
    "correction",
    "missing",
    "damaged",
    "departure",
    "replacement",
    "incomplete",
    "other",
  ],
};
const labels = {
  name: "Preferred name",
  employee: "Employee ID",
  manager: "Manager ID",
  owner: "Owner ID",
  start: "Start date",
  days: "Annual days",
  probation: "Probation days (0 for none)",
  equipment: "Require equipment",
  extension: "Extension days (0 unless extending)",
  second: "Second approver ID",
  dependency: "Prior task ID",
  cutoff: "First inactive day",
  due: "Due date",
  expiry: "Last valid day",
  file: "PNG · up to 5 MiB and 8 megapixels",
  version: "Retired version",
  audience: "Visible to",
  advice: "Recommendation",
  optional: "Optional task",
};
const hiring = "employee name manager department designation start days probation equipment";
const todayUTC = () => new Date().toISOString().slice(0, 10);
function resetWorkplace() {
  lifeVersion++;
  workplace.open = false;
  lifePage = "tasks";
  lifeFilter = "";
  lateOnly = false;
  lifePanel.replaceChildren();
}
workplace.ontoggle = () => {
  if (workplace.open) openWorkplace();
  else {
    lifeVersion++;
    lifePanel.replaceChildren();
  }
};
function pretty(key) {
  return key.replaceAll("_", " ").replace(/^./, (v) => v.toUpperCase());
}
function describe(value) {
  if (Array.isArray(value)) return value.map(describe).join(", ") || "None";
  if (value && typeof value === "object")
    return Object.entries(value)
      .filter(([, v]) => v != null && v !== "")
      .map(([k, v]) => pretty(k) + " · " + describe(v))
      .join("\n");
  return String(value ?? "");
}
async function fileRequest(path, content, headers, tab) {
  const response = await fetch("/staff/documents/" + path, {
    method: "POST",
    cache: "no-store",
    body: content,
    headers: { "X-Staff-Action": "1", "X-Staff-Tab": tab, ...headers },
  });
  if (tab !== staffTab) throw Error("Session changed.");
  if (response.status === 401) setAccount(null);
  if (!response.ok) throw Error((await response.json()).detail);
  return response;
}
async function openWorkplace(page = lifePage, after = "") {
  if (!staffTab || staffActor === "sample") return;
  if (!workplace.open) {
    lifePage = page;
    workplace.open = true;
    workplace.scrollIntoView();
    return;
  }
  const current = ++lifeVersion,
    tab = staffTab;
  if (lifePage !== page) {
    lifeFilter = "";
    lateOnly = false;
  }
  lifePage = page;
  lifePanel.replaceChildren();
  const nav = add(lifePanel, "div", "", "life-nav");
  for (const [key, title] of Object.entries(sections)) {
    const b = button(nav, title, () => openWorkplace(key), key !== page);
    b.setAttribute("aria-pressed", String(key === page));
  }
  const note = add(lifePanel, "p", "Loading records…", "note");
  note.setAttribute("role", "status");
  const warn = (e) => {
    if (current === lifeVersion) {
      note.textContent = e.message;
      note.scrollIntoView({ block: "nearest" });
    }
  };
  try {
    const { data } = await staffPost("/staff", {
      action: "people",
      page,
      after,
      overdue: lateOnly,
      employee: lifeFilter || null,
    });
    if (current !== lifeVersion) return;
    const hr = data.hr;
    note.textContent =
      "Dates use UTC. " +
      (data.rows.length ? data.rows.length + " records on this page." : "No records to show.");
    const tools = add(lifePanel, "div", "", "life-nav");
    if (hr && page !== "organization") {
      const filter = add(tools, "input", "");
      filter.placeholder = "Employee ID";
      filter.value = lifeFilter;
      filter.setAttribute("aria-label", "Filter employee ID");
      button(
        tools,
        "Filter",
        () => {
          lifeFilter = filter.value.trim().toUpperCase();
          openWorkplace();
        },
        true,
      );
    }
    if (["tasks", "cases", "assets", "documents"].includes(page))
      button(
        tools,
        lateOnly ? "Show all" : "Overdue only",
        () => {
          lateOnly = !lateOnly;
          openWorkplace();
        },
        true,
      );
    const editor = add(lifePanel, "div", "", "life-editor");
    function action(parent, title, command, fixed = {}, keys = "", defaults = {}) {
      button(
        parent,
        title,
        () => {
          editor.replaceChildren();
          const heading = add(editor, "h3", title);
          heading.tabIndex = -1;
          heading.focus();
          const fields = {};
          const form = add(editor, "div", "", "life-fields");
          for (const k of keys.split(" ").filter(Boolean)) {
            const lab = add(form, "label", labels[k] || pretty(k));
            const input = add(lab, options[k] ? "select" : "input", "");
            fields[k] = input;
            input.setAttribute("aria-label", labels[k] || pretty(k));
            if (options[k]) for (const v of options[k]) add(input, "option", pretty(v)).value = v;
            else if (["start", "due", "cutoff", "expiry"].includes(k)) input.type = "date";
            else if (["optional", "equipment"].includes(k)) input.type = "checkbox";
            else if (["days", "extension", "probation", "version"].includes(k)) {
              input.type = "number";
              input.min = "0";
              input.step = k === "days" ? "0.5" : "1";
            } else if (k === "file") {
              input.type = "file";
              input.accept = "image/png";
            }
            if (input.type === "checkbox") input.checked = Boolean(defaults[k]);
            else if (k !== "file")
              input.value =
                defaults[k] ??
                { days: 20, extension: 0, probation: 0, start: todayUTC() }[k] ??
                input.value;
            input.required =
              !["optional", "equipment", "expiry", "dependency", "second"].includes(k) &&
              !(k === "manager" && command === "transfer");
          }
          const status = add(editor, "p", "", "note");
          status.setAttribute("role", "status");
          const controls = add(editor, "div", "", "life-nav");
          const review = button(controls, "Review action", async () => {
            const payload = { ...fixed };
            for (const [k, v] of Object.entries(fields)) {
              if (!v.reportValidity()) return;
              if (k !== "file")
                payload[k] =
                  v.type === "checkbox"
                    ? v.checked
                    : v.type === "number"
                      ? Number(v.value)
                      : v.value.trim();
            }
            review.disabled = true;
            const operation = crypto.randomUUID();
            try {
              if (fields.file) {
                const file = fields.file.files[0];
                if (file.size > 5242880) throw Error("Choose a PNG up to 5 MiB.");
                const r = await fileRequest(
                  "stage",
                  file,
                  { "Content-Type": "image/png", "X-Requirement": fixed.id },
                  tab,
                );
                Object.assign(payload, await r.json());
              }
              if (current !== lifeVersion || !form.isConnected) return;
              const body = { action: "lifecycle", command, operation, fields: payload };
              const reviewed = await staffPost("/staff/preview", body);
              if (current !== lifeVersion || !form.isConnected) return;
              if (!confirm(title + "\n\n" + describe(reviewed.data.summary))) return;
              try {
                await staffPost("/staff", { ...body, review: reviewed.data.review });
              } catch (err) {
                if (current !== lifeVersion) return;
                const receipt = await staffPost("/staff", {
                  action: "people",
                  page: "receipt",
                  operation,
                });
                if (!receipt.data.saved) throw err;
              }
              if (current === lifeVersion) {
                clearResult();
                await updateDesk();
                message.textContent = "Saved. " + title + " completed.";
              }
            } catch (err) {
              status.textContent = err.message;
            } finally {
              review.disabled = false;
            }
          });
          button(controls, "Cancel", () => editor.replaceChildren(), true);
        },
        true,
      );
    }
    if (page === "people") {
      action(tools, "Request name correction", "correction", {}, "name");
      if (hr) action(tools, "Prepare hire", "hire", {}, hiring);
    }
    if (hr) {
      if (page === "organization") action(tools, "Add or rename", "catalog", {}, "kind code label");
      if (page === "tasks")
        action(tools, "Assign task", "task", {}, "employee owner label due dependency optional");
      if (page === "documents")
        action(tools, "Request document", "requirement", {}, "employee label audience mode due");
      if (page === "assets") action(tools, "Register equipment", "register", {}, "code label condition");
    }
    for (const row of data.rows) {
      const card = add(lifePanel, "article", "", "life-card");
      const d = row.data || row.profile || {},
        k = row.kind,
        id = row.id,
        e = row.subject;
      const active = row.state === "open",
        mine = e === staffActor;
      const title = d.label || d.name || row.action || k || id;
      add(card, "strong", pretty(title) + (e ? " · " + e : ""));
      const state = row.state || row.status;
      if (state) add(card, "span", pretty(state), "life-state");
      if (row.due)
        add(card, "p", "Due " + row.due + " UTC", active && row.due < todayUTC() ? "life-late" : "note");
      if (page === "people")
        add(
          card,
          "p",
          [
            id,
            row.manager && "Manager " + row.manager,
            row.start_day && "Start " + row.start_day,
            "Revision " + row.revision,
            row.cutoff,
          ]
            .filter(Boolean)
            .join(" · "),
        );
      if (page === "history") add(card, "p", new Date(row.created).toLocaleString());
      const info = Object.fromEntries(
        Object.entries(row.details || d).filter(([key]) => !["digest", "handle", "label"].includes(key)),
      );
      if (row.owner_id) info.owner = row.owner_id;
      if (k === "task") info.task_id = id;
      if (["asset", "department", "designation"].includes(k)) info.code = id;
      if (Object.keys(info).length) add(card, "p", describe(info), "life-info");
      const bar = add(card, "div", "", "life-nav");
      const doRow = (label, cmd, keys = "", defaults = {}) =>
        action(bar, label, cmd, { id }, keys, defaults);
      if (page === "people" && hr && id !== staffActor) {
        const person = (label, cmd, keys = "") =>
          action(bar, label, cmd, { employee: id }, keys, { ...d, manager: row.manager });
        if (["draft", "ready"].includes(state)) {
          action(bar, "Revise hire", "revise", { employee: id }, hiring.slice(9), d);
          person("Mark ready", "ready");
          person("Cancel hire", "cancel_hire", "reason");
        }
        if (state === "active") {
          person("Transfer", "transfer", "manager department designation");
          if (d.probation == null) person("Start probation", "enroll", "start probation");
        }
        if (["active", "scheduled"].includes(state)) {
          person("Schedule exit", "schedule", "cutoff reason");
          person("Disable now", "disable", "reason");
          person("Recover review route", "reroute", "manager second");
        }
        if (state === "scheduled") {
          person("Cancel exit", "rescind", "reason");
          person("Apply due exit", "catch_up");
        }
        if (state === "blocked") {
          person("Settle outstanding work", "settle");
          person("Hand off uncertain tickets", "handoff", "reason");
          person("Close exit", "close");
        }
        if (["scheduled", "blocked"].includes(state))
          button(
            bar,
            "Show blockers",
            async () => {
              try {
                const result = await staffPost("/staff", {
                  action: "people",
                  page: "blockers",
                  employee: id,
                });
                if (current === lifeVersion) add(card, "p", describe(result.data), "life-info");
              } catch (err) {
                warn(err);
              }
            },
            true,
          );
      }
      if (k === "task" && active) {
        if (row.owner_id === staffActor && ["prepare", "manual", "induction"].includes(d.step))
          doRow("Complete task", "complete");
        if (hr && !mine && d.optional) doRow("Waive", "waive", "reason");
        if (hr && !mine && ["prepare", "manual", "induction"].includes(d.step))
          doRow("Reassign", "reassign", "owner due");
      }
      if (k === "correction" && active && hr && !mine) doRow("Review correction", "correct", "choice");
      if (k === "onboard" && active && hr && !mine)
        action(bar, "Finish onboarding", "finish", { employee: e });
      if (k === "probation" && active && !mine) {
        if (hr) doRow("Assign reviewer", "reviewer", "owner");
        if (row.owner_id === staffActor) doRow("Recommend", "recommend", "advice");
        else if (hr && d.advice) doRow("Decide", "decide", "outcome extension reason");
      }
      if (["designation", "department"].includes(k) && hr && active)
        action(bar, "Archive", "archive", { kind: k, code: id });
      if (k === "asset" && hr) {
        if (state === "available") action(bar, "Issue", "issue", { code: id }, "employee due");
        if (state === "repair") action(bar, "Mark repaired", "repair", { code: id });
      }
      if (k === "custody" && active) {
        if (mine) {
          doRow("Acknowledge receipt", "receive");
          doRow("Dispute", "dispute", "reason");
          doRow("Request return", "return");
        } else if (hr) {
          doRow("Verify return", "inspect", "condition");
          if (d.loss) doRow("Approve write-off", "authorize_loss");
          else doRow("Propose write-off", "writeoff", "reason");
        }
      }
      if (k === "document") {
        if (hr && !mine && d.version) doRow("Purge retired copy", "purge", "version reason");
        if (state === "retired") continue;
        if (d.mode === "issue" ? hr && !mine : mine)
          doRow(d.version ? "Replace scan" : "Upload scan", "publish", "file expiry");
        if (d.version) {
          if (active && mine && d.mode === "issue") doRow("Acknowledge document", "acknowledge");
          if (active && hr && !mine && d.mode === "submit" && !row.owner_id)
            doRow("Verify", "verify", "choice reason");
          button(
            bar,
            "Download PNG",
            async () => {
              try {
                const res = await fileRequest(
                  "download",
                  JSON.stringify({ id, version: d.version }),
                  { "Content-Type": "application/json" },
                  tab,
                );
                const blob = await res.blob();
                if (current !== lifeVersion) return;
                const a = document.createElement("a");
                a.download = "staff-document.png";
                a.href = URL.createObjectURL(blob);
                a.click();
                setTimeout(() => URL.revokeObjectURL(a.href), 1000);
              } catch (err) {
                warn(err);
              }
            },
            true,
          );
        }
      }
    }
    if (after) button(lifePanel, "First page", () => openWorkplace(page), true);
    if (data.next) button(lifePanel, "Next page", () => openWorkplace(page, data.next));
  } catch (err) {
    warn(err);
  }
}
