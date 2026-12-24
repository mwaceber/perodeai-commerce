"use strict";
const {audit,enlarged}=require("./accessibility.cjs");

const assert = require("node:assert/strict");

// Two isolated guest tabs submit requests before either is accepted. A third
// context uses an authenticated owner session and the real HTTP commands.
module.exports = async function store(browser, origin, fixture, lang, password) {
  const errors = [];
  async function open(path) {
    const page = await browser.newPage({viewport:{width:320,height:820},reducedMotion:"reduce"});
    page.setDefaultTimeout(10000);
    page.on("pageerror",e=>errors.push(e.name));
    await page.route("**/*", route => new URL(route.request().url()).origin===origin ? route.continue() : route.abort());
    await page.goto(origin+path+"?lang="+lang);
    return page;
  }
  const owner = await open("/");
  await owner.locator("#login input[type=email]").fill(fixture.email);
  await owner.locator("#login input[type=password]").fill(password);
  await owner.locator("#login button").first().press("Enter");
  await owner.locator("#workspace").waitFor();
  assert.equal(await owner.locator("#business").inputValue(),fixture.org);
  const call = (path,body,key) => owner.evaluate(async ({path,body,key,actor,org})=>{
    const csrf = await (await fetch("/api/v1/auth/csrf/")).json();
    const response = await fetch("/api/v1/organizations/"+org+"/"+path+"/", {
      method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf.csrf_token,
      "Retail-Actor":actor,"Idempotency-Key":key || crypto.randomUUID()},body:JSON.stringify(body)});
    if (!response.ok) return {status:response.status};
    return {status:response.status,result:await response.json()};
  },{path,body,key,actor:fixture.actor,org:fixture.org});
  const manage = (action,body,key) => call("retail/shop/"+action,{confirmed:true,...body},key);
  const requested = lang==="sw" ? /Tunasubiri/ : /Waiting/;
  async function order(i) {
    const page = await open("/store/"+fixture.slug+"/");
    await page.locator("#products button").first().waitFor();
    if (i===1) {
      const search=page.locator("#find input");
      await search.fill(lang==="sw" ? "Fragrance chini ya TZS 30,000" : "Fragrance under TZS 30,000");
      const response=page.waitForResponse(r=>r.url().endsWith("/catalog/"));
      await search.press("Enter");
      assert.equal((await response).status(),200);
      const refresh=page.waitForResponse(r=>r.url().endsWith("/catalog/"));
      await page.locator("#compare").press("Enter");
      assert.equal((await refresh).status(),200);
      const offer=page.locator("#comparison a").first();
      await offer.waitFor();
      assert.match(await offer.textContent(),/TZS 25,000/);
      await offer.press("Enter");
      assert.equal(await page.locator("#products article:focus").count(),1);
      assert.equal(await page.locator("#items > *").count(),0);
      await page.context().setOffline(true);
      await page.locator("#compare").press("Enter");
      await page.locator("#shop-message").filter({hasText:/Store unavailable|Duka halipatikani/}).waitFor();
      assert.equal(await page.locator("#comparison a, #products button").count(),0);
      await page.locator("#retry-catalog:focus").waitFor();
      await page.context().setOffline(false);
      await page.keyboard.press("Enter");
      await offer.waitFor();
      await page.locator("#find input:focus").waitFor();
      assert.equal(await page.locator("#retry-catalog").isHidden(),true);
      assert.match(await offer.textContent(),/TZS 25,000/);
      await search.fill(lang==="sw" ? "nafuu" : "cheapest");
      await search.press("Enter");
      await offer.waitFor();
    }
    const add=page.locator("#products button").first();
    await add.press("Enter");
    if (i===1) {
      assert.equal(await page.locator("#products button:focus").count(),1);
      await page.keyboard.press("Enter");
      await page.locator("#items input:focus").waitFor();
      await page.keyboard.press("Tab");
      await page.locator("#items button:focus").waitFor();
      await page.keyboard.press("Enter");
      await page.locator("#cart-heading:focus").waitFor();
      await add.press("Enter");
      await audit(page,"store cart");
      await enlarged(page,"#market");
    }
    await page.locator("[name=buyer]").fill("Fixture buyer "+i);
    await page.locator("[name=phone]").fill("25570000000"+i);
    if (i===1) {
      const quantity=page.locator("#items input");
      await quantity.fill("0.5");
      await page.locator("[name=confirmed]").press("Space");
      await page.locator("#order button").press("Enter");
      await page.locator('#items input[aria-invalid="true"]:focus').waitFor();
      assert.equal(await quantity.getAttribute("aria-describedby"),"cart-error");
      assert.equal(await page.locator("[name=confirmed]").isChecked(),false);
      await quantity.fill("1");
      assert.equal(await quantity.getAttribute("aria-invalid"),null);
      await page.locator("[name=confirmed]").press("Space");
    } else await page.locator("[name=confirmed]").check();
    for (const width of [320,375,768,1440]) {
      await page.setViewportSize({width,height:820});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false,"shop overflow "+width);
    }
    const result = page.waitForResponse(r=>r.url().endsWith("/order/"));
    await page.locator("#order button").press("Enter");
    const response = await result;
    assert.equal(response.status(),200);
    const {id}=await response.json();
    await page.locator("#progress").filter({hasText:requested}).waitFor();
    if (i===1) {
      await page.locator("#tracking h2:focus").waitFor();
      await audit(page,"tracking");
      await enlarged(page,"#tracking");
    }
    await page.reload();
    await page.locator("#progress").filter({hasText:requested}).waitFor();
    assert.ok((await page.locator("#progress").textContent()).includes(id.slice(0,8)));
    assert.doesNotMatch(await page.locator("body").innerText(),/Fixture buyer|25570000000/);
    return {page,id};
  }
  const guests = await Promise.all([order(1),order(2)]);
  assert.notEqual(guests[0].id,guests[1].id);
  const observer=await open("/store/"+fixture.slug+"/");
  await observer.locator("#products article").first().waitFor();
  await observer.locator("#compare").click();
  await observer.locator("#comparison a").first().waitFor();
  const outcomes = await Promise.all(guests.map(g=>manage("fulfil",{order_id:g.id,state:"accepted"})));
  assert.deepEqual(outcomes.map(o=>o.status).sort(),[201,409]);
  await observer.locator("#compare").click();
  await observer.locator("#products").filter({hasText:/No matching products|Hakuna bidhaa/}).waitFor();
  assert.equal(await observer.locator("#comparison a, #products button").count(),0);
  await observer.close();
  const index = outcomes.findIndex(o=>o.status===201);
  const {page,id:order_id}=guests[index];
  const loser=guests[1-index];
  const sale_id=outcomes[index].result.sale_id;
  assert.equal((await manage("fulfil",{order_id:loser.id,state:"cancelled"})).status,201);
  await loser.page.locator("#check").click();
  await loser.page.locator("#progress").filter({hasText:lang==="sw"?/Imeghairiwa/:/Cancelled/}).waitFor();
  assert.ok(!(await loser.page.locator("#progress").textContent()).includes(order_id.slice(0,8)));
  assert.equal((await manage("fulfil",{order_id,state:"ready"})).status,201);
  assert.equal((await manage("bill",{order_id})).status,201);
  assert.equal((await manage("collect",{order_id,method:"mobile_money",payment:"SYNTHETIC"})).status,201);
  await page.locator("#check").click();
  await page.locator("#progress").filter({hasText:lang==="sw"?/Tayari/:/Ready/}).waitFor();
  await page.context().setOffline(true);
  await page.locator("#check").click();
  await page.locator("#progress").filter({hasText:lang==="sw"?/haipatikani/:/unavailable/}).waitFor();
  await page.context().setOffline(false);
  // The test adapter returns a reversal followed by the late success.
  for (let attempt=0;attempt<2;attempt++) {
    assert.equal((await manage("sync",{order_id})).result.provider_status,"REVERSED");
    assert.equal((await manage("fulfil",{order_id,state:"fulfilled"})).status,409);
  }
  await page.reload();
  await page.locator("#progress").filter({hasText:lang==="sw"?/yamerejeshwa/:/Payment returned/}).waitFor();
  assert.doesNotMatch(await page.locator("#progress").textContent(),/Ready|Tayari|BillPay|SYNTHETIC/);
  await owner.evaluate(()=>{
    window.printed=[];
    window.print=()=>window.printed.push(document.querySelector("#verified-print").textContent);
  });
  const printed=()=>owner.evaluate(()=>window.printed);
  const invoice=owner.locator("#operation-content .printable + button");
  async function showInvoice() {
    await owner.locator('[data-task="invoices"]').click();
    await owner.locator("#op-sales").selectOption({index:1});
    await invoice.waitFor();
  }
  await showInvoice();
  await invoice.click();
  await owner.waitForFunction(()=>window.printed.length===1);
  assert.match((await printed())[0],/S-0+1/);
  assert.equal(await owner.locator("#verified-print").count(),0);
  await owner.emulateMedia({media:"print"});
  assert.equal(await owner.locator("body > :visible").count(),0);
  await owner.emulateMedia({media:"screen"});
  const line=await owner.evaluate(async ({org,sale_id})=>{
    const response=await fetch("/api/v1/organizations/"+org+"/sales/lines/?sale_id="+sale_id);
    return (await response.json())[0].id;
  },{org:fixture.org,sale_id});
  assert.equal((await call("sales/returns/record",{sale_id,sale_line_id:line,quantity:"1",
    restock:true,reason:"Synthetic physical return"})).status,201);
  // A posted return changes this open invoice in another client.
  await invoice.click();
  await owner.locator("#task-error:not(:empty)").waitFor();
  assert.equal((await printed()).length,1);
  await owner.locator("#dismiss").click();
  await owner.locator('[data-task="reports"]').click();
  const printReport=owner.locator("#operation-content .printable + div button");
  await printReport.click();
  await owner.waitForFunction(()=>window.printed.length===2);
  assert.match((await printed())[1],/Ledger balances agree/);
  await owner.route("**/retail/register/",route=>route.abort(),{times:1});
  await printReport.click();
  await owner.locator("#task-error:not(:empty)").waitFor();
  assert.equal((await printed()).length,2);
  await owner.locator("#dismiss").click();
  const key=require("node:crypto").randomUUID();
  assert.equal((await manage("reverse",{order_id},key)).result.provider_status,"credited");
  assert.equal((await manage("reverse",{order_id},key)).status,200);
  assert.equal((await manage("fulfil",{order_id,state:"fulfilled"})).status,409);
  const manager=await open("/");
  await manager.locator("#login input[type=email]").fill(fixture.manager);
  await manager.locator("#login input[type=password]").fill(password);
  await manager.locator("#login button").first().click();
  await manager.locator("#counter").waitFor();
  await inventory(manager,owner,fixture);
  await branchStock(manager,owner,fixture);
  await manager.close();
  await owner.locator("#explain-profit").click();
  await owner.locator("#day-tender[open]").waitFor();
  const tender=owner.locator("#day-tender");
  assert.equal(await tender.locator("dd").nth(1).innerText(),"TZS 25,000");
  assert.equal(await tender.locator("dd").nth(2).innerText(),"TZS 25,000");
  assert.equal(await tender.locator("dd").nth(4).innerText(),"1");
  assert.match(await tender.innerText(),/S-0+1/);
  await owner.locator("#day-ledger summary").press("Enter");
  const ledger=await owner.locator("#day-ledger dd").allTextContents();
  assert.equal(ledger[1],ledger[2]);
  assert.notEqual(ledger[1],"TZS 0");
  assert.equal(ledger[4],"0");
  const filters=owner.locator("#day-review form");
  const date=await filters.locator("input").inputValue();
  await filters.locator("select").selectOption({index:1});
  assert.equal(await owner.locator("#day-ledger").count(),0);
  await filters.locator("button").click();
  await owner.locator("#day-tender[open]").waitFor();
  assert.equal(await owner.locator("#day-ledger").count(),0);
  assert.equal(await filters.locator("input").inputValue(),date);
  const branch=await filters.locator("select").inputValue();
  await filters.locator("input").fill("2000-01-01");
  await filters.locator("button").click();
  await owner.locator("#day-evidence h3").filter({hasText:"2000-01-01"}).waitFor();
  assert.equal(await filters.locator("select").inputValue(),branch);
  assert.equal(await owner.locator("#day-tender[open]").count(),0);
  assert.equal(await owner.locator("#day-review dd").first().innerText(),"TZS 0");
  assert.doesNotMatch(await owner.locator("#day-review").innerText(),/S-0+1/);
  // Invalidate the server session without the portal broadcasting a logout.
  // An invoice still in the DOM must not be printable with that session.
  await showInvoice();
  const logout=await owner.evaluate(async ()=>{
    const csrf=await (await fetch("/api/v1/auth/csrf/")).json();
    return (await fetch("/api/v1/auth/logout/",{method:"POST",body:"{}",
      headers:{"Content-Type":"application/json","X-CSRFToken":csrf.csrf_token}})).status;
  });
  assert.equal(logout,204);
  await invoice.click();
  await owner.locator("#welcome").waitFor();
  assert.equal(await owner.locator(".printable, #verified-print").count(),0);
  assert.equal((await printed()).length,2);
  assert.deepEqual(errors,[]);
  await Promise.all([owner.close(),...guests.map(g=>g.page.close())]);
};

