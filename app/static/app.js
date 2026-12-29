const login = document.querySelector("#login");
const form = document.querySelector("form");
const question = document.querySelector("#question");
const output = document.querySelector("[role=status]");
const transcript = document.querySelector("#transcript");
const account = document.querySelector("#account");
const mic = document.querySelector("#mic");
const voiceNote = document.querySelector("#voice-note");
const stopWaiting = document.querySelector("#stop-waiting");
const cancelRecording = document.querySelector("#cancel-recording");
const ask = document.querySelector("#ask");
const nextStep = document.querySelector("#next-step");
const welcome = document.querySelector(".welcome");
let speech;
try { speech = window.speechSynthesis; } catch { /* Playback is optional. */ }
let latest = 0;
let finishRecording;
let discardRecording;
let pending;
let expiry;
let expiresAt = 0;
const sessionDuration = 30 * 60 * 1000;

function setWaiting(waiting) {
  ask.disabled = question.readOnly = waiting;
  mic.hidden = waiting || !voiceNote.hidden;
  stopWaiting.hidden = !waiting;
  if (waiting) form.setAttribute("aria-busy", "true");
  else form.removeAttribute("aria-busy");
}

function clearResult() {
  latest++;
  ticket.replaceChildren();
  ticketReceipt = undefined;
  historyPanel.replaceChildren();
  historyReceipt = undefined;
  receiptInput.value = "";
  receiptInput.setCustomValidity("");
  recovery.open = false;
  lookupVersion++;
  pending?.abort();
  pending = undefined;
  discardRecording?.();
  discardRecording = undefined;
  finishRecording = undefined;
  mic.textContent = "Record question";
  cancelRecording.hidden = true;
  try { speech?.cancel(); } catch { /* Keep the form usable if audio fails. */ }
  transcript.textContent = "";
  output.replaceChildren();
  nextStep.replaceChildren();
  mic.disabled = false;
  setWaiting(false);
  return latest;
}

function setAccount(employee, tab = "") {
  staffSession(employee, tab);
  library.open = false;
  policyFilter.value = "";
  filterPolicies();
  clearTimeout(expiry);
  expiresAt = employee ? Date.now() + sessionDuration : 0;
  clearResult();
  recovery.hidden = !employee || employee === "sample";
  saved.replaceChildren();
  if (employee && !tab) refreshSaved();
  welcome.hidden = login.hidden = Boolean(employee);
  form.hidden = !employee;
  account.textContent = employee || "Signed out";
  question.setCustomValidity("");
  question.value = employee ? selectedQuestion : "";
  selectedQuestion = "";
  dialog.close();
  if (employee) {
    if (!tab) question.focus();
    expiry = setTimeout(() => setAccount(null), sessionDuration);
  } else {
    login.focus();
    output.textContent = "Your session ended. Sign in again to ask a question.";
  }
}

