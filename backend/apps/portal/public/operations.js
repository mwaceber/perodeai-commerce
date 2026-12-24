"use strict";

const operationTitles = {
  online:["Online store","Manage your storefront, orders and campaign results.","Continue"],
  purchasing:["Purchasing","Manage supplier terms, commitments and physical returns.","Continue"],
  customers:["Customers","Manage customer details and voluntary loyalty membership.","Save customer"],
  inventory:["Manage stock","Review the actual warehouse and lot before moving stock.","Post movement"],
  team:["Team & branches","Manage invitations, access and locations.","Save"],
  invoices:["Customer invoices","Review completed sales, collect balances and resolve returns.","Record"],
  reports:["Financial reports","Posted journal balances in the business currency.","View"]
};

const activities = {
  online:{settings:"Store settings",online_orders:"Review orders",campaigns:"Campaigns and conversions",watch:"Provider reconciliation and reversals",unsettled:"Unmatched payments",settlements:"Reconcile statement"},
  purchasing:{supplier_create:"Add supplier",supplier_edit:"Edit supplier and terms",order_create:"Create purchase order",orders:"Review and approve orders",purchase_return:"Return goods to supplier"},
  customers:{customer_create:"Add customer",customer_edit:"Customer history and loyalty"},
  branch:{propose_count:"Submit physical count",branch_transfer:"Transfer between warehouses",branch_history:"My counts and transfers",propose_product:"Propose product",my_products:"My product requests"},
  inventory:{stocktake:"Count a lot",proposals:"Review manager counts",catalogue_edit:"Edit product and price",product_requests:"Review new products",transfer:"Transfer between warehouses",adjustment:"Adjust stock",counts:"Count history",movements:"Movement history"},
  team:{invite:"Invite employee",invite_cancel:"Review invitations",member_edit:"Employee permissions",branch_create:"Add branch",branch_edit:"Edit branch",permissions:"Role permissions"},
  invoices:{sales:"All invoices",receivables:"Outstanding balances",refunds:"Refunds due"},
  reports:{statements:"Income and balance sheet",trial:"Trial balance",cash:"Cash and settlement movements",journals:"Journal entries"}
};