// The store has one unit after the physical return. Receive two of five,
// reconcile a two-unit shortage and reject a transfer of more than remains.
async function inventory(page, owner, fixture) {
  const click = selector=>page.locator(selector).click();
  const choose = (selector,value)=>page.locator(selector).selectOption(value);
  const fill = (selector,value)=>page.locator(selector).fill(value);
  const openOrder = async()=>{
    await click('[data-task="supplier-receipts"]');
    await choose('[name="purchase_order_id"]',fixture.order);
    await page.locator("#order-lines [data-remaining]").waitFor();
  };
  await openOrder();
  await fill('[name="delivery_reference"]',"SYNTHETIC-02");
  const checked=page.locator("[name=accepted_goods]");
  await checked.check();
  await fill("#order-lines input","2");
  assert.equal(await checked.isChecked(),false);
  await checked.check();
  let writes=0;
  await page.route("**/retail/counter/supplier-receipts/",async route=>{
    writes++;
    const response=await route.fetch();
    assert.equal(response.status(),201);
    await route.abort();
  });
  await click("#save");
  await page.locator("#check-result").waitFor();
  await page.reload();
  await click("#resolve");
  await click("#check-result");
  await page.locator("#outcome").filter({hasText:/Delivery received|Mzigo umepokelewa/}).waitFor();
  await openOrder();
  assert.equal(Number(await page.locator("#order-lines [data-remaining]").getAttribute("data-remaining")),3);
  assert.equal(writes,1);
  await click("#dismiss");

  page=owner;
  async function stock(action,qty) {
    await click('[data-task="inventory"]');
    await choose("#operation",action);
    await choose("#op-warehouse",fixture.warehouse);
    await choose("#op-stock",fixture.lot);
    if (action==="transfer") await choose("#op-destination",fixture.dest);
    await fill("#op-quantity",qty);
    await fill("#op-reason","Synthetic count 02");
    await page.locator("#operation-confirm").check();
    const response=page.waitForResponse(r=>r.url().endsWith("/operations/"+action+"/"));
    await click("#save");
    return (await response).status();
  }
  assert.equal(await stock("stocktake","1"),201);
  await page.locator("#outcome").filter({hasText:"Variance -2"}).waitFor();
  assert.equal(await stock("transfer","5"),409);
  await click("#dismiss");
  await click('[data-task="inventory"]');
  await choose("#operation","counts");
  await choose("#op-counts",{index:1});
  const history=page.locator("#operation-content");
  await history.getByText(/Synthetic count 02/).waitFor();
  assert.ok((await history.innerText()).includes(fixture.actor));
  assert.ok((await history.innerText()).includes("-2 EA"));
  await click("#dismiss");

  async function catalogue() {
    await click('[data-task="inventory"]');
    await choose("#operation","catalogue_edit");
    await choose("#op-catalogue",{index:1});
    await page.locator("#op-product").waitFor();
  }
  await catalogue();
  assert.equal(Number(await page.locator("#op-price").inputValue()),25000);
  await fill("#op-variant","50 ml EDT");
  await fill("#op-price","26500");
  await fill("#op-cost","13000");
  await page.locator("#operation-confirm").check();
  await fill("#op-reason","Supplier update");
  assert.equal(await page.locator("#operation-confirm").isChecked(),false);
  await page.locator("#operation-confirm").check();
  const edited=page.waitForResponse(r=>r.url().endsWith("/operations/catalogue_edit/"));
  await click("#save");
  assert.equal((await edited).status(),201);
  await page.locator("#outcome").filter({hasText:/Catalogue updated|Katalogi imesasishwa/}).waitFor();
  await catalogue();
  assert.equal(Number(await page.locator("#op-price").inputValue()),26500);
  assert.equal(Number(await page.locator("#op-cost").inputValue()),13000);
  assert.equal(await page.locator("#op-variant").inputValue(),"50 ml EDT");
  await click("#dismiss");
}