function render(result, spoken) {
  transcript.textContent = result.transcript ? "You said “" + result.transcript + "”" : "";
  output.textContent = result.text;
  if (result.status === "insufficient_evidence") {
    const heading = document.createElement("h2");
    heading.textContent = result.sources.length ? "Only partially verified" : "No matching policy";
    output.prepend(heading);
    button(nextStep, "Browse policies", () => {
      library.open = true;
      policyFilter.focus();
    }, true);
  }
  const unclearRecording = spoken && result.status === "clarify" && !result.transcript;
  if (unclearRecording) {
    output.append(" Try typing your question. For your own leave balance, you can say “How many leave days do I have left?”");
  }
  const tryTyping = spoken && ["clarify", "out_of_scope"].includes(result.status);
  if (tryTyping || result.status === "insufficient_evidence") {
    button(nextStep, spoken ? "Type question" : "Edit question", () => {
      question.focus();
      nextStep.replaceChildren();
    });
  }
  let privateAnswer = false;
  let workplace = false;
  for (const source of result.sources) {
    if (source.label === "My workplace") {
      workplace = privateAnswer = true;
      button(nextStep, "Open my records", () => openWorkplace(source.page));
      continue;
    }
    if (source.label === "Leave planner" && source.starts && source.ends) {
      privateAnswer = true;
      button(nextStep, "Review dates", () => reviewDates(source));
      continue;
    }
    if (source.label === "Employee leave records" && source.updated_at) {
      privateAnswer = true;
      const detail = document.createElement("div");
      detail.className = "source";
      const time = document.createElement("time");
      time.dateTime = source.updated_at;
      time.textContent = new Date(source.updated_at).toLocaleString("en-GB", {
        dateStyle: "medium", timeStyle: "short", timeZone: "UTC"
      }) + " UTC";
      detail.append(source.label + " · Updated ", time);
      output.append(detail);
      continue;
    }
    if (!/^\/policies\/[a-zA-Z0-9_-]+\/[a-zA-Z0-9_-]+#[a-zA-Z0-9_-]+$/.test(source.link)) continue;
    const link = document.createElement("a");
    link.href = source.link;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.setAttribute("aria-label", source.label + " (opens in a new tab)");
    link.textContent = source.label;
    output.append(link);
  }
  if (!spoken || !speech) return;
  try {
    const voice = speech.getVoices().find(v => v.localService && /^en\b/i.test(v.lang));
    if (privateAnswer && !voice) return;
    const message = new SpeechSynthesisUtterance(workplace ? "Open your private records for details." : result.text);
    if (voice) message.voice = voice;
    speech.speak(message);
  } catch {
    // The answer remains readable when the browser lacks playback.
  }
}

async function send(path, body) {
  const request = clearResult();
  const spoken = path === "/voice";
  const controller = pending = new AbortController();
  const signingIn = path === "/login";
  const timer = setTimeout(() => controller.abort(), signingIn ? 15000 : spoken ? 120000 : 55000);
  if (!signingIn) setWaiting(true);
  output.textContent = signingIn ? "" : spoken ? "Transcribing and checking your question…" : "Checking your question…";
  function offerRetry() {
    if (signingIn) button(nextStep, "Retry sign-in", () => login.click());
    else if (spoken) button(nextStep, "Type question", () => question.focus());
    else button(nextStep, "Retry question", () => form.requestSubmit());
  }
  try {
    const response = await fetch(path, {
      method: "POST", signal: pending.signal,
      headers: {...tabHeaders(), "Content-Type": spoken ? body.type : "application/json"},
      body: spoken ? body : JSON.stringify(body)
    });
    if (request !== latest) return;
    if (response.status === 401) return setAccount(null);
    const result = await response.json().catch(error => {
      if (controller.signal.aborted) throw error;
      return null;
    });
    if (!signingIn) checkExpiry();
    if (request !== latest) return;
    if (!response.ok || !result) {
      output.textContent = typeof result?.detail === "string" ? result.detail :
        "The helpdesk couldn’t process your request. Try again.";
      offerRetry();
    } else if (signingIn) {
      voiceNote.hidden = response.headers?.get("X-Voice-Available") !== "0";
      setAccount(result.employee_id);
    } else {
      render(result, spoken);
      if (result.status === "unavailable") offerRetry();
      const offer = response.headers?.get("X-Ticket-Offer");
      if (offer) button(ticket, "Review ticket", () => review(offer, request), true);
      else if (response.headers?.get("X-Ticket-Offer-Limit") === "1") {
        ticket.textContent = "Ticket review limit reached. Ask again in 10 minutes. You can still check saved receipts.";
      }
    }
  } catch {
    if (request === latest) {
      output.textContent = controller.signal.aborted
        ? "The request timed out. Try again or check the helpdesk service."
        : "Couldn’t reach the helpdesk. Check your connection and try again.";
      offerRetry();
    }
  } finally {
    clearTimeout(timer);
    if (request === latest) {
      pending = undefined;
      setWaiting(false);
    }
  }
}

// Stereo float PCM can exceed 5 MiB before the recording timer fires.
// Resample the entire clip locally at Whisper's rate, preserving all channels.
async function compactRecording(blob) {
  const rate = 16000;
  const context = new OfflineAudioContext(1, 1, rate);
  const buffer = await context.decodeAudioData(await blob.arrayBuffer());
  const channels = buffer.numberOfChannels;
  const stride = channels * 2;
  const bytes = buffer.length * stride;
  const wav = new DataView(new ArrayBuffer(44 + bytes));
  const tag = (offset, name) => {
    for (let i = 0; i < name.length; i++) wav.setUint8(offset + i, name.charCodeAt(i));
  };
  tag(0, "RIFF");
  wav.setUint32(4, 36 + bytes, true);
  tag(8, "WAVEfmt ");
  wav.setUint32(16, 16, true);
  wav.setUint16(20, 1, true);
  wav.setUint16(22, channels, true);
  wav.setUint32(24, rate, true);
  wav.setUint32(28, rate * stride, true);
  wav.setUint16(32, stride, true);
  wav.setUint16(34, 16, true);
  tag(36, "data");
  wav.setUint32(40, bytes, true);
  for (let ch = 0; ch < channels; ch++) {
    const samples = buffer.getChannelData(ch);
    for (let i = 0; i < samples.length; i++) {
      const value = Math.round(samples[i] * 32768);
      wav.setInt16(44 + i * stride + ch * 2, Math.max(-32768, Math.min(32767, value)), true);
    }
  }
  return new Blob([wav.buffer], {type: "audio/wav"});
}

mic.onclick = async () => {
  if (finishRecording) return finishRecording();
  let current;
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
    try {
      if (current?.state === "recording") current.stop();
    } catch { /* Still release the microphone if the browser cannot finish encoding. */ }
    stopCapture();
    chunks.length = 0;
  };
  cancelRecording.hidden = false;
  ask.disabled = mic.disabled = true;
  output.textContent = "Allow microphone access to record your question.";
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio: true});
    checkExpiry();
    if (request !== latest) return stopCapture();
    // Keep rapid consonants and digit boundaries lossless where supported.
    const pcm = "audio/webm;codecs=pcm";
    if (MediaRecorder.isTypeSupported?.(pcm) && window.OfflineAudioContext) {
      try { current = new MediaRecorder(stream, {mimeType: pcm}); }
      catch { /* Some devices only support the default encoder. */ }
    }
    current ??= new MediaRecorder(stream);
    current.ondataavailable = event => {
      if (request === latest) chunks.push(event.data);
    };
    current.onstop = async () => {
      stopCapture();
      if (request !== latest) return;
      let audio = new Blob(chunks, {type: current.mimeType});
      chunks.length = 0;
      if (!audio.size) {
        clearResult();
        output.textContent = "No audio recorded. Try again or type your question.";
        return;
      }
      if (audio.size > 5 * 1024 * 1024) {
        mic.disabled = true;
        timer = setTimeout(current.onerror, 8000);
        try {
          audio = await compactRecording(audio);
        } catch {
          current.onerror();
          return;
        } finally {
          clearTimeout(timer);
        }
      }
      checkExpiry();
      if (request !== latest) return;
      discardRecording = undefined;
      send("/voice", audio);
    };
    current.onerror = () => {
      if (request === latest) {
        clearResult();
        output.textContent = "Recording failed. Type your question instead.";
      }
    };
    finishRecording = () => {
      if (request !== latest || mic.disabled) return;
      mic.disabled = true;
      output.textContent = "Finishing recording…";
      clearTimeout(timer);
      // Some encoders stop without sending the final data or stop event.
      timer = setTimeout(() => {
        if (request !== latest) return;
        clearResult();
        output.textContent = "Recording timed out. Try again or type your question.";
      }, 8000);
      try {
        if (current.state === "recording") current.stop();
      } catch {
        clearResult();
        output.textContent = "Recording failed. Type your question instead.";
      }
    };
    current.start();
    mic.disabled = false;
    mic.textContent = "Stop and ask";
    output.textContent = "Listening… Recording stops after 29 seconds.";
    timer = setTimeout(finishRecording, 29000);
  } catch {
    if (request === latest) {
      clearResult();
      output.textContent = "Microphone unavailable. Type your question instead.";
    }
  }
};

