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
    else render(result, spoken);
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
