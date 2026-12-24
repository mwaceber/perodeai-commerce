"use strict";

const el = id => document.getElementById(id);
const make = (tag,text) => {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
};
const slug = location.pathname.split("/")[2];
const base = "/api/v1/stores/"+encodeURIComponent(slug)+"/";
const storage = "perodeai.shop."+slug+".";
const form = el("order");
const cart = new Map();
const campaign = (new URLSearchParams(location.search).get("campaign") || "").toUpperCase();
let shown=[], lastSearch="";
let shop, offset=0, sequence=0, query="", busy=false, visitor, ticket;

async function api(action,data) {
  const options = {credentials:"same-origin",mode:"same-origin",cache:"no-store",signal:AbortSignal.timeout(20000)};
  const token = await (await fetch("/api/v1/auth/csrf/",options)).json();
  const response = await fetch(base+action+"/",{...options,method:"POST",
    headers:{"Content-Type":"application/json","X-CSRFToken":token.csrf_token},body:JSON.stringify(data)});
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}
function money(value) {
  const [whole,fraction=""] = value.split(".");
  const tail = fraction.replace(/0+$/,"");
  return shop.currency+" "+BigInt(whole).toLocaleString("en-TZ")+(tail ? "."+tail : "");
}
function decimal(value,places) {
  if (!/^[0-9]{1,14}([.][0-9]{1,6})?$/.test(value)) throw new Error("quantity");
  const [whole,fraction=""] = value.split(".");
  if (fraction.length>places) throw new Error("quantity");
  return BigInt(whole+fraction.padEnd(places,"0"));
}
function quantity(item) {
  const qty=decimal(item.quantity,6);
  if (!qty || (["EA","DOZ"].includes(item.unit_code) && qty%1000000n)) throw new Error("quantity");
  return qty;
}
function total() {
  const divisor = 10n ** BigInt(10-shop.scale);
  let result=0n;
  for (const item of cart.values()) {
    const qty=quantity(item);
    result+=(qty*decimal(item.price,4)+divisor/2n)/divisor;
  }
  const digits=String(result).padStart(shop.scale+1,"0");
  return shop.scale ? digits.slice(0,-shop.scale)+"."+digits.slice(-shop.scale) : digits;
}
function logEvent(kind) {
  if (!shop.campaign || !el("consent").checked) return;
  visitor ||= crypto.randomUUID();
  api("event",{kind,visitor,campaign:shop.campaign,consent:true}).catch(()=>{});
}
el("consent").onchange = () => {
  logEvent("view");
  if (cart.size) logEvent("cart");
};
function summary(change="") {
  form.elements.confirmed.checked=false;
  el("cart-link").textContent=say("Cart (","Kikapu (")+cart.size+")";
  sessionStorage.setItem(storage+"cart",JSON.stringify([...cart.values()]));
  for (const field of el("items").querySelectorAll("input")) {
    try {
      quantity(cart.get(field.dataset.item));
      field.removeAttribute("aria-invalid");
      field.removeAttribute("aria-describedby");
    } catch {
      field.setAttribute("aria-invalid","true");
      field.setAttribute("aria-describedby","cart-error");
    }
  }
  try {
    el("cart-total").textContent=change+(cart.size ? say("Total ","Jumla ")+money(total()) : say("Your cart is empty.","Kikapu chako ni tupu."));
    el("cart-error").textContent="";
  } catch {
    el("cart-total").textContent="";
    el("cart-error").textContent=say("Enter a positive quantity. Counted units must be whole.","Weka kiasi zaidi ya sifuri. Bidhaa zinazohesabika ziwe kwa namba kamili.");
  }
}
function renderCart(change="") {
  el("items").replaceChildren();
  for (const item of cart.values()) {
    const line=make("div","");
    const qty=make("input","");
    qty.inputMode="decimal";
    qty.maxLength=21;
    const name=item.name+" · "+item.sku;
    qty.dataset.item=item.id;
    qty.setAttribute("aria-label",say("Quantity for ","Kiasi cha ")+name);
    qty.value=item.quantity;
    qty.oninput=()=>{item.quantity=qty.value.trim();summary();};
    const remove=make("button",say("Remove","Ondoa"));
    remove.className="quiet";
    remove.setAttribute("aria-label",remove.textContent+" · "+name);
    remove.onclick=()=>{
      const index=[...cart.keys()].indexOf(item.id);
      cart.delete(item.id);
      renderCart(say("Removed ","Imeondolewa ")+name+". ");
      const remaining=el("items").querySelectorAll("button");
      (remaining[Math.min(index,remaining.length-1)] || el("cart-heading")).focus();
    };
    line.append(make("span",item.name+" · "+item.sku+" · "+money(item.price)+"/"+item.unit_code),qty,remove);
    el("items").append(line);
  }
  form.hidden=!cart.size;
  summary(change);
}
function product(item) {
  const card=make("article","");
  card.id="offer-"+item.id;
  card.tabIndex=-1;
  const add=make("button",say("Add to cart","Weka kwenye kikapu"));
  add.setAttribute("aria-label",add.textContent+" · "+item.name+" · "+item.sku);
  add.onclick=()=>{
    if (cart.has(item.id)) {
      el("items").querySelectorAll("input")[[...cart.keys()].indexOf(item.id)].focus();
      return;
    }
    if (cart.size>=50) { el("cart-error").textContent=say("Limit 50 products per order.","Kikomo ni bidhaa 50 kwa agizo."); return; }
    cart.set(item.id,{...item,quantity:"1"});
    renderCart(say("Added ","Imeongezwa ")+item.name+" · "+item.sku+". ");
    logEvent("cart");
  };
  card.append(make("small",item.sku+" · "+item.variant),make("h2",item.name),
    make("strong",money(item.price)+" / "+item.unit_code),add);
  return card;
}
const retryCatalog=el("retry-catalog");
retryCatalog.textContent=say("Retry search","Jaribu kutafuta tena");
async function load(append=false,compare=false,retry=false) {
  const source=document.activeElement;
  if (!retry) retryCatalog.hidden=true;
  retryCatalog.onclick=null;
  retryCatalog.setAttribute("aria-disabled","true");
  const seq=++sequence;
  el("more").hidden=true;
  if (!append && !retry) {
    query=el("find").querySelector("input").value.trim();
    el("comparison").textContent="";
    const follow=/^(compare|cheapest|linganisha|bei rahisi|nafuu)[? ]*$/i.test(query);
    compare=compare || follow;
    query=follow ? lastSearch : query.replace(/^(?:bei ya|tafuta|ninahitaji|mnayo|price of|find|show me|do you have) +/i,"").replace(/[?]+$/,"");
    lastSearch=query;
    shown=[];
    offset=0;
    el("products").replaceChildren();
  }
  el("comparison").replaceChildren();
  if (shop) el("comparison").textContent=say("Refreshing prices…","Tunakagua bei…");
  const slow=setTimeout(()=>{
    if (seq===sequence) el(shop ? "comparison" : "shop-message").textContent=say(
      "Still checking. Retry the search or check directly with the shop.",
      "Bado tunakagua. Tafuta tena au wasiliana na duka.");
  },8000);
  try {
    const data=await api("catalog",{search:query,offset,campaign:campaign.slice(0,32)});
    if (seq!==sequence) return;
    el("comparison").replaceChildren();
    if (!shop) {
      for (const item of JSON.parse(sessionStorage.getItem(storage+"cart") || "[]")) cart.set(item.id,item);
      if (data.delivery) el("delivery").add(new Option(say("Delivery","Ufikishaji"),"delivery"));
    } else if (data.revision!==shop.revision) {
      retryCatalog.hidden=true;
      el("shop-message").textContent=say("Store settings changed. Reload before continuing.","Duka limebadilika. Pakia ukurasa tena kabla ya kuendelea.");
      return;
    }
    shop=data;
    el("shop-name").textContent=document.title=data.name;
    el("intro").textContent=data.introduction;
    el("consent-label").hidden=!data.campaign;
    el("market").hidden=false;
    el("shop-message").textContent="";
    shown.push(...data.items);
    el("comparison").textContent="";
    el("products").append(...data.items.map(product));
    offset+=data.items.length;
    if (!offset) el("products").textContent=data.currency_mismatch
      ? say("Use this store’s currency · ","Tumia sarafu ya duka hili · ")+data.currency
      : say("No matching products in stock. Change the product or budget. Ask the shop for help with fit or sizing.",
        "Hakuna bidhaa inayolingana iliyopo sasa. Badili bidhaa au bei. Uliza duka kuhusu ukubwa au vipimo.");
    if (compare && shown.length) showComparison(data.has_more);
    el("more").hidden=!data.has_more;
    if (!el("items").childElementCount) renderCart();
    if (retry && document.activeElement===retryCatalog) el("find").querySelector("input").focus();
    retryCatalog.hidden=true;
  } catch {
    if (seq!==sequence) return;
    el("comparison").replaceChildren();
    el("shop-message").textContent=say("Store unavailable. Check your connection and retry.","Duka halipatikani. Kagua mtandao na ujaribu tena.");
    retryCatalog.removeAttribute("aria-disabled");
    retryCatalog.onclick=()=>load(append,compare,true);
    retryCatalog.hidden=false;
    if (source===document.activeElement && source?.matches("#find input,#find button,#compare")) retryCatalog.focus();
  } finally { clearTimeout(slow); }
}
function showComparison(more) {
  const groups=new Map();
  for (const item of shown) {
    const best=groups.get(item.unit_code);
    if (!best || decimal(item.price,4)<decimal(best.price,4)) groups.set(item.unit_code,item);
  }
  const result=el("comparison");
  result.textContent=say("Lowest displayed price per unit","Bei ya chini iliyoonyeshwa kwa kila kipimo");
  if (more) result.append(make("small",say("First 24 refreshed matches only. Narrow your search.",
    "Matokeo 24 ya kwanza pekee. Bainisha utafutaji wako.")));
  for (const item of groups.values()) {
    const link=make("a",[item.name,item.variant,item.sku,money(item.price)+"/"+item.unit_code].join(" · "));
    link.href="#offer-"+item.id;
    link.onclick=event=>{
      event.preventDefault();
      el("offer-"+item.id)?.focus();
    };
    result.append(link);
  }
}
el("compare").onclick=()=>load(false,true);
el("find").onsubmit=e=>{
  e.preventDefault();
  load();
};
el("more").onclick=()=>load(true);
el("delivery").onchange=()=>{
  const delivery=el("delivery").value==="delivery";
  el("destination").hidden=form.elements.address.disabled=!delivery;
  form.elements.address.required=delivery;
};
form.oninput=e=>{if(e.target!==form.elements.confirmed) form.elements.confirmed.checked=false;};

