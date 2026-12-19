"use strict";

const byId = (id) => document.getElementById(id);
const business = byId("business");
const notice = byId("notice");
const tabs = document.querySelectorAll("nav button");
const element = (tag, text) => {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
};
let current = 0;
let report;
let active = "stock";
let pending;
let principal;
const root = () => "organizations/" + business.value + "/";
const decimal = (value) => {
  if (value == null) return "—";
  const [whole, fraction = ""] = String(value).split(".");
  const significant = fraction.replace(/0+$/, "");
  return (whole === "-0" ? "-0" : BigInt(whole).toLocaleString("en-TZ")) + (significant ? "." + significant : "");
};
const money = (value) => value == null ? "—" : report.currency + " " + decimal(value);

async function api(path, body, key) {
  const options = {cache: "no-store", credentials: "same-origin", mode: "same-origin"};
  if (body) {
    const token = await api("auth/csrf/");
    options.method = "POST";
    options.headers = {"Content-Type": "application/json", "X-CSRFToken": token.csrf_token};
    if (key && path.includes("/retail/")) options.headers["Retail-Actor"] = principal;
    if (key) options.headers["Idempotency-Key"] = key;
    options.body = JSON.stringify(body);
  }
  options.signal = AbortSignal.timeout(25000);
  const response = await fetch("/api/v1/" + path, options);
  if (!response.ok) throw new Error(String(response.status));
  return response.status === 204 ? null : response.json();
}

function failure(error) {
  notice.textContent = ({
    "400": "Check your details and try again.",
    "403": "Access denied. Check your account, permissions or session.",
    "409": "These details conflict with an existing record. Check before retrying.",
    "429": "Please wait before trying again."
  })[error.message] || "Unable to connect. Check your connection and retry.";
}

function clearWorkspace() {
  current++;
  report = null;
  retail.clear();
  byId("workspace").hidden = true;
  byId("lookup").reset();
  for (const id of ["grid", "chart", "evidence", "summary", "action", "answer", "context", "day"]) {
    byId(id).replaceChildren();
  }
}

function signIn() {
  byId("access").close();
  clearWorkspace();
  business.replaceChildren();
  pending = null;
  byId("onboard").reset();
  byId("session").hidden = byId("onboard").hidden = true;
  byId("welcome").hidden = false;
  notice.textContent = "";
}

async function organizations() {
  principal = (await api("auth/me/")).principal_id;
  const list = await api("organizations/");
  business.replaceChildren();
  for (const org of list) {
    if (["owner", "admin"].includes(org.role_code)) {
      const option = new Option(org.display_name, org.organization_id);
      option.dataset.role = org.role_code;
      business.add(option);
    }
  }
  byId("session").hidden = false;
  byId("welcome").hidden = true;
  byId("onboard").hidden = list.length !== 0;
  business.hidden = !business.value;
  notice.textContent = "";
  if (business.value) await refresh();
  else if (list.length) notice.textContent = "This workspace requires owner or admin access.";
}

function submit(id, handler) {
  const form = byId(id);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    button.disabled = true;
    notice.textContent = "";
    const ticket = current;
    try {
      await handler(Object.fromEntries(new FormData(form)), ticket);
    } catch (error) {
      if (ticket === current) failure(error);
    } finally {
      button.disabled = false;
    }
  });
}

submit("login", async (data) => {
  try {
    await api("auth/login/", data);
  } finally {
    byId("login").elements.password.value = "";
  }
  await organizations();
});

// Single-use account tokens never enter the retail command register or storage.
const access = byId("access");
const accessForm = byId("access-form");
function accessDialog(activation) {
  const action = activation ? "Activate account" : "Join business";
  accessForm.reset();
  byId("access-feedback").textContent = "";
  byId("access-title").textContent = byId("access-submit").textContent = action;
  byId("access-help").textContent = activation
    ? "Use the activation email first. Then sign in and join with the separate membership invitation."
    : "Sign in with the invited email address. Only accept an invitation from a business you recognize.";
  byId("access-token-label").textContent = activation ? "Activation token" : "Membership invitation token";
  accessForm.elements.password.disabled = byId("activation-password").hidden = !activation;
  access.showModal();
  accessForm.elements.token.focus();
}
byId("start-activation").onclick = () => accessDialog(true);
byId("join-business").onclick = () => accessDialog(false);
byId("access-close").onclick = () => access.close();
access.onclose = () => accessForm.reset();
access.oncancel = e => { if (byId("access-submit").disabled) e.preventDefault(); };
accessForm.onsubmit = async e => {
  e.preventDefault();
  if (byId("access-submit").disabled) return;
  const activation = !accessForm.elements.password.disabled;
  byId("access-close").disabled = byId("access-submit").disabled = true;
  byId("access-feedback").textContent = "";
  try {
    await api(activation ? "auth/activate/" : "organizations/invitations/accept/",
      Object.fromEntries(new FormData(accessForm)));
  } catch (error) {
    byId("access-feedback").textContent = error.message === "429" ? "Please wait before trying again." :
      error.message === "400" ? "Check the token and account. The token may have expired or already been used." :
      "Result uncertain. Close and sign in again to check your account before retrying.";
    return;
  } finally {
    accessForm.reset();
    byId("access-close").disabled = byId("access-submit").disabled = false;
  }
  access.close();
  if (activation) {
    notice.textContent = "Account activated. Sign in to accept your invitation.";
    byId("login").elements.email.focus();
  } else {
    try {
      await organizations();
      notice.textContent = "Invitation accepted. " + notice.textContent;
    } catch { notice.textContent = "Invitation accepted. Sign in again to refresh your memberships."; }
  }
};

