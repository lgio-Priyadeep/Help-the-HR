const login = document.querySelector("#login");
const form = document.querySelector("form");
const question = document.querySelector("#question");
const output = document.querySelector("[role=status]");
const account = document.querySelector("#account");
let latest = 0;

function setAccount(employee) {
  login.hidden = Boolean(employee);
  form.hidden = !employee;
  account.textContent = employee || "Local demo";
  question.value = "";
  if (employee) question.focus();
}

async function send(path, body) {
  const request = ++latest;
  output.textContent = "Working…";
  try {
    const response = await fetch(path, {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body)
    });
    const result = await response.json();
    if (request !== latest) return;
    if (response.status === 401) setAccount(null);
    if (!response.ok) {
      output.textContent = result.detail || "Please try again.";
    } else if (path === "/login") {
      setAccount(result.employee_id);
      output.replaceChildren();
    } else {
      output.textContent = result.text;
      for (const source of result.sources) {
        if (!/^\/policies\/[a-zA-Z0-9_/-]+#[a-zA-Z0-9_-]+$/.test(source.link)) continue;
        const link = document.createElement("a");
        link.href = source.link;
        link.textContent = source.label;
        output.append(" ", link);
      }
    }
  } catch {
    if (request === latest) output.textContent = "Connection failed. Please try again.";
  }
}

login.onclick = () => send("/login", {});
form.onsubmit = event => {
  event.preventDefault();
  send("/ask", {question: question.value});
};
