const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const {test} = require("node:test");

function mount() {
  const sockets = [], reports = [];
  class WebSocket {
    constructor() { sockets.push(this); this.sent = []; this.readyState = 0; }
    addEventListener(event, fn) { assert.equal(event, "open"); this.openListener = fn; }
    send(data) { assert.equal(this.readyState, 1); this.sent.push(JSON.parse(data)); }
    close() { this.readyState = 3; }
    history(focus = false) {
      this.readyState = 1;
      this.openListener?.();
      this.openListener = null;
      this.onopen?.();
      this.onmessage({data: JSON.stringify({history: [{id: 1, phrase: "accent", focus}]})});
    }
    drop() { this.close(); this.onclose?.({code: 1006}); }
  }
  const root = {querySelectorAll: () => []};
  const context = {
    root, WebSocket, URL, location: {href: "https://example.org/"}, esc: String,
    window: {addEventListener() {}, removeEventListener() {}},
    report: (_, reason) => reports.push(reason), Audio: class { pause() {} },
    navigator: {mediaDevices: {getUserMedia: () => new Promise(() => {})}},
    clearTimeout, setTimeout, cancelAnimationFrame() {},
  };
  vm.runInNewContext(fs.readFileSync("server/static/talk.js", "utf8") + "\ntalkCard(root)", context);
  return {root, sockets, reports, click: action => root.onclick({target: {closest: () => ({dataset: {action}})}})};
}

test("idle history releases the socket before a service restart", () => {
  const {sockets, reports, root} = mount();
  sockets[0].history();
  assert.equal(sockets[0].readyState, 3);
  sockets[0].drop();
  assert.deepEqual(reports, []);
  assert.match(root.innerHTML, /Start call/);
});

test("focus waits for acknowledgement and ignores a late close", () => {
  const {click, sockets, reports, root} = mount();
  sockets[0].history();
  click("history");
  click("focus-1");
  const ws = sockets.at(-1);
  ws.history();
  assert.deepEqual(ws.sent, [{focus: 1, enabled: true}]);
  assert.equal(ws.readyState, 1);
  ws.history(true);
  assert.match(root.innerHTML, /Remove from next call/);
  assert.equal(ws.readyState, 3);
  click("start");
  ws.drop();
  assert.deepEqual(reports, []);
  sockets.at(-1).drop();
  assert.deepEqual(reports, ["Voice socket 1006"]);
});

test("a call starting during the history fetch keeps its socket", () => {
  const {click, sockets, reports} = mount();
  click("start");
  sockets[0].history();
  assert.equal(sockets[0].readyState, 1);
  sockets[0].drop();
  assert.deepEqual(reports, ["Voice socket 1006"]);
});

test("a lost history request is reported", () => {
  const {sockets, reports} = mount();
  sockets[0].drop();
  assert.deepEqual(reports, ["Voice socket 1006"]);
});