submit("onboard", async (data, ticket) => {
  const payload = {...data, business_type: "retail", base_currency: "TZS", timezone: "Africa/Dar_es_Salaam"};
  const body = JSON.stringify(payload);
  if (pending?.body !== body) pending = {body, key: crypto.randomUUID()};
  await api("organizations/onboard/", payload, pending.key);
  if (ticket !== current) return;
  pending = null;
  await organizations();
});

byId("logout").onclick = async () => {
  clearWorkspace();
  byId("logout").disabled = business.disabled = true;
  try {
    await api("auth/logout/", {});
    signIn();
  } catch (error) {
    if (error.message === "403") signIn();
    else notice.textContent = "Sign-out not confirmed. Reconnect and sign out again.";
  } finally {
    byId("logout").disabled = business.disabled = false;
  }
};

function table(headings, rows, empty) {
  const grid = byId("grid");
  if (!rows.length) {
    grid.textContent = empty;
    return;
  }
  const node = document.createElement("table");
  const head = node.createTHead().insertRow();
  for (const title of headings) head.append(element("th", title));
  const body = node.createTBody();
  for (const cells of rows) {
    const row = body.insertRow();
    for (const value of cells) row.insertCell().textContent = value;
  }
  grid.replaceChildren(node);
}

function chart() {
  const values = new Map(report.checkout_history.map((item) => [item.day, item.revenue]));
  const date = new Date(report.date + "T00:00:00Z");
  const entries = Array.from({length: 7}, (_, i) => {
    const day = new Date(date.getTime() - (7 - i) * 86400000);
    return [day.toISOString().slice(0, 10), day.toLocaleDateString("en-GB",
      {day:"numeric", month:"short", timeZone:"UTC"})];
  });
  if (!entries.some(([key]) => values.has(key))) {
    byId("chart").append(element("p", "No checkouts recorded for these dates. Today’s figures appear above."));
    return;
  }
  const max = Math.max(1, ...entries.map(([key]) => Number(values.get(key) || 0)));
  for (const [key, label] of entries) {
    const group = element("div", label);
    const meter = document.createElement("meter");
    meter.max = max;
    meter.value = Number(values.get(key) || 0);
    meter.setAttribute("aria-label", label);
    group.append(meter, element("span", decimal(values.get(key))));
    byId("chart").append(group);
  }
}

function showInsights() {
  const {demand, sentiment, customers, quality} = report;
  const evidence = byId("evidence");
  const inactive = customers.filter(r => r.inactive).length;
  const repeats = customers.filter(r => r.frequency > 1).length;
  const {folds, mae_revenue} = demand.backtest;
  const estimate = demand.revenue_next_7d == null
    ? "There is too little recent sales history to show an estimate."
    : "Repeating last week’s recorded sales gives " + money(demand.revenue_next_7d)
      + " for the next seven days. This estimate is exploratory.";
  const error = folds
    ? "Average absolute error across " + folds + " past weeks was " + money(mae_revenue) + "."
    : "Two complete weeks are needed for a historical comparison.";
  const notes = [
    ["Demand outlook", estimate, error + " " + demand.caveat],
    ["Data coverage", demand.history_days + " calendar days, including "
      + quality.gap_days_assumed_zero + " gaps treated as zero sales.", demand.basis],
    ["Customer activity", repeats + " repeat buyers. " + inactive + " buyers inactive for at least "
      + report.inactivity_threshold_days + " days.", "Based on " + customers.length
      + (quality.limited_to_500_rows.includes("customers") ? " recent customer records." : " customer records.")
      + " Inactivity alone cannot establish churn."],
    ["Customer feedback", sentiment.positive + " positive · " + sentiment.negative + " negative · "
      + sentiment.uncertain + " uncertain", sentiment.method]
  ];
  for (const [title, detail, note] of notes) {
    const group = document.createElement("section");
    group.append(element("h3", title), element("p", detail), element("small", note));
    evidence.append(group);
  }
}

