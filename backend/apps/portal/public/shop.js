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
  el("cart-link").textContent="Cart ("+cart.size+")";
  sessionStorage.setItem(storage+"cart",JSON.stringify([...cart.values()]));
  try {
    el("cart-total").textContent=cart.size ? "Total "+money(total()) : "Your cart is empty.";
    el("cart-error").textContent="";
  } catch {
    el("cart-total").textContent="";
    el("cart-error").textContent="Enter a positive quantity. Counted units must be whole.";
  }
}
function renderCart() {
  el("items").replaceChildren();
  for (const item of cart.values()) {
    const line=make("div","");
    const qty=make("input","");
    qty.inputMode="decimal";
    qty.maxLength=21;
    qty.setAttribute("aria-label","Quantity for "+item.name);
    qty.value=item.quantity;
    qty.oninput=()=>{item.quantity=qty.value.trim();summary();};
    const remove=make("button","Remove");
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
  const add=make("button","Add to cart");
  add.onclick=()=>{
    if (cart.has(item.id)) {
      el("basket").scrollIntoView();
      return;
    }
    if (cart.size>=50) { el("cart-error").textContent="Limit 50 products per order."; return; }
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
    offset=0;
    el("products").replaceChildren();
  }
  try {
    const data=await api("catalog",{search:query,offset,campaign:campaign.slice(0,32)});
    if (seq!==sequence) return;
    if (!shop) {
      for (const item of JSON.parse(sessionStorage.getItem(storage+"cart") || "[]")) cart.set(item.id,item);
      if (data.delivery) el("delivery").add(new Option("Delivery","delivery"));
    } else if (data.revision!==shop.revision) {
      el("shop-message").textContent="Store settings changed. Reload before continuing.";
      return;
    }
    shop=data;
    el("shop-name").textContent=document.title=data.name;
    el("intro").textContent=data.introduction;
    el("consent-label").hidden=!data.campaign;
    el("market").hidden=false;
    el("shop-message").textContent="";
    el("products").append(...data.items.map(product));
    offset+=data.items.length;
    if (!offset) el("products").textContent="No matching products in stock.";
    el("more").hidden=!data.has_more;
    renderCart();
  } catch {
    if (seq===sequence) el("shop-message").textContent="Store unavailable. Check your connection and reload.";
  }
}
el("find").onsubmit=e=>{e.preventDefault();load();};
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
  const labels={requested:"Waiting for store confirmation",accepted:"Sale accepted",ready:"Ready for handover",
    dispatched:"Out for delivery",fulfilled:"Completed",cancelled:"Cancelled"};
  el("progress").textContent="Order "+data.id.slice(0,8)+" · "+labels[data.state]+" · "+data.currency+" "+data.total+
    (data.due!=null ? " · Due "+data.due : "")+
    (data.bill_number ? " · ClickPesa BillPay number "+data.bill_number+". Verify the merchant before paying." : "")+
    " · Keep this tab open to check your order.";
  el("forget").hidden=!["fulfilled","cancelled"].includes(data.state);
}
async function check() {
  el("check").disabled=true;
  try {
    const result=await api("track",{ticket});
    if (result.state!=="unknown") return showOrder(result);
    await load();
    el("shop-message").textContent="No confirmed result yet. Retry the original order in this tab using the same details.";
  } catch { el("shop-message").textContent="Retry the status check when connected."; }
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
      el("cart-error").textContent="Check contact details, stock and prices. Remove outdated items and add again after refreshing.";
    } else {
      el("tracking").hidden=false;
      el("shop-message").textContent="Result uncertain. Check status before retrying.";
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
} catch { el("shop-message").textContent="Allow tab storage for retry protection."; }
