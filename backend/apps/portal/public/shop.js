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
function total() {
  const divisor = 10n ** BigInt(10-shop.scale);
  let result=0n;
  for (const item of cart.values()) {
    const qty=decimal(item.quantity,6);
    if (!qty || (["EA","DOZ"].includes(item.unit_code) && qty%1000000n)) throw new Error("quantity");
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
function summary() {
  form.elements.confirmed.checked=false;
  el("cart-link").textContent=say("Cart (","Kikapu (")+cart.size+")";
  sessionStorage.setItem(storage+"cart",JSON.stringify([...cart.values()]));
  try {
    el("cart-total").textContent=cart.size ? say("Total ","Jumla ")+money(total()) : say("Your cart is empty.","Kikapu chako ni tupu.");
    el("cart-error").textContent="";
  } catch {
    el("cart-total").textContent="";
    el("cart-error").textContent=say("Enter a positive quantity. Counted units must be whole.","Weka kiasi zaidi ya sifuri. Bidhaa zinazohesabika ziwe kwa namba kamili.");
  }
}
function renderCart() {
  el("items").replaceChildren();
  for (const item of cart.values()) {
    const line=make("div","");
    const qty=make("input","");
    qty.inputMode="decimal";
    qty.maxLength=21;
    qty.setAttribute("aria-label",say("Quantity for ","Kiasi cha ")+item.name);
    qty.value=item.quantity;
    qty.oninput=()=>{item.quantity=qty.value.trim();summary();};
    const remove=make("button",say("Remove","Ondoa"));
    remove.className="quiet";
    remove.onclick=()=>{cart.delete(item.id);renderCart();};
    line.append(make("span",item.name+" · "+item.sku+" · "+money(item.price)+"/"+item.unit_code),qty,remove);
    el("items").append(line);
  }
  form.hidden=!cart.size;
  summary();
}
function product(item) {
  const card=make("article","");
  const add=make("button",say("Add to cart","Weka kwenye kikapu"));
  add.onclick=()=>{
    if (cart.has(item.id)) {
      el("basket").scrollIntoView();
      return;
    }
    if (cart.size>=50) { el("cart-error").textContent=say("Limit 50 products per order.","Kikomo ni bidhaa 50 kwa agizo."); return; }
    cart.set(item.id,{...item,quantity:"1"});
    renderCart();
    logEvent("cart");
  };
  card.append(make("small",item.sku+" · "+item.variant),make("h2",item.name),
    make("strong",money(item.price)+" / "+item.unit_code),add);
  return card;
}
async function load(append=false) {
  const seq=++sequence;
  el("more").hidden=true;
  if (!append) {
    query=el("find").querySelector("input").value.trim();
    el("comparison").textContent="";
    const follow=/^(compare|cheapest|linganisha|bei rahisi|nafuu)[? ]*$/i.test(query);
    query=follow ? lastSearch : query.replace(/^(?:bei ya|tafuta|ninahitaji|mnayo|price of|find|show me|do you have) +/i,"").replace(/[?]+$/,"");
    lastSearch=query;
    shown=[];
    offset=0;
    el("products").replaceChildren();
  }
  try {
    const data=await api("catalog",{search:query,offset,campaign:campaign.slice(0,32)});
    if (seq!==sequence) return;
    if (!shop) {
      for (const item of JSON.parse(sessionStorage.getItem(storage+"cart") || "[]")) cart.set(item.id,item);
      if (data.delivery) el("delivery").add(new Option(say("Delivery","Ufikishaji"),"delivery"));
    } else if (data.revision!==shop.revision) {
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
    if (!offset) el("products").textContent=say("No matching products in stock.","Hakuna bidhaa inayolingana iliyopo sasa.");
    el("more").hidden=!data.has_more;
    renderCart();
  } catch {
    if (seq===sequence) el("shop-message").textContent=say("Store unavailable. Check your connection and reload.","Duka halipatikani. Kagua mtandao na upakie ukurasa tena.");
  }
}
el("compare").onclick=()=>{
  const groups=new Map();
  for (const item of shown) {
    const best=groups.get(item.unit_code);
    if (!best || decimal(item.price,4)<decimal(best.price,4)) groups.set(item.unit_code,item);
  }
  el("comparison").textContent=shown.length ? say("Lowest displayed price per unit · ","Bei ya chini iliyoonyeshwa kwa kila kipimo · ")+
    [...groups.values()].map(i=>i.name+" · "+i.sku+" · "+money(i.price)+"/"+i.unit_code).join(" | ") :
    say("Search for products first.","Tafuta bidhaa kwanza.");
};
el("find").onsubmit=async e=>{
  e.preventDefault();
  const compare=/^(compare|cheapest|linganisha|bei rahisi|nafuu)[? ]*$/i.test(el("find").querySelector("input").value.trim());
  await load();
  if (compare) el("compare").click();
};
el("more").onclick=()=>load(true);
el("delivery").onchange=()=>{
  const delivery=el("delivery").value==="delivery";
  el("destination").hidden=form.elements.address.disabled=!delivery;
  form.elements.address.required=delivery;
};
form.oninput=e=>{if(e.target!==form.elements.confirmed) form.elements.confirmed.checked=false;};

function showOrder(data) {
  sequence++;
  form.reset();
  cart.clear();
  sessionStorage.removeItem(storage+"cart");
  el("market").hidden=el("cart-link").hidden=true;
  el("tracking").hidden=false;
  el("shop-message").textContent="";
  const labels={requested:say("Waiting for store confirmation","Tunasubiri uthibitisho wa duka"),accepted:say("Sale accepted","Agizo limekubaliwa"),ready:say("Ready for handover","Tayari kukabidhiwa"),
    dispatched:say("Out for delivery","Agizo liko njiani"),fulfilled:say("Completed","Imekamilika"),cancelled:say("Cancelled","Imeghairiwa")};
  el("progress").textContent=say("Order ","Agizo ")+data.id.slice(0,8)+" · "+labels[data.state]+" · "+data.currency+" "+data.total+
    (data.due!=null ? " · Due "+data.due : "")+
    (data.bill_number ? " · ClickPesa BillPay number "+data.bill_number+say(". Verify the merchant before paying.",". Hakiki jina la muuzaji kabla ya kulipa.") : "")+
    " · Keep this tab open to check your order.";
  el("forget").hidden=!["fulfilled","cancelled"].includes(data.state);
}
async function check() {
  el("check").disabled=true;
  try {
    const result=await api("track",{ticket});
    if (result.state!=="unknown") return showOrder(result);
    await load();
    el("shop-message").textContent=say("No confirmed result yet. Retry the original order in this tab using the same details.","Bado hakuna uthibitisho. Jaribu tena hapa kwa taarifa zilezile.");
  } catch { el("shop-message").textContent=say("Retry the status check when connected.","Kagua tena baada ya kuunganisha mtandao."); }
  finally { el("check").disabled=false; }
}
form.onsubmit=async e=>{
  e.preventDefault();
  if (busy || !cart.size) return;
  let sum;
  try {sum=total();} catch {summary();return;}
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
  } finally { busy=false; el("market").inert=false; }
};
el("check").onclick=check;
el("forget").onclick=()=>{sessionStorage.removeItem(storage+"ticket");location.reload();};
try {
  ticket=sessionStorage.getItem(storage+"ticket");
  if (ticket) { el("tracking").hidden=false;check(); }
  else load();
} catch { el("shop-message").textContent=say("Allow tab storage for retry protection.","Ruhusu hifadhi ya ukurasa kuzuia kurudia agizo."); }