async function render(view) {
  const ticket = ++current;
  active = view;
  const context = byId("context");
  const heading = byId("heading");
  notice.textContent = "";
  byId("grid").replaceChildren();
  byId("answer").replaceChildren();
  byId("evidence").replaceChildren();
  byId("evidence").hidden = view !== "insights";
  byId("lookup").hidden = view !== "lookup";
  for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.view === view));
  const limit = (key) => report.quality.limited_to_500_rows.includes(key) ? " Showing 500 results." : "";
  if (view === "stock") {
    heading.textContent = "Available stock";
    context.textContent = "Active products across branches, after reservations." + limit("stock");
    table(["Item", "Available", "Price", "Unit margin", "Days of cover"],
      report.stock.map(r => [r.product + " · " + r.variant, decimal(r.available) + " " + r.unit_code,
        money(r.price), money(r.unit_margin), decimal(r.days_of_cover)]),
      "No active products yet.");
  } else if (view === "insights") {
    heading.textContent = "How the estimates work";
    context.textContent = "Based on your business records. Check for delayed uploads before acting.";
    showInsights();
  } else if (view === "sales") {
    heading.textContent = "Channel performance";
    context.textContent = "All recorded orders, net of returns. Unlinked sales remain unattributed." + limit("channels");
    table(["Channel", "Orders", "Revenue", "Spend", "ROAS"],
      report.channels.map(r => [r.channel + (r.campaign ? " · " + r.campaign : ""), r.orders,
        money(r.revenue), money(r.spend), r.roas == null ? "—" : decimal(r.roas) + "×"]),
      "No channel activity yet.");
  } else if (view === "accounts") {
    heading.textContent = "Trial balance";
    context.textContent = "Loading account totals…";
    try {
      const rows = await api(root() + "accounting/trial-balance/?limit=100");
      if (ticket !== current) return;
      context.textContent = "Gross debits and credits since activation." + (rows.length === 100 ? " Showing first 100 accounts." : "");
      table(["Account", "Class", "Debit", "Credit"],
        rows.map(r => [r.code, r.classification, money(r.debit), money(r.credit)]),
        "Accounting has not been enabled for this business.");
    } catch (error) {
      if (ticket === current) { context.textContent = ""; failure(error); }
    }
  } else {
    heading.textContent = "Find products";
    context.textContent = "Check catalogue prices and stock across branches. Results do not reserve stock.";
  }
}

submit("lookup", async (data, ticket) => {
  byId("answer").textContent = "";
  const result = await api(root() + "insights/assistant/", data);
  if (ticket !== current) return;
  byId("answer").lang = data.language;
  byId("answer").textContent = result.answer;
});

async function refresh() {
  clearWorkspace();
  const ticket = current;
  notice.textContent = "Updating your overview…";
  try {
    const data = await api(root() + "insights/overview/");
    if (ticket !== current) return;
    report = data;
    byId("day").textContent = data.date + " · " + data.currency;
    const cards = [["Today’s net sales", money(data.today.revenue)],
      ["Gross profit today", money(data.today.gross_profit)], ["Orders today", data.today.orders]];
    for (const [label, amount] of cards) {
      const card = element("article", label);
      card.append(element("strong", amount));
      byId("summary").append(card);
    }
    chart();
    byId("action").textContent = data.recommendation;
    retail.resume();
    byId("workspace").hidden = false;
    await render(active);
  } catch (error) {
    if (ticket !== current) return;
    if (error.message === "403") signIn();
    failure(error);
    notice.append(" ", element("button", "Retry"));
    notice.lastChild.onclick = () => organizations().catch(failure);
  }
}

const retail = retailWorkspace();
business.onchange = byId("refresh").onclick = refresh;
for (const tab of tabs) tab.onclick = () => render(tab.dataset.view);
window.addEventListener("offline", () => { notice.textContent = "Offline. Refresh after reconnecting to check current figures."; });
window.addEventListener("online", () => { if (report && !byId("retail").open) refresh(); });
window.addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });
organizations().catch(error => {
  signIn();
  if (error.message !== "403") failure(error);
});
