const assert = require("node:assert/strict");
const {test} = require("node:test");
const {chromium} = require("playwright");

test("hands free cue, timed movements, interruption and phone layout", async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.setContent('<section id="duet" class="dbstage"></section>');
    await page.addStyleTag({path:"server/static/talk.css"});
    await page.addScriptTag({path:"server/static/mouth.js"});
    await page.clock.install();
    const mount = async (plan,language="en-US") => page.evaluate(([plan,language]) => {
      window.diagram?.stop();
      window.diagram = mouthDiagram(plan,language,()=>window.slow);
      document.querySelector("#duet").replaceChildren(diagram.root);
      diagram.start();
    },[plan,language]);
    const tongue = () => page.locator(".tongue").getAttribute("d");
    const plan = {word:"accent",ipa:"ˈæk.sɛnt",focus:"æ",view:"mouth"};
    await mount({word:"papa",ipa:"ˈpa.pa",focus:"a",focusIndex:3,view:"mouth"});
    await page.clock.runFor(1300);
    assert.deepEqual(await page.locator(".bipa span").evaluateAll(nodes=>nodes.map(n=>n.dataset.active)),
      ["false","false","false","true"]);
    await mount(plan);
    const rest = await tongue();
    await page.clock.runFor(300);
    const midway = await tongue();
    assert.notEqual(midway,rest);
    await page.clock.runFor(1000);
    const first = await tongue();
    assert.notEqual(first,midway);
    await page.clock.runFor(600);
    assert.equal(await tongue(),first);
    assert.equal(await page.locator(".bmouth button").count(),0);
    assert.equal(await page.locator(".bipa [data-active=true]").textContent(),"æ");
    await mount({...plan,frames:[{sound:"æ",ms:500,jaw:0,height:1},{sound:"ɛ",ms:500,tip:1}]});
    await page.clock.runFor(80);
    await page.evaluate(()=>diagram.stop());
    const stopped = await tongue();
    await page.clock.runFor(900);
    assert.equal(await tongue(),stopped);
    await mount({...plan,frames:[{sound:"æ",ms:500,jaw:0,height:1},{sound:"ɛ",ms:500,tip:1}]});
    await page.clock.runFor(180);
    assert.equal(await page.locator(".opening").textContent(),"Raised");
    await page.clock.runFor(600);
    assert.equal(await page.locator(".position").textContent(),"Tip up");
    await mount({...plan,view:"vowels",focus:"ɛ"});
    assert.match(await page.locator("output").textContent(),/bed/);
    await page.evaluate(()=>window.slow=true);
    await mount(plan);
    await page.clock.runFor(140);
    assert.notEqual(await tongue(),first);
    await page.clock.runFor(1300);
    assert.notEqual(await tongue(),first);
    await page.clock.runFor(1000);
    assert.equal(await tongue(),first);
    for(const width of [320,390,1100,1680]){
      await page.setViewportSize({width,height:844});
      await mount({word:"perro",ipa:"ˈpe.ro",focus:"e",view:"vowels"},"es");
      await page.clock.runFor(2200);
      assert.match(await page.locator("output").textContent(),/té/);
      assert.equal(await page.evaluate(()=>document.body.scrollWidth>innerWidth),false);
      assert.equal(await page.locator(".point").count(),5);
    }
  } finally { await browser.close(); }
});
