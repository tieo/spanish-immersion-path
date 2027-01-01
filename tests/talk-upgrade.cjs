const assert = require("node:assert/strict");
const fs = require("node:fs");
const {test} = require("node:test");
const {chromium} = require("playwright");

test("a stale Talk tab upgrades before starting one call and shows IPA during speech", async () => {
  const browser = await chromium.launch();
  try {
    for (const mode of ["upgrade", "current", "missing", "cancel"]) {
      const page = await browser.newPage({viewport: {width: 390, height: 844}});
      const errors = [];
      page.on("pageerror", e => errors.push(e.message));
      let peer;
      const messages=[];
      let offers = 0, loads = 0, started = false;
      const src = file => fs.readFileSync("server/static/" + file, "utf8");
      const bundle = src("mouth.js") + "\n" + src("talk.js");
      await page.route("https://example.org/**", async route => {
        const url = new URL(route.request().url());
        if (url.pathname === "/") return route.fulfill({contentType: "text/html", body: `
          <main id="box"></main><script>const esc=String;function report(...a){console.log(a)}</script>
          <script src="/static/talk.js?v=aaaaaaaaaaaaaaaa"></script>
          <script>window.closeCard=talkCard(box,"")</script>`});
        if (url.searchParams.has("module")) {
          loads++;
          if (mode === "cancel") await page.evaluate(() => document.querySelector("[data-action=end]").click());
          return route.fulfill({contentType: "text/javascript", body: bundle +
            "\nexport {talkCard};export const css=" + JSON.stringify(src("talk.css"))});
        }
        return route.fulfill({contentType: "text/javascript", body: mode === "current" ? bundle : src("talk.js")});
      });
      await page.addInitScript(() => {
        window.calls = 0;
        navigator.mediaDevices.getUserMedia = async () => {
          calls++;
          return {getAudioTracks: () => [{}], getTracks: () => []};
        };
        window.AudioContext = class {
          resume() {} close() {}
          audioWorklet = {addModule() {}};
          createMediaStreamSource() { return {connect: () => ({connect() {}})}; }
          createAnalyser() { return {getByteFrequencyData() {}}; }
        };
        window.AudioWorkletNode = class {port = window.tap = {}};
        window.RTCPeerConnection = class {
          addTrack() {} close() {} setLocalDescription() {}
          createDataChannel() { return window.dc = {}; }
          createOffer() { return {sdp: "offer"}; }
        };
      });
      await page.routeWebSocket("**/api/voice/**", ws => {
        ws.send(JSON.stringify({history: [], revision: started && !["current", "missing"].includes(mode) ?
          "bbbbbbbbbbbbbbbb" : "aaaaaaaaaaaaaaaa"}));
        ws.onMessage(m => {
          peer = ws;
          messages.push(typeof m==="string"?m:"audio");
          if (typeof m!=="string") return;
          if (m.startsWith("{") && JSON.parse(m).sdp) {
            offers++;
            assert.equal(JSON.parse(m).canvas,true);
            assert.equal(JSON.parse(m).assessments,true);
          }
        });
      });
      await page.goto("https://example.org/");
      await page.waitForFunction(() => window.closeCard);
      started = true;
      await page.click("[data-action=start]");
      if (mode === "cancel") {
        await page.waitForSelector("[data-action=start]", {timeout: 3000});
      } else {
        await page.waitForFunction(() => window.dc, null, {timeout: 3000});
        await page.evaluate(() => dc.onopen());
        await page.evaluate(() => dc.onmessage({data: JSON.stringify({type: "output_transcript.added",
          item: {text: "Accent. Stress the first syllable."}})}));
        assert.equal(await page.locator(".dbline").isVisible(), false);
        await page.locator("summary").click();
        assert.match(await page.locator(".dbline").innerText(), /Stress the first/);
        await page.locator("summary").click();
        peer.send(JSON.stringify({visual: {word: "accent", ipa: "ˈæk.sɛnt", focus: "æ", view: "mouth"}, turn: 0}));
        await page.waitForSelector(".bmouth", {timeout: 3000});
        assert.match(await page.locator(".dbstage").innerText(), /Coach speaking[\s\S]*æ/);
        assert.equal(await page.locator(".dbline").isVisible(), false);
        await page.evaluate(() => {
          window.emit = msg => dc.onmessage({data: JSON.stringify(msg)});
          emit({type:"turn.created",turn:{role:"user"}});
        });
        assert.equal(await page.locator(".bmouth").count(),1);
        await page.evaluate(() => {
          emit({type:"turn.done",turn:{role:"user",start_ms:0,end_ms:100}});
          emit({type:"output_transcript.added",item:{text:"Accent."}});
        });
        const correction = {phrase:"accent",heard:"[ˈɛk.sɛnt]",target:"/ˈæk.sɛnt/",span:[1,6],cue:"Open wider."};
        peer.send(JSON.stringify({turn:1,checked:true,correction,receipt:true}));
        await page.waitForSelector(".dbpair",{timeout:2000});
        assert.match(await page.locator(".dbpair").innerText(),/ɛ[\s\S]*æ/);
        assert.doesNotMatch(await page.locator(".dbpair").innerText(),/You said|Coach/);
        assert.deepEqual(await page.locator(".dbpair b").allTextContents(),["ɛ","æ"]);
        assert.deepEqual(await page.locator(".dbpair strong").allTextContents(),["[ˈɛk.sɛnt]","/ˈæk.sɛnt/"]);
        peer.send(JSON.stringify({turn:1,checked:true,correction:{...correction,heard:"[sit]",target:"/siːt/",span:[1,1]}}));
        await page.waitForFunction(()=>document.querySelector(".dbpair")?.textContent.includes("sit"),null,{timeout:2000});
        assert.deepEqual(await page.locator(".dbpair b").allTextContents(),["i","iː"]);
        peer.send(JSON.stringify({turn:1,checked:true,correction:{...correction,heard:"[bet]",target:"/beɪt/",span:[1,1]}}));
        await page.locator(".dbpair b").filter({hasText:"eɪ"}).waitFor({timeout:2000});
        assert.deepEqual(await page.locator(".dbpair b").allTextContents(),["e","eɪ"]);
        peer.send(JSON.stringify({turn:1,checked:true,correction}));
        await page.locator(".dbpair b").filter({hasText:"æ"}).waitFor({timeout:2000});
        for(const width of [320,390,1100]){
          await page.setViewportSize({width,height:844});
          assert.ok(await page.locator(".dbpair").evaluate(el=>el.scrollWidth<=el.clientWidth));
        }
        await page.setViewportSize({width:390,height:844});
        assert.equal(await page.locator(".bmouth").isVisible(),true);
        await page.click("[data-action=speed]");
        await page.getByText("Normal speed").waitFor();
        await page.click("[data-action=retry]");
        assert.equal(await page.locator(".dbpair").count(),0);
        await page.click("[data-action=mute]");
        assert.equal(await page.locator(".bmouth").isVisible(),true);
        await page.click("[data-action=mute]");
        await page.evaluate(() => emit({type:"turn.created",turn:{role:"user"}}));
        peer.send(JSON.stringify({turn:1,checked:true,correction}));
        peer.send(JSON.stringify({turn:2,visual:{view:"canvas",title:"Orbit",
          items:[["planet","circle",100,80,10,"blue"]]}}));
        await page.waitForSelector(".liveScene",{timeout:2000});
        await page.evaluate(()=>emit({type:"turn.done",turn:{role:"user",start_ms:0,end_ms:100}}));
        peer.send(JSON.stringify({turn:2,checked:true,correction}));
        peer.send(JSON.stringify({turn:2,control:["pause"]}));
        await page.click("[data-action=speed]");
        assert.equal(await page.locator(".dbpair").count(),0);
        await page.evaluate(() => {
          const start=id=>emit({type:"turn.created",turn:{role:"user",id,start_ms:100}});
          const ask=id=>emit({type:"delegation.created",item:{user_bidi_turn_id:id},offset_ms:1100});
          start("lost");
          for(let i=0;i<10;i++) tap.onmessage({data:new Int16Array(1600)});
          start("overlap");
          ask("overlap");
          start("a");
          for(let i=0;i<10;i++) tap.onmessage({data:new Int16Array(1600)});
          ask("a"); ask("a");
          start("b");
          ask("a");
          emit({type:"turn.done",turn:{role:"user",id:"a",start_ms:100,end_ms:3100}});
          tap.onmessage({data:new Int16Array(1600)});
          ask("b");
          emit({type:"turn.done",turn:{role:"user",id:"b",start_ms:100,end_ms:3100}});
          emit({type:"output_transcript.added",item:{text:"Uncertain."}});
        });
        await page.click("[data-action=speed]");
        assert.equal(messages.filter(m=>m===JSON.stringify({rendered:1})).length,1);
        assert.deepEqual(messages.filter(m=>["assess","audio","onset","incomplete","answered"].includes(m)).slice(-11),
          ["onset","onset","assess","incomplete","onset","assess","audio","onset","assess","incomplete","answered"]);
      }
      assert.equal(offers, mode === "cancel" ? 0 : 1);
      assert.equal(await page.evaluate(() => calls), offers);
      assert.equal(loads, mode === "current" ? 0 : 1);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally { await browser.close(); }
});
