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
const managesStock = () => business.selectedOptions[0]?.dataset.role === "manager";
const atCounter = () => ["staff","manager"].includes(business.selectedOptions[0]?.dataset.role);
const root = () => "organizations/" + business.value + "/";
const decimal = (value) => {
  if (value == null) return "—";
  const [whole, fraction = ""] = String(value).split(".");
  const significant = fraction.replace(/0+$/, "");
  return (whole === "-0" ? "-0" : BigInt(whole).toLocaleString("en-TZ")) + (significant ? "." + significant : "");
};
const money = (value) => value == null ? "—" : report.currency + " " + decimal(value);

// Only invalidation crosses tabs. No credentials, business identifiers or records.
const sessionChanges = "BroadcastChannel" in window ? new BroadcastChannel("perodeai.session") : null;
let expiryTimer, deadline, sessionEpoch = 0;
function lockScreen() {
  signIn();
  notice.textContent = say("Session changed or expired. Sign in again.","Kipindi kimebadilika au kuisha. Ingia tena.");
}
function expireAfter(seconds) {
  clearTimeout(expiryTimer);
  deadline = Date.now()+seconds*1000;
  expiryTimer = setTimeout(lockScreen,seconds*1000);
}
if (sessionChanges) sessionChanges.onmessage = lockScreen;
// Conceal cached records before leaving a tab. A different browser session
// or a remote permission change may have taken effect while it was hidden.
let visibilityCheck = 0;
document.addEventListener("visibilitychange",async ()=>{
  const ticket = ++visibilityCheck;
  if (document.hidden) {
    if (principal) document.body.classList.add("checking-access");
    return;
  }
  if (deadline && Date.now()>=deadline) return lockScreen();
  if (!document.body.classList.contains("checking-access")) return;
  const epoch = sessionEpoch;
  const selected = business.selectedOptions[0];
  const snapshot = report;
  try {
    const memberships = await api("organizations/");
    if (ticket!==visibilityCheck || epoch!==sessionEpoch) return;
    if (selected && !memberships.some(m=>m.organization_id===selected.value &&
        m.display_name===selected.text && m.role_code===selected.dataset.role &&
        m.branch_scope===selected.dataset.scope)) return lockScreen();
    if (atCounter() && snapshot) {
      const fresh = await api(root()+"retail/counter/options/");
      if (ticket!==visibilityCheck || epoch!==sessionEpoch) return;
      if (JSON.stringify(fresh.warehouses)!==JSON.stringify(snapshot.warehouses)) return lockScreen();
    }
    document.body.classList.remove("checking-access");
  } catch {
    if (ticket===visibilityCheck && epoch===sessionEpoch) lockScreen();
  }
});

const stepDialog = byId("step-up");
const stepForm = byId("step-up-form");
let finishVerification;
function finishStep(verified) {
  const done = finishVerification;
  finishVerification = null;
  stepForm.reset();
  byId("step-up-error").textContent = "";
  stepDialog.close();
  done?.(verified);
}
function confirmSession() {
  if (finishVerification) return Promise.resolve(false);
  return new Promise(resolve=>{
    finishVerification = resolve;
    stepDialog.showModal();
    stepForm.elements.code.focus();
  });
}
stepDialog.oncancel = event => {
  event.preventDefault();
  if (!byId("step-up-submit").disabled) finishStep(false);
};
byId("step-up-cancel").onclick = () => finishStep(false);
stepForm.onsubmit = async event => {
  event.preventDefault();
  if (byId("step-up-submit").disabled) return;
  byId("step-up-submit").disabled = byId("step-up-cancel").disabled = true;
  const ticket = finishVerification;
  const code = stepForm.elements.code.value;
  stepForm.reset();
  try {
    await api("auth/step-up/",{code});
    if (ticket===finishVerification) finishStep(true);
  } catch (error) {
    if (ticket!==finishVerification) return;
    byId("step-up-error").textContent = error.message==="429"
      ? say("Too many attempts. Try again later.","Umejaribu mara nyingi. Jaribu tena baadaye.")
      : say("Verification failed. Use a new code or cancel and sign in again.",
        "Uthibitishaji umeshindikana. Tumia msimbo mpya au ghairi na uingie tena.");
    stepForm.elements.code.focus();
  } finally {
    byId("step-up-submit").disabled = byId("step-up-cancel").disabled = false;
  }
};

async function api(path, body, key, retried=false) {
  const epoch = sessionEpoch;
  const actor = principal;
  const snapshot = report;
  const options = {cache: "no-store", credentials: "same-origin", mode: "same-origin"};
  if (actor && path.startsWith("organizations/")) options.headers = {"Workspace-Actor":actor};
  if (body) {
    const token = await api("auth/csrf/");
    if (epoch !== sessionEpoch || actor !== principal) throw new Error("403");
    options.method = "POST";
    options.headers = {"Content-Type": "application/json", "X-CSRFToken": token.csrf_token};
    if (actor) options.headers["Workspace-Actor"] = actor;
    if (key && path.includes("/retail/")) options.headers["Retail-Actor"] = actor;
    if (key) options.headers["Idempotency-Key"] = key;
    options.body = JSON.stringify(body);
  }
  options.signal = AbortSignal.timeout(25000);
  const started = Date.now();
  const response = await fetch("/api/v1/" + path, options);
  if (epoch !== sessionEpoch) throw new Error("403");
  if (response.status===403 && body && actor && !retried && path!=="auth/step-up/") {
    const denied = await response.clone().json().catch(()=>null);
    if (epoch !== sessionEpoch || actor !== principal) throw new Error("403");
    if (denied?.error?.code==="verification_required") {
      if (await confirmSession() && epoch===sessionEpoch && actor===principal && snapshot===report) {
        return api(path,body,key,true);
      }
      throw new Error("cancelled");
    }
  }
  if (response.status === 403 && snapshot && report === snapshot && path.startsWith("organizations/")) {
    signIn();
    notice.textContent = say("Access changed. Sign in again and check recent requests.",
      "Ruhusa zimebadilika. Ingia tena na ukague maombi ya hivi karibuni.");
  }
  if (!response.ok) throw new Error(String(response.status));
  const data = response.status === 204 ? null : await response.json();
  if (epoch !== sessionEpoch) throw new Error("403");
  if (["auth/login/","auth/logout/","auth/factor/","auth/password/reset/confirm/"].includes(path)) {
    sessionChanges?.postMessage("changed");
  }
  if (response.headers.has("X-Session-Remaining")) {
    const remaining = Number(response.headers.get("X-Session-Remaining")) - (Date.now()-started)/1000;
    if (!(remaining>0)) { lockScreen(); throw new Error("403"); }
    expireAfter(remaining);
  }
  return data;
}

function failure(error) {
  notice.textContent = ({
    cancelled: say("Verification cancelled. Nothing sent.","Uthibitishaji umeghairiwa. Hakuna kilichotumwa."),
    "400": say("Check your details and try again.","Kagua taarifa zako na ujaribu tena."),
    "403": say("Access denied. Check your account, permissions or session.","Huna ruhusa. Kagua akaunti na ruhusa zako."),
    "409": say("These details conflict with an existing record. Check before retrying.","Taarifa zinakinzana na rekodi iliyopo. Kagua kabla ya kujaribu tena."),
    "429": say("Please wait before trying again.","Subiri kabla ya kujaribu tena.")
  })[error.message] || say("Unable to connect. Check your connection and retry.","Hatukuweza kuunganisha. Kagua mtandao na ujaribu tena.");
}

let loadingTimer;
function stopLoading() {
  clearTimeout(loadingTimer);
  byId("report-loading").hidden = true;
  byId("workspace").removeAttribute("aria-busy");
}
function clearWorkspace() {
  stopLoading();
  current++;
  report = null;
  retail.clear();
  byId("workspace").hidden = true;
  previousSearch="";
  byId("matches").replaceChildren();
  byId("lookup").reset();
  byId("lookup").elements.language.value=say("en","sw");
  for (const id of ["counter-list","counter-info","counter-pages","grid", "chart", "evidence", "summary", "action", "answer", "context", "day"]) {
    byId(id).replaceChildren();
  }
}

function signIn() {
  sessionEpoch++;
  document.body.classList.remove("checking-access");
  finishStep(false);
  clearTimeout(expiryTimer);
  deadline = null;
  factor.close();
  clearFactor();
  byId("login").reset();
  byId("access").close();
  clearWorkspace();
  business.replaceChildren();
  pending = principal = null;
  byId("onboard").reset();
  byId("shop-review").replaceChildren();
  byId("session").hidden = byId("onboard").hidden = true;
  byId("welcome").hidden = false;
  notice.textContent = "";
}

async function organizations() {
  const ticket = current;
  const identity = await api("auth/me/");
  if (ticket !== current) return;
  principal = identity.principal_id;
  const list = await api("organizations/");
  if (ticket !== current) return;
  business.replaceChildren();
  for (const org of list) {
    if (["owner","admin","staff","manager"].includes(org.role_code)) {
      const option = new Option(org.display_name, org.organization_id);
      option.dataset.role = org.role_code;
      option.dataset.scope = org.branch_scope;
      business.add(option);
    }
  }
  byId("session").hidden = false;
  byId("welcome").hidden = true;
  byId("onboard").hidden = list.length !== 0;
  if (!list.length) reviewShop();
  else {
    pending=null;
    byId("onboard").reset();
    byId("shop-review").replaceChildren();
  }
  business.hidden = !business.value;
  notice.textContent = "";
  if (business.value) await refresh();
  else if (list.length) notice.textContent = say("No workspace tasks assigned. Contact your owner.","Hujapangiwa kazi. Wasiliana na mmiliki.");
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
      if (ticket === current) {
        failure(error);
        if (id==="login" && !byId("welcome").hidden) form.elements.password.focus();
      }
    } finally {
      button.disabled = false;
    }
  });
}

submit("login", async (data) => {
  let result;
  try {
    result = await api("auth/login/", data);
  } finally {
    byId("login").elements.password.value = "";
  }
  if (result.challenge) return showFactor(result);
  await organizations();
});

const factor = byId("factor");
const factorForm = byId("factor-form");
const codeList = byId("factor-codes").querySelector("ul");
function clearFactor() {
  factorForm.reset();
  byId("setup-key").textContent = "";
  byId("factor-error").textContent = "";
  codeList.replaceChildren();
}
function showFactor(result) {
  clearFactor();
  // A setup key or a one-time list should not stay visible on an idle device.
  expireAfter(300);
  const enroll = result.challenge === "enroll";
  const saved = Boolean(result.recovery_codes);
  byId("factor-codes").hidden = !saved;
  byId("factor-close").hidden = factorForm.hidden = saved;
  byId("factor-setup").hidden = factorForm.elements.email_code.disabled = !enroll;
  byId("replace-label").hidden = factorForm.elements.replace.disabled = enroll;
  byId("setup-key").textContent = result.setup_key || "";
  byId("factor-label").textContent = enroll
    ? say("Six-digit authenticator code","Msimbo wa tarakimu sita kutoka programu ya uthibitishaji")
    : say("Authenticator or recovery code","Msimbo wa uthibitishaji au urejeshaji");
  const input = factorForm.elements.code;
  input.maxLength = enroll ? 6 : 32;
  input.inputMode = enroll ? "numeric" : "text";
  if (saved) {
    for (const code of result.recovery_codes) codeList.append(element("li",code));
  }
  if (!factor.open) factor.showModal();
  (saved ? byId("factor-done") : enroll ? factorForm.elements.email_code : input).focus();
}
factor.oncancel = event => {
  if (byId("factor-submit").disabled || codeList.childElementCount) event.preventDefault();
};
factor.onclose = clearFactor;
byId("factor-close").onclick = () => factor.close();
byId("factor-done").onclick = () => {
  clearFactor();
  factor.close();
  organizations().catch(failure);
};
factorForm.onsubmit = async event => {
  event.preventDefault();
  if (byId("factor-submit").disabled) return;
  const body = Object.fromEntries(new FormData(factorForm));
  body.replace = factorForm.elements.replace.checked;
  byId("factor-submit").disabled = byId("factor-close").disabled = true;
  byId("factor-error").textContent = "";
  try {
    const result = await api("auth/factor/",body);
    if (result.challenge || result.recovery_codes) return showFactor(result);
    factor.close();
    await organizations();
  } catch (error) {
    factorForm.elements.code.value = "";
    byId("factor-error").textContent = error.message === "429"
      ? say("Too many attempts. Please wait before signing in again.","Umejaribu mara nyingi. Subiri kabla ya kuingia tena.")
      : say("Verification not confirmed. Check the codes or cancel and sign in again.",
        "Hatukuweza kuthibitisha. Kagua misimbo au ghairi na uingie tena.");
    if (!factor.open) failure(error);
  } finally {
    byId("factor-submit").disabled = byId("factor-close").disabled = false;
  }
};
window.addEventListener("pagehide", clearFactor);

