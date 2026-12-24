"use strict";

// This isolated fixture has no commerce actions or external links.
const params=new URLSearchParams(location.search);
const sw=params.get("lang")==="sw";
const text=(en,ki)=>sw ? ki : en;
const el=id=>document.getElementById(id);
const node=(tag,label)=>{const n=document.createElement(tag);n.textContent=label;return n;};
document.documentElement.lang=sw?"sw":"en";
el("fixture").textContent=text("Local rehearsal · Synthetic shop","Jaribio la ndani · Duka la majaribio");
el("market").textContent=text("Foot length guide · US men · English","Mwongozo wa urefu wa mguu · Wanaume Marekani · Kiswahili");
const messages={
  awaiting_review:text("Waiting for the store to review this row.","Tunangoja duka likague kipimo hiki."),
  clarify_measurement:text("Is this a foot or garment measurement? Check the unit.","Hiki ni kipimo cha mguu au vazi? Hakiki kipimo."),
  missing_width:text("The guide lists length only. I can’t confirm width.","Mwongozo una urefu tu. Siwezi kuthibitisha upana."),
  guide_unavailable:text("No current guide. Ask the store.","Hakuna mwongozo wa sasa. Uliza duka."),
  unavailable:text("No current offer for this model.","Hakuna bidhaa hii inayopatikana sasa."),
  withdrawn:text("This answer was withdrawn. Ask the store.","Jibu hili limeondolewa. Uliza duka."),
  review:text("Review required","Ukaguzi unahitajika"),
  answer:text("Store-reviewed guide row","Kipimo kilichokaguliwa na duka")
};
const describe=reason=>messages[reason]||text("Fit is uncertain. Ask the store.","Ukubwa hauna uhakika. Uliza duka.");
async function post(path,data) {
  const options={credentials:"same-origin",mode:"same-origin",cache:"no-store",signal:AbortSignal.timeout(12000)};
  const csrf=await (await fetch("/api/v1/auth/csrf/",options)).json();
  const response=await fetch(path+"/",{...options,method:"POST",body:JSON.stringify(data),
    headers:{"Content-Type":"application/json","X-CSRFToken":csrf.csrf_token}});
  if (!response.ok) throw Error("request");
  return response.json();
}
function citation(parent,source,expand) {
  const row=node("details","");
  row.open=expand;
  row.append(node("summary",text("Guide source","Chanzo cha mwongozo")),
    node("p",source.model+" · "+source.system+" "+source.size+" · "+source.low+"–"+source.high+" "+source.unit),
    node("small",text("Revision ","Toleo ")+source.revision+" · "+text("Row ","Mstari ")+source.row));
  parent.append(row);
  return row;
}
function shopper() {
  el("product").hidden=false;
  const panel=el("panel"), status=el("status"), answer=el("answer");
  const ask=el("ask"), transfer=el("transfer"), check=el("check");
  el("open").textContent=text("Check fit","Kagua ukubwa");
  el("title").textContent=text("Trail 1 · US men","Trail 1 · Wanaume Marekani");
  el("subject-label").textContent=text("What did you measure?","Umepima nini?");
  el("length-label").textContent=text("Length","Urefu");
  el("unit-label").textContent=text("Unit","Kipimo");
  el("width-label").textContent=text("I also need width guidance","Nahitaji pia maelezo ya upana");
  el("permission").textContent=text("Share this model and question category with the local review desk.","Tuma aina ya bidhaa na mada ya swali kwa dawati la majaribio.");
  el("close").textContent=text("Close","Funga");
  el("submit").textContent=text("Check guide","Kagua mwongozo");
  el("send").textContent=text("Ask the store","Uliza duka");
  el("support").textContent=text("Need help? Visit the Hill Store service desk (simulation).","Unahitaji msaada? Tembelea dawati la Hill Store (jaribio).");
  check.textContent=text("Check again","Kagua tena");
  const choose=text("Choose…","Chagua…");
  for (const [value,label] of [["",choose],["foot",text("Foot","Mguu")],["garment",text("Garment","Vazi")]]) el("subject").add(new Option(label,value));
  for (const unit of ["","cm","mm","in"]) el("unit").add(new Option(unit||choose,unit));
  let ticket,sequence=0;
  function clear() {
    sequence++;
    ticket=null;
    answer.replaceChildren();
    status.textContent="";
    transfer.hidden=check.hidden=true;
    transfer.reset();
    el("send").disabled=false;
  }
  ask.oninput=clear;
  el("open").onclick=()=>panel.showModal();
  el("close").onclick=()=>panel.close();
  panel.onclose=()=>{clear();ask.reset();el("open").focus();};
  async function run(action,extra={},expand=false) {
    const id=++sequence;
    const current=()=>panel.open && id===sequence;
    answer.replaceChildren();
    status.textContent=text("Checking…","Tunakagua…");
    el("send").disabled=true;
    const timer=setTimeout(()=>{
      if (current()) status.textContent=text("Still waiting. Use the service desk below if needed.","Bado tunasubiri. Ukihitaji msaada tumia dawati hapa chini.");
    },8000);
    try {
      const result=await post("question",{action,ticket,...extra});
      if (!current()) return;
      status.textContent=describe(result.reason);
      if (result.reason==="answer" && result.source) {
        const s=result.source;
        answer.append(node("strong",s.model+" · "+s.system+" "+s.size+" · "+s.low+"–"+s.high+" "+s.unit));
        const link=node("a",text("Open current guide row","Fungua kipimo cha sasa"));
        link.href="#guide-row";
        link.onclick=e=>{e.preventDefault();run("check",{},true);};
        answer.append(link);
        const details=citation(answer,s,expand);
        details.id="guide-row";
        if (expand) details.querySelector("summary").focus();
      }
      check.hidden=false;
      transfer.hidden=Boolean(result.receipt);
      if (result.receipt) status.textContent=text("Accepted by the local desk · ","Imepokelewa na dawati la majaribio · ")+result.receipt;
      if (action==="handoff") check.focus();
    } catch {
      if (!current()) return;
      status.textContent=text("No confirmation. Retry or use the service desk.","Hakuna uthibitisho. Jaribu tena au tumia dawati la huduma.");
    } finally {
      clearTimeout(timer);
      if (current()) el("send").disabled=false;
    }
  }
  ask.onsubmit=e=>{
    e.preventDefault();
    clear();
    ticket=crypto.randomUUID();
    run("ask",{model:"Trail 1",subject:el("subject").value,length:el("length").value||null,unit:el("unit").value,width:el("width").checked});
  };
  check.onclick=()=>run("check");
  transfer.onsubmit=e=>{
    e.preventDefault();
    if (ticket && el("consent").checked && !el("send").disabled) run("handoff",{consent:true});
  };
}
function staff() {
  el("reviewer").hidden=false;
  const refresh=el("refresh"),cases=el("cases"),updates=el("updates");
  refresh.textContent=text("Review cases","Kagua maswali");
  async function load(data) {
    cases.replaceChildren();
    refresh.disabled=true;
    updates.textContent=text("Checking…","Tunakagua…");
    try {
      if (data) await post("review",data);
      const {items}=await post("review",{action:"list"});
      updates.textContent=text("Cases · ","Maswali · ")+items.length;
      for (const item of items) {
        const group=node("section","");
        group.append(node("h2",describe(item.reason)),node("small",item.id));
        if (item.source) citation(group,item.source,true);
        function action(name,label) {
          const button=node("button",label);
          button.dataset.action=name;
          button.onclick=()=>load({id:item.id,revision:item.revision,action:name,row:item.source?.row});
          group.append(button);
        }
        if (item.source && !item.approved) action("approve",text("Approve this row","Idhinisha kipimo hiki"));
        if (item.approved) action("withdraw_answer",text("Withdraw answer","Ondoa jibu"));
        if (item.guide_active) action("withdraw_guide",text("Withdraw guide","Ondoa mwongozo"));
        if (item.receipt) {
          group.append(node("p",item.receipt));
          if (!item.assigned) action("assign",text("Take case","Chukua swali"));
          else group.append(node("strong",text("Assigned to me","Nimechukua swali")));
        }
        cases.append(group);
      }
    } catch { updates.textContent=text("Review unavailable. Reload cases.","Ukaguzi haupatikani. Pakia maswali tena."); }
    finally {refresh.disabled=false;if (data) refresh.focus();}
  }
  refresh.onclick=()=>load();
}
if (params.has("review")) staff(); else shopper();
