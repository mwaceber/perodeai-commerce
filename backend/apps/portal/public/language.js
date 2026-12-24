"use strict";

// Translate known interface copy only, before loading any business or customer data.
const swahili = new URLSearchParams(location.search).get("lang")==="sw";
const say=(en,sw)=>swahili ? sw : en;
const labels={
  "Find supplier":"Tafuta msambazaji","Supplier":"Msambazaji","Destination":"Ghala la kupokea",
  "Unit cost":"Gharama kwa kipimo","Expected delivery":"Tarehe ya kupokea bidhaa","Save draft":"Hifadhi rasimu",
  "Manage supplier terms, commitments and physical returns.":"Simamia masharti ya wasambazaji, maagizo na marejesho ya bidhaa.",
  "I checked the warehouse, accepted quantities, lots and delivery expenses.":"Nimekagua ghala, kiasi kilichopokelewa, makundi na gharama za usafirishaji.",
  "Enter delivered quantities only. Leave undelivered lines blank. Use a separate receipt for each lot on the same line.":"Weka kiasi kilicholetwa tu. Acha wazi bidhaa ambazo hazijafika. Tumia risiti tofauti kwa kila kundi la bidhaa kwenye mstari mmoja.",
  "Propose product":"Pendekeza bidhaa","My product requests":"Maombi yangu ya bidhaa",
  "Review new products":"Kagua bidhaa mpya","Find branch":"Tafuta tawi",
  "Product request":"Ombi la bidhaa","Find product request":"Tafuta ombi la bidhaa",
  "Supplier code":"Msimbo wa msambazaji","Supplier name":"Jina la msambazaji",
  "Create a new supplier":"Unda msambazaji mpya","Lead time in days":"Siku za kusubiri bidhaa",
  "Payment term in days":"Muda wa malipo kwa siku","Warehouse code":"Msimbo wa ghala",
  "Create a new warehouse":"Unda ghala jipya","Send for review":"Tuma kwa ukaguzi",
  "I approve this product, supplier and warehouse. The product may appear in a published shop when stocked.":"Ninaidhinisha bidhaa, msambazaji na ghala hili. Bidhaa inaweza kuonekana kwenye duka lililochapishwa ikipatikana.",
  "Review the actual warehouse and lot before moving stock.":"Kagua ghala na kundi husika kabla ya kuhamisha bidhaa.",
  "Submit physical count":"Wasilisha hesabu ya bidhaa","Review manager counts":"Kagua hesabu za meneja",
  "My counts and transfers":"Hesabu na uhamisho wangu","Source warehouse":"Ghala la chanzo",
  "Destination warehouse":"Ghala la kupokea","Physical count including reserved units":"Idadi halisi pamoja na zilizotengwa",
  "Reason or count reference":"Sababu au kumbukumbu ya hesabu","Stock record":"Rekodi ya bidhaa",
  "Find stock record":"Tafuta rekodi ya bidhaa","Product or lot":"Bidhaa au kundi","Find product or lot":"Tafuta bidhaa au kundi",
  "Decision":"Uamuzi","Review reason":"Sababu ya uamuzi","Cost per additional unit":"Gharama kwa kila kipimo cha ziada",
  "Transfer stock":"Hamisha bidhaa","Submit for independent review. Stock will not change yet.":"Wasilisha kwa ukaguzi huru. Idadi haitabadilika bado.",
  "Edit product and price":"Hariri bidhaa na bei","Find product":"Tafuta bidhaa","Product":"Bidhaa",
  "Acquisition cost per unit (optional)":"Gharama ya ununuzi kwa kipimo (si lazima)",
  "Reason for change":"Sababu ya mabadiliko","Save catalogue changes":"Hifadhi mabadiliko ya katalogi",
  "I reviewed the changes. They apply immediately, including to published offers.":"Nimekagua mabadiliko. Yataanza mara moja, hata kwa bidhaa zilizochapishwa.",
  "Country":"Nchi","Base currency":"Sarafu kuu","Business time zone":"Majira ya eneo la biashara",
  "I reviewed the retail business, currency, time zone and first branch.":"Nimekagua biashara ya rejareja, sarafu, majira na tawi la kwanza.",
  "United States":"Marekani","DR Congo":"Jamhuri ya Kidemokrasia ya Kongo",
  "Movement history":"Historia ya mabadiliko ya bidhaa","Movement":"Mabadiliko ya bidhaa",
  "Find movement":"Tafuta mabadiliko ya bidhaa",
  "Confirm your identity":"Thibitisha utambulisho wako",
  "Six-digit authenticator code":"Msimbo wa tarakimu sita kutoka programu ya uthibitishaji",
  "Enter a fresh app code to continue your request. Cancel to return without sending it.":"Weka msimbo mpya wa programu ili kuendelea. Ghairi ili kurudi bila kutuma ombi.",
  "Account verification":"Uthibitishaji wa akaunti","Cancel":"Ghairi","Verify":"Thibitisha",
  "In your authenticator app, add a time-based account with this setup key. Keep it private.":"Kwenye programu ya uthibitishaji, ongeza akaunti inayotumia muda kwa ufunguo huu. Uweke siri.",
  "Setup code from email":"Msimbo wa kuanzisha uliotumwa kwa barua pepe",
  "Replace my authenticator after verification":"Badilisha programu yangu ya uthibitishaji baada ya kuthibitisha",
  "Save these single-use recovery codes in a secure place. They will only appear once.":"Hifadhi misimbo hii ya urejeshaji mahali salama. Kila msimbo hutumika mara moja na utaonyeshwa hapa mara moja tu.",
  "I saved my codes":"Nimehifadhi misimbo yangu",
  "Record part payment and leave the balance due":"Rekodi malipo ya sehemu na uache salio kama deni",
  "Forgot password?":"Umesahau nenosiri?","New password (at least 15 characters)":"Nenosiri jipya (angalau herufi 15)",
  "Checking your session…":"Tunakagua kipindi chako…","Retail · TZS · Dar es Salaam time":"Rejareja · TZS · Saa za Dar es Salaam",
  "PerodeAI Commerce home":"Mwanzo wa PerodeAI Commerce","An open market stall with ascending shelves":"Kibanda cha soko chenye rafu zinazopanda",
  "Activate account":"Washa akaunti","Activation token":"Msimbo wa kuwasha akaunti","Membership invitation token":"Msimbo wa mwaliko",
  "Send reset instructions":"Tuma maelekezo","Reset password":"Weka nenosiri jipya","Reset token":"Msimbo wa kuweka nenosiri jipya",
  "Request a new token":"Omba msimbo mpya","I have a reset token":"Nina msimbo wa kuweka nenosiri jipya",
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
  "Welcome back":"Karibu tena","Team workspace":"Eneo la wafanyakazi",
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