// Single-use account tokens never enter the retail command register or storage.
const access = byId("access");
const accessForm = byId("access-form");
const recoverySwitch = byId("recovery-switch");
let previewToken;
const accessModes = {
  activate: ["auth/activate/", "Activate account", "Activation token",
    say("Use the activation email first. Then sign in and join with the separate membership invitation.",
      "Tumia barua ya kuwasha akaunti kwanza. Kisha ingia na utumie mwaliko wa kujiunga.")],
  join: ["organizations/invitations/accept/", "Join business", "Membership invitation token",
    say("Sign in with the invited email address. Only accept an invitation from a business you recognize.",
      "Ingia kwa anwani iliyoalikwa. Kubali mwaliko wa biashara unayoitambua tu.")],
  request: ["auth/password/reset/request/", "Send reset instructions", "",
    say("Enter the email address you use to sign in.","Andika anwani ya barua pepe unayotumia kuingia.")],
  reset: ["auth/password/reset/confirm/", "Reset password", "Reset token",
    say("Paste the token from your recovery email. It expires in 30 minutes.",
      "Weka msimbo uliotumwa kwa barua pepe. Muda wake ni dakika 30.")]
};
function accessDialog(mode) {
  previewToken=null;
  const [, action, token, help] = accessModes[mode];
  accessForm.reset();
  accessForm.dataset.mode = mode;
  byId("access-feedback").textContent = "";
  byId("access-title").textContent = byId("access-submit").textContent = ui(action);
  if (mode==="join") byId("access-submit").textContent=say("Review invitation","Kagua mwaliko");
  byId("access-help").textContent = help;
  byId("access-token-label").textContent = ui(token);
  accessForm.elements.email.disabled = byId("recovery-email").hidden = mode !== "request";
  accessForm.elements.token.disabled = byId("access-token").hidden = mode === "request";
  accessForm.elements.password.disabled = byId("activation-password").hidden = !["activate","reset"].includes(mode);
  recoverySwitch.hidden = !["request","reset"].includes(mode);
  recoverySwitch.textContent = ui(mode === "reset" ? "Request a new token" : "I have a reset token");
  recoverySwitch.onclick = () => accessDialog(mode === "reset" ? "request" : "reset");
  if (!access.open) access.showModal();
  (mode === "request" ? accessForm.elements.email : accessForm.elements.token).focus();
}
byId("forgot").onclick = () => accessDialog("request");
byId("start-activation").onclick = () => accessDialog("activate");
byId("join-business").onclick = () => accessDialog("join");
byId("access-close").onclick = () => access.close();
access.onclose = () => {
  previewToken=null;
  accessForm.reset();
  byId("access-help").textContent="";
  byId("access-feedback").textContent="";
};
access.oncancel = e => { if (byId("access-submit").disabled) e.preventDefault(); };
accessForm.onsubmit = async e => {
  e.preventDefault();
  if (byId("access-submit").disabled) return;
  const mode = accessForm.dataset.mode;
  recoverySwitch.disabled = byId("access-close").disabled = byId("access-submit").disabled = true;
  byId("access-feedback").textContent = "";
  let preview;
  try {
    const body=Object.fromEntries(new FormData(accessForm));
    if (mode==="join" && !previewToken) {
      preview=await api("organizations/invitations/preview/",body);
      if (!access.open) return;
      previewToken=body.token;
    } else {
      await api(accessModes[mode][0],mode==="join" ? {token:previewToken} : body);
    }
  } catch (error) {
    if (mode==="join" && error.message==="400") {
      accessDialog("join");
      byId("access-feedback").textContent=say("Invitation unavailable. Ask the owner for a fresh invitation.",
        "Mwaliko haupatikani. Omba mwaliko mpya kwa mmiliki.");
      return;
    }
    byId("access-feedback").textContent = error.message === "429"
      ? say("Please wait before trying again.","Tafadhali subiri kabla ya kujaribu tena.")
      : error.message === "400"
      ? say("Check your details. A token can expire or be used only once. Choose a strong password.",
        "Kagua taarifa zako. Msimbo una muda maalumu na hutumika mara moja tu. Chagua nenosiri imara.")
      : say("Result uncertain. Check your email or sign in again before retrying.",
        "Hatukuweza kuthibitisha. Kagua barua pepe au ingia tena kabla ya kujaribu.");
    return;
  } finally {
    accessForm.reset();
    recoverySwitch.disabled = byId("access-close").disabled = byId("access-submit").disabled = false;
  }
  if (preview) {
    accessForm.elements.token.disabled=byId("access-token").hidden=true;
    const branches=preview.branch_scope==="all" ? say("All branches","Matawi yote") :
      preview.branches.join(", ") || say("No branches assigned","Hujapangiwa tawi");
    const roles={admin:say("Administrator","Msimamizi"),staff:say("Staff","Mfanyakazi"),
      manager:say("Manager","Meneja"),analyst:say("Analyst","Mchambuzi")};
    byId("access-help").textContent=[preview.business,preview.slug,roles[preview.role],branches].join(" · ");
    byId("access-submit").textContent=say("Accept invitation","Kubali mwaliko");
    byId("access-submit").focus();
    return;
  }
  if (mode === "request") {
    accessDialog("reset");
    byId("access-help").textContent = say("If your account is eligible, check your email. ",
      "Ikiwa akaunti yako inastahili, angalia barua pepe. ") + accessModes.reset[3];
    return;
  }
  access.close();
  if (mode !== "join") {
    notice.textContent = mode === "reset"
      ? say("Password changed. Sign in again.","Nenosiri limebadilishwa. Ingia tena.")
      : say("Account activated. Sign in to accept your invitation.","Akaunti imewashwa. Ingia ili ukubali mwaliko.");
    byId("login").elements.email.focus();
  } else {
    try {
      await organizations();
      notice.textContent = say("Invitation accepted. ","Mwaliko umekubaliwa. ") + notice.textContent;
    } catch { notice.textContent = say("Invitation accepted. Sign in again to refresh your memberships.",
      "Mwaliko umekubaliwa. Ingia tena ili uone uanachama wako."); }
  }
};

const shopSetup=byId("onboard");
const localDefaults={
  TZ:["TZS","Africa/Dar_es_Salaam"],KE:["KES","Africa/Nairobi"],UG:["UGX","Africa/Kampala"],
  RW:["RWF","Africa/Kigali"],BI:["BIF","Africa/Bujumbura"],ZM:["ZMW","Africa/Lusaka"],
  MW:["MWK","Africa/Blantyre"],CD:["CDF","Africa/Kinshasa"],US:["USD","America/New_York"]
};
const zones = new Set([...Object.values(localDefaults).map(pair=>pair[1]),
  ...(Intl.supportedValuesOf?.("timeZone") || [])]);
for (const zone of zones) byId("local-zones").append(new Option(zone,zone));
function reviewShop(event) {
  if (event?.target===byId("shop-confirm")) return;
  const f=shopSetup.elements;
  if (event?.target===f.country_code) {
    [f.base_currency.value,f.timezone.value]=localDefaults[f.country_code.value];
  }
  byId("shop-confirm").checked=false;
  byId("shop-review").textContent=[f.display_name.value,f.slug.value,f.country_code.selectedOptions[0].text,
    f.base_currency.value,f.timezone.value,f.branch_name.value].filter(Boolean).join(" · ");
}
shopSetup.oninput=reviewShop;

submit("onboard", async (data, ticket) => {
  const payload = {...data,business_type:"retail"};
  if (pending) {
    // Never start a second business until the previous outcome is known.
    const list=await api("organizations/");
    if (ticket!==current) return;
    if (list.length) return organizations();
  }
  pending ||= crypto.randomUUID();
  try {
    await api("organizations/onboard/",payload,pending);
  } catch (error) {
    if (ticket!==current) return;
    if (["400","409","429","cancelled"].includes(error.message)) pending=null;
    else if (error.message==="403") signIn();
    else {
      notice.textContent=say("Creation uncertain. Check your connection and submit again to recover this business.",
        "Hatujathibitisha usajili. Kagua mtandao na utume tena ili kupata biashara hii.");
      return;
    }
    throw error;
  }
  if (ticket !== current) return;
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
    for (const value of cells) row.insertCell().append(value ?? "");
  }
  grid.replaceChildren(node);
}

