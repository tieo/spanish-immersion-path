const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = readFileSync(path.join(__dirname, "../server/static/daily.js"), "utf8");

// state:svc.peer=*
test("a rejected browser subscription stays off and can retry the selected time", async () => {
  const field = { value: "18:00", reportValidity: () => true };
  const save = {}, off = {}, status = {}, feedback = {};
  const elements = {
    input: field, "#reminder-save": save, "#reminder-off": off,
    "#reminder-status": status, "#reminder-error": feedback,
  };
  const dialog = {
    querySelector: key => elements[key],
    addEventListener() {},
    showModal() { this.open = true; },
  };
  const writes = [], reports = [];
  const settings = { enabled: false, key: "AA", time: "18:00" };
  const providerError = "Registration failed - push service error";
  let rejectSubscription = true;
  const context = vm.createContext({
    document: { createElement: () => dialog, body: { append() {} } },
    navigator: { serviceWorker: { ready: Promise.resolve({ pushManager: {
      getSubscription: async () => null,
      subscribe: async () => {
        if (rejectSubscription) throw new Error(providerError);
        return { toJSON: () => ({}) };
      },
    } }) } },
    window: { PushManager: {}, Notification: {} },
    Notification: { permission: "granted", requestPermission: async () => "granted" },
    localStorage: { getItem: () => "example-device" },
    api: async (_path, body) => {
      if (!body) return settings;
      writes.push(body);
      return { enabled: body.enabled, time: body.time };
    },
    report: (kind, message) => reports.push([kind, message]),
    atob,
    setTimeout() {},
  });
  await vm.runInContext(source + "\nreminderDialog()", context);
  assert.equal(status.textContent, "Off");
  field.value = "19:15";
  await save.onclick();
  assert.equal(status.textContent, "Off");
  assert.equal(feedback.hidden, false);
  assert.equal(feedback.textContent, "Couldn’t set up notifications.");
  assert.equal(save.textContent, "Retry");
  assert.equal(field.value, "19:15");
  assert.deepEqual(writes, []);
  assert.deepEqual(reports, [["reminders", providerError]]);

  rejectSubscription = false;
  await save.onclick();
  assert.equal(status.textContent, "On");
  assert.equal(feedback.hidden, true);
  assert.equal(writes.length, 1);
  assert.equal(writes[0].time, "19:15");
});
