"use strict";

// Translate known interface copy only, before loading any business or customer data.
const swahili = new URLSearchParams(location.search).get("lang")==="sw";
const say=(en,sw)=>swahili ? sw : en;
const labels={
  "Variant":"Aina","Price per unit":"Bei kwa kipimo","Unit":"Kipimo","Each":"Moja","Dozen":"Dazeni","Kilogram":"Kilogramu","Gram":"Gramu","Litre":"Lita","Millilitre":"Mililita","Metre":"Mita",
  "Branch":"Tawi","Warehouse name":"Jina la ghala","Code":"Msimbo","Filter by product or SKU":"Chuja kwa bidhaa au SKU","Find":"Tafuta",
  "Product and lot":"Bidhaa na kundi","Cost per unit":"Gharama kwa kipimo","Source or delivery reference":"Chanzo au kumbukumbu ya usafirishaji",
  "Supplier, warehouse or order ID":"Msambazaji, ghala au kitambulisho cha agizo","Purchase order":"Agizo la ununuzi","More orders":"Maagizo zaidi",
  "Delivery reference":"Kumbukumbu ya usafirishaji","Add delivery expense":"Ongeza gharama ya usafirishaji",
  "Show":"Onyesha","All deliveries":"Mizigo yote","Awaiting invoice":"Inasubiri ankara","Payment due":"Salio","Overdue":"Muda umepita",
  "Settled":"Imelipwa","Supplier owes us":"Tunamdai msambazaji","Supplier, order, delivery or invoice":"Msambazaji, agizo, usafirishaji au ankara",
  "Delivery and invoice":"Mzigo na ankara","More deliveries":"Mizigo zaidi","Record":"Rekodi","Invoice date":"Tarehe ya ankara",
  "Purchase return":"Rudisha kwa msambazaji","Reference":"Kumbukumbu","Document amount":"Kiasi kwenye hati","Customer name or reference":"Jina au namba ya mteja",
  "More customers":"Wateja zaidi","Invoice a named customer for later payment":"Andika ankara ya mteja atakayelipa baadaye",
  "Split payment":"Gawanya malipo","I have verified receipt of the full amount.":"Nimehakikisha kuwa kiasi chote kimepokelewa.",
  "Confirmed payment reference":"Kumbukumbu ya malipo yaliyothibitishwa","Remove payment":"Ondoa malipo","Stock lot":"Kundi la bidhaa",
  "Received now":"Zilizopokelewa sasa","Expense":"Gharama","Freight":"Usafiri","Handling":"Huduma","Insurance":"Bima","Other":"Nyingine",
  "Description":"Maelezo","Charged by this supplier":"Imetozwa na msambazaji huyu","Remove expense":"Ondoa gharama","Check result":"Kagua matokeo",
  "Create product":"Unda bidhaa","Create warehouse":"Unda ghala","Record receipt":"Rekodi mapokezi","Receive delivery":"Pokea mzigo",
  "Record invoice":"Rekodi ankara","New sale":"Uuzaji mpya","Complete sale":"Kamilisha mauzo",
  "Record verified funds. This does not initiate a transfer.":"Rekodi malipo yaliyothibitishwa. Hapa hutumi pesa.",
  "Create an active product with one variant and a default lot.":"Unda bidhaa yenye aina moja na kundi la msingi.",
  "Choose where your team will keep this stock.":"Chagua mahali pa kuhifadhi bidhaa.",
  "Record stock received directly. For a purchase order, choose Receive order instead.":"Rekodi bidhaa ulizopokea moja kwa moja. Kwa agizo la ununuzi chagua Pokea agizo.",
  "Store settings":"Mipangilio ya duka","Review orders":"Kagua maagizo","Campaigns and conversions":"Kampeni na mauzo",
  "Provider reconciliation and reversals":"Hakiki malipo na marejesho","Unmatched payments":"Malipo yasiyolingana","Reconcile statement":"Hakiki taarifa ya malipo",
  "Add customer":"Ongeza mteja","Customer history and loyalty":"Historia na uaminifu wa mteja","Count a lot":"Hesabu kundi",
  "Transfer between warehouses":"Hamisha kati ya maghala","Adjust stock":"Sahihisha idadi","Count history":"Historia ya hesabu",
  "All invoices":"Ankara zote","Outstanding balances":"Salio la wadaiwa","Refunds due":"Fedha za kurejesha",
  "Income and balance sheet":"Mapato na mizania","Trial balance":"Mizania ya majaribio","Journal entries":"Miamala ya uhasibu",
  "Add supplier":"Ongeza msambazaji","Create purchase order":"Unda agizo la ununuzi","Review and approve orders":"Kagua na uidhinishe maagizo",
  "Return goods to supplier":"Rudisha bidhaa kwa msambazaji","Invite employee":"Alika mfanyakazi","Add branch":"Ongeza tawi","Role permissions":"Ruhusa za majukumu",
  "Choose…":"Chagua…","Save":"Hifadhi","Continue":"Endelea","I reviewed the details and authorize this action.":"Nimekagua taarifa na kuidhinisha hatua hii.",
  "Cart":"Kikapu","Opening the store…":"Tunafungua duka…","Your order":"Agizo lako",
  "Check status":"Angalia hali","Finish and clear tracking":"Maliza na futa ufuatiliaji",
  "Karibu · Welcome":"Karibu dukani","Find a product":"Tafuta bidhaa","Search":"Tafuta","Name or SKU":"Jina au SKU",
  "Allow this shop to count campaign visits, carts and purchases.":"Naruhusu duka kuhesabu ziara, vikapu na manunuzi ya kampeni.",
  "More products":"Bidhaa zaidi","Your cart":"Kikapu chako","Name":"Jina","Phone number":"Namba ya simu",
  "Receive goods":"Kupokea bidhaa","Collect in store":"Chukua dukani","Delivery address":"Anwani ya kupeleka bidhaa",
  "The shop will confirm availability. No money is taken now. Share your details only for order handling.":"Duka litathibitisha upatikanaji. Hulipi sasa. Taarifa zako ni za kushughulikia agizo tu.",
  "I confirm the order and total.":"Nathibitisha agizo na jumla ya malipo.","Request order":"Tuma agizo",
  "Welcome back":"Karibu tena","Owner & admin workspace":"Eneo la mmiliki na msimamizi",
  "Sign in to see sales, stock and accounts.":"Ingia uone mauzo, bidhaa na hesabu.","Email address":"Barua pepe",
  "Password":"Nenosiri","Sign in →":"Ingia →","Activate invited account":"Washa akaunti uliyoalikwa",
  "Set up your business":"Sajili biashara yako","Business name":"Jina la biashara","Business ID":"Kitambulisho cha biashara",
  "First branch":"Tawi la kwanza","Create business":"Unda biashara","Business overview":"Muhtasari wa biashara",
  "Refresh ↻":"Onyesha upya ↻","New sale ↗":"Uuzaji mpya ↗","＋ Add product":"＋ Ongeza bidhaa",
  "Receive stock":"Pokea bidhaa","Receive order":"Pokea agizo","Supplier bills":"Ankara za wasambazaji",
  "Add warehouse":"Ongeza ghala","Purchasing":"Ununuzi","Customers":"Wateja","Manage stock":"Simamia bidhaa",
  "Customer invoices":"Ankara za wateja","Team & branches":"Wafanyakazi na matawi","Financial reports":"Ripoti za fedha",
  "Online store":"Duka mtandaoni","Check previous request":"Kagua ombi la awali","Checkout revenue":"Mapato ya mauzo",
  "Last seven complete days · before later returns":"Siku saba zilizopita · kabla ya marejesho ya baadaye",
  "Suggested next step":"Pendekezo la hatua inayofuata","Stock":"Bidhaa","Insights":"Uchambuzi","Channels":"Njia za mauzo",
  "Accounts":"Hesabu","Find products":"Tafuta bidhaa","Product or SKU":"Bidhaa au SKU","Language":"Lugha",
  "Sign out":"Toka","Join business":"Jiunge na biashara","Close":"Funga","Quantity":"Kiasi","Warehouse":"Ghala",
  "Add to sale":"Ongeza kwenye mauzo","Payment method":"Njia ya malipo","Amount":"Kiasi","Cash":"Pesa taslimu",
  "Mobile money":"Pesa kwa simu","Bank transfer":"Malipo ya benki","Card":"Kadi","Customer":"Mteja",
  "Add payment":"Ongeza malipo","Add product":"Ongeza bidhaa","Selling price":"Bei ya kuuza","Product name":"Jina la bidhaa",
  "Activity":"Shughuli","Compare prices":"Linganisha bei","Compare":"Linganisha","In stock":"Zilizopo",
  "Order status":"Hali ya agizo","Reports":"Ripoti","Business":"Biashara"
};
const ui=text=>swahili && Object.hasOwn(labels,text) ? labels[text] : text;
if (swahili) {
  document.documentElement.lang="sw";
  for (const rootNode of [document.body,...Array.from(document.querySelectorAll("template"),t=>t.content)]) {
  const walker=document.createTreeWalker(rootNode,NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node=walker.currentNode;
    const key=node.data.trim();
    if (Object.hasOwn(labels,key)) node.data=node.data.replace(key,labels[key]);
  }
  }
  for (const node of document.querySelectorAll("[placeholder],[aria-label]")) {
    for (const attr of ["placeholder","aria-label"]) if (node.hasAttribute(attr)) node.setAttribute(attr,ui(node.getAttribute(attr)));
  }
}
const switcher=document.getElementById("switch-language");
switcher.textContent=say("Kiswahili","English");
switcher.lang=say("sw","en");
const languageUrl=new URL(location.pathname,location.origin);
const campaignCode=new URLSearchParams(location.search).get("campaign");
if (document.body.id==="shop" && campaignCode && /^[a-z0-9_-]{1,32}$/i.test(campaignCode)) languageUrl.searchParams.set("campaign",campaignCode);
languageUrl.searchParams.set("lang",switcher.lang);
switcher.href=languageUrl.href;
