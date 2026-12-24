"use strict";

const assert=require("node:assert/strict");
const axe=require("axe-core");

async function audit(page,screen) {
  if (!(await page.evaluate(()=>Boolean(window.axe)))) await page.evaluate(axe.source);
  const result=await page.evaluate(async ()=>{
    const report=await window.axe.run(document,{
      runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]},
      resultTypes:["violations","incomplete"]
    });
    return {
      violations:report.violations.map(v=>[v.id,v.nodes.map(n=>n.target)]),
      review:report.incomplete.map(v=>[v.id,v.nodes.map(n=>n.target)]),
      passed:report.passes.length
    };
  });
  console.log("Accessibility",screen,JSON.stringify(result));
  if (screen==="workspace") {
    // Also measure solid foregrounds in the horizontally scrolling table.
    // axe may report these as incomplete when outside the viewport.
    const ratios=await page.evaluate(()=>{
      const rgb=color=>{
        const match=/^rgb\((\d+), (\d+), (\d+)\)$/.exec(color);
        if (!match) throw Error("Expected opaque sRGB");
        const [r,g,b]=match.slice(1).map(x=>x/255).map(x=>x<=0.04045 ? x/12.92 : ((x+0.055)/1.055)**2.4);
        return .2126*r+.7152*g+.0722*b;
      };
      return [...document.querySelectorAll("#explain-profit > strong,#grid th,#grid td")].map(node=>{
        const ink=rgb(getComputedStyle(node).color);
        for (let parent=node;parent;parent=parent.parentElement) {
          const style=getComputedStyle(parent);
          if (style.backgroundImage!=="none" || style.opacity!=="1") throw Error("Layer requires manual review");
          if (style.backgroundColor==="rgba(0, 0, 0, 0)") continue;
          const bg=rgb(style.backgroundColor);
          return (Math.max(ink,bg)+0.05)/(Math.min(ink,bg)+0.05);
        }
        throw Error("Missing background");
      });
    });
    assert.ok(ratios.length>=11 && Math.min(...ratios)>=4.5,"Workspace text contrast");
    console.log("Workspace minimum solid text contrast",Math.min(...ratios).toFixed(2));
  }
  assert.ok(result.passed>0,screen);
  assert.deepEqual(result.violations,[],screen);
}

async function enlarged(page,root) {
  // Double root text size on top of a narrow viewport. Native browser zoom
  // and assistive technology still need independent device review.
  const metrics=await page.evaluate(selector=>{
    const {documentElement:html}=document;
    const original=html.style.fontSize;
    try {
      html.style.fontSize="200%";
      const panel=document.querySelector(selector);
      const visible=[...panel.querySelectorAll("input,button,select,textarea")].filter(n=>n.getClientRects().length);
      return {
        size:parseFloat(getComputedStyle(html).fontSize),
        overflow:Math.max(html.scrollWidth-html.clientWidth,panel.scrollWidth-panel.clientWidth),
        clipped:visible.filter(n=>{
          const box=n.getBoundingClientRect();
          return !n.closest("#grid") && (box.width<20 || box.x<0 || box.right>innerWidth+1);
        }).map(n=>n.id||n.name||n.tagName),
        moving:document.getAnimations().filter(a=>a.playState==="running").length
      };
    } finally {html.style.fontSize=original;}
  },root);
  assert.ok(metrics.size>=32,root);
  assert.deepEqual(metrics.clipped,[],root);
  assert.ok(metrics.overflow<=1,root+" overflow "+metrics.overflow);
  assert.equal(metrics.moving,0,root);
}

module.exports={audit,enlarged};
