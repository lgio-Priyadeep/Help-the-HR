const login = document.querySelector("#login");
const form = document.querySelector("form");
const question = document.querySelector("#question");
const output = document.querySelector("[role=status]");
const transcript = document.querySelector("#transcript");
const account = document.querySelector("#account");
const mic = document.querySelector("#mic");
const cancelRecording = document.querySelector("#cancel-recording");
const speech = window.speechSynthesis;
let latest = 0;
let recorder;
let discardRecording;
let pending;
let expiry;

function clearResult() {
  latest++;
  ticket.replaceChildren();
  historyPanel.replaceChildren();
  historyReceipt = undefined;
  receiptInput.value = "";
  recovery.open = false;
  lookupVersion++;
  pending?.abort();
  pending = undefined;
  discardRecording?.();
  discardRecording = undefined;
  recorder = undefined;
  mic.textContent = "Record question";
  cancelRecording.hidden = true;
  speech?.cancel();
  transcript.textContent = "";
  output.replaceChildren();
  return latest;
}

function setAccount(employee) {
  clearTimeout(expiry);
  clearResult();
  recovery.hidden = !employee;
  saved.replaceChildren();
  if (employee) refreshSaved();
  login.hidden = Boolean(employee);
  form.hidden = !employee;
  account.textContent = employee || "Local demo";
  question.value = "";
  if (employee) {
    question.focus();
    expiry = setTimeout(() => setAccount(null), 1800000);
  } else {
    output.textContent = "Please sign in.";
  }
}

function render(result, spoken) {
  transcript.textContent = result.transcript ? "You said “" + result.transcript + "”" : "";
  output.textContent = result.text;
  let privateAnswer = false;
  for (const source of result.sources) {
    if (source.label === "Employee leave records" && source.updated_at) {
      privateAnswer = true;
      const detail = document.createElement("div");
      detail.textContent = source.label + " · Updated " + source.updated_at;
      output.append(detail);
      continue;
    }
    if (!/^\/policies\/[a-zA-Z0-9_-]+\/[a-zA-Z0-9_-]+#[a-zA-Z0-9_-]+$/.test(source.link)) continue;
    const link = document.createElement("a");
    link.href = source.link;
    link.textContent = source.label;
    output.append(" ", link);
  }
  if (!spoken || !speech) return;
  try {
    const voice = speech.getVoices().find(v => v.localService && /^en\b/i.test(v.lang));
    if (privateAnswer && !voice) return;
    const message = new SpeechSynthesisUtterance(result.text);
    if (voice) message.voice = voice;
    speech.speak(message);
  } catch {
    // The answer remains readable when the browser lacks playback.
  }
}

async function send(path, body) {
  const request = clearResult();
  const spoken = path === "/voice";
  pending = new AbortController();
  output.textContent = spoken ? "Transcribing…" : "Working…";
  try {
    const response = await fetch(path, {
      method: "POST", signal: pending.signal,
      headers: {"Content-Type": spoken ? body.type : "application/json"},
      body: spoken ? body : JSON.stringify(body)
    });
    const result = await response.json();
    if (request !== latest) return;
    if (response.status === 401) return setAccount(null);
    if (!response.ok) output.textContent = result.detail || "Please try again.";
    else if (path === "/login") setAccount(result.employee_id);
    else {
      render(result, spoken);
      const offer = response.headers?.get("X-Ticket-Offer");
      if (offer) button(ticket, "Still need help? Review ticket", () => review(offer, request));
    }
  } catch {
    if (request === latest) output.textContent = "Connection failed. Please try again.";
  }
}

mic.onclick = async () => {
  if (recorder?.state === "recording") {
    recorder.stop();
    return;
  }
  const request = clearResult();
  let stream;
  let timer;
  const chunks = [];
  const stopCapture = () => {
    clearTimeout(timer);
    stream?.getTracks().forEach(track => track.stop());
    stream = undefined;
  };
  discardRecording = () => {
    if (recorder?.state === "recording") recorder.stop();
    stopCapture();
    chunks.length = 0;
  };
  cancelRecording.hidden = false;
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio: true});
    if (request !== latest) return stopCapture();
    const current = recorder = new MediaRecorder(stream);
    current.ondataavailable = event => {
      if (request === latest) chunks.push(event.data);
    };
    current.onstop = () => {
      stopCapture();
      if (request === latest) {
        discardRecording = undefined;
        send("/voice", new Blob(chunks, {type: current.mimeType}));
      }
      chunks.length = 0;
    };
    current.onerror = () => {
      if (request === latest) {
        clearResult();
        output.textContent = "Recording failed. Type your question instead.";
      }
    };
    current.start();
    mic.textContent = "Stop and ask";
    output.textContent = "Listening… Recording stops after 29 seconds.";
    timer = setTimeout(() => {
      if (current.state === "recording") current.stop();
    }, 29000);
  } catch {
    if (request === latest) {
      clearResult();
      output.textContent = "Microphone unavailable. Type your question instead.";
    }
  }
};

cancelRecording.onclick = clearResult;
login.onclick = () => send("/login", {});
form.onsubmit = event => {
  event.preventDefault();
  send("/ask", {question: question.value});
};
window.addEventListener("pagehide", clearResult);