function operationsPanel(save,error) {
  const menu = byId("operation"), content = byId("operation-content");
  const check = byId("operation-check"), confirm = byId("operation-confirm");
  let options, pending, generation = 0, purchaseSku = "";
  const value = node => node.value.trim();
  const heading = (parent,text) => parent.append(element("strong",text));
  const note = (parent,text) => parent.append(element("small",text));
  const box = parent => {
    const node = element("div","");
    node.className = "op-group";
    parent.append(node);
    return node;
  };
  function control(parent,title,id,type="text",initial="",required=true) {
    const label = element("label",ui(title));
    const node = document.createElement(type === "select" ? "select" : "input");
    if (type !== "select") node.type = type;
    node.id = "op-" + id;
    node.required = required;
    node.autocomplete = "off";
    if (type === "checkbox") {
      node.checked = !!initial;
      label.className = "check";
      label.prepend(node);
    } else {
      node.value = initial ?? "";
      label.append(node);
    }
    parent.append(label);
    return node;
  }
  function select(parent,title,id,choices,initial) {
    const node = control(parent,title,id,"select");
    for (const [key,text] of Object.entries(choices)) node.add(new Option(text,key));
    if (initial !== undefined) node.value = initial;
    return node;
  }
  function amount(parent,title,id,initial="") {
    const input = control(parent,title,id,"text",initial);
    input.inputMode = "decimal";
    input.maxLength = 29;
    return input;
  }
  function button(parent,label,run) {
    const node = element("button",label);
    node.className = "quiet";
    node.type = "button";
    node.onclick = run;
    parent.append(node);
    return node;
  }
  function failure(code) {
    return ({"400":"Check the required details, quantities, dates and references.",
      "403":"This action or record is unavailable to your account.",
      "409":"A record changed, stock is unavailable or this reference already exists. Reopen and review before retrying.",
      number:"Check the amount or quantity and decimal places.",lines:"Add at least one distinct product.",
      review:"Review and confirm this operation first."})[code] || "Unable to load. Check your connection and reopen this activity.";
  }
  function reset() {
    pending = null;
    error.textContent = "";
    save.hidden = check.hidden = confirm.disabled = true;
    confirm.checked = false;
  }
  function clear() {
    generation++;
    reset();
    menu.replaceChildren();
    content.replaceChildren();
    save.hidden = false;
    options = null;
  }
  function prepare(action,label,read,confirmation="I reviewed the details and authorize this action.") {
    reset();
    pending = {action,read};
    check.querySelector("span").textContent = ui(confirmation);
    save.hidden = check.hidden = confirm.disabled = false;
    save.textContent = ui(label);
  }
  function command() {
    if (!pending || !confirm.checked) throw new Error("review");
    return {route:pending.action.startsWith("shop/") ? pending.action : "operations/" + pending.action,data:{...pending.read(),confirmed:true}};
  }
  const success = result => {
    if (result.action==="propose_product") return result.sku+say(" submitted for owner review."," imetumwa kwa mmiliki ili ikaguliwe.");
    if (result.action==="review_product") return result.sku+(result.decision==="approve"
      ? say(" is active. Receive stock separately."," imewezeshwa. Pokea bidhaa kando.")
      : say(" was rejected."," imekataliwa."));
    if (result.action==="propose_count") return say("Count submitted for review. Stock unchanged.","Hesabu imetumwa kukaguliwa. Idadi haijabadilika.");
    if (result.action==="branch_transfer") return say("Stock transferred","Bidhaa zimehamishwa")+" · "+result.operation_id;
    if (result.action==="review_count") return result.decision==="reject"
      ? say("Count rejected. Stock unchanged.","Hesabu imekataliwa. Idadi haijabadilika.")
      : say("Count approved · Variance ","Hesabu imeidhinishwa · Tofauti ")+decimal(result.variance);
    if (result.action==="catalogue_edit") return say("Catalogue updated","Katalogi imesasishwa")+" · "+result.sku;
    if (result.action==="shop_reverse") return "Verified reversal recorded";
    if (result.action==="shop_settlements") return result.matched+" matched"+(result.exceptions.length ? " · Rows "+result.exceptions.join(", ") : "");
    if (result.action==="shop_fulfil") return "Order "+result.state+(result.receipt_number ? " · Sale "+result.receipt_number : "");
    const labels = {shop_publish:"Store settings saved",shop_campaign:"Campaign saved",shop_spend:"Spend recorded",
      shop_fiscal:"Fiscal reference recorded",shop_bill:"BillPay number available on order",shop_collect:"Payment verified and recorded",
      supplier_create:"Supplier added",supplier_edit:"Supplier updated",order_create:"Draft created",
      order_approve:"Order approved",order_place:"Order marked as placed",order_cancel:"Order cancelled",
      order_close_short:"Order closed short",purchase_return:"Goods returned",transfer:"Stock transferred",
      adjustment:"Stock adjusted",stocktake:"Count recorded",customer_create:"Customer added",customer_edit:"Customer updated",
      branch_create:"Branch added",branch_edit:"Branch updated",invite:"Invitation created",invite_cancel:"Invitation cancelled",
      member_edit:"Access updated",customer_payment:"Payment recorded",customer_return:"Return recorded",customer_refund:"Refund recorded"};
    const id = result.purchase_order_id || result.sale_id || result.operation_id;
    return (labels[result.action] || "Recorded") + (id ? " · " + id.slice(0,8) : "") +
      (result.variance != null ? " · Variance " + decimal(result.variance) : "");
  };
  const register = (resource,params={}) => api(root()+"retail/register/",{resource,...params});
  async function pages(path) {
    const rows = [], ticket = generation;
    while (ticket === generation) {
      const page = await api(path + (path.includes("?") ? "&" : "?") + "limit=100&offset=" + rows.length);
      rows.push(...page);
      if (page.length < 100) break;
    }
    return rows;
  }
  function guard(parent,task) {
    const ticket = generation;
    const status = element("small","Loading…");
    parent.append(status);
    return task().catch(e => {
      if (ticket === generation && parent.isConnected) error.textContent = failure(e.message);
    }).finally(() => status.remove());
  }
  // Only explicit selection populates a write form. Discard replies to older
  // searches, removed controls, previous activities and previous tenants.
  function finder(parent,resource,title,label,choose,params={},standalone=true) {
    const area = box(parent), ticket = generation;
    const search = control(area,"Find " + title.toLowerCase(),resource+"-search","search",resource==="variants" ? purchaseSku : "",false);
    search.maxLength = 128;
    const find = button(area,ui("Find"),() => load());
    const list = select(area,title,resource,{"":"Choose…"});
    list.required = standalone;
    const more = button(area,say("More results","Matokeo zaidi"),() => load(true));
    const status = element("small","");
    status.setAttribute("role","status");
    area.append(status);
    const detail = box(parent);
    let seq = 0, rows = [], term;
    function clearMatches() {
      if (standalone) reset();
      rows = [];
      list.replaceChildren(new Option(ui("Choose…"),""));
      detail.replaceChildren();
    }
    search.oninput=()=>{
      seq++;
      more.hidden=true;
      // Keep an explicitly selected record and any unsaved draft until
      // the operator requests another search. Retire unselected matches.
      if (standalone && list.value) {
        status.textContent=say("Current selection retained. Searching again clears its form.",
          "Chaguo la sasa limehifadhiwa. Utafutaji mpya utafuta taarifa za fomu.");
      } else {
        clearMatches();
        status.textContent=say("Press Find to search.","Bonyeza Tafuta ili kutafuta.");
      }
    };
    async function load(append=false) {
      const request = ++seq;
      more.hidden = true;
      status.textContent = say("Searching…","Tunatafuta…");
      if (!append) {
        clearMatches();
        term = value(search);
      }
      try {
        const data = await register(resource,{...params,search:term,offset:rows.length});
        if (ticket !== generation || request !== seq || !area.isConnected) return;
        for (const row of data.items) {
          rows.push(row);
          list.add(new Option(label(row),row.id || row.principal_id));
        }
        more.hidden = !data.has_more;
        status.textContent = rows.length ? rows.length + (data.has_more ? say("+ matches","+ zimepatikana") : say(" found"," zimepatikana")) : say("No matches.","Hakuna matokeo.");
        if (rows[0]?.total_due != null) status.textContent += " · To collect "+money(rows[0].total_due)+" · To refund "+money(rows[0].total_refund);
      } catch(e) {
        if (ticket !== generation || request !== seq || !area.isConnected) return;
        more.hidden=!append;
        status.textContent = ["400","403","409"].includes(e.message) ? failure(e.message) :
          append ? say("Retry More results.","Jaribu Matokeo zaidi tena.") :
            say("Search unavailable. Press Find to retry.","Utafutaji haupatikani. Bonyeza Tafuta ili ujaribu tena.");
      }
    }
    search.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); find.click(); } };
    list.onchange = () => {
      if (standalone) reset();
      detail.replaceChildren();
      const selected = rows.find(r => (r.id || r.principal_id) === list.value);
      if (selected) choose(box(detail),selected);
    };
    load();
    return list;
  }
  function proposeProduct(area,branch) {
    heading(area,branch.name+" · "+branch.code+" · "+options.currency);
    note(area,say("The owner must approve this product before it becomes available. No stock will be received.",
      "Mmiliki lazima aidhinishe bidhaa kabla haijapatikana. Hakuna bidhaa zitakazopokelewa."));
    const name=control(area,"Product name","name");
    const variant=control(area,"Variant","variant");
    const sku=control(area,"SKU","sku");
    const unit=select(area,"Unit","unit",Object.fromEntries(["EA","DOZ","G","KG","MG","ML","L","MM","CM","M","MIN","H"].map(code=>[code,code])));
    const price=amount(area,"Price per unit","price");
    const cost=amount(area,"Cost per unit","cost");
    for (const field of [price,cost]) field.pattern="[0-9]{1,14}([.][0-9]{1,4})?";
    name.maxLength=variant.maxLength=200;
    sku.maxLength=80;
    const supplier=control(area,"Supplier code","supplier-code");
    supplier.maxLength=80;
    const createSupplier=control(area,"Create a new supplier","create-supplier","checkbox",false,false);
    const supplierName=control(area,"Supplier name","supplier-name");
    const lead=control(area,"Lead time in days","lead","number");
    const terms=control(area,"Payment term in days","terms","number");
    for (const field of [lead,terms]) { field.min=0; field.max=365; }
    const warehouse=control(area,"Warehouse code","warehouse-code");
    warehouse.maxLength=64;
    const createWarehouse=control(area,"Create a new warehouse","create-warehouse","checkbox",false,false);
    const warehouseName=control(area,"Warehouse name","warehouse-name");
    supplierName.maxLength=warehouseName.maxLength=200;
    function conditional(toggle,fields) {
      toggle.onchange=()=>{
        for (const field of fields) field.disabled=field.parentElement.hidden=!toggle.checked;
      };
      toggle.onchange();
    }
    conditional(createSupplier,[supplierName,lead,terms]);
    conditional(createWarehouse,[warehouseName]);
    note(area,say("Use existing codes unless you select creation. The warehouse must belong to this branch.",
      "Tumia misimbo iliyopo isipokuwa ukichagua kuunda rekodi mpya. Ghala lazima liwe la tawi hili."));
    prepare("propose_product","Send for review",()=>({
      branch_id:branch.id,name:value(name),variant:value(variant),sku:value(sku).toUpperCase(),
      unit_code:unit.value,price:value(price),acquisition_cost:value(cost),
      supplier_code:value(supplier).toUpperCase(),warehouse_code:value(warehouse).toUpperCase(),
      ...(createSupplier.checked ? {supplier_name:value(supplierName),expected_lead_days:value(lead),payment_term_days:value(terms)} : {}),
      ...(createWarehouse.checked ? {warehouse_name:value(warehouseName)} : {})
    }));
  }

  async function existingProduct(area,sku) {
    const ticket=generation;
    try {
      const {items}=await register("sku",{search:sku});
      if (ticket!==generation || !area.isConnected || !items.length) return;
      const item=items[0];
      const detail=element("details","");
      detail.append(element("summary",say("View existing product · ","Ona bidhaa iliyopo · ")+item.sku));
      heading(detail,[item.name,item.variant,item.unit_code].join(" · "));
      note(detail,say("Product status · ","Hali ya bidhaa · ")+item.product_status);
      note(detail,say("Variant status · ","Hali ya aina · ")+item.status);
      note(detail,item.id);
      area.append(detail);
    } catch {
      if (ticket===generation && area.isConnected) note(area,say("Unable to verify this SKU. Reopen to retry.",
        "Imeshindikana kuhakiki SKU hii. Fungua tena ili ujaribu."));
    }
  }
  function productRequest(area,row) {
    heading(area,[row.name,row.variant,row.sku,row.unit_code].join(" · "));
    note(area,[row.branch,row.branch_code,row.requested_at,row.actor_id].join(" · "));
    note(area,ui("Price per unit")+" · "+options.currency+" "+row.price);
    if (row.acquisition_cost!=null) note(area,ui("Cost per unit")+" · "+options.currency+" "+row.acquisition_cost);
    note(area,[ui("Supplier code"),row.supplier_code,row.supplier_name || say("Use existing supplier","Tumia msambazaji aliyepo")].join(" · "));
    if (row.supplier_name) {
      note(area,ui("Lead time in days")+" · "+row.expected_lead_days);
      note(area,ui("Payment term in days")+" · "+row.payment_term_days);
    }
    note(area,[ui("Warehouse code"),row.warehouse_code,row.warehouse_name || say("Use existing warehouse","Tumia ghala lililopo")].join(" · "));
    if (row.decision) {
      heading(area,row.decision==="approve" ? say("Approved","Imeidhinishwa") : say("Rejected","Imekataliwa"));
      return note(area,row.reason);
    }
    if (menu.value==="my_products") return note(area,say("Awaiting owner review","Inasubiri ukaguzi wa mmiliki"));
    existingProduct(box(area),row.sku);
    const choices={"":ui("Choose…"),reject:say("Reject request","Kataa ombi")};
    if (row.eligible) choices.approve=say("Approve and activate","Idhinisha na wezesha");
    else note(area,say("The manager no longer has this assignment. Reject this request.",
      "Meneja hayupo tena kwenye tawi hili. Kataa ombi hili."));
    const decision=select(area,"Decision","decision",choices);
    const reason=control(area,"Review reason","reason");
    reason.maxLength=500;
    decision.onchange=()=>{
      reset();
      if (decision.value) prepare("review_product",choices[decision.value],()=>({
        catalogue_request_id:row.id,decision:decision.value,reason:value(reason)
      }),decision.value==="approve" ?
        "I approve this product, supplier and warehouse. The product may appear in a published shop when stocked." : undefined);
    };
  }
  function editProduct(parent,row) {
    heading(parent,row.sku+" · "+row.unit_code+" · "+options.currency);
    note(parent,say("The product name applies to all sizes. The price and cost apply to this SKU only.",
      "Jina la bidhaa linahusu ukubwa wote. Bei na gharama zinahusu SKU hii pekee."));
    const name = control(parent,"Product name","product","text",row.name);
    const variant = control(parent,"Variant","variant","text",row.variant);
    name.maxLength = variant.maxLength = 200;
    const price = amount(parent,"Price per unit","price",row.selling_price);
    const cost = amount(parent,"Acquisition cost per unit (optional)","cost",row.acquisition_cost);
    cost.required = false;
    note(parent,say("A blank cost means unknown. This does not revalue stock or change old receipts.",
      "Gharama iliyo wazi haijulikani. Hii haibadili thamani ya bidhaa zilizopo wala risiti za awali."));
    for (const field of [price,cost]) field.pattern = "[0-9]{1,14}([.][0-9]{1,4})?";
    const reason = control(parent,"Reason for change","reason");
    reason.maxLength = 500;
    prepare("catalogue_edit","Save catalogue changes",()=>({
      name:value(name),variant:value(variant),selling_price:value(price),
      acquisition_cost:value(cost)||null,reason:value(reason),variant_id:row.id,
      product_version:row.product_version,variant_version:row.variant_version,expected_revision:row.revision
    }),"I reviewed the changes. They apply immediately, including to published offers.");
  }
  const supplierName = s => s.name + " · " + s.code;
  function supplier(parent,row) {
    const code = row ? null : control(parent,"Supplier code","code");
    const name = control(parent,"Supplier name","name","text",row?.name);
    const email = control(parent,"Email (optional)","email","email",row?.email,false);
    const phone = control(parent,"Phone (optional)","phone","tel",row?.phone,false);
    const days = control(parent,"Payment terms in days","terms","number",row?.payment_term_days ?? 0);
    const lead = control(parent,"Expected lead time in days","lead","number",row?.expected_lead_days ?? 0);
    for (const n of [days,lead]) { n.min=0; n.max=365; }
    const active = row && control(parent,"Active supplier","active","checkbox",row.is_active,false);
    const enabled = control(parent,"Enable purchasing","enabled","checkbox",row?.purchasing_enabled ?? true,false);
    if (active) active.onchange = () => { if (!active.checked) enabled.checked = false; };
    prepare(menu.value,"Save supplier",() => ({
      ...(row ? {supplier_id:row.id,updated_at:row.updated_at,terms_updated:row.terms_updated,is_active:active.checked}
        : {code:value(code).toUpperCase()}),name:value(name),email:value(email),phone:value(phone),
      payment_term_days:value(days),expected_lead_days:value(lead),purchasing_enabled:enabled.checked}));
  }
  function warehouses(parent,title,id,exclude) {
    return select(parent,title,id,{"":"Choose…",...Object.fromEntries(options.warehouses.filter(w => w.id !== exclude).map(w => [w.id,w.name]))});
  }
  function draft(parent,s) {
    if (!s.is_active || !s.purchasing_enabled) return note(parent,say("Enable purchasing for this supplier first.","Ruhusu ununuzi kwa msambazaji huyu kwanza."));
    note(parent,supplierName(s) + " · " + s.payment_term_days + say(" days to pay · "," siku za kulipa · ") + s.expected_lead_days + say(" days lead time"," siku za kusubiri"));
    if (!options.warehouses.length) return note(parent,say("Add an active warehouse before drafting an order.","Ongeza ghala linalotumika kabla ya kuandaa agizo."));
    const warehouse = warehouses(parent,"Destination","warehouse");
    const date = control(parent,"Expected delivery","delivery","date");
    const lines = new Map(), basket = box(parent);
    const divisor = 10n ** BigInt(10-options.scale);
    function render() {
      confirm.checked = false;
      basket.replaceChildren();
      let total = 0n;
      for (const [id,row] of lines) {
        total += (scaled(value(row.qty),6)*scaled(value(row.price),4)+divisor/2n)/divisor;
        note(basket,row.sku + " · " + value(row.qty) + " × " + money(value(row.price)));
        button(basket,say("Remove ","Ondoa ") + row.sku,() => {
          lines.delete(id);
          render();
          variants.focus();
        });
      }
      heading(basket,say("Order total ","Jumla ya agizo ") + money(fixed(total,options.scale)));
    }
    const variants=finder(parent,"variants","Product",r => r.sku+" · "+r.name+" · "+r.variant,(part,r) => {
      const qty = amount(part,ui("Quantity")+" (" + r.unit_code + ")","quantity","1");
      const price = amount(part,"Unit cost","cost");
      qty.required = price.required = false;
      for (const field of [qty,price]) field.oninput=()=>{
        field.removeAttribute("aria-invalid");
        field.removeAttribute("aria-describedby");
        error.textContent="";
      };
      button(part,say("Add line","Ongeza mstari"),() => {
        confirm.checked=false;
        if (lines.has(r.id) || lines.size>=100) {
          error.textContent=say("Remove a duplicate or start another order after 100 lines.","Ondoa bidhaa iliyorudiwa au anza agizo jipya baada ya mistari 100.");
          return;
        }
        let field=qty;
        try {
          if (!scaled(value(qty),6)) throw new Error("number");
          field=price;
          scaled(value(price),4);
        } catch {
          error.textContent=field===qty ? say("Enter a positive quantity.","Weka kiasi zaidi ya sifuri.") :
            say("Enter a nonnegative unit cost with up to four decimal places.","Weka gharama ya kipimo isiyopungua sifuri yenye hadi desimali nne.");
          field.setAttribute("aria-invalid","true");
          field.setAttribute("aria-describedby","task-error");
          field.focus();
          return;
        }
        lines.set(r.id,{sku:r.sku,qty,price});
        error.textContent="";
        render();
        part.replaceChildren();
        variants.value="";
        variants.focus();
      });
    },{},false);
    prepare("order_create","Save draft",() => {
      if (!lines.size) throw new Error("lines");
      return {warehouse_id:warehouse.value,supplier_id:s.id,expected_delivery_date:date.value,
        lines:[...lines].map(([variant_id,r]) => ({variant_id,quantity:value(r.qty),unit_cost:value(r.price)}))};
    });
  }
  function order(parent,row) {
    heading(parent,row.supplier+" · "+row.status.replaceAll("_"," "));
    note(parent,row.warehouse+" · Expected "+row.expected_delivery_date+" · "+row.payment_term_days+" days to pay");
    guard(parent,async () => {
      const detail = await register("order_lines",{target:row.id});
      if (!parent.isConnected) return;
      for (const l of detail.items) note(parent,l.sku+" · "+l.name+" · "+decimal(l.quantity)+" × "+money(l.unit_cost)+" · Received "+decimal(l.received));
      heading(parent,"Total "+money(row.amount));
      const choices = {draft:{approve:"Approve",cancel:"Cancel order"},approved:{place:"Mark placed",cancel:"Cancel order"},
        ordered:{cancel:"Cancel order"},partially_received:{close_short:"Close without remaining goods"}}[row.status];
      if (!choices) return;
      const decision = select(parent,"Next action","decision",{"":"Choose…",...choices});
      note(parent,"Mark placed only after submitting the order to the supplier. This app sends no purchase order.");
      decision.onchange = () => {
        reset();
        if (!decision.value) return;
        const closure = ["cancel","close_short"].includes(decision.value)
          ? {expected_status:row.status,expected_received:row.received_value} : {};
        prepare("order_"+decision.value,choices[decision.value],() => ({purchase_order_id:row.id,...closure}));
      };
    });
  }
  function purchaseReturn(parent,row) {
    heading(parent,row.supplier+" · "+row.warehouse+" · "+row.lot_code);
    note(parent,"Available to return "+decimal(row.remaining)+". Record supplier credit separately under Supplier bills.");
    if (!scaled(row.remaining,6)) return;
    const qty = amount(parent,"Quantity returned","quantity");
    const reason = control(parent,"Reason","reason");
    prepare("purchase_return","Record physical return",() => ({purchase_order_id:row.purchase_order_id,
      receipt_line_id:row.id,expected_remaining:row.remaining,quantity:value(qty),reason:value(reason)}),
      "I confirm these goods have left the warehouse.");
  }

  function fixed(n,digits=6) {
    if (n<0n) return "-"+fixed(-n,digits);
    if (!digits) return String(n);
    const s = String(n).padStart(digits+1,"0");
    return s.slice(0,-digits)+"."+s.slice(-digits);
  }
  function movementDetails(area,row) {
    heading(area,row.time+" · "+row.timezone);
    note(area,say("Operation ","Operesheni ")+row.id);
    note(area,say("Operator ","Mtendaji ")+row.actor);
    note(area,say("Reason · ","Sababu · ")+(row.reason || "—"));
    for (const leg of row.legs) {
      const line=box(area);
      heading(line,leg.warehouse+" ("+leg.code+") · "+decimal(leg.quantity)+" "+leg.unit);
      note(line,[leg.type,leg.sku,leg.lot].filter(Boolean).join(" · "));
      note(line,say("Reserved change ","Badiliko la zilizotengwa ")+decimal(leg.reserved)+" "+leg.unit+
        say(" · Balance version "," · Toleo la salio ")+leg.version);
      note(line,leg.id);
    }
  }
  function branchRecord(area,row) {
    heading(area,[row.sku,row.lot_code,row.warehouse,row.destination].filter(Boolean).join(" · "));
    note(area,row.recorded_at+" · "+row.actor_id);
    note(area,row.reason);
    if (row.counted!=null) {
      heading(area,say("Expected ","Ilitarajiwa ")+decimal(row.expected_on_hand)+
        say(" · Counted "," · Iliyohesabiwa ")+decimal(row.counted)+
        say(" · Variance "," · Tofauti ")+decimal(row.variance)+" "+row.unit_code);
      if (row.decision) {
        note(area,(row.decision==="approve"?say("Approved","Imeidhinishwa"):say("Rejected","Imekataliwa"))+" · "+row.reviewer);
        note(area,row.review_reason);
      } else {
        note(area,row.stale ? say("Stock changed. Reject this count and request a recount.",
          "Idadi imebadilika. Kataa hesabu hii na uombe ihesabiwe tena.") : say("Awaiting review","Inasubiri ukaguzi"));
        if (menu.value!=="proposals") return;
        const decisions={"":ui("Choose…"),reject:say("Reject count","Kataa hesabu")};
        if (!row.stale) decisions.approve=say("Approve and post variance","Idhinisha na rekodi tofauti");
        const decision=select(area,"Decision","decision",decisions);
        const fields=box(area);
        decision.onchange=()=>{
          reset();
          fields.replaceChildren();
          if (!decision.value) return;
          const increase=decision.value==="approve" && !row.variance.startsWith("-") && scaled(row.variance,6)>0n;
          const cost=increase && amount(fields,"Cost per additional unit","cost");
          const reason=control(fields,"Review reason","reason");
          reason.maxLength=1000;
          prepare("review_count",decisions[decision.value],()=>({
            proposal_id:row.id,decision:decision.value,unit_cost:cost ? value(cost) : null,reason:value(reason)
          }));
        };
      }
    }
    for (const leg of row.legs || []) {
      heading(area,leg.warehouse+" ("+leg.code+") · "+decimal(leg.quantity)+" "+row.unit_code);
      note(area,leg.id);
    }
    if (row.operation_id) note(area,say("Operation ","Operesheni ")+row.operation_id);
  }

  function stock(parent) {
    const warehouse = warehouses(parent,"Source warehouse","warehouse");
    const part = box(parent);
    warehouse.onchange = () => {
      part.replaceChildren();
      reset();
      if (warehouse.value) finder(part,managesStock() ? "branch_stock" : "stock","Product or lot",r => [r.sku,r.name,r.lot_code].join(" · "),(area,row) => {
        heading(area,say("On hand ","Zilizopo ")+decimal(row.on_hand)+" "+row.unit_code+say(" · Reserved "," · Zilizotengwa ")+decimal(row.reserved));
        const proposal = menu.value==="propose_count";
        const transfer = ["transfer","branch_transfer"].includes(menu.value), count = proposal || menu.value==="stocktake";
        const dest = transfer && warehouses(area,"Destination warehouse","destination",warehouse.value);
        const direction = menu.value==="adjustment" && select(area,"Direction","direction",{decrease:"Decrease",increase:"Increase"});
        const qty = amount(area,count ? "Physical count including reserved units" : "Quantity","quantity");
        const preview = element("strong","");
        preview.setAttribute("role","status");
        area.append(preview);
        const cost = amount(area,"Cost per additional unit","cost");
        const reason = control(area,"Reason or count reference","reason");
        function change() {
          preview.textContent = "";
          let increase = direction?.value==="increase";
          if (count && qty.value) {
            try {
              const delta = scaled(value(qty),6)-scaled(row.on_hand,6);
              preview.textContent = say("Variance ","Tofauti ")+decimal(fixed(delta))+" "+row.unit_code;
              increase = delta>0n;
            } catch { preview.textContent=failure("number"); }
          }
          cost.disabled = cost.parentElement.hidden = proposal || !increase;
        }
        change();
        qty.oninput = qty.onchange = change;
        if (direction) direction.onchange = change;
        prepare(menu.value,proposal ? "Submit physical count" : count ? "Post verified count" : transfer ? "Transfer stock" : "Post adjustment",() => {
          const data = {warehouse_id:warehouse.value,lot_id:row.id,expected_on_hand:row.on_hand,reason:value(reason)};
          if (managesStock()) data.balance_version=row.balance_version;
          if (proposal) return {...data,counted:value(qty)};
          if (transfer) return {...data,destination_warehouse_id:dest.value,quantity:value(qty)};
          data.unit_cost = cost.disabled ? null : value(cost);
          return count ? {...data,counted:value(qty)} : {...data,direction:direction.value,quantity:value(qty)};
        },proposal ? "Submit for independent review. Stock will not change yet." : count ? "I verified the count and authorize the variance as a stock adjustment." : undefined);
      },{target:warehouse.value});
    };
  }

  function customer(parent,row) {
    if (row) {
      heading(parent,row.purchases+" purchases · Net sales "+money(row.spend));
      note(parent,"Last purchase "+(row.last_visit || "—")+" · Due "+money(row.due));
    }
    const name = control(parent,"Customer name","name","text",row?.display_name);
    const ref = control(parent,"Reference (optional)","reference","text",row?.external_reference,false);
    const enrolled = control(parent,"Loyalty member with customer consent","enrolled","checkbox",row?.enrolled,false);
    note(parent,"Clear to withdraw membership. Membership records repeat visits and carries no monetary reward or marketing consent.");
    prepare(menu.value,"Save customer",() => ({display_name:value(name),external_reference:value(ref)||null,enrolled:enrolled.checked,
      ...(row ? {customer_id:row.id,revision:row.revision} : {})}));
  }
  function branch(parent,row) {
    const name = control(parent,"Branch name","name","text",row?.name);
    const code = !row && control(parent,"Branch code","code");
    const status = row && select(parent,"Status","status",{active:"Active",inactive:"Inactive"},row.status);
    prepare(menu.value,"Save branch",() => ({name:value(name),...(row ?
      {branch_id:row.id,updated_at:row.updated_at,status:status.value} : {code:value(code).toUpperCase()})}));
  }
  function team(parent,row,branches) {
    const email = !row && control(parent,"Employee email","email","email");
    const roles = {staff:"Staff",manager:"Manager",analyst:"Analyst"};
    if (business.selectedOptions[0].dataset.role==="owner") roles.admin="Administrator";
    const role = select(parent,"Role","role",roles,row?.role_code);
    const status = row && select(parent,"Membership","status",{active:"Active",revoked:"Revoked"},row.status);
    const scope = select(parent,"Branch access","scope",{assigned:"Selected branches",all:"All branches"},row?.branch_scope);
    const assignment = box(parent);
    const checks = branches.filter(b => b.status==="active").map(b =>
      [b.id,control(assignment,b.name+" · "+b.code,"scope-"+b.id,"checkbox",row?.branch_ids.includes(b.id),false)]);
    function update() {
      scope.disabled = role.value==="admin";
      if (scope.disabled) scope.value="all";
      assignment.hidden = scope.value==="all" || status?.value==="revoked";
    }
    role.onchange = scope.onchange = update;
    if (status) status.onchange = update;
    update();
    prepare(menu.value,row ? "Update permissions" : "Send invitation",() => {
      const branch_ids = assignment.hidden ? [] : checks.filter(([,c]) => c.checked).map(([id]) => id);
      if (!assignment.hidden && !branch_ids.length) throw new Error("review");
      return {role_code:role.value,branch_scope:scope.value,branch_ids,...(row ?
        {principal_id:row.principal_id,updated_at:row.updated_at,status:status.value} : {email:value(email)})};
    },row ? "I verified this employee and their access." : "I authorize sending this employee an email invitation.");
  }
  function directory(parent,rows,title,label,render) {
    if (!rows.length) return note(parent,"No matching records.");
    const list = select(parent,title,"record",{"":"Choose…",...Object.fromEntries(rows.map(r => [r.id || r.principal_id,label(r)]))});
    const part = box(parent);
    list.onchange = () => {
      reset();
      part.replaceChildren();
      if (list.value) render(box(part),rows.find(r => (r.id || r.principal_id)===list.value));
    };
  }
  function manage(parent,mode) {
    guard(parent,async () => {
      if (mode==="permissions") {
        const {items} = await register("permissions");
        for (const row of items) {
          const details = element("details","");
          details.append(element("summary",row.role_code));
          note(details,row.permissions.join(" · "));
          parent.append(details);
        }
        return;
      }
      if (mode==="invite_cancel") {
        const invitations = await pages(root()+"invitations/");
        if (!parent.isConnected) return;
        directory(parent,invitations,"Invitations",r => r.email+" · "+r.status,(part,r) => {
          note(part,r.role_code+" · Expires "+r.expires_at.slice(0,10));
          if (r.status==="pending") prepare(mode,"Cancel invitation",() => ({invitation_id:r.id}));
        });
        return;
      }
      const branches = await pages(root()+"branches/");
      if (!parent.isConnected) return;
      if (mode==="branch_edit") return directory(parent,branches,"Branch",b => b.code+" · "+b.name,branch);
      if (mode==="invite") return team(parent,null,branches);
      const rows = [];
      while (parent.isConnected) {
        const page = await register("members",{offset:rows.length});
        rows.push(...page.items);
        if (!page.has_more) break;
      }
      if (!parent.isConnected) return;
      const owner = business.selectedOptions[0].dataset.role==="owner";
      directory(parent,rows.filter(r => r.principal_id!==principal && r.role_code!=="owner" && (owner || r.role_code!=="admin")),
        "Employee",r => (r.email || r.principal_id)+" · "+r.role_code+" · "+r.status,(p,r) => team(p,r,branches));
    });
  }
  // Browser print shortcuts never include the workspace. Only expose a copy
  // while the selected document still agrees with fresh authorized reads.
  function printButton(parent,label,documentNode,verify) {
    const ticket = generation, snapshot = report, org = business.value;
    const name = business.selectedOptions[0].text;
    const print = button(parent,label,() => {
      print.disabled = true;
      error.textContent = "";
      guard(parent,async () => {
        const memberships = await api("organizations/");
        if (ticket!==generation || !documentNode.isConnected) return;
        if (!memberships.some(m=>m.organization_id===org && m.display_name===name)) throw new Error("409");
        const matches = await verify();
        if (ticket!==generation || snapshot!==report || !documentNode.isConnected ||
            !byId("retail").open || business.value!==org || document.hidden) return;
        if (!deadline || Date.now()>=deadline) return lockScreen();
        if (!matches) throw new Error("409");
        const copy = documentNode.cloneNode(true);
        copy.id = "verified-print";
        document.body.append(copy);
        try { window.print(); } finally { copy.remove(); }
      }).finally(()=>{ print.disabled = false; });
    });
    return print;
  }
  function sale(parent,row) {
    const path = root()+"sales/";
    guard(parent,async () => {
      const details = () => Promise.all(["lines","payments","returns"].map(r =>
        pages(path+r+"/?sale_id="+row.id)));
      const [lines,entries,returns] = await details();
      if (!parent.isConnected) return;
      const sum = (rows,key) => rows.reduce((n,r) => n+scaled(r[key],2),0n);
      if (sum(entries.filter(e => e.entry_type==="payment"),"amount")!==scaled(row.paid,2) ||
          sum(entries.filter(e => e.entry_type==="refund"),"amount")!==scaled(row.refunded,2) ||
          sum(returns,"credit_amount")!==scaled(row.credit,2) || sum(lines,"net_amount")!==scaled(row.amount,2)) {
        note(parent,"The invoice changed. Search again to review the latest entries.");
        return;
      }
      const statement = box(parent);
      statement.classList.add("printable");
      heading(statement,business.selectedOptions[0].text);
      heading(statement,"Commercial invoice · "+row.number);
      note(statement,[row.issued,row.customer || "Walk-in",row.external_reference,row.warehouse].filter(Boolean).join(" · "));
      const available = {}, refundable = {};
      for (const l of lines) {
        note(statement,l.product_name+" · "+l.sku+" · "+decimal(l.quantity)+" × "+money(l.unit_price)+" · Net "+money(l.net_amount));
        const left = scaled(l.quantity,6)-returns.filter(r => r.sale_line_id===l.id).reduce((n,r) => n+scaled(r.quantity,6),0n);
        if (left>0n) available[l.id] = l.sku+" · "+decimal(fixed(left))+" "+l.unit_code+" · "+l.lot_id.slice(0,8);
      }
      heading(statement,"Invoice total "+money(row.amount));
      note(statement,"Return credits "+money(row.credit)+" · Received "+money(row.paid)+" · Refunded "+money(row.refunded));
      heading(statement,"Balance due "+money(row.due)+" · Refund due "+money(row.refund));
      for (const entry of entries) {
        note(statement,[entry.entry_type,entry.method,money(entry.amount),entry.external_reference || entry.id.slice(0,8)].join(" · "));
        if (entry.entry_type!=="payment") continue;
        const left = scaled(entry.amount,2)-entries.filter(e => e.original_payment_id===entry.id).reduce((n,e) => n+scaled(e.amount,2),0n);
        if (left>0n) refundable[entry.id] = entry.method+" · "+money(fixed(left,2))+" · "+(entry.external_reference || entry.id.slice(0,8));
      }
      note(statement,"Commercial record only. No fiscal certification.");
      printButton(parent,"Print invoice",statement,async () => {
        const {items} = await register("sales",{search:row.number});
        const fresh = items.find(item=>item.id===row.id);
        // Register totals cover the search result, not the selected invoice.
        return fresh && Object.keys(row).every(k=>["total_due","total_refund"].includes(k) || fresh[k]===row[k])
          && JSON.stringify(await details())===JSON.stringify([lines,entries,returns]);
      });
      fiscalPreview(parent,row.id);
      const choices = {"":"Review only"};
      if (scaled(row.due,2)) choices.payment="Record payment";
      if (Object.keys(available).length) choices.return="Return goods";
      if (scaled(row.refund,2) && Object.keys(refundable).length) choices.refund="Record refund";
      const type = select(parent,"Invoice action","invoice-action",choices);
      const fields = box(parent);
      type.onchange = () => {
        reset();
        fields.replaceChildren();
        if (!type.value) return;
        const data = {sale_id:row.id,paid:row.paid,credit:row.credit,refunded:row.refunded};
        if (type.value==="return") {
          const line = select(fields,"Returnable item","line",available);
          const qty = amount(fields,"Quantity","quantity");
          const restock = control(fields,"Return to sellable stock","restock","checkbox",false,false);
          const reason = control(fields,"Reason","reason");
          return prepare("customer_return","Record return",() => ({...data,sale_line_id:line.value,
            quantity:value(qty),restock:restock.checked,reason:value(reason)}));
        }
        const refund = type.value==="refund";
        const original = refund && select(fields,"Original payment","original",refundable);
        const method = !refund && select(fields,"Method","method",{cash:"Cash",mobile_money:"Mobile money",bank_transfer:"Bank transfer",card:"Card"});
        const sum = amount(fields,refund ? "Refund amount" : "Amount received","amount");
        const ref = control(fields,"Verified reference (required for electronic funds)","reference","text","",false);
        const reason = refund && control(fields,"Refund reason","reason");
        const update = () => {
          ref.value="";
          ref.required = (refund ? entries.find(e => e.id===original.value).method : method.value)!=="cash";
        };
        (original || method).onchange = update;
        update();
        prepare("customer_"+type.value,choices[type.value],() => ({...data,amount:value(sum),external_reference:value(ref)||null,
          ...(refund ? {original_payment_id:original.value,reason:value(reason)} : {method:method.value})}),
          "I verified the funds and reference independently. This records the transaction only.");
      };
    });
  }

  function reports(parent,mode) {
    if (mode==="journals") {
      const list = box(parent);
      let offset=0;
      const more = button(parent,"More entries",load);
      function load() {
        more.hidden=true;
        guard(parent,async () => {
          const rows = await api(root()+"accounting/journals/?limit=25&offset="+offset);
          if (!parent.isConnected) return;
          if (!rows.length) note(list,"No more journal entries.");
          for (const row of rows) {
            const details = element("details","");
            details.append(element("summary",row.posting_date+" · "+row.reference));
            note(details,row.source+" · "+row.id.slice(0,8));
            for (const l of row.lines) note(details,l.code+" · Debit "+money(l.debit)+" · Credit "+money(l.credit));
            list.append(details);
          }
          offset+=rows.length;
          more.hidden=rows.length<25;
        });
      }
      load();
      return;
    }
    const today = report.date;
    const from = control(parent,"From","from","date",today.slice(0,4)+"-01-01");
    const through = control(parent,"Through","through","date",today);
    const run = button(parent,"Show report",render);
    const result = box(parent);
    let sequence=0;
    const printArea = box(parent);
    function invalidate() { sequence++; result.replaceChildren(); printArea.replaceChildren(); }
    from.oninput = through.oninput = invalidate;
    function render() {
      invalidate();
      const ticket = sequence;
      error.textContent="";
      if (!from.value || !through.value || from.value>through.value) {
        error.textContent="Choose a valid date range.";
        return;
      }
      run.disabled=true;
      guard(parent,async () => {
        const range = {from_day:from.value,through_day:through.value};
        const {items} = await register("statements",range);
        if (!parent.isConnected || ticket!==sequence) return;
        if (!items.length) return note(result,"No accounting books enabled. An owner must choose a cutover first.");
        result.classList.add("printable");
        heading(result,business.selectedOptions[0].text+" · "+activities.reports[mode]);
        note(result,from.value+" to "+through.value+" · Posted entries only, starting at accounting cutover.");
        const totals={asset:0n,liability:0n,equity:0n,revenue:0n,expense:0n};
        let debit=0n,credit=0n,earnings=0n;
        for (const r of items) {
          const d=scaled(r.debit,6), c=scaled(r.credit,6);
          const end=scaledSigned(r.balance);
          debit+=d;
          credit+=c;
          if (mode==="trial") note(result,r.code+" · "+r.name+" · Dr "+money(r.debit)+" · Cr "+money(r.credit));
          if (["revenue","expense"].includes(r.classification)) {
            earnings-=end;
            totals[r.classification]+=r.classification==="revenue" ? c-d : d-c;
          } else totals[r.classification]+=r.classification==="asset" ? end : -end;
        }
        const amount = n => money(fixed(n));
        if (mode==="cash") {
          let receipts=0n,disbursements=0n,closing=0n;
          for (const r of items.filter(r => ["CASH","MOBILE","BANK","CARD"].includes(r.code))) {
            const inflow=scaled(r.debit,6),outflow=scaled(r.credit,6),end=scaledSigned(r.balance);
            receipts+=inflow;
            disbursements+=outflow;
            closing+=end;
            heading(result,r.name+" · "+amount(end));
            note(result,"Opening "+amount(end-inflow+outflow)+" · In "+amount(inflow)+" · Out "+amount(outflow));
          }
          heading(result,"Net movement "+amount(receipts-disbursements)+" · Closing "+amount(closing));
          note(result,"Includes card clearing. Reconcile each account against its provider statement.");
        } else if (mode==="trial") {
          heading(result,"Period debits "+amount(debit)+" · Credits "+amount(credit));
        } else {
          heading(result,"Income statement");
          note(result,"Revenue "+amount(totals.revenue)+" · Expenses "+amount(totals.expense));
          heading(result,"Net income "+amount(totals.revenue-totals.expense));
          heading(result,"Balance sheet · "+through.value);
          note(result,"Assets "+amount(totals.asset)+" · Liabilities "+amount(totals.liability));
          note(result,"Posted equity "+amount(totals.equity)+" · Cumulative earnings "+amount(earnings));
          heading(result,"Total equity "+amount(totals.equity+earnings));
          for (const r of items.filter(r => ["AR","AP","INVENTORY","CASH","BANK","MOBILE","CARD"].includes(r.code))) {
            note(result,r.name+" · "+money(r.code==="AP" ? fixed(-scaledSigned(r.balance)) : r.balance));
          }
        }
        heading(result,debit===credit && totals.asset===totals.liability+totals.equity+earnings
          ? "Ledger balances agree" : "Discrepancy · Pause posting and reconcile the journal");
        printButton(printArea,"Print report",result,async () => {
          const fresh = await register("statements",range);
          return ticket===sequence && JSON.stringify(fresh.items)===JSON.stringify(items);
        });
      }).finally(() => { run.disabled=false; });
    }
    render();
  }
  function scaledSigned(text) {
    return (text.startsWith("-") ? -1n : 1n)*scaled(text.replace(/^-/,""),6);
  }
  function shopLink(area,slug,code) {
    const link=element("a",location.origin+"/store/"+slug+"/"+(code ? "?campaign="+encodeURIComponent(code) : ""));
    link.href=link.textContent;
    link.target="_blank";
    link.rel="noopener noreferrer";
    area.append(link);
  }
  function publication(area,cfg) {
    heading(area,cfg.published ? "Live storefront" : "Private · store offline");
    if (cfg.published) shopLink(area,cfg.slug);
    if (business.selectedOptions[0].dataset.role!=="owner") return note(area,"Only the owner can change publication.");
    const warehouse=warehouses(area,"Stock source","warehouse");
    if (cfg.warehouse_id) warehouse.value=cfg.warehouse_id;
    if (cfg.warehouse_id && !warehouse.value) warehouse.add(new Option("Inactive · unpublish or change",cfg.warehouse_id,true,true));
    const intro=control(area,"Store introduction and pickup instructions","intro","text",cfg.introduction,false);
    intro.maxLength=300;
    const delivery=control(area,"Allow delivery at the displayed total","delivery","checkbox",cfg.delivery,false);
    const published=control(area,"Publish this store","publish","checkbox",cfg.published,false);
    prepare("shop/publish","Save storefront",()=>({revision:cfg.revision,warehouse_id:value(warehouse),
      introduction:value(intro),delivery:delivery.checked,published:published.checked}),
      "I understand that publishing lists all eligible products and prices from this warehouse, including future additions.");
  }
  function campaign(area,cfg,row) {
    if (row.code) {
      shopLink(area,cfg.slug,row.code);
      heading(area,row.views+" views · "+row.carts+" carts · "+row.orders+" accepted orders");
      note(area,"Opt-in only. Views and carts count once per page visit. Repeat orders can count separately.");
      note(area,"Net sales "+money(row.revenue)+" · Gross profit "+money(row.profit)+" · Spend "+money(row.spend));
    }
    const mode=select(area,"Activity","campaign-action",row.code ? {edit:"Edit campaign",spend:"Log new spend"} : {edit:"Create campaign"});
    const part=box(area);
    mode.onchange=()=>{
      part.replaceChildren();
      if (mode.value==="spend") {
        const cost=amount(part,"Additional spend","spend");
        return prepare("shop/spend","Log spend",()=>({code:row.code,amount:value(cost)}),
          "This is new marketing spend for analytics only.");
      }
      const code=control(part,"Campaign code · A–Z, 0–9, dash or underscore","code","text",row.code);
      code.readOnly=!!row.code;
      code.pattern="[A-Z0-9_\\-]{1,32}";
      const title=control(part,"Title","campaign-title","text",row.title);
      title.maxLength=120;
      const active=control(part,"Enable tracking for consenting visitors","active","checkbox",row.active,false);
      prepare("shop/campaign","Save campaign",()=>({code:value(code),title:value(title),active:active.checked,revision:row.revision || 0}));
    };
    mode.onchange();
  }
  function settlementBatch(area) {
    heading(area,"Match a verified statement");
    note(area,"Paste up to 100 rows without a header or quotes. Use mobile_money or bank_transfer and YYYY-MM-DD.");
    const label=element("label","Order UUID, method, reference, currency, gross, fee, net, date");
    const rows=element("textarea","");
    rows.rows=6;
    rows.required=true;
    rows.id="op-statement";
    label.append(rows);
    area.append(label);
    const fields=["order_id","method","reference","currency","gross","fee","net","settled_on"];
    prepare("shop/settlements","Match payments",()=>({entries:value(rows).split(/\r?\n/).map(line=>{
      const cells=line.split(",");
      if (cells.length!==fields.length) throw new Error("review");
      return Object.fromEntries(fields.map((field,i)=>[field,cells[i].trim()]));
    })}),"I checked the source statement. Matches are final and do not post fees to the ledger.");
  }
  function fiscalPreview(area,sale_id) {
    const section=element("details","");
    section.append(element("summary","TRA preparation · VAT workpaper"));
    area.append(section);
    const part=box(section);
    section.ontoggle=()=>{
      if (!section.open || part.childElementCount) return;
      const request=data=>api(root()+"retail/shop/fiscal-preview/",{sale_id,...data});
      guard(part,async()=>{
        const draft=await request({});
        if (!part.isConnected) return;
        heading(part,draft.receipt+" · "+draft.sale_date+" · "+money(draft.total));
        note(part,"Draft only. Confirm registration, legal name, dates and buyer requirements. Nothing here is stored or issued to TRA.");
        if (draft.fiscal_reference) note(part,"Reference · "+draft.fiscal_reference);
        const fields={};
        for (const [key,label] of Object.entries({seller_name:"Seller legal name",seller_tin:"Seller TIN",seller_vrn:"Seller VRN",
          buyer_name:"Buyer legal name",buyer_address:"Buyer address",buyer_tin:"Buyer TIN",buyer_vrn:"Buyer VRN"})) {
          fields[key]=control(part,label,key,"text","",false);
        }
        const required=control(part,"Buyer particulars required","buyer-required","checkbox",true,false);
        const lines=draft.lines.map(row=>{
          note(part,row.sku+" · "+row.description+" · "+money(row.total));
          return {line:row.line,category:control(part,"Tax category","cat-"+row.line,"text","",false),
            tax:control(part,"Included VAT","vat-"+row.line,"text","",false)};
        });
        const status=element("small","");
        status.role="status";
        let sequence=0;
        part.oninput=()=>{sequence++;status.textContent="";};
        button(part,"Check draft",()=>guard(part,async()=>{
          const seq=++sequence;
          status.textContent="";
          const data=Object.fromEntries(Object.entries(fields).filter(([,n])=>value(n)).map(([k,n])=>[k,value(n)]));
          data.buyer_required=required.checked;
          data.taxes=lines.map(r=>({line:r.line,category:value(r.category),included_vat:value(r.tax)}));
          const reviewed=await request(data);
          if (seq!==sequence) return;
          status.textContent="Net "+money(reviewed.exclusive)+" · VAT "+money(reviewed.included_vat)+
            (reviewed.review.length ? " · Check "+reviewed.review.join(", ") : " · Arithmetic checked. Verify externally before issue.");
        }));
        part.append(status);
      });
    };
  }
  function watchPayments(area,rows,cfg) {
    note(area,"Provider status and statement matches are separate. Review returned funds before shipping. No transfer is initiated.");
    if (!cfg.billpay) note(area,"Live status checks are disabled for this organization.");
    const active=rows.filter(r=>!["credited","REFUNDED","REVERSED"].includes(r.provider_status));
    const state=element("small","");
    state.role="status";
    if (cfg.billpay && active.length) {
      const path=root()+"retail/shop/sync/";
      const run=button(area,"Check "+active.length+" collections on this page",async()=>{
        run.disabled=true;
        let count=0;
        for (const row of active) {
          if (!area.isConnected || path!==root()+"retail/shop/sync/") return;
          state.textContent="Checking "+(++count)+" of "+active.length;
          try {
            const result=await api(path,{order_id:row.id,confirmed:true},crypto.randomUUID());
            row.failed=false;
            row.provider_status=result.provider_status;
          } catch { row.failed=true; }
        }
        if (!area.isConnected) return;
        reset();
        area.replaceChildren();
        watchPayments(area,rows,cfg);
      });
      area.append(state);
    }
    directory(area,rows,"Collection",r=>[r.receipt,r.failed ? "Check failed" : r.provider_status || "Unchecked",money(r.total)].join(" · "),(part,row)=>{
      note(part,row.id+" · "+row.receipt+" · "+(row.provider_status || "No verified update"));
      if (row.failed) note(part,"Check provider evidence before continuing. Reopen this activity and retry.");
      if (["REVERSED","REFUNDED"].includes(row.provider_status)) {
        note(part,"Provider returned funds. Stop handover. Verify physical returns and existing refunds in Customer invoices.");
        if (business.selectedOptions[0].dataset.role==="owner" && scaled(row.refund_due,2)===scaled(row.total,2)) {
          prepare("shop/reverse","Record verified reversal",()=>({order_id:row.id}),
            "I verified the full return and provider reversal. This records the refund once without sending money.");
        }
      }
    });
  }
  function onlineOrder(area,cfg,row) {
    const order_id=row.id;
    heading(area,row.state+" · "+money(row.total)+" · "+row.warehouse);
    note(area,order_id+" · "+new Date(row.created_at).toLocaleString());
    note(area,row.buyer+" · "+row.phone+" · "+(row.address || "Pickup"));
    for (const line of row.items) note(area,line.sku+" · "+line.name+" · "+decimal(line.quantity)+" × "+money(line.unit_price));
    if (row.receipt) {
      heading(area,row.receipt+" · Due "+money(row.due)+" · Return credit "+money(row.credit));
      note(area,"Use Customer invoices for manual receipts, returns and refunds. Issue any required fiscal document externally.");
      if (row.fiscal_reference) note(area,"Fiscal reference · "+row.fiscal_reference);
      if (row.bill_number) note(area,"BillPay · "+row.bill_number);
      for (const p of row.payments) note(area,[p.method,p.reference,money(p.amount),
        p.date ? p.date+" · Net "+money(p.net)+" · Fee "+money(p.fee) : p.method==="cash" ? "" : "Unmatched"].filter(Boolean).join(" · "));
    }
    const moves={requested:{accepted:"Accept and record sale",cancelled:"Decline request"},accepted:{ready:"Mark packed and ready"},
      ready:row.address ? {dispatched:"Dispatch delivery"} : {fulfilled:"Confirm pickup"},dispatched:{fulfilled:"Confirm delivery"}};
    if (row.provider_status) note(area,"Provider · "+row.provider_status);
    const stop=["REVERSED","REFUNDED","credited"].includes(row.provider_status);
    if (stop) note(area,"Funds returned. Do not release goods.");
    const choices=stop ? {} : {...moves[row.state]};
    if (choices.fulfilled && scaled(row.due,2)>0n) {
      delete choices.fulfilled;
      note(area,"Collect the outstanding balance before confirming handover.");
    }
    if (row.sale_id && !row.fiscal_reference) choices.fiscal="Record external fiscal reference";
    if (cfg.billpay && row.currency==="TZS" && row.sale_id && scaled(row.due,2)===scaled(row.total,2)) {
      if (row.bill_number) choices.collect="Verify BillPay payment";
      else choices.bill="Request ClickPesa BillPay number";
    }
    if (!Object.keys(choices).length) return;
    const mode=select(area,"Next action","next",{"":"Choose…",...choices});
    const part=box(area);
    mode.onchange=()=>{
      reset();
      part.replaceChildren();
      const state=mode.value,label=choices[state];
      if (!state) return;
      if (state==="fiscal") {
        const ref=control(part,"Reference on the issued fiscal document","fiscal");
        return prepare("shop/fiscal",label,()=>({order_id,reference:value(ref)}),"I verified the external receipt. This reference can be recorded once.");
      }
      if (state==="bill") return prepare("shop/bill",label,()=>({order_id}),"I authorize creating a live control number for the full balance.");
      if (state==="collect") {
        const method=select(part,"Channel on provider statement","channel",{"":"Choose…",mobile_money:"Mobile money",bank_transfer:"Bank transfer"});
        const payment=control(part,"Payment reference","payment");
        return prepare("shop/collect",label,()=>({order_id,method:method.value,payment:value(payment)}),
          "I verified the channel. A successful provider lookup records the full payment.");
      }
      prepare("shop/fulfil",label,()=>({order_id,state}),state==="accepted"
        ? "I confirmed the order with the buyer. Accepting completes a sale, deducts stock and creates a receivable."
        : "I verified this order and its next status.");
    };
  }
  function storefront(area,mode,offset=0) {
    const read=query=>api(root()+"retail/shop/review/",query);
    guard(area,async()=>{
      const cfg=await read({section:"settings"});
      if (!area.isConnected) return;
      if (mode==="settings") return publication(area,cfg);
      if (mode==="settlements") return settlementBatch(area);
      if (mode==="campaigns" && !cfg.revision) return note(area,"Save store settings first. The store can stay offline.");
      const {items,has_more}=await read({section:mode,offset});
      if (!area.isConnected) return;
      function page(start) {
        reset();
        area.replaceChildren();
        storefront(box(area),mode,start);
      }
      if (offset) button(area,"Previous page",()=>page(offset-50));
      if (has_more) button(area,"Next page",()=>page(offset+50));
      if (mode==="watch") return watchPayments(box(area),items,cfg);
      if (mode==="campaigns") {
        const rows=[{id:"+",title:"Create campaign"},...items.map(r=>({...r,id:r.code}))];
        return directory(area,rows,"Campaign",r=>r.title+(r.code ? " · "+r.code+(r.active ? "" : " · Paused") : ""),
          (part,r)=>campaign(part,cfg,r));
      }
      directory(area,items,"Order",r=>[r.state,r.buyer,r.id.slice(0,8),money(r.total)].join(" · "),
        (part,r)=>onlineOrder(part,cfg,r));
    });
  }
  function changeActivity() {
    generation++;
    reset();
    content.replaceChildren();
    const part = box(content), mode = menu.value;
    if (Object.hasOwn(activities.online,mode)) return storefront(part,mode==="online_orders" ? "orders" : mode);
    switch (mode) {
      case "propose_product": return finder(part,"catalogue_branches","Branch",r=>r.name+" · "+r.code,proposeProduct);
      case "my_products": case "product_requests": return finder(part,mode,"Product request",
        r=>[r.sku,r.name,r.branch,r.decision ? say("Reviewed","Imekaguliwa") : say("Pending","Inasubiri")].join(" · "),productRequest);
      case "catalogue_edit": return finder(part,"catalogue","Product",r =>
        [r.sku,r.name,r.variant].join(" · "),editProduct);
      case "supplier_create": return supplier(part);
      case "supplier_edit": return finder(part,"suppliers","Supplier",supplierName,supplier);
      case "order_create": return finder(part,"suppliers","Supplier",supplierName,draft);
      case "orders": return finder(part,"orders","Order",r => [r.supplier,r.status,r.id.slice(0,8)].join(" · "),order);
      case "purchase_return": return finder(part,"deliveries","Delivery",r => [r.delivery_reference,r.sku,r.supplier,r.lot_code].join(" · "),purchaseReturn);
      case "customer_create": return customer(part);
      case "customer_edit": return finder(part,"customers","Customer",r => [r.display_name,r.external_reference || r.id.slice(0,8),r.enrolled ? "Member" : "Guest"].join(" · "),customer);
      case "movements": return finder(part,"movements","Movement",r =>
        [r.time,r.type,r.legs[0].sku,r.legs.map(leg=>leg.code).join(" → ")].join(" · "),movementDetails);
      case "counts": return finder(part,"counts","Count",r => [r.counted_at.slice(0,10),r.warehouse,r.sku,r.lot_code].join(" · "),(area,r) => {
        heading(area,"Counted "+decimal(r.counted)+" · Variance "+decimal(r.variance));
        if (!r.operation_id) return note(area,say("No movement · Operator ","Hakuna mabadiliko · Mtendaji ")+r.actor_id);
        const details=box(area);
        guard(details,async()=>{
          const result=await register("movements",{search:r.operation_id});
          if (!details.isConnected) return;
          const row=result.items.find(item=>item.id===r.operation_id);
          if (row) movementDetails(details,row);
          else note(details,say("Movement unavailable.","Taarifa ya mabadiliko haipatikani."));
        });
      });
      case "proposals": case "branch_history": return finder(part,mode,"Stock record",r =>
        [r.recorded_at.slice(0,10),r.warehouse,r.sku,r.lot_code,r.destination || (r.decision ?
          say("Reviewed","Imekaguliwa") : say("Pending","Inasubiri"))].join(" · "),branchRecord);
      case "propose_count": case "branch_transfer":
      case "stocktake": case "adjustment": case "transfer": return stock(part);
      case "branch_create": return branch(part);
      case "invite": case "invite_cancel": case "member_edit": case "branch_edit": case "permissions": return manage(part,mode);
      case "sales": case "receivables": case "refunds": return finder(part,mode,"Invoice",r => r.number+" · "+(r.customer || "Walk-in")+" · "+money(r.amount),sale);
      default: return reports(part,mode);
    }
  }
  function open(group,config,sku="") {
    purchaseSku=group==="purchasing" ? sku : "";
    options=config;
    if (group==="inventory" && managesStock()) group="branch";
    menu.replaceChildren(...Object.entries(activities[group])
      .filter(([id])=>id!=="product_requests" || business.selectedOptions[0]?.dataset.role==="owner").map(([id,name]) => new Option(ui(name),id)));
    if (purchaseSku) menu.value="order_create";
    changeActivity();
  }
  menu.onchange = changeActivity;
  content.oninput = content.onchange = () => { confirm.checked=false; };
  return {open,clear,command,success,failure,existingProduct};
}