function chart() {
  const values = new Map(report.checkout_history.map((item) => [item.day, item.revenue]));
  const date = new Date(report.date + "T00:00:00Z");
  const entries = Array.from({length: 7}, (_, i) => {
    const day = new Date(date.getTime() - (7 - i) * 86400000);
    return [day.toISOString().slice(0, 10), day.toLocaleDateString(say("en-GB","sw-TZ"),
      {day:"numeric", month:"short", timeZone:"UTC"})];
  });
  if (!entries.some(([key]) => values.has(key))) {
    byId("chart").append(element("p", say("No checkouts recorded for these dates. Today’s figures appear above.","Hakuna mauzo kwa tarehe hizi. Takwimu za leo ziko hapo juu.")));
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

function skuReview(host, stock) {
  const snapshot = report, path = root();
  const form = element("form","");
  form.id = "sku-review";
  const variant = element("select","");
  variant.add(new Option(say("Enter a SKU","Andika SKU"),""));
  for (const row of stock) variant.add(new Option(row.product+" · "+row.variant,row.variant_id));
  const code = element("input","");
  code.maxLength = 80;
  code.autocomplete = "off";
  code.required = true;
  const branch = element("select","");
  branch.add(new Option(say("All branches","Matawi yote"),""));
  const horizon = element("select","");
  for (let n=1;n<=7;n++) horizon.add(new Option(String(n),String(n),false,n===7));
  for (const [name,control] of [[say("Product","Bidhaa"),variant],["SKU",code],[ui("Branch"),branch],
      [say("Days from today","Siku kuanzia leo"),horizon]]) {
    const label = element("label",name);
    label.append(control);
    form.append(label);
  }
  const branchStatus=element("p","");
  branchStatus.setAttribute("role","status");
  branchStatus.id="forecast-branch-status";
  const retryBranches=element("button",say("Retry branches","Pakia matawi tena"));
  retryBranches.type="button";
  retryBranches.className="quiet";
  retryBranches.hidden=true;
  retryBranches.setAttribute("aria-describedby",branchStatus.id);
  branch.parentElement.after(branchStatus,retryBranches);
  const submit = element("button",say("Review forecast","Kagua utabiri"));
  const status = element("p","");
  status.setAttribute("role","status");
  const result = element("div","");
  form.append(submit);
  host.append(element("h3",say("Forecast by SKU","Utabiri kwa SKU")),form,status,result);
  let sequence=0, loaded=false;
  const currentReport = () => host.isConnected && snapshot===report && root()===path;
  async function loadBranches() {
    if (!host.open || loaded) return;
    loaded=true;
    branch.disabled=true;
    branchStatus.textContent=say("Loading branches…","Inapakia matawi…");
    retryBranches.setAttribute("aria-disabled","true");
    const choices=[];
    try {
      for (let start=0;start<=100000;start+=100) {
        const batch=await api(path+"branches/?limit=100&offset="+start);
        if (!currentReport()) return;
        choices.push(...batch);
        if (batch.length<100) break;
      }
      for (const item of choices) branch.add(new Option(item.name,item.id));
    } catch {
      loaded=false;
      if (!currentReport()) return;
      branchStatus.textContent=say("Branch list unavailable. Only all-branch totals are available.",
        "Orodha ya matawi haipatikani. Jumla ya matawi yote pekee inapatikana.");
      retryBranches.hidden=false;
      retryBranches.removeAttribute("aria-disabled");
      return;
    }
    branch.disabled=false;
    branchStatus.textContent="";
    if (document.activeElement===retryBranches) branch.focus();
    retryBranches.hidden=true;
  }
  retryBranches.onclick=loadBranches;
  host.addEventListener("toggle",loadBranches);
  form.addEventListener("input",()=>{
    sequence++;
    submit.disabled=false;
    code.disabled=code.parentElement.hidden=Boolean(variant.value);
    code.removeAttribute("aria-invalid");
    code.removeAttribute("aria-describedby");
    status.textContent="";
    result.replaceChildren();
  });
  form.addEventListener("submit",async event=>{
    event.preventDefault();
    const ticket=++sequence;
    const valid=()=>ticket===sequence && currentReport();
    if (!variant.value && !code.value.trim()) {
      status.id="forecast-error";
      status.textContent=say("Enter a SKU or choose a product.","Andika SKU au chagua bidhaa.");
      code.setAttribute("aria-invalid","true");
      code.setAttribute("aria-describedby",status.id);
      code.focus();
      return;
    }
    const query=variant.value ? {variant_id:variant.value} : {sku:code.value.trim()};
    if (branch.value) query.branch=branch.value;
    submit.disabled=true;
    result.replaceChildren();
    status.textContent=say("Checking stock and sales…","Tunakagua bidhaa na mauzo…");
    try {
      const data=await api(path+"insights/forecast/",query);
      if (!valid()) return;
      status.textContent=[data.product,data.variant,data.sku,data.unit,branch.selectedOptions[0].text,data.timezone].join(" · ");
      renderForecast(result,data,Number(horizon.value));
    } catch (error) {
      if (!valid()) return;
      result.replaceChildren();
      status.textContent=["400","404"].includes(error.message)
        ? say("Check the SKU of an active physical product.","Hakiki SKU ya bidhaa halisi iliyo hai.")
        : say("Forecast unavailable. Try again.","Utabiri haupatikani. Jaribu tena.");
    } finally { if (valid()) submit.disabled=false; }
  });
}

function renderForecast(output,data,days) {
  const note=text=>output.append(element("p",text));
  note(say("Days with unknown opening stock / stockouts / zero sales while available",
    "Siku zenye salio la mwanzo lisilojulikana / bidhaa kuisha / hakuna mauzo bidhaa zikiwepo")+
    " · "+[data.unknown_days,data.stockout_days,data.zero_sales_days].join(" / "));
  note(say("Check missing uploads. Sales exclude later returns. Review available and incoming stock before ordering.",
    "Kagua rekodi zinazokosekana. Mauzo hayajapunguzwa kwa marejesho ya baadaye. Kagua salio na bidhaa zinazoletwa kabla ya kuagiza."));
  const week=element("select","");
  const label=element("label",say("Past week starting","Wiki iliyopita kuanzia"));
  const observed=element("div","");
  for (let start=data.history.length-7;start>=0;start-=7)
    week.add(new Option(data.history[start].day,String(start)));
  function observations() {
    const start=Number(week.value);
    const states={available:say("Available","Ipo"),stockout:say("Stockout","Iliisha"),unknown:say("Unknown","Haijulikani")};
    observed.replaceChildren(...data.history.slice(start,start+7).map(row=>
      element("small",[row.day,decimal(row.units),money(row.revenue),states[row.availability]].join(" · "))));
  }
  label.append(week);
  output.append(label,observed);
  week.onchange=observations;
  observations();
  note(say("Weeks compared / excluded","Wiki zilizolinganishwa / zilizoachwa")+" · "+data.fold_starts.length+" / "+data.excluded_folds);
  if (data.withheld) {
    note(data.withheld==="incomplete_week"
      ? say("Forecast withheld. The last week needs seven days of known, available stock.","Hakuna utabiri. Salio la bidhaa linahitaji kujulikana na kutosha kwa siku saba zilizopita.")
      : say("Forecast withheld. No sales last week.","Hakuna utabiri. Hakukuwa na mauzo wiki iliyopita."));
    return;
  }
  note(say("Mean absolute error per day and daily baseline comparisons use last week / four matching weekdays.",
    "Wastani wa hitilafu kamili kwa siku na makadirio ya kulinganisha hutumia wiki iliyopita / siku sawa za wiki nne."));
  for (const [key,name,format] of [["units",say("Units","Idadi"),decimal],["revenue",say("Sales","Mauzo"),money]]) {
    const metric=data.evaluation[key];
    const method=metric.method==="previous_week" ? say("Last week","Wiki iliyopita") : say("Four-week mean","Wastani wa wiki nne");
    output.append(element("h3",name+" · "+method));
    note(say("Error","Hitilafu")+" · "+format(metric.previous_week_mae)+" / "+format(metric.weekday_mean_mae));
    note(metric.p90_absolute_error===null
      ? say("Range needs eight comparable test weeks.","Kiwango kinahitaji wiki nane za kulinganisha.")
      : say("Ranges use the 90th percentile of past absolute errors. Future errors may differ.",
            "Viwango hutumia asilimia ya 90 ya hitilafu za zamani. Hitilafu zijazo zinaweza kutofautiana."));
    for (const row of data.daily.slice(0,days)) {
      const range=row[key+"_range"];
      output.append(element("strong",row.date+" · "+format(row[key])),
        element("small",say("Compare","Linganisha")+" · "+format(row[key+"_baseline"])+" / "+format(row[key+"_mean"])));
      if (range) output.append(element("small",say("Range","Kiwango")+" · "+range.map(format).join(" – ")));
    }
  }
}

function reviewEvidence(host) {
  const snapshot=report,path=root()+"insights/reviews/";
  const languages={all:say("All","Zote"),en:"English",sw:"Kiswahili",mixed:say("Mixed","Mchanganyiko"),unknown:say("Unknown","Haijulikani")};
  const topics={all:say("All","Zote"),delivery:say("Delivery","Ufikishaji"),price:say("Price","Bei"),
    quality:say("Quality","Ubora"),service:say("Service","Huduma"),other:say("Other","Nyingine")};
  const names={positive:say("Positive","Chanya"),negative:say("Negative","Hasi"),
    uncertain:say("Uncertain","Haina uhakika"),negation:say("Negation","Kanusho")};
  function choices(parent,title,options) {
    const label=element("label",title);
    const select=element("select","");
    for (const [key,text] of Object.entries(options)) select.add(new Option(text,key));
    label.append(select);
    parent.append(label);
    return select;
  }
  const filters=element("form","");
  const language=choices(filters,say("Feedback language","Lugha ya maoni"),languages);
  const topic=choices(filters,say("Topic","Mada"),topics);
  const submit=element("button",say("Review signals","Kagua ishara"));
  filters.append(submit);
  const status=element("p","");
  status.setAttribute("role","status");
  const output=element("div","");
  host.append(element("p",say("Last 60 local days. Only topic and word categories are kept. Check the original independently before correcting a label. No reply is sent.",
    "Siku 60 zilizopita. Mada na aina za maneno pekee zinahifadhiwa. Kagua maoni ya awali kabla ya kusahihisha. Hakuna jibu litakalotumwa.")),filters,status,output);
  let sequence=0;
  function reset() {
    sequence++;
    submit.disabled=false;
    status.textContent="";
    output.replaceChildren();
  }
  filters.onchange=reset;
  filters.onsubmit=event=>{event.preventDefault();load(0);};
  async function load(offset,notice="") {
    reset();
    const token=sequence;
    const valid=()=>host.isConnected && snapshot===report && token===sequence;
    submit.disabled=true;
    status.textContent=notice+say("Loading…","Inapakia…");
    try {
      const data=await api(path,{language:language.value,topic:topic.value,offset});
      if (!valid()) return;
      status.textContent=notice+data.date+say(" · Total / uncertain / pending · "," · Jumla / bila uhakika / zinazosubiri · ")+
        [data.total,data.abstentions,data.pending].join(" / ");
      output.append(element("p",say("Negative after review, prior → latest 30 days · ","Hasi baada ya ukaguzi, siku 30 za awali → karibuni · ")+
        data.prior_negative+" → "+data.recent_negative));
      if (offset || data.has_more) {
        for (const [title,target] of [[say("Previous","Nyuma"),offset-20],[say("Next","Mbele"),offset+20]]) {
          if (target<0 || target>100000 || (target>offset && !data.has_more)) continue;
          const page=element("button",title);
          page.type="button";
          page.onclick=()=>load(target);
          output.append(page);
        }
      }
      if (!data.items.length) {
        output.append(element("small",say("No flagged reviews on this page.","Hakuna maoni ya kukagua hapa.")));
        return;
      }
      const selected=choices(output,say("Feedback reference","Kumbukumbu ya maoni"),
        Object.fromEntries(data.items.map((row,i)=>[i,[row.day,row.id.slice(0,8),topics[row.topic],languages[row.language]].join(" · ")])));
      const detail=element("div","");
      output.append(detail);
      function display() {
        const item=data.items[selected.selectedIndex];
        detail.replaceChildren();
        const cues=item.cues===null ? languages.unknown : item.cues.map(c=>names[c]).join(", ") || "—";
        detail.append(element("small",say("Word categories · ","Aina za maneno · ")+cues),
          element("small",say("Automatic / reviewed · ","Moja kwa moja / iliyokaguliwa · ")+names[item.automatic]+" / "+
            (names[item.classification] || "—")+" · v"+item.revision));
        const form=element("form","");
        detail.append(form);
        const classification=choices(form,say("Human classification","Uamuzi wa mkaguzi"),
          {"":say("Choose…","Chagua…"),positive:names.positive,negative:names.negative,uncertain:names.uncertain});
        classification.required=true;
        const check=element("input","");
        check.type="checkbox";
        check.required=true;
        classification.onchange=()=>{check.checked=false;};
        const label=element("label",say("I checked this feedback and confirm the label.","Nimekagua maoni na kuthibitisha uamuzi."));
        label.className="check";
        label.prepend(check);
        const save=element("button",say("Save review","Hifadhi ukaguzi"));
        form.append(label,save);
        let retry;
        form.onsubmit=async event=>{
          event.preventDefault();
          if (!valid() || save.disabled || !check.checked || !classification.value) return;
          const payload={event_id:item.id,revision:item.revision,review_label:classification.value,confirmed:true};
          if (retry?.value!==classification.value) retry={value:classification.value,key:crypto.randomUUID()};
          const controls=[language,topic,selected,classification,check,save,submit,...output.querySelectorAll("button")];
          for (const node of controls) node.disabled=true;
          status.textContent=say("Saving review…","Tunahifadhi ukaguzi…");
          let saved=false;
          try {
            await api(path+"classify/",payload,retry.key);
            saved=true;
          } catch (error) {
            if (valid()) status.textContent=error.message==="409" ?
              say("Review changed. Reload signals before editing.","Uamuzi umebadilika. Pakia ishara tena.") :
              say("Unable to confirm. Retry unchanged or reload signals.","Hatuwezi kuthibitisha. Rudia bila kubadili au pakia ishara tena.");
          } finally {
            if (valid()) for (const node of controls) node.disabled=false;
          }
          if (valid() && saved) await load(0,say("Review saved. ","Ukaguzi umehifadhiwa. "));
        };
      }
      selected.onchange=display;
      display();
    } catch {
      if (valid()) status.textContent=notice+say("Could not load reviews. Retry.","Maoni hayapatikani. Jaribu tena.");
    } finally { if (valid()) submit.disabled=false; }
  }
}

function channelRecords(parent,row) {
  const snapshot=report, path=root();
  const controls=element("div",""), status=element("p",""), list=element("div","");
  controls.className="pair";
  status.setAttribute("aria-live","polite");
  parent.append(controls,status,list);
  let sequence=0;
  function button(label,run) {
    const node=element("button",label);
    node.type="button";
    node.className="quiet";
    node.onclick=run;
    return node;
  }
  async function load(records,offset=0) {
    const ticket=++sequence;
    const valid=()=>ticket===sequence && parent.isConnected && report===snapshot && root()===path;
    const spend=records==="spend";
    const count=spend ? row.spend_records : row.orders;
    const fields=spend ? ["spend"] : ["original_sales","credits","refunds","revenue","cost"];
    const restoreFocus=list.contains(document.activeElement);
    list.replaceChildren();
    list.setAttribute("aria-busy","true");
    status.textContent=say("Checking records…","Tunakagua rekodi…");
    if (restoreFocus) status.focus();
    try {
      const result=await api(path+"insights/channel-records/",{
        source:row.channel,campaign:row.campaign,records,offset
      });
      if (!valid()) return;
      if (result.currency!==snapshot.currency || result.count!==count ||
          fields.some(k=>decimal(result[k])!==decimal(row[k]))) {
        status.textContent=say("Records changed. Refresh the overview before comparing totals.",
          "Rekodi zimebadilika. Onyesha muhtasari upya kabla ya kulinganisha jumla.");
        return;
      }
      status.textContent=(spend ? say("Spend entries","Rekodi za gharama") : say("Receipts","Risiti"))+
        " · "+(offset+1)+"–"+(offset+result.items.length)+" / "+count+" · "+result.timezone;
      for (const entry of result.items) {
        const timestamp=entry.recorded.slice(0,19).replace("T"," ");
        const part=element("section","");
        part.append(element("strong",spend ? money(entry.amount) : entry.number),element("small",timestamp));
        if (!spend) {
          part.append(element("small",say("Sale / credit / refund","Mauzo / punguzo la marejesho / fedha zilizorejeshwa")+
            " · "+[entry.original_sales,entry.credits,entry.refunds].map(money).join(" / ")),
            element("small",say("Net sales / cost","Mauzo halisi / gharama")+" · "+money(entry.revenue)+" / "+money(entry.cost)));
        }
        list.append(part);
      }
      if (offset) list.append(button(say("Previous page","Ukurasa uliopita"),()=>load(records,offset-20)));
      if (offset+result.items.length<count) {
        if (offset<100000) list.append(button(say("Next page","Ukurasa unaofuata"),()=>load(records,offset+20)));
        else list.append(element("small",say("More records exist beyond the page limit.","Kuna rekodi zaidi ya kikomo cha kurasa.")));
      }
    } catch {
      if (!valid()) return;
      status.textContent=say("Unable to load records.","Rekodi hazipatikani.");
      list.replaceChildren(button(say("Retry","Jaribu tena"),()=>load(records,offset)));
    } finally { if (valid()) list.removeAttribute("aria-busy"); }
  }
  status.tabIndex=-1;
  if (row.orders) controls.append(button(say("View receipts","Angalia risiti"),()=>load("receipts")));
  if (row.spend_records && !row.currency_conflicts) controls.append(button(say("View spend","Angalia gharama"),()=>load("spend")));
  if (!row.spend_records && row.channel!=="unattributed") {
    status.textContent=say("No spend entry. Check invoices before interpreting ROI.",
      "Hakuna rekodi ya gharama. Kagua ankara kabla ya kutathmini ROI.");
  }
}

function channelEvidence(host,channels,marketing,action) {
  const rows=channels.filter(row=>!marketing || row.campaign);
  if (!rows.length) {
    host.append(element("p",marketing ? say("No named campaigns recorded.","Hakuna kampeni yenye jina iliyorekodiwa.") :
      say("No channel activity recorded.","Hakuna shughuli ya njia iliyorekodiwa.")));
    return;
  }
  const select=element("select","");
  const label=element("label",marketing ? say("Campaign","Kampeni") : say("Channel and campaign","Njia na kampeni"));
  label.append(select);
  const output=element("div","");
  output.setAttribute("role","status");
  const drilldown=element("div","");
  host.append(label,output,drilldown);
  const names={web:say("Web","Tovuti"),store:say("Store","Duka"),social:say("Social","Mitandao"),
    whatsapp:"WhatsApp",marketplace:say("Marketplace","Soko"),unattributed:say("Unattributed","Bila chanzo")};
  rows.forEach((row,i)=>select.add(new Option([names[row.channel] || row.channel,row.campaign].filter(Boolean).join(" · "),String(i))));
  function display() {
    const row=rows[select.selectedIndex];
    output.replaceChildren();
    const note=text=>output.append(element("p",text));
    const line=(name,value)=>output.append(element("small",name+" · "+value));
    const pct=value=>value==null ? "—" : decimal(value)+"%";
    note(say("All recorded dates. Requests cover consenting online orders only. Fees and other expenses can be missing.",
      "Tarehe zote zilizorekodiwa. Maombi ni maagizo ya mtandaoni yenye idhini pekee. Ada na gharama nyingine zinaweza kukosekana."));
    if (row.channel==="unattributed") note(say("Check these receipts for missing attribution.","Kagua chanzo cha risiti hizi."));
    line(say("Views / baskets / requests / sales","Mionekano / vikapu / maombi / mauzo"),
      [row.views,row.carts,row.requested,row.orders].map(decimal).join(" / "));
    if (row.requested!==null) line(say("Pending / cancelled / accepted","Yanayosubiri / yaliyofutwa / yaliyokubaliwa"),
      [row.pending,row.cancelled,row.accepted].map(decimal).join(" / "));
    if (!row.consistent) note(say("Counts do not reconcile. Check attribution before interpreting conversion.",
      "Idadi hazilingani. Kagua chanzo kabla ya kutathmini mauzo."));
    else {
      line(say("Views to baskets / baskets to sales","Mionekano hadi vikapu / vikapu hadi mauzo"),
        pct(row.view_to_cart_pct)+" / "+pct(row.cart_to_order_pct));
      if (row.requested!==null) line(say("Baskets to requests / requests to sales","Vikapu hadi maombi / maombi hadi mauzo"),
        pct(row.cart_to_request_pct)+" / "+pct(row.request_to_sale_pct));
      if (row.bottleneck) line(say("Review","Kagua"),row.bottleneck==="discovery" ? say("Discovery","Utafutaji") : say("Checkout","Malipo"));
    }
    if (row.currency_conflicts) note(say("Currency conflict. Reconcile sources before comparing results.",
      "Sarafu hazilingani. Hakiki vyanzo kabla ya kulinganisha matokeo."));
    line(say("Original sales / return credits","Mauzo ya awali / thamani ya marejesho"),money(row.original_sales)+" / "+money(row.credits));
    line(say("Receipts with returns / refunded","Risiti za marejesho / fedha zilizorejeshwa"),row.returned+" / "+money(row.refunds));
    line(say("Net sales / merchandise cost","Mauzo halisi / gharama za bidhaa"),money(row.revenue)+" / "+money(row.cost));
    line(say("Gross profit","Faida ghafi"),money(row.gross_profit));
    line(say("Marketing entries / spend","Rekodi za matangazo / gharama"),row.spend_records+" / "+money(row.spend));
    if (row.last_spend) line(say("Latest spend entry (UTC)","Rekodi ya mwisho (UTC)"),new Date(row.last_spend).toISOString().slice(0,10));
    line(say("Spend per order","Gharama kwa agizo"),money(row.spend_per_order));
    line(say("Contribution after spend","Faida ghafi baada ya matangazo"),money(row.contribution));
    line("ROI / ROAS",pct(row.roi_pct)+" / "+decimal(row.roas));
    if (marketing) {
      note(say("Match spend to invoices before acting. These figures cannot establish causality.",
        "Linganisha gharama na ankara kabla ya hatua. Takwimu hizi hazithibitishi chanzo cha matokeo."));
      line(say("Review","Kagua"),action[row.budget_review]);
    }
    const records=element("div","");
    drilldown.replaceChildren(records);
    channelRecords(records,row);
  }
  select.onchange=display;
  display();
}

function journeyEvidence(host) {
  const snapshot=report;
  const form=element("form","");
  const label=element("label",say("Days including today","Siku ikiwemo leo"));
  const period=element("select","");
  for (const days of [7,30,90,365]) period.add(new Option(String(days),String(days),false,days===30));
  label.append(period);
  const submit=element("button",say("Review visits","Kagua ziara"));
  form.append(label,submit);
  const status=element("p","");
  status.setAttribute("role","status");
  const output=element("div","");
  host.append(form,status,output);
  let sequence=0;
  period.onchange=()=>{
    sequence++;
    output.replaceChildren();
    status.textContent="";
    submit.disabled=false;
  };
  form.onsubmit=async event=>{
    event.preventDefault();
    const ticket=++sequence;
    const valid=()=>snapshot===report && sequence===ticket && host.isConnected;
    submit.disabled=true;
    output.replaceChildren();
    status.textContent=say("Checking visits…","Tunakagua ziara…");
    try {
      const result=await api(root()+"insights/journeys/",{days:Number(period.value)});
      if (!valid()) return;
      status.textContent=result.from_date+" – "+result.through_date+" · "+result.timezone;
      if (!result.campaigns.length) {
        status.textContent+=say(" · No campaign visits recorded."," · Hakuna ziara za kampeni zilizorekodiwa.");
        return;
      }
      if (result.limited) output.append(element("small",say("Top 500 campaigns by visits.","Kampeni 500 zenye ziara nyingi zaidi.")));
      const campaign=element("select","");
      const choose=element("label",say("Campaign","Kampeni"));
      choose.append(campaign);
      const counts=element("div","");
      for (const row of result.campaigns) campaign.add(new Option(row.campaign,row.campaign));
      function display() {
        const row=result.campaigns[campaign.selectedIndex];
        counts.replaceChildren();
        const line=(text,value)=>counts.append(element("small",text+" · "+value));
        line(say("Visits / views / baskets","Ziara / mionekano / vikapu"),[row.visits,row.views,row.carts].join(" / "));
        line(say("Basket after view / views","Kikapu baada ya kutazama / mionekano"),
          row.progressed+" / "+row.views+(row.progress_pct===null ? "" : " · "+decimal(row.progress_pct)+"%"));
        line(say("View only","Kutazama tu"),row.view_only);
        line(say("Basket without a view","Kikapu bila kutazama"),row.missing_view);
        line(say("Basket before view","Kikapu kabla ya kutazama"),row.reversed);
      }
      campaign.onchange=display;
      display();
      output.append(choose,counts,element("p",say(
        "Grouped by first event received. A reload can start a new visit. Missing steps may reflect interrupted uploads. Declared crawlers are filtered on new events. No buyer identity is linked.",
        "Ziara huanza kwa tukio la kwanza lililopokelewa. Kupakia tena kunaweza kuanzisha ziara nyingine. Mtandao ukikatika hatua zinaweza kukosekana. Roboti zinazojitambulisha huchujwa kwa matukio mapya. Hakuna utambulisho wa mnunuzi.")));
    } catch {
      if (valid()) status.textContent=say("Unable to load visits. Try again.","Ziara hazipatikani. Jaribu tena.");
    } finally { if (valid()) submit.disabled=false; }
  };
}

function inboundOrders(host,row) {
  const snapshot=report,path=root();
  const toggle=element("button",say("Review incoming orders","Kagua maagizo yanayokuja"));
  toggle.type="button";
  toggle.className="quiet";
  toggle.setAttribute("aria-expanded","false");
  const status=element("p","");
  status.setAttribute("aria-live","polite");
  const entries=element("div","");
  host.append(toggle,status,entries);
  let sequence=0;
  function page(label,offset) {
    const action=element("button",label);
    action.type="button";
    action.className="quiet";
    action.onclick=()=>{toggle.focus();load(offset);};
    entries.append(action);
  }
  async function load(offset) {
    const ticket=++sequence;
    const current=()=>ticket===sequence && entries.isConnected && path===root() && snapshot===report;
    entries.replaceChildren();
    status.textContent=say("Checking orders…","Tunakagua maagizo…");
    try {
      const data=await api(path+"insights/inbound-orders/",{variant_id:row.variant_id,offset});
      if (!current()) return;
      if (data.date!==snapshot.date || data.sku!==row.sku || data.unit_code!==row.unit_code ||
          data.pending_orders!==row.pending_orders || data.next_delivery!==row.next_delivery ||
          decimal(data.pending_units)!==decimal(row.pending_units) || decimal(data.late_units)!==decimal(row.late_units)) {
        status.textContent=say("Orders changed. Refresh the overview before planning.","Maagizo yamebadilika. Onyesha muhtasari upya kabla ya kupanga.");
        return;
      }
      if (!data.pending_orders) {
        status.textContent=say("No outstanding delivery for this product.","Hakuna mzigo unaosubiriwa kwa bidhaa hii.");
        return;
      }
      status.textContent=data.sku+" · "+(offset+1)+"–"+(offset+data.items.length)+" / "+data.pending_orders+" · "+data.date;
      for (const order of data.items) {
        const item=element("section","");
        item.append(element("strong",order.supplier+" · "+order.expected+
          (order.expected<data.date ? say(" · Overdue"," · Imechelewa") : "")),
          element("small",order.branch+" · "+order.warehouse),
          element("small",say("Ordered / received / remaining · ","Zilizoagizwa / zilizopokelewa / zinazosubiriwa · ")+
            [order.ordered,order.received,order.remaining].map(decimal).join(" / ")+" "+data.unit_code),
          element("small",say("Order ","Agizo ")+order.order_id));
        entries.append(item);
      }
      if (offset) page(say("Previous orders","Maagizo yaliyotangulia"),offset-20);
      if (offset+data.items.length<data.pending_orders) {
        if (offset<100000) page(say("Next orders","Maagizo yanayofuata"),offset+20);
        else entries.append(element("small",say("More orders exist beyond the page limit.","Kuna maagizo zaidi ya kikomo cha kurasa.")));
      }
    } catch {
      if (!current()) return;
      entries.replaceChildren();
      status.textContent=say("Incoming orders unavailable.","Maagizo yanayokuja hayapatikani.");
      page(say("Retry orders","Jaribu maagizo tena"),offset);
    }
  }
  toggle.onclick=()=>{
    const expand=toggle.getAttribute("aria-expanded")==="false";
    toggle.setAttribute("aria-expanded",String(expand));
    if (expand) return load(0);
    sequence++;
    entries.replaceChildren();
    status.textContent="";
  };
}

function purchasingEvidence(host,stock) {
  if (!stock.length) {
    host.append(element("p",say("No active products to plan for.","Hakuna bidhaa hai za kupanga.")));
    return;
  }
  const snapshot=report;
  const select=element("select","");
  const label=element("label",say("Review a SKU","Kagua SKU"));
  label.append(select);
  const output=element("div","");
  host.append(label,output);
  for (const item of stock) {
    const title=[item.sku,item.product,item.variant];
    if (item.review_reorder) title.push(say("Review stock","Kagua salio"));
    select.add(new Option(title.join(" · "),item.variant_id));
  }
  const priority=stock.find(r=>r.review_reorder);
  if (priority) select.value=priority.variant_id;
  function show() {
    output.replaceChildren();
    const row=stock[select.selectedIndex];
    const line=(title,value)=>output.append(element("small",title+" · "+value));
    const note=text=>output.append(element("p",text));
    line(say("Available now","Zilizopo sasa"),decimal(row.available)+" "+row.unit_code);
    line(say("Open orders / units pending / overdue units","Maagizo wazi / kiasi kinachosubiriwa / kiasi kilichochelewa"),
      [row.pending_orders,row.pending_units,row.late_units].map(decimal).join(" / "));
    line(say("Earliest expected date","Tarehe ya kwanza inayotarajiwa"),row.next_delivery || "—");
    inboundOrders(output,row);
    line(say("Complete days since first stock, up to 30","Siku kamili tangu kupokea bidhaa, hadi 30"),row.observed_days);
    line(say("Units sold in 30 days / per day","Zilizouzwa kwa siku 30 / kwa siku"),
      decimal(row.units_30d)+" / "+decimal(row.velocity));
    line(say("Lead days","Siku za kusubiri"),row.lead_days+(row.lead_observations ?
      say(" · Orders sampled "," · Maagizo yaliyopimwa ")+row.lead_observations : say(" · Assumed"," · Makadirio")));
    line(say("Days of cover / excess days","Siku za kutosha / siku za ziada"),
      decimal(row.days_of_cover)+" / "+decimal(row.excess_days));
    line(say("Buffer / reorder point / suggested quantity","Akiba / kiwango cha kuagiza / kiasi kinachopendekezwa"),
      [row.safety_stock,row.reorder_point,row.suggested_units].map(decimal).join(" / "));
    if (row.at_reorder_point) note(say(
      "Stock is at or below the reorder point. Check supplier lead time and the buffer.",
      "Salio limefikia au liko chini ya kiwango cha kuagiza. Kagua muda wa kusubiri na akiba."));
    else if (row.review_reorder) note(say(
      "Less than seven days of cover. Check availability before the next weekly review.",
      "Salio linatosha kwa chini ya siku saba. Kagua kiasi kilichopo kabla ya ukaguzi wa wiki ijayo."));
    if (row.pending_orders) note(say("Check open orders before considering another purchase. Incoming stock is excluded from cover.",
      "Kagua maagizo wazi kabla ya kuagiza tena. Bidhaa zinazoletwa hazijahesabiwa katika salio."));
    if (row.days_of_cover===null) note(say("Cover needs 30 complete days and some sales.",
      "Ili kukadiria muda wa salio, zinahitajika siku 30 kamili na mauzo."));
    note(say("Check stockouts and missing uploads in Weekly seasonality. Sales can understate demand.",
      "Kagua bidhaa kuisha na rekodi zinazokosekana katika Mauzo ya wiki. Mauzo yanaweza kuonyesha mahitaji madogo kuliko halisi."));
    const lots=element("div","");
    const review=element("button",say("Review lots","Kagua makundi ya bidhaa"));
    review.type="button";
    review.className="quiet";
    const labelReview=review.textContent;
    review.onclick=async()=>{
      if (review.getAttribute("aria-disabled")==="true") return;
      const valid=()=>report===snapshot && lots.isConnected;
      const path=root()+"retail/";
      review.setAttribute("aria-disabled","true");
      review.textContent=labelReview;
      const loading=element("small",say("Loading…","Inapakia…"));
      loading.setAttribute("role","status");
      lots.replaceChildren(loading);
      try {
        const options=await api(path+"options/");
        if (!valid()) return;
        const warehouse=element("select","");
        const name=element("label",say("Warehouse","Ghala"));
        name.append(warehouse);
        for (const w of options.warehouses) warehouse.add(new Option(w.name,w.id));
        const records=element("div","");
        records.setAttribute("role","status");
        lots.replaceChildren(name,records);
        let sequence=0;
        async function load(offset=0) {
          const ticket=++sequence;
          const target=warehouse.value;
          if (records.contains(document.activeElement)) warehouse.focus();
          records.replaceChildren(element("small",say("Loading…","Inapakia…")));
          try {
            const data=await api(path+"register/",{resource:"stock",target,search:row.sku,offset});
            if (!valid() || ticket!==sequence || !records.isConnected) return;
            const matches=data.items.filter(item=>item.sku===row.sku);
            records.replaceChildren(element("small",say("Lot · on hand / reserved","Kundi · zilizopo / zilizotengwa")));
            for (const item of matches) records.append(element("small",(item.lot_code || "—")+" · "+
              decimal(item.on_hand)+" / "+decimal(item.reserved)));
            if (!matches.length) records.append(element("small",say("No exact match on this page.","Hakuna inayolingana katika ukurasa huu.")));
            if (data.has_more && data.items.length) {
              const more=element("button",say("Next page","Ukurasa unaofuata"));
              more.type="button";
              more.onclick=()=>load(offset+data.items.length);
              records.append(more);
            }
          } catch {
            if (!valid() || ticket!==sequence || !records.isConnected) return;
            const retry=element("button",say("Retry lot review","Jaribu kukagua tena"));
            retry.type="button";
            retry.className="quiet";
            retry.onclick=()=>{if (warehouse.value===target) load(offset);};
            records.replaceChildren(element("small",say("Lot balances unavailable.","Salio la makundi halipatikani.")),retry);
          }
        }
        warehouse.onchange=()=>load();
        if (warehouse.value) await load();
        else records.textContent=say("No warehouse.","Hakuna ghala.");
      } catch {
        if (!valid()) return;
        loading.textContent=say("Warehouses unavailable. Retry lot review.","Maghala hayapatikani. Jaribu kukagua tena.");
        review.textContent=say("Retry lot review","Jaribu kukagua tena");
      } finally { review.removeAttribute("aria-disabled"); }
    };
    const draft=element("button",say("Open purchase draft","Fungua rasimu ya agizo"));
    draft.type="button";
    draft.onclick=()=>{if (report===snapshot) retail.purchase(row.sku);};
    output.append(review,lots,draft,element("h3",say("Price scenarios","Bei za majaribio")));
    line(say("Current price / unit cost","Bei sasa / gharama kwa kipimo"),money(row.price)+" / "+money(row.unit_cost));
    if (!row.price_scenarios.length) note(say("Price and cost required.","Bei na gharama zinahitajika."));
    for (const scenario of row.price_scenarios) {
      line(scenario.change_pct+"% "+say("price / margin per unit","bei / faida kwa kipimo"),
        money(scenario.price)+" / "+money(scenario.margin));
    }
    note(say("Cost stays fixed. These scenarios neither forecast demand nor change prices.",
      "Gharama haibadiliki. Haya ni majaribio tu bila kutabiri mahitaji au kubadili bei."));
  }
  select.onchange=show;
  show();
}

function purchaseDays(host,buyer) {
  const snapshot=report, path=root()+"insights/buyer-history/";
  const status=element("p","");
  const entries=element("div","");
  status.setAttribute("aria-live","polite");
  status.tabIndex=-1;
  const open=element("button",say("Purchase history","Historia ya ununuzi"));
  open.className="quiet";
  open.type="button";
  open.setAttribute("aria-expanded","false");
  host.append(open,status,entries);
  let sequence=0;
  function pageButton(title,offset) {
    const node=element("button",title);
    node.type="button";
    node.className="quiet";
    node.onclick=()=>{ status.focus(); load(offset); };
    entries.append(node);
  }
  async function load(offset) {
    const ticket=++sequence;
    const valid=()=>ticket===sequence && snapshot===report && open.isConnected;
    entries.replaceChildren();
    entries.setAttribute("aria-busy","true");
    status.textContent=say("Checking purchase dates…","Tunakagua tarehe za ununuzi…");
    try {
      const data=await api(path,{customer_id:buyer.id,offset});
      if (!valid()) return;
      if (data.date!==snapshot.date || data.currency!==snapshot.currency ||
          data.frequency!==buyer.frequency || decimal(data.monetary)!==decimal(buyer.monetary)) {
        status.textContent=say("Purchases changed. Refresh the overview.","Ununuzi umebadilika. Onyesha muhtasari upya.");
        return;
      }
      status.textContent=say("Purchase dates","Tarehe za ununuzi")+" · "+(offset+1)+"–"+
        (offset+data.items.length)+" / "+data.days+" · "+data.timezone;
      entries.append(element("small",say("Credits include later returns against each day's receipts.",
        "Thamani ya marejesho inajumuisha bidhaa zilizorudishwa baadaye kwa risiti za siku hiyo.")));
      for (const item of data.items) {
        const row=element("section","");
        row.append(element("strong",item.day+" · "+say("Receipts","Risiti")+" "+item.receipts),
          element("small",say("Original / credits / net","Awali / marejesho / halisi")+" · "+
            [item.original,item.credits,item.net].map(money).join(" / ")));
        entries.append(row);
      }
      if (offset) pageButton(say("Previous page","Ukurasa uliopita"),offset-20);
      if (offset+data.items.length<data.days) {
        if (offset<100000) pageButton(say("Next page","Ukurasa unaofuata"),offset+20);
        else entries.append(element("small",say("More dates exist beyond the page limit.","Kuna tarehe zaidi ya kikomo cha kurasa.")));
      }
    } catch {
      if (!valid()) return;
      status.textContent=say("Purchase history unavailable.","Historia ya ununuzi haipatikani.");
      pageButton(say("Retry","Jaribu tena"),offset);
    } finally { if (valid()) entries.removeAttribute("aria-busy"); }
  }
  open.onclick=()=>{
    const expand=open.getAttribute("aria-expanded")==="false";
    open.setAttribute("aria-expanded",String(expand));
    if (expand) return load(0);
    sequence++;
    status.textContent="";
    entries.replaceChildren();
    entries.removeAttribute("aria-busy");
  };
}

function buyerEvidence(host,customers,retention,hold,action) {
  const active=say("Active","Hai"), inactive=say("Inactive","Hajanunua kwa siku 60");
  const segments={
    no_purchase:say("No purchase","Hajanunua"), inactive,
    first_purchase:say("First purchase","Ununuzi wa kwanza"),
    repeat:say("Repeat","Amerudi"),
    repeat_above_median_spend:say("Repeat above median spend","Amerudi na matumizi juu ya thamani ya kati")
  };
  const note=text=>host.append(element("p",text));
  if (retention) {
    note(say("60-day test · eligible / flagged / inactive. Precision / recall / prevalence",
      "Jaribio la siku 60 · wanaostahili / waliobainishwa / wasiorudi. Usahihi / uwiano waliobainika / kiwango cha kutorudi"));
    for (const [label,row] of [[say("All","Wote"),hold],[say("3 visit days","Siku 3 za ziara"),hold.cohorts.three],
        [say("4+ visit days","Siku 4 au zaidi"),hold.cohorts.four_plus]]) {
      host.append(element("small",label+" · "+[row.eligible,row.flagged,row.inactive].join(" / ")+" · "+
        [row.precision,row.recall,row.base_rate].map(decimal).join(" / ")));
    }
    note(say("Intervals need three visit days in the last 365 complete days. A purchase today resets the index.",
      "Muda wa wastani unahitaji siku tatu za ziara katika siku 365 kamili zilizopita. Ununuzi leo hurejesha alama hadi sifuri."));
  } else {
    note(say("Ties share their midpoint rank. More recent purchases, more receipts and higher net spend rank higher. Below five buyers only groups appear.",
      "Wenye thamani sawa hushiriki nafasi ya kati. Ununuzi wa karibuni, risiti nyingi na matumizi makubwa baada ya marejesho huongeza alama. Chini ya wanunuzi watano huonyeshwa makundi tu."));
  }
  note(say("Inactive means at least 60 days since purchase. No contact permission is inferred.",
    "Asiyerejea amefikisha angalau siku 60 bila kununua. Hii haitoi ruhusa ya kuwasiliana."));
  const group=element("select","");
  const member=element("select","");
  const evidence=element("div","");
  evidence.setAttribute("role","status");
  const filters=retention ? [
    [say("Overdue","Waliochelewa"),c=>c.overdue_index>=75],
    [say("Sparse history","Historia fupi"),c=>c.frequency && c.overdue_index===null],
    [inactive,c=>c.inactive],
    [say("All buyers","Wanunuzi wote"),c=>c.frequency]
  ] : Object.entries(segments).map(([key,label])=>[label,c=>c.segment===key]);
  const movement=report.buyer_movement;
  const newRecord=say("New record","Rekodi mpya");
  if (!retention && movement && customers.length) {
    note(say("Opening on ","Mwanzo wa siku ya ")+movement.cutoff+" → "+report.date+
      say(" · Buyers among displayed records "," · Wanunuzi katika rekodi zinazoonyeshwa ")+
      movement.previous_buyers+" → "+movement.current_buyers);
    note(say("Compare groups below. Ranks use the buyers at each date, including ties.",
      "Linganisha makundi hapa chini. Alama hutumia wanunuzi wa kila tarehe, pamoja na walio sawa."));
    for (const pair of movement.groups) {
      const label=(segments[pair.previous] || newRecord)+" → "+segments[pair.current];
      filters.push([label,c=>(c.previous?.segment || "new_record")===pair.previous && c.segment===pair.current]);
    }
  }
  const groups=filters.map(([name,accept])=>[name,customers.filter(accept)]).filter(([,rows])=>rows.length);
  if (!groups.length) {
    note(say("No matching records.","Hakuna rekodi zinazolingana."));
    return;
  }
  groups.forEach(([name,rows],i)=>group.add(new Option(name+" · "+rows.length,String(i))));
  for (const [name,field] of [[say("Group","Kundi"),group],[say("Customer reference","Kumbukumbu ya mteja"),member]]) {
    const label=element("label",name);
    label.append(field);
    host.append(label);
  }
  const history=element("div","");
  host.append(evidence,history);
  function inspect() {
    const c=groups[group.selectedIndex][1][member.selectedIndex];
    const prior=c.previous_activity===null ? "—" : c.previous_activity==="inactive" ? inactive : active;
    const entries=[
      [say("Last purchase","Ununuzi wa mwisho"),c.last_visit || "—"],
      [say("Days since purchase","Siku tangu kununua"),decimal(c.recency_days)],
      [say("Visit days in 365 days","Siku za ziara ndani ya siku 365"),c.visit_days],
      [say("Mean days between visits","Wastani wa siku kati ya ziara"),decimal(c.mean_interval_days)],
      [say("Overdue index","Alama ya kuchelewa"),decimal(c.overdue_index)],
      [say("Receipts","Risiti"),c.frequency],
      [say("Net spend","Matumizi baada ya marejesho"),money(c.monetary)],
      ["RFM",c.rfm || "—"],
      [say("Activity 60 days ago → now","Hali siku 60 zilizopita → sasa"),prior+" → "+(c.inactive===null ? "—" : c.inactive ? inactive : active)],
      [segments[c.segment],action[c.intervention]]
    ];
    if (!retention && movement) {
      const old=c.previous;
      entries.push([say("Group movement","Mabadiliko ya kundi"),(old ? segments[old.segment] : newRecord)+" → "+segments[c.segment]]);
      if (old) {
        entries.push([say("Previous days since purchase / receipts","Siku tangu ununuzi wa awali / risiti"),decimal(old.recency_days)+" / "+old.frequency],
          [say("Earlier net spend","Matumizi halisi ya awali"),money(old.monetary)],
          [say("Earlier RFM","RFM ya awali"),old.rfm || "—"]);
      }
    }
    evidence.replaceChildren(...entries.map(([label,value])=>element("small",label+" · "+value)));
    history.replaceChildren();
    if (c.frequency) purchaseDays(history,c);
  }
  function choose() {
    member.replaceChildren();
    groups[group.selectedIndex][1].forEach((c,index)=>member.add(new Option((index+1)+" · "+c.id.slice(0,8),String(index))));
    inspect();
  }
  group.onchange=choose;
  member.onchange=inspect;
  choose();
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
    [], [],
    [],
    [],
    journeys.map(r=>[r.campaign,r.started+" → "+r.progressed,r.out_of_order]),
    sentiment.topics.map(t=>[swahili ? ({delivery:"Ufikishaji",price:"Bei",quality:"Ubora",service:"Huduma",other:"Nyingine"})[t.topic] : t.topic,t.prior+" → "+t.recent]),
    [],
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
    part.dataset.product = String(i+1);
    part.append(element("summary",titles[i]+" · "+check.count));
    if (i===0) {
      skuReview(part,stock);
      part.append(element("h3",say("Business-wide comparison","Ulinganisho wa biashara nzima")));
    }
    part.append(element("p",tips[i]));
    if (i===0 && season.folds) part.append(element("small",say("Daily revenue error vs last week · ","Hitilafu ya mauzo kwa siku dhidi ya wiki iliyopita · ")+money(season.evaluation.revenue.daily_mae)+" / "+money(season.evaluation.revenue.previous_week_mae)));
    const watch=season.monitoring?.revenue;
    if (i===0 && watch) {
      part.append(element("small",say("Historical daily error, 90th percentile · ","Hitilafu ya kila siku, asilimia ya 90 · ")+money(watch.p90_error)+
        say(" · Held-out coverage "," · Uwiano wa siku ndani ya makadirio ")+decimal(watch.coverage)));
      if (watch.drift_review) part.append(element("strong",say("Recent errors more than doubled. Review the data.","Hitilafu zimeongezeka zaidi ya mara mbili. Kagua data.")));
    }
    if (i===6) {
      reviewEvidence(part);
      part.append(element("h3",say("Original automatic counts","Idadi ya awali ya kiotomatiki")));
    }
    if (i===3 || i===7) channelEvidence(part,channels,i===3,action);
    if (i===5) {
      journeyEvidence(part);
      part.append(element("h3",say("All recorded visits","Ziara zote zilizorekodiwa")));
    }
    if (i===4) purchasingEvidence(part,stock);
    if (i===8) {
      part.append(element("p",say(
        "Catalogue lookup covers price and stock only. Ask staff to verify fit against the current guide.",
        "Utafutaji unaonyesha bei na salio pekee. Mwombe mhudumu athibitishe ufaafu kwa mwongozo wa sasa.")));
      const find=element("button",say("Find products","Tafuta bidhaa"));
      find.type="button";
      find.onclick=()=>{
        render("lookup");
        byId("lookup").elements.query.focus();
      };
      part.append(find);
    }
    if (i===1 || i===2) buyerEvidence(part,customers,i===1,hold,action);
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

function stockLink(item) {
  const label = element("button",item.product+" · "+item.variant);
  label.className = "quiet stock-link";
  label.type = "button";
  label.append(element("small",item.sku+" · "+(item.review_reorder ?
    say("Review replenishment","Kagua hitaji la kuagiza") : say("View stock plan","Angalia mpango wa bidhaa"))));
  label.onclick = () => render("insights",item.variant_id);
  return label;
}

async function render(view,variantId=null) {
  const ticket = ++current;
  active = view;
  const context = byId("context");
  const heading = byId("heading");
  notice.textContent = "";
  byId("grid").removeAttribute("aria-busy");
  byId("grid").replaceChildren();
  byId("answer").replaceChildren();
  byId("matches").replaceChildren();
  // Keep filters only for this report. clearWorkspace destroys the panels
  // before refresh, business changes or logout. Never carry an approval away.
  const evidence=byId("evidence");
  evidence.hidden = view !== "insights";
  if (evidence.hidden) {
    for (const checkbox of evidence.querySelectorAll('input[type="checkbox"]')) checkbox.checked=false;
  }
  byId("lookup").hidden = view !== "lookup";
  for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.view === view));
  const limit = (key) => report.quality.limited_to_500_rows.includes(key) ? " Showing 500 results." : "";
  if (view === "stock") {
    heading.textContent = say("Available stock","Bidhaa zilizopo");
    context.textContent = say("Active products across branches, after reservations.","Bidhaa zilizopo katika matawi baada ya kuweka kando maagizo.") + limit("stock");
    table([say("Item","Bidhaa"), say("Available","Zilizopo"), say("Price","Bei"), say("Unit margin","Faida kwa bidhaa"), say("Days of cover","Siku zilizobaki")],
      report.stock.map(r => [stockLink(r), decimal(r.available) + " " + r.unit_code,
        money(r.price), money(r.unit_margin), decimal(r.days_of_cover)]),
      say("No active products yet.","Hakuna bidhaa hai bado."));
  } else if (view === "insights") {
    heading.textContent = say("How the estimates work","Ufafanuzi wa makadirio");
    context.textContent = say("Based on your business records. Check for delayed uploads before acting.","Kutoka rekodi za biashara yako. Kagua data iliyochelewa kabla ya kuchukua hatua.");
    if (!evidence.childElementCount) showInsights();
    if (variantId) {
      const panel=byId("evidence").querySelector('[data-product="5"]');
      const selector=panel.querySelector("select");
      selector.value=variantId;
      selector.dispatchEvent(new Event("change"));
      panel.open=true;
      selector.focus();
    }
  } else if (view === "sales") {
    heading.textContent = say("Channel performance","Matokeo kwa njia za mauzo");
    context.textContent = say("All recorded orders, net of returns. Unlinked sales remain unattributed.","Mauzo baada ya marejesho. Mauzo bila kiungo hayahusishwi na kampeni.") + limit("channels");
    table([say("Channel","Njia"), say("Orders","Maagizo"), say("Revenue","Mauzo"), say("Spend","Gharama"), "ROAS"],
      report.channels.map(r => [r.channel + (r.campaign ? " · " + r.campaign : ""), r.orders,
        money(r.revenue), money(r.spend), r.roas == null ? "—" : decimal(r.roas) + "×"]),
      say("No channel activity yet.","Hakuna shughuli bado."));
  } else if (view === "accounts") {
    heading.textContent = say("Trial balance","Mizania ya majaribio");
    context.textContent = say("Loading account totals…","Tunapakia jumla za akaunti…");
    const grid = byId("grid");
    grid.setAttribute("aria-busy","true");
    const timer = setTimeout(()=>{
      if (ticket===current) grid.replaceChildren(byId("report-loading").cloneNode(true));
      if (ticket===current) {
        grid.firstChild.removeAttribute("id");
        grid.firstChild.hidden=false;
      }
    },300);
    try {
      const rows = await api(root() + "accounting/trial-balance/?limit=100");
      if (ticket !== current) return;
      grid.replaceChildren();
      context.textContent = say("Gross debits and credits since activation.","Jumla ya debiti na krediti tangu kuanza.") +
        (rows.length === 100 ? say(" Showing first 100 accounts."," Akaunti 100 za kwanza.") : "");
      table([say("Account","Akaunti"), say("Class","Kundi"), say("Debit","Debiti"), say("Credit","Krediti")],
        rows.map(r => [r.code, r.classification, money(r.debit), money(r.credit)]),
        say("Accounting has not been enabled for this business.","Mfumo wa uhasibu haujawashwa kwa biashara hii."));
    } catch (error) {
      if (ticket !== current) return;
      context.textContent = "";
      failure(error);
      const retry=element("button",say("Retry","Jaribu tena"));
      retry.onclick=()=>{ render("accounts"); heading.focus(); };
      grid.replaceChildren(retry);
    } finally {
      clearTimeout(timer);
      if (ticket === current) grid.removeAttribute("aria-busy");
    }
  } else {
    heading.textContent = say("Find products","Tafuta bidhaa");
    context.textContent = say("Check catalogue prices and stock across branches. Results do not reserve stock.","Kagua bei na upatikanaji katika matawi. Kutafuta hakuzuii bidhaa.");
  }
}

let lookupSequence=0;
byId("lookup").oninput=()=>{
  lookupSequence++;
  byId("matches").replaceChildren();
  byId("answer").replaceChildren();
};
submit("lookup", async (data, ticket) => {
  const request=++lookupSequence;
  const valid=()=>request===lookupSequence && ticket===current;
  const answer=byId("answer");
  answer.lang=data.language;
  answer.textContent=data.language==="sw" ? "Tunakagua bei na salio…" : "Checking prices and stock…";
  byId("matches").replaceChildren();
  if (previousSearch) data.previous=previousSearch;
  const slow=setTimeout(()=>{
    if (valid()) answer.textContent=data.language==="sw" ? "Bado tunakagua. Fungua Bidhaa ili kutafuta mwenyewe." :
      "Still checking. Open Stock to check the catalogue manually.";
  },8000);
  let result;
  try {
    result = await api(root() + "insights/assistant/", data);
  } catch (error) {
    if (!valid()) return;
    answer.textContent="";
    throw error;
  } finally { clearTimeout(slow); }
  if (!valid()) return;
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

// Keep this disclosure attached to its dashboard snapshot. Switching businesses
// removes the nodes and invalidates all outstanding filter and paging requests.
function dayEvidence(output,result,selectedBranch) {
  const panel=element("section","");
  panel.id="day-evidence";
  panel.append(element("h3",say("Review the day","Kagua siku")+" · "+result.date));
  const {tender_on_date:tender,statements_on_date:statement,
    customer_position:customers,supplier_position:suppliers,books}=result;
  function group(id,title,rows,caption) {
    const section=element("details","");
    section.id=id;
    const list=element("dl","");
    for (const [label,value] of rows) {
      const pair=element("div","");
      pair.append(element("dt",label),element("dd",value));
      list.append(pair);
    }
    section.append(element("summary",title),list,element("p",caption));
    panel.append(section);
    return section;
  }
  const exceptions=result.payment_exceptions;
  if (exceptions.length || statement.returned || books?.reconciliation_exceptions) {
    panel.append(element("p",say("Review the exceptions below before closing this day.",
      "Kagua tofauti zilizo hapa chini kabla ya kufunga siku hii.")));
  }
  const payments=group("day-tender",say("Payments and refunds","Malipo na marejesho"),[
    [say("Cash recorded","Taslimu zilizorekodiwa"),money(tender.cash)],
    [say("Electronic payments recorded","Malipo ya kielektroniki yaliyorekodiwa"),money(tender.electronic)],
    [say("Refunds recorded","Fedha zilizorejeshwa"),money(tender.refunds)],
    [say("Orders confirmed by provider","Maagizo yaliyothibitishwa na mtoa huduma"),tender.provider_confirmed_orders],
    [say("Orders with funds returned","Maagizo yaliyorejeshewa fedha"),tender.provider_returns],
    [say("Unmatched online payments","Malipo ya mtandaoni bila uthibitisho wa taarifa"),tender.unmatched_store_payments]
  ],say("Payments recorded on this date, including payments on earlier sales. Provider status is current. Check cash and card receipts separately.",
    "Malipo yaliyorekodiwa tarehe hii, yakiwemo ya mauzo ya awali. Hali ya mtoa huduma ni ya sasa. Kagua taslimu na malipo ya kadi kando."));
  if (exceptions.length) {
    payments.open=true;
    payments.append(element("h3",say("Online payment exceptions · up to 20","Tofauti za malipo ya mtandaoni · hadi 20")));
    for (const item of exceptions) {
      payments.append(element("p",[item.receipt,item.unmatched && say("Unmatched","Haijalinganishwa"),
        item.returned && say("Funds returned","Fedha zimerejeshwa")].filter(Boolean).join(" · ")));
    }
  }
  const matches=group("day-statements",say("Online store statements","Taarifa za duka la mtandaoni"),[
    [say("Statement matches","Malipo yaliyolinganishwa"),statement.matches],
    [say("Gross matched","Jumla kabla ya ada"),money(statement.gross)],
    [say("Fees","Ada"),money(statement.fees)],
    [say("Net on statement","Kiasi halisi kwenye taarifa"),money(statement.net)],
    [say("Matches with returned funds","Malipo yaliyorejeshwa baada ya kulinganishwa"),statement.returned]
  ],say("Uses the settlement date on imported statements. Later reversals leave the original figures intact. Reconcile returned funds separately.",
    "Inatumia tarehe ya malipo kwenye taarifa zilizoingizwa. Marejesho ya baadaye hayabadili takwimu za awali. Hakiki fedha zilizorejeshwa kando."));
  if (statement.returned) matches.open=true;
  group("day-balances",say("Current balances across all dates","Salio la sasa kwa tarehe zote"),[
    [say("Customers owe","Wateja wanadaiwa"),money(customers.outstanding)],
    [say("Customer refunds due","Marejesho kwa wateja"),money(customers.refundable)],
    [say("Due to suppliers","Madeni kwa wasambazaji"),money(suppliers.outstanding)],
    [say("Due from suppliers","Madai kwa wasambazaji"),money(suppliers.recoverable)],
    [say("Deliveries awaiting invoices","Mizigo inayosubiri ankara"),suppliers.unbilled]
  ],say("Balances include later activity. Review unbilled deliveries before interpreting supplier debt.",
    "Salio linajumuisha shughuli za baadaye. Kagua mizigo isiyo na ankara kabla ya kutathmini madeni."));
  panel.append(element("p",say("Delivery costs added to inventory on this date · ",
    "Gharama za usafirishaji zilizoongezwa kwenye thamani ya bidhaa tarehe hii · ")+money(suppliers.landed_on_date)));
  if (books) {
    const ledger=group("day-ledger",say("Organization ledger","Daftari la biashara"),[
      [say("Other posted expenses on this date","Gharama nyingine za tarehe hii"),money(books.other_expenses)],
      [say("Debits through this date","Debiti hadi tarehe hii"),money(books.debits)],
      [say("Credits through this date","Krediti hadi tarehe hii"),money(books.credits)],
      [say("Closed through","Imefungwa hadi"),books.closed_through || "—"],
      [say("Current reconciliation differences","Tofauti za sasa za upatanisho"),books.reconciliation_exceptions]
    ],say("Posting dates govern the ledger. Other expenses exclude merchandise cost. Reconciliation covers all activity since books were enabled.",
      "Daftari linatumia tarehe za uhasibu. Gharama nyingine hazijumuishi gharama za bidhaa zilizouzwa. Upatanisho unahusu shughuli zote tangu uhasibu ulipoanzishwa."));
    ledger.append(element("p",books.period_closed?say("Period closed","Kipindi kimefungwa"):say("Period open","Kipindi kiko wazi")));
    if (books.reconciliation_exceptions) ledger.open=true;
  } else panel.append(element("p",selectedBranch ?
    say("Choose all branches to review the organization ledger.","Chagua matawi yote ili kukagua daftari la biashara.") :
    say("Accounting books are not enabled.","Uhasibu haujawezeshwa.")));
  output.append(panel);
}

function profitDisclosure(card, snapshot) {
  const toggle = element("button", "");
  toggle.id = "explain-profit";
  toggle.className = "quiet";
  toggle.setAttribute("aria-expanded", "false");
  toggle.setAttribute("aria-controls", "day-review");
  toggle.append(element("strong", money(snapshot.today.gross_profit)),
    element("span", say("Show calculation", "Onyesha hesabu")));
  card.append(toggle);
  const panel = element("section", "");
  panel.id = "day-review";
  panel.hidden = true;
  panel.setAttribute("aria-labelledby", "review-heading");
  const heading = element("h2", say("Sales by trading day", "Mauzo kwa siku ya biashara"));
  heading.id = "review-heading";
  const filters = element("form", "");
  const date = element("input", "");
  date.type = "date";
  date.required = true;
  date.value = date.max = snapshot.date;
  const branch = element("select", "");
  branch.add(new Option(say("All branches", "Matawi yote"), ""));
  for (const [name, field] of [[say("Sale date","Tarehe ya mauzo"),date],[ui("Branch"),branch]]) {
    const label = element("label", name);
    label.append(field);
    filters.append(label);
  }
  filters.append(element("button", say("Review","Kagua")));
  const status = element("p", "");
  status.setAttribute("role","status");
  const output = element("div", "");
  panel.append(heading, filters, status, output);
  byId("summary").append(panel);
  let sequence = 0, loaded = false;
  async function review(offset = 0) {
    const ticket = ++sequence;
    const valid = () => report === snapshot && ticket === sequence && panel.isConnected;
    output.replaceChildren();
    status.textContent = say("Checking receipts…","Tunakagua risiti…");
    const query = new URLSearchParams({date:date.value, offset});
    if (branch.value) query.set("branch",branch.value);
    try {
      const path = root();
      if (!loaded) {
        let start = 0;
        const choices = [];
        while (start <= 100000) {
          const branches = await api(path+"branches/?limit=100&offset="+start);
          if (!valid()) return;
          choices.push(...branches);
          if (branches.length < 100) break;
          start += 100;
        }
        for (const item of choices) branch.add(new Option(item.name, item.id));
        loaded = true;
      }
      const result = await api(path+"insights/trading-day/?"+query);
      if (!valid()) return;
      const when = new Date(result.as_of).toLocaleString(say("en-TZ","sw-TZ"), {timeZone:result.timezone});
      status.textContent = result.orders + say(" receipts · Updated "," risiti · Imesasishwa ") + when + " · " + result.timezone;
      const values = element("dl", "");
      for (const [label,field] of [
        [say("Net sales","Mauzo halisi"),"revenue"],
        [say("Less merchandise cost","Toa gharama ya bidhaa"),"cost"],
        [say("Gross profit","Faida ghafi"),"gross_profit"],
        [say("Return credits","Thamani ya marejesho"),"credits"],
        [say("Recorded less refunds","Malipo baada ya marejesho"),"recorded"],
        [say("Still due","Salio la kulipa"),"due"],
        [say("Refund due","Fedha za kurejesha"),"refundable"]
      ]) {
        const pair = element("div","");
        pair.append(element("dt",label), element("dd",money(result[field])));
        values.append(pair);
      }
      output.append(values,element("p",say(
        "Includes later returns and payments on these sales. Check recorded payments against statements.",
        "Hesabu inajumuisha marejesho na malipo ya baadaye kwa mauzo haya. Hakiki malipo kwa taarifa za akaunti.")));
      if (date.value===snapshot.date && !branch.value &&
          (result.orders!==snapshot.today.orders || result.gross_profit!==snapshot.today.gross_profit ||
           result.revenue!==snapshot.today.revenue)) {
        output.append(element("p",say("Sales have changed. Refresh the overview.","Mauzo yamebadilika. Onyesha muhtasari upya.")));
      }
      for (const row of result.receipts) {
        const detail = element("details","");
        detail.append(element("summary",row.number+" · "+row.branch+" · "+money(row.revenue)),
          element("p",say("Cost ","Gharama ")+money(row.cost)+say(" · Due "," · Salio ")+money(row.due)),
          element("h3",say("Stock movements","Mabadiliko ya bidhaa")));
        for (const move of row.movements) {
          detail.append(element("p",move.sku+" · "+decimal(move.quantity)+" "+move.unit+" · "+money(move.value)),
            element("small",move.id));
        }
        output.append(detail);
      }
      dayEvidence(output,result,branch.value);
      for (const [title,target] of [[say("Previous","Nyuma"),offset-20],[say("Next","Mbele"),offset+20]]) {
        if (target < 0 || (target>offset && target>=result.orders)) continue;
        const page = element("button",title);
        page.className="quiet";
        page.onclick=()=>{ filters.querySelector("button").focus(); review(target); };
        output.append(page);
      }
    } catch (error) {
      if (!valid()) return;
      status.textContent = say("Unable to load this day. Check the filters and retry.",
        "Hatukuweza kupakia siku hii. Kagua tarehe na tawi kisha ujaribu tena.");
    }
  }
  filters.oninput = () => {
    sequence++;
    output.replaceChildren();
    status.textContent = say("Select Review to apply filters.","Chagua Kagua kutumia vichujio.");
  };
  filters.onsubmit = event => {event.preventDefault(); review();};
  toggle.onclick = () => {
    panel.hidden = !panel.hidden;
    toggle.setAttribute("aria-expanded", String(!panel.hidden));
    toggle.lastChild.textContent = panel.hidden ? say("Show calculation","Onyesha hesabu") : say("Hide calculation","Ficha hesabu");
    if (!panel.hidden) { date.focus(); review(); }
    else sequence++;
  };
}

function workspaceMode(counter) {
  byId("workspace-title").textContent = counter
    ? say("Sales counter","Mauzo") : ui("Business overview");
  byId("counter").hidden = !counter;
  for (const node of document.querySelectorAll(
    "#tasks [data-task], #summary, #workspace > .history, #workspace > aside, #workspace > nav, #panel"
  )) node.hidden = counter && !(managesStock() && ["inventory","supplier-receipts"].includes(node.dataset.task));
  document.querySelector('[data-task="checkout"]').disabled = false;
}

function receiptDetail(row, selected) {
  const detail = document.createElement("details");
  detail.open = selected;
  detail.append(element("summary",row.number+" · "+money(row.total)+" · "+row.time),
    element("p",row.branch+" · "+row.warehouse+" · "+row.timezone));
  for (const line of row.lines) {
    detail.append(element("h3",line.product+" · "+line.variant+" · "+line.sku),
      element("p",decimal(line.quantity)+" "+line.unit+" × "+money(line.price)+" = "+money(line.total)),
      element("small",say("Stock movement ","Mabadiliko ya bidhaa ")+decimal(line.delta)+" "+line.unit+" · "+line.movement));
  }
  for (const [label,value] of [
    [say("Return credit","Thamani ya marejesho"),row.credit],
    [say("Net funds recorded","Malipo halisi yaliyorekodiwa"),row.received],
    [say("Still due","Salio"),row.due],
    [say("Refund due","Kiasi cha kurejesha"),row.refundable]
  ]) detail.append(element("p",label+" · "+money(value)));
  return detail;
}

async function showCounter(ticket, sale, offset) {
  const path = root()+"retail/counter/";
  const params = new URLSearchParams(sale ? {sale_id:sale} : {offset});
  const [options,receipts] = await Promise.all([api(path+"options/"),api(path+"receipts/?"+params)]);
  if (ticket !== current) return;
  report = options;
  byId("day").textContent = options.currency+" · "+options.warehouses.map(w=>w.name).join(" / ");
  document.querySelector('[data-task="checkout"]').disabled = !options.warehouses.length;
  byId("counter-title").textContent = sale ? say("Sale receipt","Risiti ya mauzo") : say("My receipts","Risiti zangu");
  byId("counter-info").textContent = say(
    "Recorded funds are shown after refunds. Check electronic settlement separately.",
    "Malipo yanaonyeshwa baada ya marejesho. Hakiki malipo ya kielektroniki kando.");
  const list = byId("counter-list");
  if (!receipts.items.length) list.append(element("p",say("No receipts here yet.","Bado hakuna risiti hapa.")));
  for (const row of receipts.items) list.append(receiptDetail(row,Boolean(sale)));
  function addPage(label,next) {
    const button = element("button",label);
    button.className = "quiet";
    button.onclick = () => refresh(null,next);
    byId("counter-pages").append(button);
  }
  if (sale) addPage(say("All my receipts","Risiti zangu zote"),0);
  if (offset) addPage(say("Previous","Nyuma"),offset-10);
  if (receipts.has_more && offset<100000) addPage(say("Next","Mbele"),offset+10);
  notice.textContent = options.warehouses.length ? "" :
    say("No active warehouse assigned. Contact your owner.","Hujapangiwa ghala linalotumika. Wasiliana na mmiliki.");
  stopLoading();
  retail.resume();
  byId("workspace").hidden = false;
  byId("counter-title").focus();
}

async function refresh(sale=null, offset=0) {
  clearWorkspace();
  const ticket = current;
  notice.textContent = say("Updating your overview…","Tunahuisha muhtasari…");
  byId("workspace").setAttribute("aria-busy","true");
  loadingTimer=setTimeout(()=>{if(ticket===current) byId("report-loading").hidden=false;},300);
  try {
    workspaceMode(atCounter());
    if (atCounter()) return await showCounter(ticket,sale,offset);
    const data = await api(root() + "insights/overview/");
    if (ticket !== current) return;
    report = data;
    byId("day").textContent = data.date + " · " + data.currency;
    const cards = [[say("Today’s net sales","Mauzo halisi leo"), money(data.today.revenue)],
      [say("Gross profit today","Faida ghafi leo"), money(data.today.gross_profit)], [say("Orders today","Maagizo leo"), data.today.orders]];
    for (const [index, [label, amount]] of cards.entries()) {
      const card = element("article", label);
      if (index === 1) profitDisclosure(card, data);
      else card.append(element("strong", amount));
      byId("summary").append(card);
    }
    byId("summary").append(byId("day-review"));
    chart();
    byId("action").textContent = say(data.recommendation,
      data.stock.some(r=>r.review_reorder) ? "Kagua bidhaa zinazohitaji kuongezwa, muda wa kusubiri na maagizo wazi kabla ya kununua." :
      data.demand.units_next_7d===null ? "Kusanya mauzo ya wiki nzima na kagua siku bila rekodi." : "Linganisha bidhaa zilizopo na mauzo ya wiki iliyopita.");
    stopLoading();
    retail.resume();
    byId("workspace").hidden = false;
    await render(active);
  } catch (error) {
    if (ticket !== current) return;
    stopLoading();
    if (error.message === "403") signIn();
    failure(error);
    notice.append(" ", element("button", say("Retry","Jaribu tena")));
    notice.lastChild.onclick = () => organizations().catch(failure);
  }
}

const retail = retailWorkspace();
business.onchange = byId("refresh").onclick = () => refresh();
for (const tab of tabs) tab.onclick = () => {
  render(tab.dataset.view);
  byId("heading").focus();
};
window.addEventListener("offline", () => { notice.textContent = say("Offline. Refresh after reconnecting to check current figures.","Hakuna mtandao. Unganisha tena kisha uonyeshe takwimu upya."); });
window.addEventListener("online", () => { if (report && !byId("retail").open) refresh(); });
window.addEventListener("pagehide", event => { if (event.persisted) signIn(); });
window.addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });
organizations().catch(error => {
  signIn();
  if (error.message !== "403") failure(error);
});
