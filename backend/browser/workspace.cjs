"use strict";
const {audit,enlarged}=require("./accessibility.cjs");

const assert = require("node:assert/strict");
const playwright = require("playwright");
const fixture = JSON.parse(require("node:fs").readFileSync(0,"utf8"));
const origin = "http://127.0.0.1:" + fixture.port;

// Hold an actual successful response until a different filter is selected.
async function changeDuringRead(page,url,button,change) {
  let release,ready;
  const held=new Promise(resolve=>{release=resolve;});
  const started=new Promise(resolve=>{ready=resolve;});
  await page.route(url,async route=>{
    const response=await route.fetch();
    ready(response.status());
    await held;
    await route.fulfill({response});
  },{times:1});
  let delivered;
  try {
    await button.press("Enter");
    assert.equal(await Promise.race([started,page.waitForTimeout(5000)]),200,url);
    await change();
    delivered=page.waitForResponse(url);
  } finally { release(); }
  await (await delivered).finished();
  await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done()))));
}

async function counter(browser, owner, lang) {
  const email = fixture.cashiers.shift();
  const context = await browser.newContext({reducedMotion:"reduce",viewport:{width:320,height:820}});
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror",e=>errors.push(e.message));
  page.on("request",r=>{
    if (r.url().includes("/organizations/") && !r.url().includes("/retail/counter/") && !r.url().endsWith("/organizations/")) errors.push("privileged request");
  });
  await page.route("**/*",route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  await page.goto(origin+"/?lang="+lang);
  async function login() {
    await page.locator("#login input[type=email]").fill(email);
    await page.locator("#login input[type=password]").fill(fixture.password);
    await page.locator("#login button").first().press("Enter");
    await page.locator("#counter").waitFor();
    assert.equal(await page.locator("#workspace [data-task]:visible").count(),1);
    assert.equal(await page.locator("#summary").isVisible(),false);
  }
  await login();
  if (lang==="sw") {
    // Model an idle deadline closer than the 25-second transport timeout.
    await page.route(url=>url.pathname.endsWith("/counter/options/") && !!url.search,async route=>{
      const response=await route.fetch();
      assert.equal(response.status(),200);
      assert.ok(Number(response.headers()["x-session-remaining"])>15);
      await route.fulfill({response,headers:{...response.headers(),"x-session-remaining":"6"}});
    },{times:1});
  }
  await page.locator('[data-task="checkout"]').press("Enter");
  if (lang==="en") {
    await page.locator("#add-line").waitFor();
    const quantity=page.locator('#stock-fields [name="quantity"]');
    await quantity.fill("0");
    await page.locator("#add-line").press("Enter");
    await page.locator('#stock-fields [aria-invalid="true"]:focus').waitFor();
    assert.equal(await quantity.getAttribute("aria-describedby"),"task-error");
    await quantity.fill("1");
    await page.locator("#add-line").press("Enter");
    await page.locator("#cart button").press("Enter");
    await page.locator("#add-line:focus").waitFor();
    await page.keyboard.press("Escape");
    await page.locator('[data-task="checkout"]:focus').waitFor();
    await page.keyboard.press("Enter");
  }
  await page.locator("#add-line").waitFor();
  await page.locator("#add-line").press("Enter");
  await audit(page,"checkout");
  await enlarged(page,"#retail");
  await page.locator("[name=confirmed]").check();
  for (const width of [320,375,768,1440]) {
    await page.setViewportSize({width,height:820});
    assert.equal(await page.locator("#retail").evaluate(el=>el.scrollWidth<=el.clientWidth),true,"checkout overflow "+width);
  }
  let attempts=0, posted, data, release, committed;
  const resume=new Promise(resolve=>{ release=resolve; });
  const saved=new Promise(resolve=>{ committed=resolve; });
  await page.route("**/counter/checkout/",async route=>{
    attempts++;
    data=route.request().postDataJSON();
    const res=await route.fetch();
    posted=res.status();
    committed();
    if (lang==="en") return route.abort();
    await resume;
    await route.fulfill({response:res});
  });
  await page.locator("#save").dblclick();
  if (lang==="sw") {
    await Promise.race([saved,page.waitForTimeout(10000)]);
    assert.equal(posted,201);
    console.log("Checkout committed. Waiting for screen lock.");
    await page.locator("#welcome").waitFor().catch(error=>{release(); throw error;});
    const delivered=page.waitForResponse("**/counter/checkout/");
    release();
    assert.equal((await delivered).status(),201);
    // Wait for the application to settle the pending write, not just the network.
    await page.waitForFunction(async ()=>!(await navigator.locks.query()).held.length);
    console.log("Delayed response delivered after lock.");
    assert.equal(await page.locator("#retail").isVisible(),false);
    assert.equal(await page.locator("#counter-list, #task-note, #outcome, #cart").allTextContents().then(a=>a.join("")),"");
  } else {
    await page.locator("#check-result").waitFor();
    await page.locator("#dismiss").click();
    const sibling=await page.context().newPage();
    sibling.setDefaultTimeout(10000);
    await sibling.goto(origin+"/?lang="+lang);
    await sibling.locator("#counter-list details").waitFor();
    await page.locator("#logout").click();
    await sibling.locator("#welcome").waitFor();
    assert.equal(await sibling.locator("#counter-list").textContent(),"");
    await sibling.close();
  }
  assert.equal(attempts,1);
  assert.equal(posted,201);
  await login();
  await page.locator("#resolve").click();
  await page.locator("#check-result").click();
  await page.locator("#counter-list details[open]").waitFor();
  assert.match(await page.locator("#counter-list").innerText(),/S-0+\d+/);
  assert.match(await page.locator("#counter-list").innerText(),/-1 EA/);
  assert.equal(await page.locator("#counter-list details").count(),1);
  assert.equal(await page.locator("#resolve").isVisible(),false);
  assert.deepEqual(errors,[]);
  await page.unroute("**/counter/checkout/");
  const base="/api/v1/organizations/"+fixture.org+"/retail/";
  const revoked=await owner.evaluate(async ({base,email})=>{
    const token=await (await fetch("/api/v1/auth/csrf/")).json();
    const post=(path,body)=>fetch(base+path,{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":token.csrf_token,
      "Idempotency-Key":crypto.randomUUID()},body:JSON.stringify(body)});
    const members=await (await post("register/",{resource:"members"})).json();
    const {principal_id,updated_at}=members.items.find(m=>m.email===email);
    return (await post("operations/member_edit/",{principal_id,updated_at,role_code:"staff",
      confirmed:true,branch_scope:"assigned",branch_ids:[],status:"revoked"})).status;
  },{base,email});
  assert.equal(revoked,201);
  const denied=await page.evaluate(async ({base,data})=>{
    const token=await (await fetch("/api/v1/auth/csrf/")).json();
    return (await fetch(base+"counter/checkout/",{method:"POST",headers:{"Content-Type":"application/json",
      "X-CSRFToken":token.csrf_token,"Idempotency-Key":crypto.randomUUID()},body:JSON.stringify(data)})).status;
  },{base,data}).catch(()=>0);
  assert.equal(denied,403);
  if (lang==="en") {
    await page.locator("#refresh").click();
  } else {
    // Headless engines do not consistently background sibling tabs.
    await page.evaluate(()=>{
      Object.defineProperty(document,"hidden",{configurable:true,value:true});
      document.dispatchEvent(new Event("visibilitychange"));
    });
    assert.equal(await page.locator("#counter-list").isVisible(),false);
    await page.evaluate(()=>{
      delete document.hidden;
      document.dispatchEvent(new Event("visibilitychange"));
    });
  }
  await page.locator("#welcome").waitFor();
  assert.equal(await page.locator("#counter-list").textContent(),"");
  await context.close();
}

