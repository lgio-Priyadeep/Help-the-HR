// Run in the isolated tests.ticket_live serve fixture.
(async () => {
  const wait = async predicate => {
    for (let i = 0; i < 200; i++) {
      if (predicate()) return;
      await new Promise(r => setTimeout(r, 50));
    }
    throw Error("Ticket UI timed out");
  };
  const click = async label => {
    const find = () => [...ticket.querySelectorAll("button")].find(b => b.textContent === label);
    await wait(find);
    find().click();
  };
  await send("/login", {});
  const askTicket = async () => {
    await send("/ask", {question: "Does the company reimburse a second home-office monitor?"});
    await click("Review ticket");
    await wait(() => ticket.querySelector("button"));
    if (ticket.textContent.includes("Review a new issue")) await click("Review a new issue");
    await wait(() => ticket.querySelector("code"));
    if (!ticket.textContent.includes("Local mock helpdesk") || !ticket.textContent.includes("[Ref R")) throw Error("Preview");
  };
  await askTicket();
  await click("Cancel");
  await wait(() => ticket.textContent.includes("cancelled"));
  await askTicket();
  const id = ticket.querySelector("code").textContent;
  // Delay a genuinely pending status response until after the confirmation succeeds.
  const original = window.fetch;
  let release;
  window.fetch = async (path, options) => {
    const response = await original(path, options);
    if (path === "/tickets" && JSON.parse(options.body).action === "status") {
      if ((await response.clone().json()).state !== "pending") throw Error("Expected pending");
      await new Promise(resolve => { release = resolve; });
    }
    return response;
  };
  const late = lookup(id);
  await wait(() => release);
  window.fetch = original;
  await click("Create ticket");
  await wait(() => ticket.textContent.includes("MOCK-"));
  const reference = ticket.querySelector("samp")?.textContent;
  if (!reference?.startsWith("MOCK-")) throw Error("Separate ticket reference");
  release();
  await late;
  if (historyPanel.textContent.includes("Waiting for confirmation")) throw Error("Stale pending status after success");
  await send("/login", {});
  if (ticket.textContent || !savedHandles().includes(id)) throw Error("Reset");
  await lookup(id);
  if (historyPanel.querySelector("samp")?.textContent !== reference) throw Error("Recovery");
  return "PASS preview, cancellation, confirmation, re-login and recovery";
})()
