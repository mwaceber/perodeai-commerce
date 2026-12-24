"use strict";
const assert = require("node:assert/strict");

module.exports = async function reports(page,lang,fixture) {
  const tab = async name=>{
    await page.locator('[data-view="'+name+'"]').press("Enter");
    assert.equal(await page.locator("#heading").evaluate(el=>el===document.activeElement),true);
  };
  const grid=page.locator("#grid");
  await tab("stock");
  assert.match(await grid.innerText(),lang==="sw"?/Hakuna bidhaa/:/No active products/);
  assert.match(await page.locator("#summary").innerText(),/TZS 0/);
  await tab("sales");
  assert.match(await grid.innerText(),lang==="sw"?/Hakuna shughuli/:/No channel activity/);
  await tab("insights");
  assert.equal(await page.locator("#evidence details").count(),9);
  const emptyLabels=lang==="sw" ?
    ["Utabiri kwa SKU","Hakuna rekodi zinazolingana","Hakuna rekodi zinazolingana","Hakuna kampeni yenye jina",
     "Hakuna bidhaa hai za kupanga","Hakuna ziara za kampeni","Hakuna maoni ya kukagua","Hakuna shughuli ya njia","Utafutaji unaonyesha bei"] :
    ["Forecast by SKU","No matching records","No matching records","No named campaigns",
     "No active products to plan","No campaign visits","No flagged reviews","No channel activity","Catalogue lookup covers price"];
  for (let i=0;i<9;i++) {
    const panel=page.locator('#evidence [data-product="'+(i+1)+'"]');
    const summary=panel.locator("summary");
    await summary.press("Enter");
    assert.equal(await panel.evaluate(el=>el.open),true);
    if (i===5 || i===6) await panel.locator("form button").first().press("Enter");
    await panel.getByText(emptyLabels[i]).first().waitFor();
    assert.doesNotMatch(await panel.innerText(),/NaN|undefined|PRIVATE_EXAMPLE|TZS 2,600|S-000000000001/);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false);
    if (i===8) {
      await panel.locator("button").press("Enter");
      assert.equal(await page.locator("#lookup input:focus").count(),1);
    } else await summary.press("Enter");
  }
  await page.locator("#lookup input").fill("Fragrance");
  await page.locator("#lookup button").press("Enter");
  await page.locator("#answer").filter({hasText:lang==="sw"?/Hakuna/:/No matching/}).waitFor();
  assert.equal(await page.locator("#matches button").count(),0);

  const accounts="**/accounting/trial-balance/**";
  await page.route(accounts,route=>route.abort(),{times:1});
  await tab("accounts");
  await page.locator("#grid button").press("Enter");
  await grid.filter({hasText:lang==="sw"?/haujawashwa/:/not been enabled/}).waitFor();
  assert.equal(await grid.getAttribute("aria-busy"),null);
  let unblock;
  const delay=new Promise(resolve=>{unblock=resolve;});
  await page.route(accounts,async route=>{
    const response=await route.fetch();
    await delay;
    await route.fulfill({response});
  },{times:1});
  await tab("accounts");
  await page.locator("#grid .loading-blocks").waitFor();
  await tab("stock");
  const complete=page.waitForResponse(r=>r.url().includes("/accounting/trial-balance/"));
  unblock();
  await (await complete).finished();
  assert.match(await grid.innerText(),lang==="sw"?/Hakuna bidhaa/:/No active products/);
  assert.equal(await page.locator(".loading-blocks:visible").count(),0);

  // Switch language while either the shared product data or accounts are pending.
  let release;
  const suspended = new Promise(resolve=>{release=resolve;});
  const shared=lang==="sw";
  await page.route(shared ? "**/"+fixture.other+"/insights/overview/" : accounts,async route=>{
    await suspended;
    await route.abort().catch(()=>{});
  },{times:1});
  if (shared) {
    await tab("insights");
    assert.equal(await page.locator("#evidence details").count(),9);
    await page.locator("#refresh").press("Enter");
    await page.locator("#report-loading").waitFor();
    assert.equal(await page.locator("#evidence details").count(),0);
  } else {
    await tab("accounts");
    await page.locator("#grid .loading-blocks").waitFor();
  }
  await page.unroute("**/"+fixture.org+"/insights/overview/");
  await page.locator("#switch-language").press("Enter");
  await page.locator('html[lang="'+(lang==="sw"?"en":"sw")+'"]').waitFor();
  release();
  await page.locator("#workspace").waitFor();
  await page.locator("#business").selectOption(fixture.other);
  await grid.filter({hasText:lang==="sw"?/No active products/:/Hakuna bidhaa/}).waitFor();
  assert.equal(await page.locator("#workspace .loading-blocks:visible").count(),0);
  await tab("insights");
  const panels=page.locator("#evidence details");
  assert.equal(await panels.count(),9);
  assert.match(await panels.first().locator("summary").textContent(),lang==="sw"?/Weekly seasonality/:/Mauzo ya wiki/);
  assert.doesNotMatch(await page.locator("#evidence").textContent(),/S-000000000001|TZS 2,600|PRIVATE_EXAMPLE/);
};
