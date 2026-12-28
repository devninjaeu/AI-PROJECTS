"use strict";

const $ = (id) => document.getElementById(id);
const euro = new Intl.NumberFormat("en-GB", { style: "currency", currency: "EUR", maximumFractionDigits: 0 });
const number = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });

// Builds elements with textContent only, so data can never be read as HTML.
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null));
  return node;
}

async function api(path, body) {
  const options = body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const response = await fetch(path, options);
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(typeof detail.detail === "string" ? detail.detail : `The request failed (${response.status}).`);
  }
  return response.json();
}

const problem = (error) => el("p", { className: "high", textContent: error.message });

function risk(order) {
  if (order.risk === null) return el("span", { textContent: "Not scored" });
  const level = order.risk >= 0.5 ? "high" : order.risk >= 0.3 ? "mid" : "low";
  const text = order.status === "overdue" ? "Overdue" : `${Math.round(order.risk * 100)}%`;
  return el("span", { className: level, textContent: text });
}

function table(rows) {
  if (!rows.length) return null;
  const names = Object.keys(rows[0]);
  const show = (v) => (typeof v === "number" ? number.format(v) : String(v ?? ""));
  return el("table", {},
    el("thead", {}, el("tr", {}, ...names.map((n) => el("th", { textContent: n.replaceAll("_", " ") })))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, ...names.map((n) => el("td", { textContent: show(r[n]) }))))));
}

async function open(line, row) {
  document.querySelectorAll("#orders tr").forEach((r) => r.setAttribute("aria-selected", r === row));
  $("detail").replaceChildren(el("p", { className: "hint", textContent: "Loading…" }));
  try {
    const data = await api(`api/orders/${line}`);
    if (row.getAttribute("aria-selected") === "true") show(data, line, row);
  } catch (error) {
    $("detail").replaceChildren(problem(error));
  }
}

function show({ order, recommendation: advice, decisions }, line, row) {
  const comment = el("textarea", { id: "comment", rows: 2, maxLength: 500 });
  const status = el("div");
  const decide = (decision) => async (event) => {
    const buttons = event.target.parentElement.querySelectorAll("button");
    buttons.forEach((b) => (b.disabled = true));
    try {
      await api(`api/orders/${line}/decisions`, { decision, action: advice.action, comment: comment.value });
      await open(line, row);
    } catch (error) {
      status.replaceChildren(problem(error));
      buttons.forEach((b) => (b.disabled = false));
    }
  };
  $("detail").replaceChildren(
    el("h2", { textContent: advice.headline }),
    el("p", { className: "small", textContent: `${order.order_line} · ${order.supplier_name} · ${order.description} · plant ${order.plant}` }),
    el("p", { textContent: advice.explanation }),
    order.reasons.length ? el("h3", { textContent: "Why it is at risk" }) : null,
    el("ul", {}, ...order.reasons.map((r) => el("li", { textContent: r }))),
    advice.contract.length ? el("h3", { textContent: "What the contract says" }) : null,
    ...advice.contract.map((c) => el("blockquote", {}, el("strong", { textContent: `${c.section}. ` }), c.text)),
    el("h3", {}, el("label", { htmlFor: "comment", textContent: "Your decision" })),
    comment,
    el("p", { className: "row" },
      el("button", { type: "button", textContent: "Approve", onclick: decide("approve") }),
      el("button", { type: "button", className: "second", textContent: "Reject", onclick: decide("reject") })),
    status,
    el("p", { className: "small", textContent: "This records your decision. It does not change SAP." }),
    ...decisions.map((d) => el("p", { className: "small", textContent:
      `${new Date(d.decided_at).toLocaleString()}: ${d.decided_by} chose to ${d.decision}${d.comment ? ` (${d.comment})` : ""}` })));
}

$("ask").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.target.querySelector("button");
  button.disabled = true;
  $("answer").replaceChildren(el("p", { className: "hint", textContent: "Looking…" }));
  try {
    const answer = await api("api/ask", { question: $("question").value });
    const rows = table(answer.rows);
    $("answer").replaceChildren(...[
      el("p", { textContent: answer.text }), rows && el("div", { className: "scroll" }, rows),
      answer.sql && el("details", {}, el("summary", { textContent: "Show the SQL" }), el("pre", { textContent: answer.sql })),
    ].filter(Boolean));
  } catch (error) {
    $("answer").replaceChildren(problem(error));
  }
  button.disabled = false;
});

async function start() {
  try {
    const { platform, user, summary, orders, suggested_questions: questions } = await api("api/overview");
    $("platform").textContent = `${platform} · ${user}`;
    const cards = [
      [number.format(summary.open_lines), "open order lines"], [number.format(summary.overdue_lines), "overdue"],
      [number.format(summary.high_risk_lines), "likely to be late"], [euro.format(summary.value_at_risk), "value at risk"],
    ];
    $("summary").replaceChildren(...cards.map(([v, t]) => el("div", {}, el("strong", { textContent: v }), el("span", { textContent: t }))));
    $("suggestions").replaceChildren(...questions.map((value) => el("option", { value })));
    $("orders").replaceChildren(...orders.map((o) => {
      const row = el("tr");
      row.append(
        el("td", {}, el("button", { type: "button", textContent: o.order_line, onclick: () => open(o.order_line, row) })),
        el("td", { textContent: o.supplier_name }), el("td", { textContent: o.description }),
        el("td", { textContent: o.due_date }), el("td", { className: "num", textContent: euro.format(o.order_value) }),
        el("td", {}, risk(o)));
      return row;
    }));
  } catch (error) {
    $("summary").replaceChildren(problem(error));
  }
}

start();
