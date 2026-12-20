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
        window.AudioWorkletNode = class {port = {}};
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
          if (m.startsWith("{") && JSON.parse(m).sdp) {
            offers++;
            ws.send(JSON.stringify({visual: {word: "accent", ipa: "ˈæk.sɛnt", focus: "æ", view: "mouth"}, turn: 0}));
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
        await page.evaluate(() => dc.onmessage({data: JSON.stringify({type: "output_transcript.added",
          item: {text: "Accent. Stress the first syllable."}})}));
        await page.waitForSelector(".bmouth", {timeout: 3000});
        assert.match(await page.locator(".dbstage").innerText(), /Coach speaking[\s\S]*æ/);
        assert.equal(await page.locator(".dbline").isVisible(), false);
      }
      assert.equal(offers, mode === "cancel" ? 0 : 1);
      assert.equal(await page.evaluate(() => calls), offers);
      assert.equal(loads, mode === "current" ? 0 : 1);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally { await browser.close(); }
});
