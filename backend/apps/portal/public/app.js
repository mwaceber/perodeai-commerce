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
let previousSearch="";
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
  previousSearch="";
  byId("matches").replaceChildren();
  byId("lookup").reset();
  byId("lookup").elements.language.value=say("en","sw");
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

function explainProducts(evidence) {
  const {qualification,customers,stock,channels,demand,retention_holdout:hold,sentiment,journeys}=report;
  const titles=say(["Weekly seasonality","Retention","Buyer segments","Campaigns","Purchasing and prices","Shopper journeys","Complaints","Channel profit","Shopping assistant"],
    ["Mauzo ya wiki","Kudumisha wateja","Makundi ya wateja","Kampeni","Ununuzi na bei","Hatua za wateja","Malalamiko","Faida kwa njia","Msaidizi wa ununuzi"]);
  const tips=say([
    "Average of four matching weekdays. Gaps count as zero. Check delayed uploads.",
    "75 means 1.5 usual visit intervals overdue. This index is not a probability. Check service before outreach.",
    "RFM ranks run from 1 to 5 for recency, frequency and spend among displayed buyers. Get consent before marketing.",
    "Review measured costs and run a small controlled experiment before changing spend.",
    "One standard deviation of demand over lead time, plus a seven-day review cycle. Check inbound stock. Prices are scenarios.",
    "Consenting visits only. Out-of-order events can reflect network delays.",
    "Keyword signals need human review. Compare negative counts over two 30-day periods.",
    "Sales less product cost and recorded marketing spend. Unknown spend leaves contribution blank.",
    "Search products, then ask ‘cheapest’. Verify the warehouse and price before confirming checkout."
  ],[
    "Wastani wa siku sawa katika wiki nne. Siku bila rekodi huhesabiwa sifuri. Kagua rekodi zilizochelewa.",
    "75 ni mara 1.5 ya muda wa kawaida kati ya ziara. Huu si uwezekano. Kagua huduma kabla ya kuwasiliana.",
    "Alama za RFM ni 1 hadi 5 kwa muda tangu ununuzi, marudio na thamani. Pata idhini kabla ya kutangaza.",
    "Kagua gharama na ujaribu kwa kiwango kidogo kabla ya kubadili bajeti.",
    "Akiba hutumia mkengeuko sanifu wa mahitaji wakati wa kusubiri bidhaa. Kagua bidhaa zinazokuja na bei za majaribio.",
    "Ziara zenye idhini pekee. Matukio yanaweza kuchelewa kwa sababu ya mtandao.",
    "Kagua maana ya maneno. Linganisha malalamiko katika vipindi viwili vya siku 30.",
    "Mauzo baada ya gharama za bidhaa na matangazo. Bila gharama za matangazo, faida huachwa wazi.",
    "Tafuta bidhaa kisha uliza ‘nafuu’. Hakiki ghala na bei kabla ya kuthibitisha mauzo."
  ]);
  const action={
    observe:say("Observe","Fuatilia"),check_service:say("Check service","Kagua huduma"),
    review_winback:say("Review reactivation","Kagua uwezekano wa kurejesha mteja"),
    first_purchase_followup:say("First order follow-up","Fuatilia ununuzi wa kwanza"),
    thank_repeat_buyer:say("Thank loyal buyer","Mshukuru mteja wa mara kwa mara"),
    collect_evidence:say("Collect more data","Kusanya data zaidi"),review_loss:say("Review loss","Kagua hasara"),
    test_small_increment:say("Test small increment","Jaribu ongezeko dogo"),verify_cost_and_spend:say("Check costs","Kagua gharama")
  };
  const season=demand.seasonal;
  const rows=[
    season.daily.map(r=>[r.date,decimal(r.units),money(r.revenue)]),
    customers.filter(c=>c.overdue_index!==null).sort((a,b)=>b.overdue_index-a.overdue_index).map(c=>[c.id.slice(0,8),c.overdue_index,action[c.intervention]]),
    customers.map(c=>[c.id.slice(0,8),c.rfm || "—",money(c.monetary),action[c.intervention]]),
    channels.filter(c=>c.campaign).map(c=>[c.campaign,"ROI "+(c.roi_pct===null ? "—" : decimal(c.roi_pct)+"%"),action[c.budget_review]]),
    stock.map(r=>[r.product,r.variant,r.lead_days+(r.lead_observations ? "" : "*"),decimal(r.safety_stock),decimal(r.suggested_units),decimal(r.stockout_in_days),...r.price_scenarios.map(x=>money(x.margin))]),
    journeys.map(r=>[r.campaign,r.started+" → "+r.progressed,r.out_of_order]),
    sentiment.topics.map(t=>[swahili ? ({delivery:"Ufikishaji",price:"Bei",quality:"Ubora",service:"Huduma",other:"Nyingine"})[t.topic] : t.topic,t.prior+" → "+t.recent]),
    channels.map(c=>[c.channel,c.campaign,money(c.contribution),c.bottleneck==="discovery" ? say("Discovery","Utafutaji") : c.bottleneck ? say("Checkout","Malipo") : "—"]),
    []
  ];
  const captions=say(["Date · units · revenue","Buyer · index · review","Buyer · RFM · spend · review","Campaign · ROI · review",
    "Lead days (* assumed) · buffer · suggested units · days to stockout · margin at −5% / +5% price",
    "Campaign · views → carts · out of order","Topic · previous → recent","Channel · campaign · contribution · bottleneck",""],
    ["Tarehe · idadi · mauzo","Mteja · alama · hatua","Mteja · RFM · matumizi · hatua","Kampeni · ROI · hatua",
    "Siku za kusubiri (* makadirio) · akiba · idadi ya kuagiza · siku za kuisha · faida bei ikibadilika −5% / +5%",
    "Kampeni · ziara → vikapu · matukio yaliyopishana","Mada · awali → sasa","Njia · kampeni · faida · kikwazo",""]);
  const warning=element("p",say("Exploratory only. Counts show available evidence. No automatic actions.","Makadirio ya majaribio. Idadi inaonyesha data iliyopo. Hakuna hatua ya moja kwa moja."));
  evidence.append(warning);
  qualification.checks.forEach((check,i)=>{
    const part=element("details","");
    part.append(element("summary",titles[i]+" · "+check.count),element("p",tips[i]));
    if (i===0 && season.folds) part.append(element("small",say("Daily revenue error vs last week · ","Hitilafu ya mauzo kwa siku dhidi ya wiki iliyopita · ")+money(season.evaluation.revenue.daily_mae)+" / "+money(season.evaluation.revenue.previous_week_mae)));
    const watch=season.monitoring?.revenue;
    if (i===0 && watch) {
      part.append(element("small",say("Historical daily error, 90th percentile · ","Hitilafu ya kila siku, asilimia ya 90 · ")+money(watch.p90_error)+
        say(" · Held-out coverage "," · Uwiano wa siku ndani ya makadirio ")+decimal(watch.coverage)));
      if (watch.drift_review) part.append(element("strong",say("Recent errors more than doubled. Review the data.","Hitilafu zimeongezeka zaidi ya mara mbili. Kagua data.")));
    }
    if (i===1 && hold.eligible) part.append(element("small",say("60-day precision / recall · ","Usahihi / kiwango cha waliobainika kwa siku 60 · ")+decimal(hold.precision)+" / "+decimal(hold.recall)));
    if (!check.count) part.append(element("small",say("Insufficient evidence. Review the underlying records.","Data haitoshi. Kagua rekodi za awali.")));
    if (rows[i].length) part.append(element("small",captions[i]));
    for (const row of rows[i].slice(0,25)) part.append(element("p",row.filter(v=>v!=="").join(" · ")));
    if (rows[i].length>25) part.append(element("small",say("Showing the first 25.","Rekodi 25 za kwanza.")));
    evidence.append(part);
  });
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
  explainProducts(evidence);
  if (swahili) return;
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
  byId("matches").replaceChildren();
  byId("evidence").replaceChildren();
  byId("evidence").hidden = view !== "insights";
  byId("lookup").hidden = view !== "lookup";
  for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.view === view));
  const limit = (key) => report.quality.limited_to_500_rows.includes(key) ? " Showing 500 results." : "";
  if (view === "stock") {
    heading.textContent = say("Available stock","Bidhaa zilizopo");
    context.textContent = say("Active products across branches, after reservations.","Bidhaa zilizopo katika matawi baada ya kuweka kando maagizo.") + limit("stock");
    table([say("Item","Bidhaa"), say("Available","Zilizopo"), say("Price","Bei"), say("Unit margin","Faida kwa bidhaa"), say("Days of cover","Siku zilizobaki")],
      report.stock.map(r => [r.product + " · " + r.variant, decimal(r.available) + " " + r.unit_code,
        money(r.price), money(r.unit_margin), decimal(r.days_of_cover)]),
      say("No active products yet.","Hakuna bidhaa hai bado."));
  } else if (view === "insights") {
    heading.textContent = say("How the estimates work","Ufafanuzi wa makadirio");
    context.textContent = say("Based on your business records. Check for delayed uploads before acting.","Kutoka rekodi za biashara yako. Kagua data iliyochelewa kabla ya kuchukua hatua.");
    showInsights();
  } else if (view === "sales") {
    heading.textContent = say("Channel performance","Matokeo kwa njia za mauzo");
    context.textContent = say("All recorded orders, net of returns. Unlinked sales remain unattributed.","Mauzo baada ya marejesho. Mauzo bila kiungo hayahusishwi na kampeni.") + limit("channels");
    table([say("Channel","Njia"), say("Orders","Maagizo"), say("Revenue","Mauzo"), say("Spend","Gharama"), "ROAS"],
      report.channels.map(r => [r.channel + (r.campaign ? " · " + r.campaign : ""), r.orders,
        money(r.revenue), money(r.spend), r.roas == null ? "—" : decimal(r.roas) + "×"]),
      say("No channel activity yet.","Hakuna shughuli bado."));
  } else if (view === "accounts") {
    heading.textContent = say("Trial balance","Mizania ya majaribio");
    context.textContent = "Loading account totals…";
    try {
      const rows = await api(root() + "accounting/trial-balance/?limit=100");
      if (ticket !== current) return;
      context.textContent = "Gross debits and credits since activation." + (rows.length === 100 ? " Showing first 100 accounts." : "");
      table([say("Account","Akaunti"), say("Class","Kundi"), say("Debit","Debiti"), say("Credit","Krediti")],
        rows.map(r => [r.code, r.classification, money(r.debit), money(r.credit)]),
        say("Accounting has not been enabled for this business.","Mfumo wa uhasibu haujawashwa kwa biashara hii."));
    } catch (error) {
      if (ticket === current) { context.textContent = ""; failure(error); }
    }
  } else {
    heading.textContent = say("Find products","Tafuta bidhaa");
    context.textContent = say("Check catalogue prices and stock across branches. Results do not reserve stock.","Kagua bei na upatikanaji katika matawi. Kutafuta hakuzuii bidhaa.");
  }
}

