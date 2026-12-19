"use strict";

// The retail workspace owns the pending key and transmission. This panel only
// reviews a snapshot and prepares the selected procurement document.
function payablePanel(field, save, error, read, message) {
  const search = byId("bill-search");
  const summary = byId("bill-summary");
  const more = byId("bill-more");
  const selected = field("bill_receipt");
  const review = byId("bill-review");
  const actions = byId("bill-actions");
  const action = field("bill_action");
  const amount = field("bill_amount");
  const method = field("bill_method");
  const reference = field("bill_reference");
  const returned = field("bill_return");
  const date = field("invoice_date");
  const confirmed = field("bill_confirmed");
  const preview = byId("bill-preview");
  const status = {unbilled:"Awaiting invoice",unpaid:"Unpaid",partially_paid:"Part paid",
    settled:"Settled",supplier_credit_due:"Supplier owes us"};
  let listSeq = 0, detailSeq = 0, filters, offset, bill, scale;

  function failure(code) {
    return ({
      "409":"This balance or reference has changed, or the document conflicts with the receipt. Find the delivery again and check the entries.",
      "400":"Check the date, amount, return and reference against the document.",
      number:"Check the amount and currency precision.",
      mismatch:"Invoice total must match goods plus supplier charges.",
      limit:"Enter a positive amount within the available balance.",
      review:"Choose a document and verify the details first."
    })[code] || message(code);
  }

  function line(label, value) {
    const row = element("div",label);
    row.className = "bill-line";
    row.append(element("strong",value));
    return row;
  }

  function hideActions() {
    actions.hidden = save.hidden = true;
    for (const input of actions.querySelectorAll("input,select")) input.disabled = true;
    action.replaceChildren();
    returned.replaceChildren();
    reference.value = date.value = amount.value = preview.textContent = "";
    confirmed.checked = false;
  }

  function resetReview() {
    detailSeq++;
    bill = null;
    error.textContent = "";
    review.replaceChildren();
    hideActions();
  }

  function clear() {
    listSeq++;
    resetReview();
    summary.replaceChildren();
    selected.replaceChildren();
    save.hidden = false;
  }

  async function load(append = false) {
    const ticket = ++listSeq;
    more.hidden = true;
    if (!append) {
      resetReview();
      offset = 0;
      filters = {search:search.value.trim(),bucket:field("bill_status").value};
      selected.replaceChildren(new Option("Choose a delivery",""));
    }
    summary.textContent = "Checking balances…";
    try {
      const result = await read({...filters,offset});
      if (ticket !== listSeq) return;
      summary.replaceChildren(element("strong",result.count + " matching deliveries"),
        line("Awaiting invoice",money(result.unbilled)),line("To pay",money(result.outstanding)),
        line("To recover",money(result.recoverable)));
      const ids = new Set([...selected.options].map(o => o.value));
      for (const row of result.items) {
        const title = [row.supplier,row.delivery_reference,row.invoice_reference,
          row.overdue ? "Overdue" : status[row.status],row.purchase_order_id.slice(0,8)].filter(Boolean).join(" · ");
        if (!ids.has(row.id)) selected.add(new Option(title,row.id));
      }
      offset += result.items.length;
      more.hidden = !result.has_more;
    } catch (e) {
      if (ticket === listSeq) summary.textContent = message(e.message);
    }
  }

  function history(title, entries) {
    if (!entries.length) return;
    const group = element("details","");
    group.append(element("summary",title + " (" + entries.length + ")"));
    for (const text of entries) group.append(element("small",text));
    review.append(group);
  }

  function reconciles(data) {
    const sum = rows => rows.reduce((total,row) => total + units(row.amount),0n);
    const goods = sum(data.lines);
    const charges = sum(data.expenses.filter(e => e.supplier));
    if (goods !== units(bill.merchandise) || charges !== units(bill.supplier_expenses) ||
        goods + charges !== units(bill.expected) ||
        sum(data.expenses) - charges !== units(bill.independent_expenses)) return false;
    if (!bill.invoice_id) return true;
    const credits = sum(data.entries.filter(e => e.method === "credit"));
    const paid = sum(data.entries) - credits;
    return units(bill.invoiced) === units(bill.expected) && credits === units(bill.credited) &&
      paid === units(bill.paid) && units(bill.invoiced) - paid - credits === units(bill.outstanding) - units(bill.recoverable);
  }

  function compareStatement() {
    const label = element("label","Supplier statement balance for this invoice (optional)");
    const input = document.createElement("input");
    input.inputMode = "decimal";
    input.id = "statement-amount";
    input.maxLength = 29;
    input.autocomplete = "off";
    const comparison = element("small","Enter a negative amount for a credit in your favour.");
    comparison.setAttribute("role","status");
    input.oninput = () => {
      confirmed.checked = false;
      if (!input.value.trim()) {
        comparison.textContent = "Enter a negative amount for a credit in your favour.";
        return;
      }
      try {
        const raw = input.value.trim();
        const value = raw.replace(/^-/,"");
        scaled(value,scale);
        const stated = units(value) * (raw.startsWith("-") ? -1n : 1n);
        const difference = stated - (units(bill.outstanding) - units(bill.recoverable));
        comparison.textContent = difference === 0n ? "Statement matches the recorded balance." :
          "Statement is " + display(difference < 0n ? -difference : difference) +
          (difference > 0n ? " higher." : " lower.") + " Check payment and credit references.";
      } catch { comparison.textContent = failure("number"); }
    };
    input.onkeydown = e => { if (e.key === "Enter") e.preventDefault(); };
    label.append(input,comparison);
    review.append(label);
  }

  function render(data) {
    bill = data.items[0];
    review.replaceChildren(element("strong",bill.supplier + " · " + bill.code),
      element("small",bill.warehouse + " · Order " + bill.purchase_order_id.slice(0,8) +
        " · Delivery " + bill.delivery_reference),
      line("Goods",money(bill.merchandise)),line("Supplier charges",money(bill.supplier_expenses)),
      line("Expected invoice",money(bill.expected)),line("Excluded costs",money(bill.independent_expenses)));
    history("Delivery breakdown",[
      ...data.lines.map(l => l.sku + " · " + decimal(l.quantity) + " × " + money(l.unit_cost) + " = " + money(l.amount)),
      ...data.expenses.map(e => e.description + " · " + money(e.amount) + (e.supplier ? " · Supplier" : " · Excluded"))
    ]);
    if (!reconciles(data)) {
      review.append(element("strong","Amounts do not reconcile. Pause posting and contact your accountant."));
      return;
    }
    if (!bill.invoice_id) {
      review.append(element("small","Terms · " + bill.payment_term_days + " days from invoice date"));
      action.add(new Option("Supplier invoice","invoices"));
    } else {
      review.append(element("strong",bill.invoice_reference + " · " + status[bill.status]),
        element("small","Issued " + bill.invoice_date + " · Due " + bill.due_date + (bill.overdue ? " · Overdue" : "")),
        line("Invoiced",money(bill.invoiced)),line("Paid",money(bill.paid)),line("Credits",money(bill.credited)),
        line("To pay",money(bill.outstanding)),line("To recover",money(bill.recoverable)));
      history("Payments and credits",data.entries.map(e => [e.recorded_at.slice(0,10),
        e.method.replaceAll("_"," "),e.reference || e.id.slice(0,8),money(e.amount)].join(" · ")));
      compareStatement();
      if (units(bill.outstanding)) action.add(new Option("Verified payment","payments"));
      for (const r of data.returns) {
        if (!units(r.remaining)) continue;
        const option = new Option(r.sku + " · " + decimal(r.quantity) +
          " returned · " + money(r.remaining) + " available · " + r.id.slice(0,8),r.id);
        option.dataset.remaining = r.remaining;
        returned.add(option);
      }
      if (returned.length && units(bill.credited) < units(bill.invoiced)) {
        action.add(new Option("Supplier credit note","credits"));
      }
    }
    if (!action.length) return;
    actions.hidden = save.hidden = false;
    for (const input of actions.querySelectorAll("input,select")) input.disabled = false;
    action.onchange();
  }

  selected.onchange = async () => {
    resetReview();
    const ticket = detailSeq;
    if (!selected.value) return;
    review.textContent = "Loading delivery…";
    try {
      const data = await read({receipt_id:selected.value});
      if (ticket !== detailSeq) return;
      render(data);
    } catch (e) {
      if (ticket !== detailSeq) return;
      resetReview();
      review.textContent = message(e.message);
    }
  };

  // Normalize server decimals to hundredths, including zero-decimal currencies.
  const units = value => scaled(String(value),2);
  function display(value) {
    const digits = value.toString().padStart(3,"0");
    return money(digits.slice(0,-2) + "." + digits.slice(-2));
  }

  function checkAmount() {
    const value = amount.value.trim();
    scaled(value,scale);
    const n = units(value);
    if (action.value === "invoices") {
      if (n !== units(bill.expected)) throw new Error("mismatch");
      return "Matches delivery · " + display(n);
    }
    const credit = action.value === "credits";
    const limit = credit ? units(returned.selectedOptions[0].dataset.remaining) : units(bill.outstanding);
    if (!n || n > limit || (credit && n > units(bill.invoiced) - units(bill.credited))) throw new Error("limit");
    const left = units(bill.outstanding) - units(bill.recoverable) - n;
    return left < 0n ? "To recover after credit · " + display(-left) : "Remaining after posting · " + display(left);
  }

  function update() {
    confirmed.checked = false;
    preview.textContent = error.textContent = "";
    if (!amount.value) return;
    try { preview.textContent = checkAmount(); }
    catch (e) { preview.textContent = failure(e.message); }
  }

  method.onchange = () => {
    const cash = action.value === "payments" && method.value === "cash";
    reference.required = !cash;
    reference.value = "";
    byId("bill-ref-label").textContent = cash ? "Cash voucher reference (optional)" :
      action.value === "invoices" ? "Invoice reference" : action.value === "credits" ? "Credit note reference" : "Payment reference";
    update();
  };
  action.onchange = () => {
    const invoice = action.value === "invoices";
    const payment = action.value === "payments";
    for (const [input,visible] of [[date,invoice],[method,payment],[returned,!invoice && !payment]]) {
      input.disabled = input.parentElement.hidden = !visible;
    }
    method.value = "cash";
    amount.value = date.value = "";
    save.textContent = invoice ? "Record invoice" : payment ? "Record payment" : "Record credit";
    byId("bill-confirm-label").textContent = invoice ? "I checked the supplier invoice against this delivery." :
      payment ? "I verified the outgoing payment and checked for an existing entry." :
        "I verified this supplier credit note against the selected return.";
    method.onchange();
  };
  returned.onchange = date.onchange = reference.oninput = amount.oninput = amount.onchange = update;
  byId("bill-find").onclick = field("bill_status").onchange = () => load();
  more.onclick = () => load(true);
  search.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); load(); } };

  function payload() {
    if (!bill || actions.hidden || !confirmed.checked) throw new Error("review");
    checkAmount();
    const data = {purchase_order_id:bill.purchase_order_id,amount:amount.value.trim(),confirmed:true};
    const ref = reference.value.trim();
    if (action.value === "invoices") {
      return {...data,receipt_id:bill.id,invoice_date:date.value,invoice_reference:ref};
    }
    const balance = {...data,invoice_id:bill.invoice_id,expected_paid:bill.paid,expected_credited:bill.credited};
    if (action.value === "credits") return {...balance,purchase_return_id:returned.value,credit_reference:ref};
    return {...balance,method:method.value,external_reference:ref || null};
  }

  function outcome(result) {
    const label = result.payment_id ? "Payment" : result.credit_id ? "Credit" : "Invoice";
    const balance = units(result.recoverable) ? "to recover " + money(result.recoverable) : "due " + money(result.outstanding);
    return label + " recorded · Invoice " + result.invoice_id.slice(0,8) + " · At posting, " + balance;
  }

  return {clear,open:digits => { scale = digits; return load(); },route:() => "supplier-" + action.value,
    payload,outcome,failure};
}
