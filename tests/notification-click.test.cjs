const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const worker = fs.readFileSync(path.join(__dirname, "../server/static/sw.js"), "utf8");

// state:svc.lifecycle=cold-start,running
for (const state of ["cold-start", "running"]) {
  test(`a reminder opens the normal Immersion entry point when the app is ${state}`, async () => {
    const handlers = new Map(), opened = [];
    let closed = false, pending;
    const origin = "https://immersion.example";
    const daily = {
      url: origin + "/?daily=1",
      focus: async () => assert.fail("Notification must show the normal entry point"),
    };
    vm.runInNewContext(worker, {
      URL,
      self: {
        location: { origin },
        addEventListener: (name, handler) => handlers.set(name, handler),
        clients: {
          matchAll: async () => state === "cold-start" ? [] : [daily],
          openWindow: async url => opened.push(url),
        },
      },
    });
    handlers.get("notificationclick")({
      notification: { close: () => { closed = true; } },
      waitUntil: operation => { pending = operation; },
    });
    await pending;
    assert.equal(closed, true);
    assert.deepEqual(opened, [origin + "/"]);
  });
}