stopWaiting.onclick = () => {
  clearResult();
  question.focus();
};
cancelRecording.onclick = () => {
  clearResult();
  mic.focus();
};
login.onclick = async () => {
  login.disabled = staffLogin.disabled = true;
  login.setAttribute("aria-busy", "true");
  try {
    await send("/login", {});
  } finally {
    login.disabled = staffLogin.disabled = false;
    login.removeAttribute("aria-busy");
  }
};
form.onsubmit = event => {
  event.preventDefault();
  if (!question.value.trim()) {
    question.setCustomValidity("Enter an HR or IT question.");
    question.reportValidity();
    return;
  }
  send("/ask", {question: question.value.trim()});
};
question.oninput = () => {
  question.setCustomValidity("");
  nextStep.replaceChildren();
};
window.addEventListener("pagehide", clearResult);

// Browsers can suspend timers in background tabs and the back/forward cache.
function checkExpiry() {
  if (expiresAt && Date.now() >= expiresAt) setAccount(null);
}
window.addEventListener("pageshow", checkExpiry);
document.addEventListener("visibilitychange", checkExpiry);

const ticket = document.querySelector("#ticket");
const recovery = document.querySelector("#recovery");
const receiptInput = document.querySelector("#receipt");
const historyPanel = document.querySelector("#history");
const saved = document.querySelector("#saved");
const prefix = "helpdesk.receipt.";
let lookupVersion = 0;
let historyReceipt;
let ticketReceipt;
const changingReceipts = new Set();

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
  if (staffTab) return;
  try {
    for (const id of savedHandles()) {
      button(saved, "Check …" + id.slice(-7), () => lookup(id));
    }
  } catch { /* Manual recovery stays available. */ }
}