submit("lookup", async (data, ticket) => {
  byId("answer").textContent = "";
  byId("matches").replaceChildren();
  if (previousSearch) data.previous=previousSearch;
  const result = await api(root() + "insights/assistant/", data);
  if (ticket !== current) return;
  byId("answer").lang = data.language;
  previousSearch=result.context;
  byId("answer").textContent = result.answer;
  for (const item of result.products) {
    if (scaled(item.available,6)<=0n || scaled(item.price,4)<=0n) continue;
    const button=element("button",(data.language==="sw" ? "Kagua mauzo · " : "Review checkout · ")+item.sku);
    button.type="button";
    button.onclick=()=>{if(ticket===current) retail.review(item.sku);};
    byId("matches").append(button);
  }
});

async function refresh() {
  clearWorkspace();
  const ticket = current;
  notice.textContent = say("Updating your overview…","Tunahuisha muhtasari…");
  try {
    const data = await api(root() + "insights/overview/");
    if (ticket !== current) return;
    report = data;
    byId("day").textContent = data.date + " · " + data.currency;
    const cards = [[say("Today’s net sales","Mauzo halisi leo"), money(data.today.revenue)],
      [say("Gross profit today","Faida ghafi leo"), money(data.today.gross_profit)], [say("Orders today","Maagizo leo"), data.today.orders]];
    for (const [label, amount] of cards) {
      const card = element("article", label);
      card.append(element("strong", amount));
      byId("summary").append(card);
    }
    chart();
    byId("action").textContent = say(data.recommendation,
      data.stock.some(r=>r.review_reorder) ? "Kagua bidhaa zinazoweza kuisha ndani ya siku saba na muda wa kusubiri usambazaji." :
      data.demand.units_next_7d===null ? "Kusanya mauzo ya wiki nzima na kagua siku bila rekodi." : "Linganisha bidhaa zilizopo na mauzo ya wiki iliyopita.");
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
