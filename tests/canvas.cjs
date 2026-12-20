const {test} = require("node:test");
const assert = require("node:assert/strict");
const {chromium} = require("playwright");

test("animate, hold, seek, replay slowly and cancel a general scene", async () => {
  const browser=await chromium.launch();
  try {
    const page=await browser.newPage();
    await page.clock.install();
    await page.setContent('<main id="box"></main>');
    await page.addScriptTag({path:"server/static/talk.js"});
    await page.evaluate(()=>{
      window.slow=false;
      window.plan={title:"Orbit",items:[
        ["star","circle",180,140,24,"gold"],
        ["planet","circle",50,140,12,"mint",[[2000,240,0]]],
        ["label","text",180,210,"<Planet>","ink"]
      ]};
      window.d=sceneDiagram(plan,()=>slow);
      box.append(d.root);
    });
    const pos=()=>page.locator("circle").last().getAttribute("transform");
    const start=await pos();
    await page.evaluate(()=>d.start());
    await page.evaluate(()=>{
      let count=0;
      const timer=setInterval(()=>{
        d.update({...plan,items:[...plan.items,["tick","text",170,60,String(count),"blue"]]});
        if(++count===40)clearInterval(timer);
      },8);
    });
    await page.clock.runFor(950);
    const mid=await pos();
    assert.notEqual(start,mid);
    assert.ok(parseFloat(mid.slice(10))>100);
    await page.evaluate(()=>d.control("pause"));
    await page.clock.runFor(2200);
    assert.equal(await pos(),mid);
    await page.evaluate(()=>d.control("seek",2000));
    const end=await pos();
    assert.notEqual(end,mid);
    await page.evaluate(()=>{window.slow=true;d.control("replay")});
    await page.clock.runFor(2500);
    assert.notEqual(await pos(),end);
    await page.clock.runFor(2000);
    assert.equal(await pos(),end);
    assert.equal(await page.locator("text").first().textContent(),"<Planet>");
    await page.evaluate(()=>{d.control("replay");d.stop()});
    await page.clock.runFor(1000);
    assert.equal(await pos(),start);
  } finally {await browser.close()}
});