async function branchStock(manager,owner,fixture) {
  const activity=async(page,action)=>{
    await page.locator('[data-task="inventory"]').click();
    await page.locator("#operation").selectOption(action);
  };
  const lot=async(action,warehouse,qty)=>{
    await activity(manager,action);
    assert.deepEqual(await manager.locator("#operation option").evaluateAll(nodes=>nodes.map(n=>n.value)),
      ["propose_count","branch_transfer","branch_history","propose_product","my_products"]);
    await manager.locator("#op-warehouse").selectOption(warehouse);
    await manager.locator("#op-branch_stock").selectOption(fixture.lot);
    await manager.locator("#op-quantity").fill(qty);
    await manager.locator("#op-reason").fill("Cycle 14");
  };
  const submit=async(page,action)=>{
    await page.locator("#operation-confirm").check();
    const saved=page.waitForResponse(r=>r.url().endsWith("/operations/"+action+"/"));
    await page.locator("#save").click();
    assert.equal((await saved).status(),201);
    await page.locator("#outcome").filter({hasText:/\S/}).waitFor();
  };
  await lot("branch_transfer",fixture.warehouse,"1");
  await manager.locator("#op-destination").selectOption(fixture.dest);
  await submit(manager,"branch_transfer");
  await activity(manager,"branch_history");
  await manager.locator("#op-branch_history").selectOption({index:1});
  const log=manager.locator("#operation-content");
  assert.match(await log.innerText(),/-1 EA/);
  assert.match(await log.innerText(),/SECOND\) · 1 EA/);
  await manager.locator("#dismiss").click();
  await lot("propose_count",fixture.dest,"0");
  await submit(manager,"propose_count");
  await activity(owner,"proposals");
  await owner.locator("#op-proposals").selectOption({index:1});
  await owner.locator("#operation-content").getByText("Cycle 14").waitFor();
  await owner.locator("#op-decision").selectOption("approve");
  await owner.locator("#op-reason").fill("Verified count 14");
  await submit(owner,"review_count");
  await activity(manager,"branch_history");
  await manager.locator("#op-branch_history").selectOption({label:await manager.locator("#op-branch_history option").filter({hasText:/Reviewed|Imekaguliwa/}).innerText()});
  await log.getByText("Verified count 14").waitFor();
  assert.match(await log.innerText(),/-1 EA/);
  await manager.locator("#dismiss").click();

  await activity(manager,"propose_product");
  await manager.locator("#op-catalogue_branches").selectOption({index:1});
  await manager.locator("#op-create-supplier").check();
  await manager.locator("#op-create-warehouse").check();
  for (const [field,value] of Object.entries({
    name:"Amber perfume",sku:"amber-50",variant:"50 ml",price:"20000",cost:"12000.1250",
    "supplier-code":"OILS","supplier-name":"Synthetic Oils",lead:"3",terms:"14",
    "warehouse-code":"SOUTH","warehouse-name":"South shop"
  })) await manager.locator("#op-"+field).fill(value);
  assert.ok(await manager.locator("#retail").evaluate(node=>node.scrollWidth<=node.clientWidth));
  await submit(manager,"propose_product");
  await activity(owner,"product_requests");
  await owner.locator("#op-product_requests").selectOption({index:1});
  const review=owner.locator("#operation-content");
  assert.match(await review.innerText(),/12000[.]1250/);
  assert.match(await review.innerText(),/AMBER-50/);
  assert.match(await review.innerText(),/South shop/);
  await owner.locator("#op-decision").selectOption("approve");
  await owner.locator("#op-reason").fill("Checked 50 ml price");
  await submit(owner,"review_product");
  await activity(manager,"my_products");
  await manager.locator("#op-my_products").selectOption({index:1});
  await log.getByText("Checked 50 ml price").waitFor();
  assert.doesNotMatch(await log.innerText(),/12000/);
  await manager.locator("#dismiss").click();
  await activity(owner,"catalogue_edit");
  await owner.locator("#op-catalogue").selectOption({label:await owner.locator("#op-catalogue option").filter({hasText:/AMBER-50/}).innerText()});
  assert.equal(await owner.locator("#op-cost").inputValue(),"12000.1250");
  assert.equal(await owner.locator("#op-price").inputValue(),"20000.0000");
  await owner.locator("#dismiss").click();
  await owner.locator('[data-task="products"]').click();
  for (const [name,value] of Object.entries({name:"Duplicate",sku:"AMBER-50",price:"30000"})) {
    await owner.locator('#product-fields [name="'+name+'"]').fill(value);
  }
  const conflict=owner.waitForResponse(r=>r.url().endsWith("/retail/products/"));
  await owner.locator("#save").click();
  assert.equal((await conflict).status(),409);
  await owner.locator("#existing-item summary").press("Enter");
  await owner.locator("#existing-item details[open]").waitFor();
  assert.match(await owner.locator("#existing-item").innerText(),/Amber perfume/);
  await owner.locator('#product-fields [name="sku"]').fill("AMBER-51");
  assert.equal(await owner.locator("#existing-item details").count(),0);
  await owner.locator("#dismiss").click();
}
