// Run with node --test tools/test_pwa.cjs. No browser subscription or network required.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const read = name => fs.readFileSync(path.join(__dirname, "..", name));
const scope = "https://example.org/StudyBuddy/";

function worker() {
  const events = {}, cache = new Map(), notifications = [], opened = [];
  const self = {
    registration: { scope, showNotification: (title, options) => notifications.push({ title, ...options }) },
    clients: { matchAll: async () => [], openWindow: url => opened.push(url) },
    addEventListener: (event, fn) => { events[event] = fn; }
  };
  const caches = { open: async () => ({
    addAll: items => items.forEach(request => cache.set(request.url, read(new URL(request.url).pathname.slice(new URL(scope).pathname.length)))),
    match: url => cache.get(url)
  }) };
  vm.runInNewContext(read("sw.js").toString(), {
    self, caches, URL, Request, fetch: async () => { throw new Error("offline"); }
  });
  function emit(name, data = {}) {
    let result;
    const take = value => { result = value; };
    events[name]({ waitUntil: take, respondWith: take, ...data });
    return result;
  }
  return { emit, cache, notifications, opened };
}

test("install assets exist, match the HTML and support offline startup", async () => {
  const { emit, cache } = worker();
  await emit("install");
  for (const page of ["index.html", "privacy.html"]) {
    for (const [, asset] of read(page).toString().matchAll(/(?:href|src)="([^"]+\.(?:js|css|png|svg|webmanifest)(?:\?[^"]*)?)"/g)) {
      if (!asset.startsWith("https:")) assert(cache.has(scope + asset), asset);
    }
  }
  const request = { url: scope, method: "GET", mode: "navigate", headers: new Headers() };
  assert.deepEqual(await emit("fetch", { request }), read("index.html"));
  for (const url of [scope+"admin.html", "https://example.org/users", scope+"chat/poll"]) {
    assert.equal(emit("fetch", { request: { ...request, url } }), undefined);
  }
  request.headers.set("Authorization", "Bearer dummy");
  assert.equal(emit("fetch", { request }), undefined);
  for (const icon of JSON.parse(read("manifest.webmanifest")).icons) {
    const bytes = read(icon.src);
    assert.equal(bytes.readUInt32BE(16) + "x" + bytes.readUInt32BE(20), icon.sizes);
  }
});

test("alerts omit private details and open the correct section", async () => {
  const { emit, notifications, opened } = worker();
  for (const [kind, target] of Object.entries({message:"chats", request:"chats", invitation:"study", room:"study"})) {
    await emit("push", { data: { json: () => ({kind, body:"private text"}) } });
    const notification = notifications.at(-1);
    assert(!JSON.stringify(notification).includes("private text"));
    await emit("notificationclick", { notification: { ...notification, close() {} } });
    assert.equal(opened.at(-1), scope + "#" + target);
  }
  emit("push", { data: { json: () => ({kind:"unknown"}) } });
  assert.equal(notifications.length, 4);
});
