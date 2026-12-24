"use strict";

// Keep quantities, line rounding and tenders exact through the JSON boundary.
function scaled(value, places) {
  if (!/^[0-9]{1,26}([.][0-9]{1,6})?$/.test(value) || (places > 2 && value.split(".")[0].length > 14)) throw new Error("number");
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
    ...operationTitles,
    products: ["Add product", "Create an active product with one variant and a default lot.", "Create product"],
    warehouses: ["Add warehouse", "Choose where your team will keep this stock.", "Create warehouse"],
    receipts: ["Receive stock", "Record stock received directly. For a purchase order, choose Receive order instead.", "Record receipt"],
    "supplier-receipts": ["Receive order", "Enter delivered quantities only. Leave undelivered lines blank. Use a separate receipt for each lot on the same line.", "Receive delivery"],
    payables: ["Supplier bills", "Match a delivery to its invoice, then record verified payments or return credits. No funds are transferred.", "Record invoice"],
    checkout: ["New sale", "Record verified funds. This does not initiate a transfer.", "Complete sale"]
  };
  const section = {payables:"payables", products: "product", warehouses: "warehouse", receipts: "receipt", "supplier-receipts":"order", checkout: "checkout"};
  let generation = 0, searchNumber = 0, task, options, items = [], busy = false;
  let path, storageKey;
  function savedKey() {
    return localStorage.getItem(storageKey);
  }

  function resume() {
    path = root() + (atCounter() ? "retail/counter/" : "retail/");
    storageKey = "perodeai.pending." + principal + "." + business.value;
    try {
      byId("resolve").hidden = !savedKey();
      if (!byId("resolve").hidden) byId("outcome").textContent = say("Check the previous request before posting again.","Kagua ombi lililopita kabla ya kutuma tena.");
    } catch {
      byId("outcome").textContent = "Browser storage is required to protect against duplicate requests.";
    }
  }

  function clear() {
    generation++;
    searchNumber++;
    modal.close();
    form.reset();
    clearDetails();
    cart.clear();
    items = [];
    options = null;
    path = storageKey = null;
    busy = false;
    for (const select of [warehouse, lot, field("branch_id")]) select.replaceChildren();
    for (const id of ["outcome", "task-error", "task-title", "task-note", "cart", "total", "availability"]) byId(id).replaceChildren();
    byId("resolve").hidden = true;
  }

  function message(code) {
    return ({
      "400": "Check quantities, prices, payment details and required fields.",
      "403": "Access changed. Reload and sign in again.",
      "409": "Check for a duplicate code or reference, changed price, outstanding order quantity or insufficient stock. Refresh before trying again.",
      number: say("Enter a positive quantity in the correct unit and check the price.","Weka kiasi zaidi ya sifuri kwa kipimo sahihi na uhakiki bei."),
      stock: say("There are not enough available units at this warehouse.","Hakuna bidhaa za kutosha katika ghala hili."),
      cart: "Add at least one priced product to this sale first.",
      partial: say("Enter a positive payment below the total. Select a customer for the balance.",
        "Weka kiasi cha malipo kikubwa kuliko sifuri na kidogo kuliko jumla. Chagua mteja wa kulipa salio."),
      balance: "Enter a positive amount for each payment. Together they must match the sale total.",
      reference: "Use a distinct verified reference for each electronic payment of the same type.",
      delivery: "Choose a stock lot and enter a positive quantity within the outstanding balance for at least one line.",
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
    byId("task-title").textContent = ui("Check previous request");
    byId("task-note").textContent = say("We couldn’t confirm this request. Check its result before trying again. If nothing was saved, we’ll block late delivery.",
      "Hatukuweza kuthibitisha ombi hili. Kagua matokeo kabla ya kujaribu tena. Kama halikuhifadhiwa, tutazuia ombi likichelewa.");
    form.hidden = true;
    byId("recovery").hidden = false;
    byId("resolve").hidden = false;
    byId("outcome").textContent = say("Previous request needs checking.","Kagua ombi lililopita.");
    byId("check-result").focus();
  }

  const payments = byId("payments");
  const expenses = byId("expenses");
  const order = field("purchase_order_id");
  const orderLines = byId("order-lines");
  const customer = field("customer_id");
  const clone = id => byId(id).content.firstElementChild.cloneNode(true);
  let directoryNumber = 0, detailNumber = 0;

  const bills = payablePanel(field, save, error, data => api(path + "payables/", data), message);
  const operations = operationsPanel(save,error);
  function clearDetails() {
    operations.clear();
    byId("existing-item").replaceChildren();
    bills.clear();
    directoryNumber++;
    detailNumber++;
    for (const node of [payments, expenses, customer, order, orderLines, byId("orders-status"),
      byId("customers-status"), byId("balance")]) node.replaceChildren();
    byId("add-expense").disabled = false;
  }

  function directory(resource, select, placeholder, label) {
    const input = byId(resource + "-search");
    const status = byId(resource + "-status");
    const more = byId(resource + "-more");
    let search, offset;
    async function load(append = false) {
      const seq = ++directoryNumber;
      more.hidden = true;
      status.textContent = "Searching…";
      if (!append) {
        search = input.value.trim();
        offset = 0;
        // Preserve the explicit selection across searches, including failed requests.
        const selected = select.value && select.selectedOptions[0];
        select.replaceChildren(new Option(resource==="customers" ? say("Walk-in customer","Mteja wa kawaida") : placeholder,""));
        if (selected) {
          select.add(selected);
          select.value = selected.value;
        }
      }
      if (resource==="customers" && atCounter() && !search) {
        status.textContent = say("Search by full name or exact reference.","Tafuta kwa jina kamili au namba kamili ya kumbukumbu.");
        return;
      }
      try {
        const data = await api(path + (resource==="orders" && managesStock() ? "receiving/" : "lookup/"), {resource,search,offset});
        if (seq !== directoryNumber) return;
        const ids = new Set([...select.options].map(o => o.value));
        for (const row of data.items) {
          if (!ids.has(row.id)) select.add(new Option(label(row),row.id));
        }
        offset += data.items.length;
        status.textContent = offset ? offset + (data.has_more ? say("+ matches","+ wamepatikana") : say(" found"," wamepatikana")) : say("No matches.","Hakuna aliyepatikana.");
        if (select.value) status.textContent += " Current selection kept.";
        more.hidden = !data.has_more;
      } catch (e) {
        if (seq === directoryNumber) status.textContent = message(e.message);
      }
    }
    byId(resource + "-find").onclick = () => load();
    more.onclick = () => load(true);
    input.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); load(); } };
    return load;
  }

  const findCustomers = directory("customers",customer,"Walk-in customer",
    c => [c.display_name,c.external_reference || c.id.slice(0,8)].join(" · "));
  const findOrders = directory("orders",order,"Choose an open order",
    p => [p.id.slice(0,8),p.supplier,p.code,p.branch,p.warehouse,p.warehouse_code,p.expected_delivery_date].filter(Boolean).join(" · "));

  order.onchange = async () => {
    const seq = ++detailNumber;
    const purchase_order_id = order.value;
    field("delivery_reference").value = "";
    expenses.replaceChildren();
    byId("add-expense").disabled = false;
    orderLines.replaceChildren();
    error.textContent = "";
    if (!purchase_order_id) return;
    orderLines.textContent = say("Loading order…","Tunapakia agizo…");
    try {
      const data = await api(path + (managesStock() ? "receiving/" : "lookup/"), {resource:"lines",purchase_order_id});
      if (seq !== detailNumber) return;
      orderLines.replaceChildren(element("small",order.selectedOptions[0].text));
      if (!data.items.length) orderLines.append(say("No open lines. Refresh the order list.","Hakuna bidhaa zinazosubiri. Pakia tena orodha ya maagizo."));
      for (const line of data.items) {
        const row = clone("delivery-row");
        row.querySelector("strong").textContent = line.sku + " · " + line.description;
        row.querySelector("small").textContent = decimal(line.remaining) + " " + line.unit_code +
          say(" outstanding · "," zimebaki · ") + money(line.unit_cost) + say(" per "," kwa ") + line.unit_code;
        const select = row.querySelector("select");
        fill(select,line.lots);
        if (line.lots.length !== 1) select.prepend(new Option(line.lots.length ? say("Choose lot","Chagua kundi") : say("No eligible lots","Hakuna kundi linalofaa"),"",true,true));
        row.querySelector("input").disabled = !line.lots.length;
        row.dataset.line = line.id;
        row.dataset.remaining = line.remaining;
        orderLines.append(row);
      }
    } catch (e) {
      if (seq === detailNumber) orderLines.textContent = message(e.message);
    }
  };

  const unconfirmDelivery=()=>{ field("accepted_goods").checked=false; };
  byId("order-fields").addEventListener("input",unconfirmOnEdit);
  byId("order-fields").addEventListener("change",unconfirmOnEdit);
  function unconfirmOnEdit(event) {
    if (event.target!==field("accepted_goods")) unconfirmDelivery();
  }
  byId("add-expense").onclick = () => {
    unconfirmDelivery();
    const row = clone("expense-row");
    row.querySelector("button").onclick = () => { unconfirmDelivery(); row.remove(); byId("add-expense").disabled = false; };
    expenses.append(row);
    byId("add-expense").disabled = expenses.childElementCount >= 30;
    row.querySelector("select").focus();
  };

  function delivery() {
    const lines = [];
    for (const row of orderLines.querySelectorAll(".entry")) {
      const quantity = row.querySelector("input").value.trim();
      if (!quantity) continue;
      const lot_id = row.querySelector("select").value;
      const count = scaled(quantity,6);
      if (!lot_id || count <= 0n || count > scaled(row.dataset.remaining,6)) throw new Error("delivery");
      lines.push({purchase_order_line_id:row.dataset.line,lot_id,quantity});
    }
    if (!lines.length) throw new Error("delivery");
    return {...(managesStock() ? {confirmed:field("accepted_goods").checked} : {}),purchase_order_id:order.value,delivery_reference:field("delivery_reference").value.trim(),lines,
      expenses:[...expenses.children].map(row => {
        const [amount,description,supplier] = row.querySelectorAll("input");
        if (scaled(amount.value.trim(),options.scale) <= 0n) throw new Error("number");
        return {expense_type:row.querySelector("select").value,amount:amount.value.trim(),
          description:description.value.trim(),charged_by_supplier:supplier.checked};
      })};
  }

  function tenderState() {
    let remaining = cartTotal();
    const rows = [...payments.children].map(row => {
      const method = row.querySelector("select").value;
      const [amount,reference] = row.querySelectorAll("input");
      const value = amount.value.trim();
      const units = value ? scaled(value,options.scale) : 0n;
      remaining -= units;
      return {method,amount:value,external_reference:reference.value.trim() || null,units};
    });
    return {remaining,rows};
  }

  function showBalance() {
    field("confirmed").checked = false;
    const label = byId("balance");
    try {
      const {remaining,rows} = tenderState();
      if (remaining < 0n) label.textContent = say("Over by ","Ziada ") + money(formatAmount(-remaining));
      else if (remaining > 0n) label.textContent = say("Still due ","Bado ") + money(formatAmount(remaining));
      else label.textContent = rows.every(r => r.units > 0n) ? say("Fully allocated","Malipo yamekamilika") : say("Enter each payment amount.","Weka kila kiasi cha malipo.");
    } catch {
      label.textContent = "Check amount precision for " + options.currency + ".";
    }
  }

  function updatePayments() {
    const single = payments.childElementCount === 1;
    for (const row of payments.children) {
      const amount = row.querySelector("input");
      row.querySelector("button").hidden = single;
      amount.readOnly = single && !field("partial").checked;
      if (amount.readOnly) amount.value = formatAmount(cartTotal());
    }
    byId("split").disabled = payments.childElementCount >= 20;
    showBalance();
  }

  function addPayment() {
    const row = clone("payment-row");
    const method = row.querySelector("select");
    const [amount,reference] = row.querySelectorAll("input");
    if (payments.childElementCount === 1) payments.querySelector("input").value = "";
    method.onchange = () => {
      reference.parentElement.hidden = method.value === "cash";
      reference.required = method.value !== "cash";
      reference.value = "";
      showBalance();
    };
    amount.oninput = amount.onchange = reference.oninput = reference.onchange = showBalance;
    row.querySelector("button").onclick = () => { row.remove(); updatePayments(); };
    payments.append(row);
    updatePayments();
  }

  function tenders() {
    const {remaining,rows} = tenderState();
    const partial = field("partial").checked;
    if (partial && (remaining <= 0n || rows.some(r => r.units <= 0n))) throw new Error("partial");
    if (!rows.length || (!partial && remaining !== 0n) || rows.some(r => r.units <= 0n)) throw new Error("balance");
    const refs = new Set();
    return rows.map(({method,amount,external_reference}) => {
      if (method !== "cash") {
        const ref = method + ":" + external_reference;
        if (!external_reference || refs.has(ref)) throw new Error("reference");
        refs.add(ref);
      }
      return {method,amount,external_reference};
    });
  }

  function fill(select, rows) {
    select.replaceChildren(...rows.map(r => new Option(r.name, r.id)));
  }

  async function open(action,sku="",retry=false) {
    if (modal.open !== retry || !storageKey || (atCounter() && !["checkout","resolve"].includes(action) && !(managesStock() && ["inventory","supplier-receipts"].includes(action)))) return;
    const ticket = ++generation;
    try {
      if (savedKey()) action = "resolve";
    } catch {
      byId("outcome").textContent = message("blocked");
      return;
    }
    task = action;
    clearQuantityError();
    form.reset();
    clearDetails();
    cart.clear();
    items = [];
    error.textContent = "";
    byId("outcome").textContent = "";
    byId("recovery").hidden = true;
    form.hidden = true;
    lock(false);
    if (!retry) modal.showModal();
    if (task === "resolve") {
      showRecovery();
      return;
    }
    const [title, note, label] = tasks[task].map(ui);
    byId("task-title").textContent = title;
    byId("task-note").textContent = say("Loading…","Inapakia…");
    save.textContent = label;
    const commercial = Object.hasOwn(operationTitles,action);
    const stock = ["receipts","checkout"].includes(action);
    for (const group of form.querySelectorAll("fieldset")) {
      group.hidden = group.disabled = !(group.id === (commercial ? "operations" : section[task]) + "-fields" || (stock && group.id === "stock-fields"));
    }
    try {
      const loaded = await api(path + "options/");
      if (ticket !== generation || !modal.open) return;
      options = loaded;
      byId("task-note").textContent = note + (action === "warehouses" ? "" : " Currency " + options.currency + ".");
      if (action === "warehouses") fill(field("branch_id"), options.branches);
      if (commercial) operations.open(action,options,sku);
      if (action === "payables") await bills.open(options.scale);
      if (action === "supplier-receipts") {
        byId("manager-receipt").hidden=field("accepted_goods").disabled=!managesStock();
        await findOrders();
      }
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
          filter.value=sku;
          await findCustomers();
          if (ticket !== generation) return;
          addPayment();
          invoiceMode();
          renderCart();
        }
        await loadItems();
      }
      if (ticket !== generation) return;
      form.hidden = false;
      form.querySelector("fieldset:not([hidden]) :is(input,select)").focus();
    } catch (e) {
      if (ticket !== generation || !modal.open) return;
      const feedback=byId("task-note");
      feedback.textContent=message(e.message);
      if (action==="purchasing" && !["400","403","409","cancelled"].includes(e.message)) {
        feedback.textContent=say("Purchasing unavailable. Check your connection. ","Ununuzi haupatikani. Kagua mtandao. ");
        const again=element("button",say("Retry purchasing","Jaribu ununuzi tena"));
        again.type="button";
        again.className="quiet";
        again.onclick=()=>{if (ticket===generation && modal.open) open(action,sku,true);};
        feedback.append(again);
        if (document.activeElement===byId("dismiss")) again.focus();
      }
    }
  }

  function availability() {
    const item = items.find(i => i.lot_id === lot.value);
    byId("availability").textContent = item
      ? decimal(item.available) + " " + item.unit_code + say(" available · "," zilizopo · ") + money(item.unit_price) + say(" per "," kwa ") + item.unit_code
      : "No matching products. Check your filter or add a product.";
    if (options.has_more) byId("availability").textContent += " Showing 100 matches. Narrow the filter.";
  }

  async function loadItems() {
    const seq = ++searchNumber;
    items = [];
    lot.replaceChildren();
    byId("availability").textContent = say("Checking stock…","Tunakagua bidhaa…");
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

  function cartTotal() {
    return [...cart.values()].reduce((sum,row) => sum + lineAmount(row),0n);
  }

  function formatAmount(units) {
    const digits = units.toString().padStart(options.scale + 1,"0");
    if (!options.scale) return digits;
    return digits.slice(0,-options.scale) + "." + digits.slice(-options.scale);
  }

  function renderCart() {
    const list = byId("cart");
    list.replaceChildren();
    for (const [id,row] of cart) {
      const line = element("div", row.label + " · " + decimal(row.quantity) + " × " + money(row.unit_price));
      const remove = element("button",say("Remove","Ondoa"));
      remove.type = "button";
      remove.className = "quiet";
      remove.setAttribute("aria-label",remove.textContent+" · "+row.label);
      remove.onclick = () => {
        const index=[...cart.keys()].indexOf(id);
        cart.delete(id);
        renderCart();
        const remaining=list.querySelectorAll("button");
        (remaining[Math.min(index,remaining.length-1)] || byId("add-line")).focus();
      };
      line.append(remove);
      list.append(line);
    }
    byId("total").textContent = say("Total ","Jumla ") + money(formatAmount(cartTotal()));
    updatePayments();
    warehouse.disabled = cart.size > 0;
  }

  function selection() {
    const item = items.find(i => i.lot_id === lot.value);
    const qty = field("quantity").value.trim();
    const count = scaled(qty,6);
    if (!item || count <= 0n || (["EA","DOZ"].includes(item.unit_code) && count % 1000000n)) throw new Error("number");
    return {item, qty, count};
  }

  const clearQuantityError = () => {
    if (!field("quantity").hasAttribute("aria-invalid")) return;
    field("quantity").removeAttribute("aria-invalid");
    field("quantity").removeAttribute("aria-describedby");
    error.textContent="";
  };
  field("quantity").oninput=clearQuantityError;
  byId("add-line").onclick = () => {
    clearQuantityError();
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
    } catch (e) {
      error.textContent=message(e.message);
      if (lot.value) {
        const qty=field("quantity");
        qty.setAttribute("aria-invalid","true");
        qty.setAttribute("aria-describedby","task-error");
        qty.focus();
      } else lot.focus();
    }
  };

  function invoiceMode() {
    const later = field("on_account").checked;
    payments.hidden = byId("balance").hidden = byId("split").hidden = later;
    for (const input of payments.querySelectorAll("select,input,button")) input.disabled = later;
    const partial = field("partial").checked;
    customer.required = later || partial;
    updatePayments();
    byId("task-note").textContent = later ? say("Record an unpaid sale for a named customer. Stock is deducted now. Collect funds under Customer invoices.","Rekodi mauzo ya mkopo. Bidhaa zinaondolewa sasa. Pokea malipo kupitia Ankara za wateja.")
      : ui(tasks.checkout[1])+say(" Currency "," Sarafu ")+options.currency+".";
    field("confirmed").checked = false;
    byId("checkout-confirm").textContent = later
      ? say("I confirm the goods are sold and this customer owes the full amount.","Nathibitisha bidhaa zimeuzwa na mteja anadaiwa kiasi chote.")
      : say("I have verified receipt of the full amount.","Nimehakikisha kuwa kiasi chote kimepokelewa.");
    save.textContent = later ? say("Issue unpaid invoice","Toa ankara ya mkopo") : say("Complete sale","Kamilisha mauzo");
    if (partial) {
      byId("task-note").textContent = say(
        "Choose a customer. Enter only funds received now and review the balance due.",
        "Chagua mteja. Weka fedha ulizopokea sasa tu na uhakiki salio la deni.");
      byId("checkout-confirm").textContent = say(
        "I verified these payments and the selected customer’s remaining debt.",
        "Nimehakikisha malipo haya na salio la deni la mteja niliyemchagua.");
      save.textContent = say("Confirm part payment and sale","Thibitisha malipo ya sehemu na mauzo");
    }
  }
  field("on_account").onchange = () => {
    if (field("on_account").checked) field("partial").checked = false;
    invoiceMode();
  };
  field("partial").onchange = () => {
    if (field("partial").checked) {
      field("on_account").checked = false;
      for (const row of payments.children) row.querySelector("input").value = "";
    }
    invoiceMode();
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
    if (task === "supplier-receipts") return delivery();
    const warehouse_id = warehouse.value;
    if (task === "receipts") {
      const {item, qty} = selection();
      return {warehouse_id,lot_id:item.lot_id,quantity:qty,unit_cost:value("unit_cost"),reason:value("reason")};
    }
    if (!cart.size || cartTotal() === 0n) throw new Error("cart");
    const settlement = field("on_account").checked ? {total:formatAmount(cartTotal())} : {payments:tenders()};
    if (atCounter() || field("partial").checked) settlement.total = formatAmount(cartTotal());
    return {warehouse_id,customer_id:customer.value || null,...settlement,
      confirmed:field("confirmed").checked,
      lines:[...cart].map(([lot_id,row]) => ({lot_id,quantity:row.quantity,unit_price:row.unit_price}))};
  }

  function success(result) {
    if (!result.committed) return "Nothing was saved. You can safely enter the request again.";
    if (result.action === "partial_checkout") return say("Sale ","Mauzo ") + result.receipt_number +
      say(" recorded · Still due "," yamerekodiwa · Salio ") + money(result.outstanding);
    if (result.action === "customer_invoice") return say("Invoice ","Ankara ") + result.receipt_number + say(" issued · Payment due."," imetolewa · Malipo yanahitajika.");
    if (result.invoice_id) return bills.outcome(result);
    switch (result.action) {
      default: return operations.success(result);
      case "product": return "Product " + result.sku + " is active.";
      case "warehouse": return "Warehouse added.";
      case "branch_receipt": return say("Delivery received for order ","Mzigo umepokelewa kwa agizo ")+result.purchase_order_id.slice(0,8)+say(" · Receipt "," · Risiti ")+result.receipt_id.slice(0,8);
      case "receipt": return result.receipt_id
        ? "Delivery received for order " + result.purchase_order_id.slice(0,8) + " · Receipt " + result.receipt_id.slice(0,8)
        : "Stock received. Operation " + result.operation_id.slice(0,8) + ".";
      case "checkout": return say("Sale ","Mauzo ") + result.receipt_number + say(" recorded · "," yamerekodiwa · ") + money(result.total) + (result.payment_count > 1 ? " · " + result.payment_count + say(" payments"," malipo") : "");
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
      let route = "resolve", data = {};
      if (!resolve) {
        if (Object.hasOwn(operationTitles,task)) {
          ({route,data} = operations.command());
        } else if (task === "payables") {
          route = bills.route();
          data = bills.payload();
        } else {
          route = task;
          if (task === "checkout" && field("on_account").checked) route = "operations/customer_invoice";
          if (task === "checkout" && field("partial").checked) route = "operations/partial_checkout";
          data = payload();
        }
      }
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
      feedback.textContent = task==="checkout" ? say("Saving sale…","Tunahifadhi mauzo…") : say("Checking with the server…","Tunathibitisha kwenye seva…");
      const result = await api(path + route + "/",data,key);
      if (ticket !== generation) return;
      const text = success(result);
      modal.close();
      await refresh(atCounter() ? result.sale_id : null);
      // Retain the key if the dashboard could not reload after the write.
      if (slot === storageKey && !byId("workspace").hidden) {
        byId("outcome").textContent = text;
        if (savedKey() === key) localStorage.removeItem(slot);
        byId("resolve").hidden = !savedKey();
      }
    } catch (e) {
      if (ticket !== generation) return;
      if (key && !resolve && !["400","403","409","429","cancelled"].includes(e.message)) showRecovery();
      else {
        if (!resolve && key && savedKey() === key) localStorage.removeItem(slot);
        feedback.textContent = e.message==="cancelled"
          ? say("Verification cancelled. Review and submit when ready.","Uthibitishaji umeghairiwa. Kagua na utume ukiwa tayari.")
          : Object.hasOwn(operationTitles,task) ? operations.failure(e.message)
          : task === "payables" ? bills.failure(e.message) : message(e.message);
        if (e.message==="409" && task==="products") {
          const match=byId("existing-item");
          match.replaceChildren();
          const panel=element("div","");
          match.append(panel);
          await operations.existingProduct(panel,field("sku").value.trim());
          if (ticket===generation && panel.isConnected && panel.querySelector("summary")) {
            feedback.textContent=say("This SKU is already in use.","SKU hii tayari inatumika.");
            panel.querySelector("summary").focus();
          }
        }
      }
    }
  }

  field("sku").oninput=()=>byId("existing-item").replaceChildren();
  form.onsubmit = event => { event.preventDefault(); send(false); };
  modal.oncancel = event => { if (busy) event.preventDefault(); };
  modal.onclose = () => {
    if (modal.open) return;
    generation++;
    searchNumber++;
    form.reset();
    byId("cart").replaceChildren();
    clearDetails();
    cart.clear();
  };
  byId("dismiss").onclick = () => modal.close();
  byId("check-result").onclick = () => send(true);
  byId("resolve").onclick = () => open("resolve");
  document.querySelectorAll("[data-task]").forEach(button => { button.onclick = () => open(button.dataset.task); });
  warehouse.onchange = byId("filter").onclick = loadItems;
  filter.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); loadItems(); } };
  lot.onchange = () => { clearQuantityError(); availability(); };
  customer.onchange = () => { field("confirmed").checked = false; };
  byId("split").onclick = () => {
    addPayment();
    (payments.childElementCount === 2 ? payments.firstElementChild : payments.lastElementChild).querySelector("input").focus();
  };
  return {clear,resume,purchase:sku=>open("purchasing",sku),review:sku=>open("checkout",sku)};
}