async function run(engine) {
  const browser = await playwright[engine].launch({headless:true});
  try {
    for (const lang of ["en","sw"]) {
      const page = await browser.newPage({reducedMotion:"reduce",viewport:{width:320,height:820}});
      const errors = [];
      page.setDefaultTimeout(10000);
      page.on("pageerror", e => {errors.push(e.name); console.error(engine, e.message);});
      page.on("response", r => {
        const path = new URL(r.url()).pathname;
        if (path.endsWith("/insights/forecast/") && r.status()===404 &&
            r.request().postDataJSON().sku==="MISSING-ITEM") return;
        if (!r.ok() && !(path === "/api/v1/auth/me/" && r.status()===403)) errors.push(r.status());
      });
      await page.route("**/*", route => {
        if (new URL(route.request().url()).origin !== origin) {
          errors.push("unexpected external request");
          return route.abort();
        }
        return route.continue();
      });
      await page.goto(origin+"/?lang="+lang);
      await page.locator("#welcome").waitFor();
      assert.equal(await page.locator("html").getAttribute("lang"),lang);
      await audit(page,"login");
      await enlarged(page,"#welcome");
      await page.locator("#forgot").press("Enter");
      await page.locator("#recovery-email input").fill("unknown-"+engine+"-"+lang+"@example.invalid");
      await page.locator("#access-submit").press("Enter");
      try {
        await page.locator("#access-token input").waitFor();
      } catch(error) {
        console.error(engine,lang,errors,await page.locator("#access-feedback").textContent(),
          await page.locator("#access-form").evaluate(form=>Array.from(form.elements).map(e=>[e.name,e.disabled,e.validationMessage])));
        throw error;
      }
      assert.match(await page.locator("#access-help").textContent(), lang==="sw" ? /inastahili/ : /eligible/);
      await page.keyboard.press("Escape");
      await page.locator("#login input[type=email]").fill(fixture.email);
      await page.route("**/auth/login/",route=>route.abort(),{times:1});
      await page.locator("#login input[type=password]").fill(fixture.password);
      await page.locator("#login button").first().press("Enter");
      await page.locator("#login input[type=password]:focus").waitFor();
      assert.equal(await page.locator("#login input[type=password]").inputValue(),"");
      await page.locator("#notice:not(:empty)").waitFor();
      await page.locator("#login input[type=password]").fill(fixture.password);
      await page.locator("#login button").first().press("Enter");
      await page.locator("#workspace").waitFor();
      await page.locator("#business").selectOption(fixture.org);
      await page.locator("#grid").getByText(/Fragrance/).first().waitFor();
      await audit(page,"workspace");
      await enlarged(page,"#workspace");
      const stockLink=page.locator("#grid .stock-link").filter({hasText:/Fragrance/}).first();
      const sku=(await stockLink.locator("small").textContent()).split(" · ")[0];
      await stockLink.press("Enter");
      const planSelect=page.locator('#evidence [data-product="5"][open] select:focus');
      await planSelect.waitFor();
      assert.equal((await planSelect.locator("option:checked").textContent()).split(" · ")[0],sku);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false);
      await page.locator('[data-view="stock"]').press("Enter");
      await page.locator("#explain-profit").press("Enter");
      await page.locator("#day-review summary").first().press("Enter");
      await page.locator("#day-review details[open] small").waitFor();
      const priorCashiers=6-fixture.cashiers.length;
      assert.equal(await page.locator("#day-review details small").count(),priorCashiers+1);
      assert.equal(await page.locator("#day-review dd").nth(2).innerText(),
        "TZS "+(24400+12200*priorCashiers).toLocaleString("en-TZ"));
      for (const id of ["day-tender","day-statements","day-balances"]) {
        await page.locator("#"+id+" summary").press("Enter");
        await page.locator("#"+id+"[open] dd").first().waitFor();
      }
      for (const width of [320,375,768,1440]) {
        await page.setViewportSize({width,height:820});
        const overflow = await page.evaluate(()=>document.documentElement.scrollWidth > window.innerWidth);
        assert.equal(overflow,false,engine+" "+lang+" at "+width);
      }
      await page.locator('[data-view="insights"]').press("Enter");
      assert.equal(await page.locator("#evidence details").count(),9);
      assert.equal(await page.locator("#heading").evaluate(node=>node===document.activeElement),true);
      await page.route(url=>url.pathname.endsWith("/branches/"),route=>route.abort(),{times:1});
      await page.locator('#evidence [data-product="1"] summary').press("Enter");
      const skuForm=page.locator("#sku-review");
      const choices=skuForm.locator("select");
      await choices.nth(0).selectOption({index:1});
      const productId=await choices.first().inputValue();
      await skuForm.getByText(/Branch list unavailable|Orodha ya matawi haipatikani/).waitFor();
      assert.ok(await choices.nth(1).isDisabled());
      await skuForm.getByRole("button",{name:/Retry branches|Pakia matawi tena/}).press("Enter");
      await skuForm.locator("select:focus").waitFor();
      assert.ok(await choices.nth(1).evaluate(node=>node===document.activeElement));
      assert.equal(await choices.first().inputValue(),productId);
      await choices.nth(1).selectOption({index:1});
      await choices.nth(2).selectOption("3");
      await page.setViewportSize({width:320,height:820});
      await audit(page,"insights");
      await enlarged(page,"#workspace");
      await page.setViewportSize({width:1440,height:820});
      await skuForm.getByRole("button",{name:/Review forecast|Kagua utabiri/}).press("Enter");
      const forecast=page.locator('#evidence [data-product="1"]');
      await forecast.getByText(/Forecast withheld|Hakuna utabiri/).waitFor();
      const past=forecast.locator("select").nth(3);
      assert.equal(await past.locator("option").count(),52);
      await past.selectOption({index:51});
      await page.setViewportSize({width:320,height:820});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false);
      await changeDuringRead(page,"**/insights/forecast/",skuForm.getByRole("button",{name:/Review forecast|Kagua utabiri/}),
        ()=>choices.first().selectOption({index:0}));
      assert.equal(await past.count(),0);
      await skuForm.locator("input").fill("   ");
      await skuForm.getByRole("button",{name:/Review forecast|Kagua utabiri/}).press("Enter");
      await skuForm.locator('input[aria-invalid="true"]:focus').waitFor();
      await skuForm.locator("input").fill("MISSING-ITEM");
      const missing=page.waitForResponse(r=>r.url().endsWith("/insights/forecast/"));
      await skuForm.getByRole("button",{name:/Review forecast|Kagua utabiri/}).click();
      assert.equal((await missing).status(),404);
      await forecast.getByText(/Check the SKU|Hakiki SKU/).waitFor();
      for (const product of [2,3]) {
        const panel=page.locator('#evidence [data-product="'+product+'"]');
        await panel.locator("summary").press("Enter");
        await panel.locator("select").first().selectOption({index:0});
        assert.match(await panel.getByRole("status").innerText(),/TZS 50,000/);
        assert.equal(await panel.locator("a").count(),0);
        assert.equal(await panel.locator("button").count(),1);
        const history=panel.getByRole("button",{name:/Purchase history|Historia ya ununuzi/});
        const historyUrl="**/insights/buyer-history/";
        if (product===2) {
          await page.route(historyUrl,route=>route.abort(),{times:1});
          await history.press("Enter");
          await panel.getByRole("button",{name:/Retry|Jaribu tena/}).press("Enter");
        } else {
          const group=panel.locator("select").first();
          const changed=group.locator("option").filter({hasText:/New record|Rekodi mpya/});
          const index=await changed.getAttribute("value");
          assert.match(await panel.getByRole("status").innerText(),/Group movement|Mabadiliko ya kundi/);
          let resumeHistory,startedHistory;
          const held=new Promise(resolve=>{resumeHistory=resolve;});
          const asked=new Promise(resolve=>{startedHistory=resolve;});
          await page.route(historyUrl,async route=>{
            const response=await route.fetch();
            startedHistory();
            await held;
            await route.fulfill({response});
          },{times:1});
          await history.press("Enter");
          await Promise.race([asked,page.waitForTimeout(5000).then(()=>{throw Error("Missing history request");})]);
          await group.selectOption(index);
          const delivery=page.waitForResponse(historyUrl);
          resumeHistory();
          await (await delivery).finished();
          assert.equal(await panel.locator("section").count(),0);
          assert.equal(await history.getAttribute("aria-expanded"),"false");
          await history.press("Enter");
        }
        await panel.locator("section strong").filter({hasText:/Receipts 1|Risiti 1/}).waitFor();
        assert.match(await panel.locator("section").innerText(),/TZS 50,000 \/ TZS 0 \/ TZS 50,000/);
        assert.doesNotMatch(await panel.innerText(),/Synthetic buyer|PRIVATE_EXAMPLE/);
        await history.press("Enter");
        assert.equal(await panel.locator("section").count(),0);
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false);
      }
      // Exercise the actual renderer with Python-computed 30-day scenarios
      // separately from the fresh shop and its real purchase draft.
      const preview=await page.evaluate(stock=>{
        const host=document.createElement("section");
        purchasingEvidence(host,stock);
        const select=host.querySelector("select");
        const first=select.value;
        const inbound=host.textContent;
        select.value="WEEKLY";
        select.dispatchEvent(new Event("change"));
        return {first,inbound,weekly:host.textContent};
      },fixture.planning);
      assert.equal(preview.first,"INBOUND");
      assert.match(preview.inbound,/at or below the reorder point|limefikia au liko chini/);
      assert.match(preview.inbound,/Check open orders|Kagua maagizo wazi/);
      assert.match(preview.weekly,/Less than seven days|chini ya siku saba/);
      assert.doesNotMatch(preview.weekly,/Check open orders|Kagua maagizo wazi/);
      const plan=page.locator('#evidence [data-product="5"]');
      assert.equal(await plan.evaluate(node=>node.open),true);
      assert.equal((await plan.locator("select option:checked").textContent()).split(" · ")[0],sku);
      await plan.getByText(/Cover needs 30 complete days|siku 30 kamili na mauzo/).waitFor();
      const selectedSKU=(await plan.locator("select option:checked").textContent()).split(" · ")[0];
      const inbound=plan.getByRole("button",{name:/Review incoming orders|Kagua maagizo yanayokuja/});
      const inboundUrl="**/insights/inbound-orders/";
      await changeDuringRead(page,inboundUrl,inbound,()=>inbound.press("Enter"));
      assert.equal(await inbound.getAttribute("aria-expanded"),"false");
      assert.equal(await plan.locator("section").count(),0);
      await page.route(inboundUrl,route=>route.abort(),{times:1});
      await inbound.press("Enter");
      await plan.getByRole("button",{name:/Retry orders|Jaribu maagizo tena/}).press("Enter");
      const incoming=plan.locator("section").filter({hasText:fixture.inbound});
      await incoming.waitFor();
      assert.match(await incoming.innerText(),/5 \/ 0 \/ 5 EA/);
      assert.doesNotMatch(await incoming.innerText(),/ZZEMPTY/);
      const lotReview=plan.getByRole("button",{name:/Review lots|Kagua makundi/});
      const warehouse=plan.getByRole("combobox",{name:/Warehouse|Ghala/});
      const register="**/retail/register/";
      const options="**/retail/options/";
      await page.route(options,route=>route.abort(),{times:1});
      await lotReview.press("Enter");
      await plan.getByText(/Warehouses unavailable|Maghala hayapatikani/).waitFor();
      const retryLots=plan.getByRole("button",{name:/Retry lot review|Jaribu kukagua tena/});
      await changeDuringRead(page,register,retryLots,async()=>{
        await warehouse.selectOption({index:1});
        assert.match(await warehouse.locator("option:checked").innerText(),/ZZEMPTY/);
        await plan.getByRole("status").getByText(/ · 0 \/ 0$/).waitFor();
      });
      assert.match(await plan.getByRole("status").innerText(),/ · 0 \/ 0/);
      await warehouse.selectOption({index:0});
      const inStock=new RegExp(" · "+(8-priorCashiers)+" / 0");
      await plan.getByRole("status").getByText(inStock).waitFor();
      await page.route(register,route=>route.abort(),{times:1});
      await warehouse.selectOption({index:1});
      await retryLots.press("Enter");
      await plan.getByRole("status").getByText(/ · 0 \/ 0$/).waitFor();
      assert.match(await warehouse.locator("option:checked").innerText(),/ZZEMPTY/);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false);

      const draftButton=plan.getByRole("button",{name:/Open purchase draft|Fungua rasimu/});
      await page.route(options,route=>route.abort(),{times:1});
      await draftButton.press("Enter");
      await page.route(register,route=>route.abort(),{times:1});
      const retryDraft=page.getByRole("button",{name:/Retry purchasing|Jaribu ununuzi tena/});
      await retryDraft.press("Enter");
      const failedSearch=page.getByText(/Search unavailable|Utafutaji haupatikani/);
      await failedSearch.waitFor();
      await page.locator("#op-suppliers-search").press("Enter");
      await page.locator("#op-suppliers option").nth(1).waitFor({state:"attached"});
      await page.route(register,route=>route.abort(),{times:1});
      await page.locator("#op-suppliers").selectOption({index:1});
      assert.equal(await page.locator("#operation").inputValue(),"order_create");
      const variantSearch=page.locator("#op-variants-search");
      const variants=page.locator("#op-variants");
      await failedSearch.waitFor();
      assert.equal(await variantSearch.inputValue(),selectedSKU);
      await changeDuringRead(page,register,variantSearch,()=>variantSearch.fill("NOT-FOUND"));
      assert.equal(await variants.locator("option").count(),1);
      await variantSearch.press("Enter");
      await page.getByText(/No matches\.|Hakuna matokeo\./).waitFor();
      await variantSearch.fill(selectedSKU);
      await variantSearch.press("Enter");
      await variants.selectOption({index:1});
      assert.ok((await variants.locator("option:checked").textContent()).startsWith(selectedSKU+" · "));
      const addDraftLine=page.getByRole("button",{name:/Add line|Ongeza mstari/});
      await page.locator("#op-quantity").fill("0");
      await addDraftLine.press("Enter");
      await page.locator('#op-quantity[aria-invalid="true"]:focus').waitFor();
      await page.locator("#op-quantity").fill("2");
      await page.locator("#op-cost").fill("1.12345");
      await addDraftLine.press("Enter");
      await page.locator('#op-cost[aria-invalid="true"]:focus').waitFor();
      await page.locator("#op-cost").fill("12500");
      await addDraftLine.press("Enter");
      await page.locator("#op-variants:focus").waitFor();
      await page.locator("#operation-content strong").filter({hasText:/TZS 25,000/}).waitFor();
      await page.locator("#operation-confirm").check();
      await page.getByRole("button",{name:(lang==="sw" ? "Ondoa " : "Remove ")+selectedSKU}).press("Enter");
      assert.equal(await page.locator("#operation-confirm").isChecked(),false);
      await page.locator("#op-variants:focus").waitFor();
      await page.keyboard.press("Escape");
      await page.locator('#evidence [data-product="5"] button:focus').waitFor();
      const visits=page.locator('#evidence [data-product="6"]');
      await visits.locator("summary").press("Enter");
      await changeDuringRead(page,"**/insights/journeys/",visits.locator("form button"),
        ()=>visits.locator("form select").selectOption("7"));
      assert.equal(await visits.getByRole("status").textContent(),"");
      await page.route("**/insights/journeys/",route=>route.abort(),{times:1});
      await visits.locator("form button").press("Enter");
      await visits.getByText(/Unable to load visits|Ziara hazipatikani/).waitFor();
      await visits.locator("form button").press("Enter");
      await visits.getByText(/No campaign visits|Hakuna ziara/).waitFor();
      await visits.locator("form select").selectOption("30");
      assert.equal(await visits.getByRole("status").textContent(),"");
      const campaign=page.locator('#evidence [data-product="4"]');
      await campaign.locator("summary").press("Enter");
      const records="**/insights/channel-records/";
      await page.route(records,route=>route.abort(),{times:1});
      await campaign.getByRole("button",{name:/View spend|Angalia gharama/}).press("Enter");
      await campaign.getByRole("button",{name:/Retry|Jaribu tena/}).press("Enter");
      await campaign.locator("section strong").filter({hasText:"TZS 2,600"}).waitFor();
      await campaign.getByRole("button",{name:/View receipts|Angalia risiti/}).press("Enter");
      await campaign.locator("section strong").filter({hasText:/S-0+1/}).waitFor();
      assert.match(await campaign.locator("section").innerText(),/TZS 50,000/);
      assert.doesNotMatch(await campaign.innerText(),/Synthetic buyer|PRIVATE_EXAMPLE/);
      const sources=page.locator('#evidence [data-product="8"]');
      await sources.locator("summary").press("Enter");
      assert.match(await sources.getByRole("status").innerText(),/ROI \/ ROAS/);
      const source=sources.locator("select");
      const option=await source.locator("option").filter({hasText:"REVIEW"}).getAttribute("value");
      await source.selectOption(option);
      let releasePage,signalPage;
      const delayPage=new Promise(resolve=>{releasePage=resolve;});
      const startedPage=new Promise(resolve=>{signalPage=resolve;});
      await page.route(records,async route=>{
        const response=await route.fetch();
        signalPage();
        await delayPage;
        await route.fulfill({response});
      },{times:1});
      await sources.getByRole("button",{name:/View spend|Angalia gharama/}).press("Enter");
      await Promise.race([startedPage,page.waitForTimeout(5000).then(()=>{throw Error("Missing spend request");})]);
      await source.selectOption({index:0});
      const finishedPage=page.waitForResponse(records);
      releasePage();
      await (await finishedPage).finished();
      assert.equal(await sources.locator("section").count(),0);
      assert.doesNotMatch(await sources.innerText(),/TZS 2,600/);
      // Commit another spend through the real API without refreshing this report.
      const newEntry=await page.evaluate(async org=>{
        const token=await (await fetch("/api/v1/auth/csrf/")).json();
        return (await fetch("/api/v1/organizations/"+org+"/insights/events/",{
          method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":token.csrf_token,
            "Idempotency-Key":crypto.randomUUID()},
          body:JSON.stringify({kind:"spend",amount:"1.00",channel:"web",campaign:"REVIEW",consent:true})
        })).status;
      },fixture.org);
      assert.equal(newEntry,201);
      await campaign.getByRole("button",{name:/View spend|Angalia gharama/}).press("Enter");
      await campaign.getByText(/Records changed|Rekodi zimebadilika/).waitFor();
      assert.equal(await campaign.locator("section").count(),0);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false);
      const reviews=page.locator('#evidence [data-product="7"]');
      await reviews.locator("summary").press("Enter");
      const reviewFilters=reviews.locator("form").first();
      await changeDuringRead(page,"**/insights/reviews/",reviewFilters.locator("button"),
        ()=>reviewFilters.locator("select").first().selectOption("sw"));
      assert.equal(await reviews.getByRole("status").textContent(),"");
      assert.equal(await reviews.locator("form").count(),1);
      await page.route("**/insights/reviews/",route=>route.abort(),{times:1});
      await reviewFilters.locator("button").press("Enter");
      await reviews.getByText(/Could not load reviews|Maoni hayapatikani/).waitFor();
      await reviews.locator("form button").first().press("Enter");
      const correction=reviews.locator("form").nth(1);
      await correction.locator("select").selectOption("negative");
      assert.doesNotMatch(await reviews.innerText(),/PRIVATE_EXAMPLE/);
      await correction.locator("input").check();
      await correction.locator("select").selectOption("uncertain");
      assert.equal(await correction.locator("input").isChecked(),false);
      await correction.locator("input").check();
      await visits.locator("form select").selectOption("90");
      await page.locator('[data-view="sales"]').press("Enter");
      assert.ok(await page.locator("#evidence").isHidden());
      await page.locator('[data-view="insights"]').press("Enter");
      assert.equal(await page.locator("#evidence details").count(),9);
      assert.equal(await choices.nth(2).inputValue(),"3");
      assert.equal(await skuForm.locator("input").inputValue(),"MISSING-ITEM");
      assert.equal(await visits.locator("form select").inputValue(),"90");
      assert.equal(await reviewFilters.locator("select").first().inputValue(),"sw");
      assert.ok(await correction.isVisible());
      assert.equal(await correction.locator("input").isChecked(),false);
      await correction.locator("input").check();
      await correction.locator("button").press("Enter");
      await reviews.getByText(/Review saved|Ukaguzi umehifadhiwa/).waitFor();
      await reviews.getByText(/v[1-9]/).waitFor();
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false);
      // Editing the question retires both the old answer and its checkout links.
      await page.locator('[data-view="lookup"]').press("Enter");
      const lookup=page.locator("#lookup input");
      const search=page.locator("#lookup button");
      await lookup.fill("Fragrance");
      await search.press("Enter");
      await page.locator("#matches button").first().waitFor();
      await changeDuringRead(page,"**/insights/assistant/",search,
        ()=>lookup.fill("MISSING-ITEM"));
      await page.locator("#lookup button:enabled").waitFor();
      assert.equal(await page.locator("#matches button").count(),0);
      assert.equal(await page.locator("#answer").textContent(),"");
      await search.press("Enter");
      await page.locator("#answer").filter({hasText:lang==="sw"?/Hakuna/:/No matching/}).waitFor();
      assert.equal(await page.locator("#matches button").count(),0);
      await page.locator('[data-view="insights"]').press("Enter");
      // Deliver the earlier business's private report only after switching.
      let unblock, started;
      const blocked = new Promise(resolve=>{unblock=resolve;});
      const pending = new Promise(resolve=>{started=resolve;});
      await page.route("**/insights/trading-day/**",async route=>{
        const response = await route.fetch();
        started();
        await blocked;
        await route.fulfill({response});
      });
      await page.locator("#day-review form button").click();
      await Promise.race([pending,page.waitForTimeout(5000).then(()=>{throw Error("missing day request");})]);
      await page.locator("#business").selectOption(fixture.other);
      await page.locator("#workspace").waitFor();
      const delivered = page.waitForResponse(r=>r.url().includes("/insights/trading-day/"));
      unblock();
      await delivered;
      await page.locator("#explain-profit").waitFor();
      assert.doesNotMatch(await page.locator("#workspace").textContent(),/Fragrance|S-000000000001|24,400/);
      assert.equal(await page.locator("#sku-review input").inputValue(),"");
      assert.equal(await page.locator("#evidence details[open]").count(),0);
      assert.equal(await visits.locator("form select").inputValue(),"30");
      assert.equal(await reviewFilters.locator("select").first().inputValue(),"all");
      assert.equal(await correction.count(),0);
      assert.deepEqual(errors,[]);
      let deliver, began;
      const waiting = new Promise(resolve=>{deliver=resolve;});
      const intercepted = new Promise(resolve=>{began=resolve;});
      await page.route("**/"+fixture.org+"/insights/overview/",async route=>{
        const response=await route.fetch();
        began();
        await waiting;
        await route.fulfill({response});
      });
      await page.locator("#business").selectOption(fixture.org);
      await Promise.race([intercepted,page.waitForTimeout(5000).then(()=>{throw Error("missing overview");})]);
      await page.locator("#business").selectOption(fixture.other);
      await page.locator("#explain-profit").waitFor();
      const finished = page.waitForResponse(r=>r.url().includes(fixture.org+"/insights/overview/"));
      deliver();
      await (await finished).finished();
      assert.equal(await page.locator("#business").inputValue(),fixture.other);
      assert.doesNotMatch(await page.locator("#workspace").textContent(),/Fragrance/);
      await require("./reports.cjs")(page,lang,fixture);
      console.log("Checking cashier session",engine,lang);
      await counter(browser,page,lang);
      console.log("Checking storefront and print authorization",engine,lang);
      await require("./store.cjs")(browser,origin,fixture.shops.shift(),lang,fixture.password);
      assert.deepEqual(errors,[]);
      await page.locator("#logout").click();
      await page.locator("#welcome").waitFor();
      await page.close();
      console.log("PASS",engine,lang,"320/375/768/1440, recovery, day report, keyboard, delayed tenant switch, cashier retry, revocation, guest race, reversal, inventory, catalogue edits, manager delivery recovery and transfer, count review, owner product activation, duplicate SKU, SKU forecast, lot review and draft handoff, retention and buyer groups, day exceptions, empty branch date and report loading");
    }
  } finally {
    await browser.close();
  }
}
(async()=>{for (const engine of ["chromium","firefox","webkit"]) await run(engine);})()
  .catch(error=>{console.error(error);process.exitCode=1;});
