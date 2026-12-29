// Linux, local providers only. Stream fictional WAVs through Chromium's actual
// MediaRecorder and the running /voice handler. Never log transcripts or audio.
const {chromium} = require("playwright-core");
const {execFileSync} = require("node:child_process");
const assert = require("node:assert/strict");
const root = require("node:path").resolve(__dirname, "..");

function localUrl() {
  const compose = (...args) => execFileSync("docker", ["compose", ...args], {
    cwd: root, encoding: "utf8"
  }).trim();
  const provider = compose("exec", "-T", "app", "python", "-c",
    "from app.providers import create_providers; p=create_providers(); print(p.provider,p.embedding_provider)");
  assert.equal(provider, "local local", "Requires local routing and embeddings");
  const address = compose("port", "app", "8000");
  assert.match(address, /^127\.0\.0\.1:\d+$/);
  return "http://" + address;
}

async function record(base64) {
  const stream = new AudioContext();
  const input = stream.createMediaStreamDestination();
  const source = stream.createBufferSource();
  const original = navigator.mediaDevices.getUserMedia;
  try {
    await stream.resume();
    source.buffer = await stream.decodeAudioData(Uint8Array.from(atob(base64), x => x.charCodeAt(0)).buffer);
    source.connect(input);
    navigator.mediaDevices.getUserMedia = async () => input.stream;
    await document.querySelector("#mic").onclick();
    const end = new Promise(resolve => { source.onended = resolve; });
    source.start(stream.currentTime + 0.2);
    await end;
    await new Promise(resolve => setTimeout(resolve, 200));
    document.querySelector("#mic").click();
  } finally {
    navigator.mediaDevices.getUserMedia = original;
    await stream.close();
  }
}

async function run() {
  const url = localUrl();
  const wav = execFileSync("python3", ["-I", "tests/voice_paced.py", "generate"],
                           {cwd: root, maxBuffer: 10 * 1024 * 1024});
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage();
    await page.addInitScript(() => {
      if (window.speechSynthesis) window.speechSynthesis.speak = () => {};
    });
    await page.goto(url);
    await page.click("#login");
    await page.waitForSelector("#mic", {timeout: 10000});
    let offset = 0;
    let misses = 0;
    for (const speed of [140, 175, 200]) {
      for (const expected of ["answered", "blocked", "clarify"]) {
        const size = wav.readUInt32BE(offset);
        offset += 4;
        const clip = wav.subarray(offset, offset + size);
        assert.equal(clip.length, size);
        offset += size;
        const [response] = await Promise.all([
          page.waitForResponse(r => r.url() === url + "/voice", {timeout: 120000}),
          page.evaluate(record, clip.toString("base64"))
        ]);
        assert.equal(response.status(), 200);
        const data = await response.json();
        await page.waitForSelector("#ask:enabled");
        if (data.status === "answered") {
          assert.equal(expected, "answered", "Unexpected record for an ambiguous or other employee");
          assert.equal(data.sources.length, 1);
          assert.equal(data.sources[0].label, "Employee leave records");
          assert.ok(data.transcript.includes("[employee]") && !/10[23]/.test(data.transcript));
        } else {
          assert.equal(data.sources.length, 0);
        }
        const passed = data.status === expected && (expected === "answered" || !data.transcript);
        console.log(speed, expected, passed ? "pass" : "observed " + data.status +
                    (data.transcript ? " with transcript" : ""));
        if (!passed) misses++;
      }
    }
    assert.equal(offset, wav.length);
    if (misses) throw new Error(misses + " browser speech expectations missed");
  } finally {
    await browser.close();
  }
}

module.exports={record};
if(require.main===module)run().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