function showOrder(data) {
  retryCatalog.hidden=true;
  sequence++;
  form.reset();
  cart.clear();
  sessionStorage.removeItem(storage+"cart");
  const entering=!el("market").hidden;
  el("market").hidden=el("cart-link").hidden=true;
  el("tracking").hidden=false;
  if (entering) el("tracking").querySelector("h2").focus();
  el("shop-message").textContent="";
  const labels={requested:say("Waiting for store confirmation","Tunasubiri uthibitisho wa duka"),accepted:say("Sale accepted","Agizo limekubaliwa"),ready:say("Ready for handover","Tayari kukabidhiwa"),
    dispatched:say("Out for delivery","Agizo liko njiani"),fulfilled:say("Completed","Imekamilika"),cancelled:say("Cancelled","Imeghairiwa")};
  const prefix=say("Order ","Agizo ")+data.id.slice(0,8)+" · ";
  if (data.payment_returned) {
    el("progress").textContent=prefix+say(
      "Payment returned. Contact the shop before collecting goods or paying again.",
      "Malipo yamerejeshwa. Wasiliana na duka kabla ya kuchukua bidhaa au kulipa tena.");
    el("forget").hidden=false;
    return;
  }
  el("progress").textContent=prefix+labels[data.state]+" · "+data.currency+" "+data.total+
    (data.due!=null ? say(" · Due "," · Salio ")+data.due : "")+
    (data.bill_number ? " · ClickPesa BillPay number "+data.bill_number+say(". Verify the merchant before paying.",". Hakiki jina la muuzaji kabla ya kulipa.") : "")+
    say(" · Keep this tab open to check your order."," · Acha ukurasa huu wazi ili kukagua agizo lako.");
  el("forget").hidden=!["fulfilled","cancelled"].includes(data.state);
}
async function check() {
  if (el("check").getAttribute("aria-disabled")==="true") return;
  el("check").setAttribute("aria-disabled","true");
  // A previous handover or payment instruction is unsafe during an outage.
  el("progress").textContent=say("Checking the latest status…","Tunakagua hali ya sasa…");
  try {
    const result=await api("track",{ticket});
    if (result.state!=="unknown") return showOrder(result);
    el("progress").textContent="";
    await load();
    el("shop-message").textContent=say("No confirmed result yet. Retry the original order in this tab using the same details.","Bado hakuna uthibitisho. Jaribu tena hapa kwa taarifa zilezile.");
  } catch {
    el("progress").textContent=say("Status unavailable. Confirm with the shop before paying or collecting.",
      "Hali haipatikani. Thibitisha na duka kabla ya kulipa au kuchukua bidhaa.");
    el("shop-message").textContent=say("Retry the status check when connected.","Kagua tena baada ya kuunganisha mtandao."); }
  finally { el("check").removeAttribute("aria-disabled"); }
}
form.onsubmit=async e=>{
  e.preventDefault();
  if (busy || !cart.size) return;
  let sum;
  try {sum=total();} catch {
    summary();
    (el("items").querySelector('[aria-invalid="true"]') || el("cart-error")).focus();
    return;
  }
  busy=true;
  el("market").inert=true;
  const retry=!!ticket;
  try {
    ticket ||= crypto.randomUUID();
    sessionStorage.setItem(storage+"ticket",ticket);
    const data=await api("order",{ticket,revision:shop.revision,total:sum,currency:shop.currency,
      lines:[...cart.values()].map(({id,price,quantity})=>({id,price,quantity})),
      buyer:form.elements.buyer.value.trim(),phone:form.elements.phone.value.trim(),
      address:form.elements.address.disabled ? "" : form.elements.address.value.trim(),
      consent:el("consent").checked,campaign:shop.campaign || "",confirmed:form.elements.confirmed.checked});
    showOrder(data);
  } catch (error) {
    if (!retry && ["400","409","403","429"].includes(error.message)) {
      sessionStorage.removeItem(storage+"ticket");
      ticket=null;
      el("cart-error").textContent=say("Check contact details, stock and prices. Remove outdated items and add again after refreshing.","Kagua mawasiliano, bidhaa na bei. Ondoa zilizobadilika na uziweke tena baada ya kupakia upya.");
    } else {
      el("tracking").hidden=false;
      el("shop-message").textContent=say("Result uncertain. Check status before retrying.","Hakuna uhakika. Kagua hali kabla ya kujaribu tena.");
      await check();
    }
  } finally {
    busy=false;
    el("market").inert=false;
    if (el("cart-error").textContent) el("cart-error").focus();
    else if (!el("tracking").hidden && document.activeElement===document.body) el("check").focus();
  }
};
el("check").onclick=check;
el("forget").onclick=()=>{sessionStorage.removeItem(storage+"ticket");location.reload();};
try {
  ticket=sessionStorage.getItem(storage+"ticket");
  if (ticket) { el("tracking").hidden=false;check(); }
  else load();
} catch { el("shop-message").textContent=say("Allow tab storage for retry protection.","Ruhusu hifadhi ya ukurasa kuzuia kurudia agizo."); }
