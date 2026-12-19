"use strict";

// Keep quantities, line rounding and tenders exact through the JSON boundary.
function scaled(value, places) {
  if (!/^[0-9]{1,14}([.][0-9]{1,6})?$/.test(value)) throw new Error("number");
  const [whole, fraction = ""] = value.split(".");
  if (fraction.length > places) throw new Error("number");
  return BigInt(whole + fraction.padEnd(places, "0"));
}

function retailWorkspace() {
  const modal = byId("retail");
  const form = byId("task-form");
  const field = (name) => form.elements.namedItem(name);
  const warehouse = field("warehouse_id");
  const lot = field("lot_id");
  const error = byId("task-error");
  const save = byId("save");
  const filter = byId("item-filter");
  const cart = new Map();
  const tasks = {
    products: ["Add product", "Create an active product with one variant and a default lot.", "Create product"],
    warehouses: ["Add warehouse", "Choose where your team will keep this stock.", "Create warehouse"],
    receipts: ["Receive stock", "Record stock received directly. Use procurement for deliveries against purchase orders.", "Record receipt"],
    checkout: ["New sale", "Record one verified payment. This does not initiate a transfer.", "Complete sale"]
  };
  const section = {products: "product", warehouses: "warehouse", receipts: "receipt", checkout: "checkout"};
  let generation = 0, searchNumber = 0, task, options, items = [], busy = false;
  let path, storageKey;
  function savedKey() {
    return localStorage.getItem(storageKey);
  }

  function resume() {
    path = root() + "retail/";
    storageKey = "perodeai.pending." + principal + "." + business.value;
    try {
      byId("resolve").hidden = !savedKey();
      if (!byId("resolve").hidden) byId("outcome").textContent = "Check the previous request before posting again.";
    } catch {
      byId("outcome").textContent = "Browser storage is required to protect against duplicate requests.";
    }
  }

  function clear() {
    generation++;
    searchNumber++;
    modal.close();
    form.reset();
    cart.clear();
    items = [];
    options = null;
    path = storageKey = null;
    busy = false;
    for (const select of [warehouse, lot, field("branch_id"), field("customer_id")]) select.replaceChildren();
    for (const id of ["outcome", "task-error", "cart", "total", "availability"]) byId(id).replaceChildren();
    byId("resolve").hidden = true;
  }

  function message(code) {
    return ({
      "400": "Check quantities, prices, payment details and required fields.",
      "403": "Access changed. Reload and sign in again.",
      "409": "Check for a duplicate code or reference, changed price or insufficient stock. Refresh before trying again.",
      number: "Enter a positive quantity in the correct unit and check the price.",
      stock: "There are not enough available units at this warehouse.",
      cart: "Add at least one priced product to this sale first.",
      blocked: "Allow browser storage to protect against duplicate requests."
    })[code] || "Unable to load. Check your connection, then reopen this form.";
  }

  function lock(value) {
    busy = value;
    byId("dismiss").disabled = value;
    byId("check-result").disabled = value;
    form.inert = value;
    save.disabled = value;
  }

  function showRecovery() {
    task = "resolve";
    byId("task-title").textContent = "Check previous request";
    byId("task-note").textContent = "We’ll look up the result. If nothing was saved, we’ll block any late delivery of this request so you can safely start again.";
    form.hidden = true;
    byId("recovery").hidden = false;
    byId("resolve").hidden = false;
    byId("outcome").textContent = "Previous request needs checking.";
    byId("check-result").focus();
  }

  function paymentFields() {
    const electronic = field("method").value !== "cash";
    byId("payment-ref").hidden = !electronic;
    field("external_reference").required = electronic;
    field("external_reference").value = "";
    field("confirmed").checked = false;
  }

  function fill(select, rows) {
    select.replaceChildren(...rows.map(r => new Option(r.name, r.id)));
  }

  async function open(action) {
    if (modal.open || !storageKey) return;
    const ticket = ++generation;
    try {
      if (savedKey()) action = "resolve";
    } catch {
      byId("outcome").textContent = message("blocked");
      return;
    }
    task = action;
    form.reset();
    cart.clear();
    items = [];
    error.textContent = "";
    byId("outcome").textContent = "";
    byId("recovery").hidden = true;
    form.hidden = true;
    lock(false);
    modal.showModal();
    if (task === "resolve") {
      showRecovery();
      return;
    }
    const [title, note, label] = tasks[task];
    byId("task-title").textContent = title;
    byId("task-note").textContent = "Loading…";
    save.textContent = label;
    const stock = ["receipts","checkout"].includes(action);
    for (const group of form.querySelectorAll("fieldset")) {
      group.hidden = group.disabled = !(group.id === section[task] + "-fields" || (stock && group.id === "stock-fields"));
    }
    try {
      options = await api(path + "options/");
      if (ticket !== generation) return;
      byId("task-note").textContent = note + (action === "warehouses" ? "" : " Currency " + options.currency + ".");
      if (action === "warehouses") fill(field("branch_id"), options.branches);
      if (stock) {
        if (!options.warehouses.length) {
          byId("task-note").textContent = "Add a warehouse for this business first.";
          return;
        }
        fill(warehouse, options.warehouses);
        warehouse.disabled = false;
        byId("add-line").hidden = action !== "checkout";
        lot.required = field("quantity").required = action === "receipts";
        if (action === "checkout") {
          const customers = await api(root() + "sales/customers/?limit=100");
          if (ticket !== generation) return;
          field("customer_id").replaceChildren(new Option("Walk-in customer",""),
            ...customers.map(c => new Option(c.display_name + " · " + c.id.slice(0,8),c.id)));
          if (customers.length === 100) byId("task-note").textContent += " Showing the first 100 customers.";
          paymentFields();
          renderCart();
        }
        await loadItems();
      }
      if (ticket !== generation) return;
      form.hidden = false;
      form.querySelector("fieldset:not([hidden]) :is(input,select)").focus();
    } catch (e) {
      if (ticket === generation) byId("task-note").textContent = message(e.message);
    }
  }

  function availability() {
    const item = items.find(i => i.lot_id === lot.value);
    byId("availability").textContent = item
      ? decimal(item.available) + " " + item.unit_code + " available · " + money(item.unit_price) + " per " + item.unit_code
      : "No matching products. Check your filter or add a product.";
    if (options.has_more) byId("availability").textContent += " Showing 100 matches. Narrow the filter.";
  }

  async function loadItems() {
    const seq = ++searchNumber;
    items = [];
    lot.replaceChildren();
    byId("availability").textContent = "Checking stock…";
    const query = new URLSearchParams({warehouse_id:warehouse.value, search:filter.value.trim()});
    try {
      const data = await api(path + "options/?" + query);
      if (seq !== searchNumber) return;
      items = data.items;
      options.has_more = data.has_more;
      fill(lot,items.map(i => ({id:i.lot_id,name:[i.name,i.variant,i.sku,i.lot_code].join(" · ")})));
      availability();
    } catch (e) {
      if (seq === searchNumber) byId("availability").textContent = message(e.message);
    }
  }

  function lineAmount(row) {
    const divisor = 10n ** BigInt(10 - options.scale);
    const gross = scaled(row.unit_price,4) * scaled(row.quantity,6);
    return (gross + divisor / 2n) / divisor;
  }

  function total() {
    const digits = [...cart.values()].reduce((sum,row) => sum + lineAmount(row),0n)
      .toString().padStart(options.scale + 1,"0");
    if (!options.scale) return digits;
    return digits.slice(0,-options.scale) + "." + digits.slice(-options.scale);
  }

  function renderCart() {
    const list = byId("cart");
    list.replaceChildren();
    for (const [id,row] of cart) {
      const line = element("div", row.label + " · " + decimal(row.quantity) + " × " + money(row.unit_price));
      const remove = element("button","Remove");
      remove.type = "button";
      remove.className = "quiet";
      remove.onclick = () => { cart.delete(id); renderCart(); };
      line.append(remove);
      list.append(line);
    }
    byId("total").textContent = "Total " + money(total());
    field("confirmed").checked = false;
    warehouse.disabled = cart.size > 0;
  }

  function selection() {
    const item = items.find(i => i.lot_id === lot.value);
    const qty = field("quantity").value.trim();
    const count = scaled(qty,6);
    if (!item || count <= 0n || (["EA","DOZ"].includes(item.unit_code) && count % 1000000n)) throw new Error("number");
    return {item, qty, count};
  }

  byId("add-line").onclick = () => {
    error.textContent = "";
    try {
      const {item,qty,count} = selection();
      if (count > scaled(item.available,6)) throw new Error("stock");
      if (cart.has(item.lot_id)) {
        error.textContent = "Remove this lot from the sale before changing its quantity.";
        return;
      }
      cart.set(item.lot_id,{label:item.name + " · " + item.sku,unit_price:item.unit_price,quantity:qty});
      field("quantity").value = "1";
      renderCart();
    } catch (e) { error.textContent = message(e.message); }
  };

  function payload() {
    const value = name => field(name).value.trim();
    if (task === "products") {
      if (scaled(value("price"),4) <= 0n) throw new Error("number");
      return {name:value("name"),sku:value("sku").toUpperCase(),variant:value("variant"),
        unit_code:value("unit_code"),price:value("price")};
    }
    if (task === "warehouses") {
      return {branch_id:value("branch_id"),name:value("warehouse_name"),code:value("code").toUpperCase()};
    }
    const warehouse_id = warehouse.value;
    if (task === "receipts") {
      const {item, qty} = selection();
      return {warehouse_id,lot_id:item.lot_id,quantity:qty,unit_cost:value("unit_cost"),reason:value("reason")};
    }
    if (!cart.size || BigInt(total().replace(".","")) === 0n) throw new Error("cart");
    return {warehouse_id, customer_id:value("customer_id") || null,method:value("method"),
      external_reference:value("external_reference") || null,payment_amount:total(),
      confirmed:field("confirmed").checked,
      lines:[...cart].map(([lot_id,row]) => ({lot_id,quantity:row.quantity,unit_price:row.unit_price}))};
  }

  function success(result) {
    if (!result.committed) return "Nothing was saved. You can safely enter the request again.";
    switch (result.action) {
      case "product": return "Product " + result.sku + " is active.";
      case "warehouse": return "Warehouse added.";
      case "receipt": return "Stock received. Operation " + result.operation_id.slice(0,8) + ".";
      case "checkout": return "Sale " + result.receipt_number + " recorded · " + money(result.total);
    }
  }

  async function send(resolve) {
    if (busy) return;
    const ticket = generation;
    const slot = storageKey;
    if (!slot) return;
    lock(true);
    // Two tabs must not both observe an empty pending slot and issue new keys.
    const run = () => ticket === generation && transmit(resolve, ticket, slot);
    try {
      if (navigator.locks) {
        await navigator.locks.request(slot, {ifAvailable:true}, held => {
          if (held) return run();
          const note = resolve ? byId("task-note") : error;
          note.textContent = "Another tab is posting. Check that tab before starting another request.";
        });
      } else await run();
    } finally {
      if (ticket === generation) lock(false);
    }
  }

  async function transmit(resolve, ticket, slot) {
    const feedback = resolve ? byId("task-note") : error;
    feedback.textContent = "";
    let key;
    try {
      const data = resolve ? {} : payload();
      key = savedKey();
      if (!resolve && key) return showRecovery();
      if (resolve && !key) {
        modal.close();
        await refresh();
        return;
      }
      if (!resolve) {
        key = crypto.randomUUID();
        try { localStorage.setItem(slot,key); } catch { throw new Error("blocked"); }
      }
      feedback.textContent = "Checking with the server…";
      const result = await api(path + (resolve ? "resolve" : task) + "/",data,key);
      if (ticket !== generation) return;
      const text = success(result);
      modal.close();
      await refresh();
      // Retain the key if the dashboard could not reload after the write.
      if (slot === storageKey && !byId("workspace").hidden) {
        byId("outcome").textContent = text;
        if (savedKey() === key) localStorage.removeItem(slot);
        byId("resolve").hidden = !savedKey();
      }
    } catch (e) {
      if (ticket !== generation) return;
      if (key && !resolve && !["400","403","409","429"].includes(e.message)) showRecovery();
      else {
        if (!resolve && key && savedKey() === key) localStorage.removeItem(slot);
        feedback.textContent = message(e.message);
      }
    }
  }

  form.onsubmit = event => { event.preventDefault(); send(false); };
  modal.oncancel = event => { if (busy) event.preventDefault(); };
  modal.onclose = () => {
    if (modal.open) return;
    generation++;
    searchNumber++;
    form.reset();
    byId("cart").replaceChildren();
    field("customer_id").replaceChildren();
    cart.clear();
  };
  byId("dismiss").onclick = () => modal.close();
  byId("check-result").onclick = () => send(true);
  byId("resolve").onclick = () => open("resolve");
  document.querySelectorAll("[data-task]").forEach(button => { button.onclick = () => open(button.dataset.task); });
  warehouse.onchange = byId("filter").onclick = loadItems;
  filter.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); loadItems(); } };
  lot.onchange = availability;
  field("method").onchange = paymentFields;
  return {clear,resume};
}