const ticket = document.querySelector("#ticket");
const recovery = document.querySelector("#recovery");
const receiptInput = document.querySelector("#receipt");
const historyPanel = document.querySelector("#history");
const saved = document.querySelector("#saved");
const prefix = "helpdesk.receipt.";
let lookupVersion = 0;
let historyReceipt;

function invalidateLookup(receipt) {
  if (historyReceipt !== receipt) return;
  lookupVersion++;
  historyReceipt = undefined;
  historyPanel.replaceChildren();
}

function button(panel, text, action, secondary = false) {
  const control = document.createElement("button");
  control.type = "button";
  control.textContent = text;
  control.onclick = action;
  if (secondary) control.className = "secondary";
  panel.append(control);
  return control;
}

function savedHandles() {
  return Object.keys(sessionStorage).filter(k => k.startsWith(prefix)).map(k => k.slice(prefix.length));
}

function refreshSaved() {
  saved.replaceChildren();
  try {
    for (const id of savedHandles()) {
      button(saved, "Check …" + id.slice(-7), () => lookup(id));
    }
  } catch { /* Manual recovery stays available. */ }
}

async function ticketPost(body) {
  const response = await fetch("/tickets", {
    method: "POST", headers: {"Content-Type": "application/json", "X-Ticket-Action": "1"},
    body: JSON.stringify(body), cache: "no-store"
  });
  if (!response.ok) throw new Error("Ticket request failed");
  return response.json();
}

function showOutcome(panel, data) {
  const messages = {
    sending: "Submission in progress. Check status again.",
    unknown: "Creation could not be verified. Contact support before trying again.",
    cancelled: "Ticket cancelled.", expired: "Preview expired.",
    rejected: "No ticket was sent. Ask again for a new preview.",
    pending: "Waiting for confirmation. No ticket sent.",
    success: "Ticket created. Reference " + data.item
  };
  panel.textContent = messages[data.state] || "Check ticket status.";
  if (data.state === "success" && data.link && /^https:\/\/[a-z0-9-]+\.monday\.com\/boards\/[1-9]\d*\/pulses\/[1-9]\d*$/.test(data.link)) {
    const link = document.createElement("a");
    link.href = data.link;
    link.textContent = "Open ticket";
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    panel.append(" ", link);
  }
  if (["success", "cancelled", "expired", "rejected"].includes(data.state)) {
    button(panel, "Dismiss receipt", () => {
      try { sessionStorage.removeItem(prefix + data.receipt); } catch {}
      panel.replaceChildren();
      refreshSaved();
    }, true);
  }
}

async function lookup(receipt) {
  const version = ++lookupVersion;
  historyReceipt = receipt;
  historyPanel.textContent = "Checking…";
  try {
    const data = await ticketPost({action: "status", receipt});
    if (version === lookupVersion) showOutcome(historyPanel, data);
  } catch {
    if (version === lookupVersion) historyPanel.textContent = "Unable to check. Verify the code and sign in again if needed.";
  }
}
document.querySelector("#lookup").onclick = () => lookup(receiptInput.value.trim());

async function review(offer, request, repeat) {
  ticket.textContent = "Preparing preview…";
  try {
    const data = await ticketPost({action: "preview", offer, repeat});
    if (request !== latest) return;
    if (data.state === "prior") {
      ticket.textContent = "A ticket already exists for this topic. Is this a new issue? ";
      button(ticket, "Review a new issue", () => review(offer, request, data.repeat));
      button(ticket, "Dismiss", () => ticket.replaceChildren(), true);
      return;
    }
    if (data.state !== "pending") return showOutcome(ticket, data);
    const receipt = data.receipt;
    ticket.textContent = "Send to " + data.destination;
    const title = document.createElement("p");
    title.textContent = data.title;
    const code = document.createElement("code");
    code.textContent = receipt;
    ticket.append(title, "Private receipt code for recovery", code);
    const change = async action => {
      invalidateLookup(receipt);
      ticket.textContent = "Checking ticket…";
      try {
        const result = await ticketPost({action, offer, receipt});
        if (request !== latest) return;
        invalidateLookup(receipt);
        showOutcome(ticket, result);
      } catch {
        if (request !== latest) return;
        ticket.textContent = "Outcome unavailable. Check ticket status before trying again.";
        ticket.append(code);
      }
    };
    const confirmTicket = button(ticket, "Confirm creation", () => change("confirm"));
    button(ticket, "Cancel", () => change("cancel"), true);
    try {
      if (savedHandles().length >= 32 && !sessionStorage.getItem(prefix + receipt)) throw new Error();
      sessionStorage.setItem(prefix + receipt, "1");
      refreshSaved();
    } catch {
      confirmTicket.disabled = true;
      button(ticket, "I saved my receipt code", event => {
        confirmTicket.disabled = false;
        event.currentTarget.remove();
      }, true);
    }
  } catch {
    if (request !== latest) return;
    ticket.textContent = "Preview unavailable. Check for an existing ticket or try again after five minutes.";
    button(ticket, "Retry preview", () => review(offer, request, repeat), true);
  }
}
