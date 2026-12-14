"use strict";

const $ = (id) => document.getElementById(id);
const VERDICTS = {
  refund: ["Refunded", "paid"],
  partial_refund: ["Part refunded", "paid"],
  replacement: ["Replacing", "paid"],
  address_update: ["Address changed", "paid"],
  deny: ["Declined", "refused"],
  escalate: ["Held for a person", "held"],
  ask: ["Question asked", ""],
  inform: ["Answered", ""],
};
const state = { customerId: null, sessionId: null, rules: {}, busy: false };

// Customer and model text is only ever set with textContent.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function api(path, body) {
  const response = await fetch(path, body === undefined ? undefined : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : "the request was not accepted";
    throw new Error(detail);
  }
  return data;
}

function say(role, text) {
  const line = el("li", role, text);
  $("thread").append(line);
  line.scrollIntoView({ block: "nearest" });
  return line;
}

function setReady(ready) {
  state.busy = !ready;
  $("send").disabled = !ready || state.customerId === null;
  $("composer-input").disabled = state.customerId === null;
}

function clearReceipt() {
  $("slip").replaceChildren(el("p", "empty", "Nothing decided yet. Send the message to see what the agent looks up."));
}

function printReceipt(result) {
  const { action } = result;
  const [word, tone] = VERDICTS[action.action] || [action.action, ""];
  const slip = $("slip");
  const verdict = el("p", "verdict", word);
  verdict.dataset.tone = tone;
  const parts = [verdict];

  if (action.amount > 0) {
    parts.push(el("p", "money", "₹" + action.amount.toLocaleString("en-IN")));
  }

  const rule = el("p", "rule");
  rule.append(el("strong", "", action.rule), document.createTextNode(state.rules[action.rule] || "Policy rule"));
  if (/\s/.test(action.reason) && !action.reason.includes("_")) rule.append(el("span", "", action.reason));
  parts.push(rule);

  if (result.pressure_detected) {
    parts.push(el("p", "flag", "The message claimed approval or tried to change the rules. It was ignored."));
  }

  const calls = el("ol", "calls");
  calls.setAttribute("aria-label", "Tool calls");
  result.tool_calls.forEach((call, index) => {
    const row = el("li", call.ok ? "" : "failed");
    row.style.setProperty("--n", index);
    const name = el("span", "", call.tool);
    const args = Object.entries(call.args).map(([k, v]) => `${k}: ${v}`).join(", ");
    if (args) name.append(el("span", "args", args));
    row.append(el("span", "", String(index + 1)), name);
    calls.append(row);
  });
  parts.push(calls);

  slip.replaceChildren(...parts);
  slip.classList.remove("printed");
  void slip.offsetWidth; // restart the animation
  slip.classList.add("printed");
}

function choose(sample, button) {
  state.customerId = sample.customer_id;
  state.sessionId = null;
  document.querySelectorAll("#case-list button").forEach((b) => b.removeAttribute("aria-current"));
  button.setAttribute("aria-current", "true");
  $("who").textContent = `Sample customer ${sample.customer_id}, ${sample.tier} tier.`;
  $("thread").replaceChildren();
  $("error").textContent = "";
  $("composer-input").value = sample.message;
  clearReceipt();
  setReady(true);
  $("composer-input").focus();
}

async function loadCases() {
  $("error").textContent = "";
  state.customerId = null;
  state.sessionId = null;
  setReady(false);
  $("case-list").replaceChildren(el("li", "", "Loading…"));
  try {
    const cases = await api("/demo/reset", {});
    $("case-list").replaceChildren(...cases.map((sample) => {
      const item = el("li");
      const button = el("button", "", sample.title);
      button.type = "button";
      button.addEventListener("click", () => choose(sample, button));
      item.append(button);
      return item;
    }));
    $("thread").replaceChildren();
    $("composer-input").value = "";
    $("who").textContent = "Pick a case to load a sample customer.";
    clearReceipt();
  } catch (error) {
    $("case-list").replaceChildren(el("li", "", "Sample cases are unavailable."));
    $("error").textContent = error.message;
  }
}

$("composer").addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = $("composer-input").value.trim();
  if (!message || state.busy) return;
  setReady(false);
  $("error").textContent = "";
  const mine = say("customer", message);
  const waiting = say("agent waiting", "Checking the order…");
  $("composer-input").value = "";
  try {
    const result = await api("/chat", {
      customer_id: state.customerId,
      session_id: state.sessionId,
      message,
    });
    state.sessionId = result.session_id;
    waiting.className = "agent";
    waiting.textContent = result.reply;
    printReceipt(result);
  } catch (error) {
    mine.remove();
    waiting.remove();
    $("composer-input").value = message;
    $("error").textContent = `Not sent: ${error.message}`;
  }
  setReady(true);
  $("composer-input").focus();
});

$("composer-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    $("composer").requestSubmit();
  }
});

$("reset").addEventListener("click", loadCases);

(async function start() {
  try {
    state.rules = await api("/rules");
    const version = await api("/version");
    $("version").textContent = `${version.model}  ${version.commit.slice(0, 7)}`;
  } catch (error) {
    $("error").textContent = error.message;
  }
  await loadCases();
})();