async function ticketPost(body, timeout = 40000) {
  const request = latest;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetch("/tickets", {
      method: "POST", headers: {...tabHeaders(), "Content-Type": "application/json", "X-Ticket-Action": "1"},
      signal: controller.signal, body: JSON.stringify(body), cache: "no-store"
    });
    if (response.status === 401 && request === latest) {
      setAccount(null);
      output.textContent = "Your session ended. Sign in again and check the receipt before retrying a ticket.";
    }
    if (!response.ok) throw new Error("Ticket request failed");
    const result = await response.json();
    checkExpiry();
    return result;
  } finally {
    clearTimeout(timer);
  }
}

function showOutcome(panel, data) {
  const messages = {
    sending: "Submission in progress. Check status again.",
    unknown: "Creation could not be verified. Contact support before trying again.",
    cancelled: "Ticket cancelled.", expired: "Preview expired. Ask your question again for a new preview.",
    rejected: "No ticket was sent. Ask again for a new preview.",
    pending: "Preview pending. Only the original preview can confirm it. If closed, wait up to five minutes for expiry.",
    success: "Ticket created. Reference"
  };
  const outcome = document.createElement("p");
  outcome.textContent = messages[data.state] || "Check ticket status.";
  if (data.state === "success") {
    const reference = document.createElement("samp");
    reference.textContent = data.item;
    outcome.append(" ", reference);
    if (data.progress) outcome.append(" · " + data.progress);
  }
  panel.replaceChildren(outcome);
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
      if (ticketReceipt === data.receipt) {
        ticket.replaceChildren();
        ticketReceipt = undefined;
      }
      invalidateLookup(data.receipt);
      if (receiptInput.value.trim() === data.receipt) receiptInput.value = "";
      refreshSaved();
    }, true);
  }
}

async function lookup(receipt) {
  const version = ++lookupVersion;
  historyReceipt = receipt;
  receiptInput.value = receipt;
  receiptInput.setCustomValidity("");
  if (changingReceipts.has(receipt)) {
    historyPanel.textContent = "Ticket update in progress. Check again when it finishes.";
    return;
  }
  historyPanel.textContent = "Checking…";
  try {
    const data = await ticketPost({action: "status", receipt});
    if (version === lookupVersion) showOutcome(historyPanel, data);
  } catch {
    if (version === lookupVersion) historyPanel.textContent = "Unable to check. Verify the code and sign in again if needed.";
  }
}
function checkReceipt() {
  const receipt = receiptInput.value.trim();
  receiptInput.setCustomValidity(receipt ? "" : "Enter the private code from your ticket preview.");
  if (receiptInput.reportValidity()) lookup(receipt);
}
receiptInput.oninput = () => {
  receiptInput.setCustomValidity("");
  if (historyReceipt && receiptInput.value.trim() !== historyReceipt) invalidateLookup(historyReceipt);
};
receiptInput.onkeydown = event => {
  if (event.key === "Enter") checkReceipt();
};
document.querySelector("#lookup").onclick = checkReceipt;

async function review(offer, request, repeat) {
  ticketReceipt = undefined;
  ticket.textContent = "Preparing preview…";
  ticket.focus();
  try {
    const data = await ticketPost({action: "preview", offer, repeat});
    if (request !== latest) return;
    if (data.state === "prior") {
      ticket.textContent = "A ticket already exists for this topic. Is this a new issue? ";
      button(ticket, "Review a new issue", () => review(offer, request, data.repeat));
      button(ticket, "Dismiss", () => ticket.replaceChildren(), true);
      return;
    }
    ticketReceipt = data.receipt;
    if (data.state !== "pending") return showOutcome(ticket, data);
    const receipt = data.receipt;
    ticket.textContent = "Send to " + data.destination;
    const title = document.createElement("p");
    title.textContent = data.title;
    const code = document.createElement("code");
    code.textContent = receipt;
    ticket.append(title, "Private receipt code for recovery", code);
    const change = async action => {
      changingReceipts.add(receipt);
      invalidateLookup(receipt);
      ticket.textContent = "Checking ticket…";
      ticket.focus();
      try {
        const result = await ticketPost({action, offer, receipt});
        if (request !== latest) return;
        showOutcome(ticket, result);
      } catch {
        if (request !== latest) return;
        ticket.textContent = "Outcome unavailable. Check ticket status before trying again.";
        ticket.append(code);
      } finally {
        changingReceipts.delete(receipt);
        if (request === latest) invalidateLookup(receipt);
      }
    };
    const confirmTicket = button(ticket, "Create ticket", () => change("confirm"));
    button(ticket, "Cancel", () => change("cancel"), true);
    try {
      if (staffTab) return;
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

const dialog = document.querySelector("dialog");
const draft = document.querySelector("#draft");
const proceed = document.querySelector("#continue");
let selectedQuestion = "";

function showGuide(example = "") {
  document.querySelector("#dialog-title").textContent = example ? "Sign in to ask" : "How it works";
  draft.textContent = example;
  document.querySelector("#instructions").textContent = example
    ? "You can edit this question before sending it. The demo uses fictional employee records."
    : "Start the guided tour or sign in with a staff key. Ask about payroll, expenses or time off. Try “Can I take next Friday off?” and then “Make it Thursday and Friday instead.” Check the sources below your answer. If a ticket is offered, review it and confirm before it’s created.";
  proceed.hidden = login.hidden || login.disabled;
  dialog.showModal();
}

document.querySelector("#guide").onclick = () => showGuide();
document.querySelector("#close").onclick = () => dialog.close();
proceed.onclick = () => {
  selectedQuestion = draft.textContent;
  dialog.close();
  login.click();
};

for (const example of document.querySelectorAll(".examples button")) {
  example.onclick = () => {
    if (login.disabled) return;
    if (form.hidden) return showGuide(example.textContent);
    clearResult();
    question.setCustomValidity("");
    question.value = example.textContent;
    question.focus();
  };
}

const library = document.querySelector("#library");
const policyFilter = document.querySelector("#filter");
const matches = document.querySelector("#matches");
const documents = document.querySelector("#documents");
let policies;
let loadingPolicies = false;

function filterPolicies() {
  if (!policies) return;
  const words = policyFilter.value.trim().toLowerCase().split(/\s+/);
  documents.replaceChildren();
  for (const {domain, title, version, section, body, link} of policies) {
    const text = [domain, title, section, body].join(" ").toLowerCase();
    if (!words.every(word => text.includes(word))) continue;
    const article = document.createElement("article");
    const heading = document.createElement("h3");
    const citation = document.createElement("a");
    citation.textContent = domain + " · " + title + " (" + version + ")";
    citation.href = link;
    citation.target = "_blank";
    citation.rel = "noopener noreferrer";
    heading.append(citation);
    const excerpt = document.createElement("p");
    excerpt.textContent = body;
    article.append(heading, excerpt);
    documents.append(article);
  }
  const count = documents.childElementCount;
  matches.textContent = count ? count + (count === 1 ? " result" : " results")
    : "No matching results. Try fewer words or clear the search.";
}

async function loadPolicies() {
  if (!library.open || loadingPolicies || policies) return;
  loadingPolicies = true;
  matches.textContent = "Loading policies…";
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetch("/policies", {signal: controller.signal, cache: "no-store"});
    if (!response.ok) throw new Error();
    policies = await response.json();
    filterPolicies();
  } catch {
    policies = undefined;
    matches.textContent = "Couldn’t load policies. ";
    button(matches, "Retry", loadPolicies, true);
  } finally {
    clearTimeout(timeout);
    loadingPolicies = false;
  }
}
library.ontoggle = loadPolicies;
policyFilter.oninput = filterPolicies;
