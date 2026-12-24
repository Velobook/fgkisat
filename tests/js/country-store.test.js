"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const LocalApi = require("../../static/store.js");

const empty = () => ({ generated_at: null, window: null, last_run_status: null, competitions: [] });
const countries = Object.fromEntries(["FI", "EE", "LV", "LT", "FR"].map((c) => [c, empty()]));
for (const [country, name, lat, lng] of [["FI", "Finland", 60.2, 24.9], ["FR", "France", 48.8, 2.3]]) {
  countries[country] = {
    generated_at: "2026-01-01T00:00:00Z", window: { from: "2026-01-01", to: "2026-06-01" },
    last_run_status: country === "FR" ? "error" : "ok",
    competitions: [{ id: 1, name, date_start: "2026-03-01", lat, lng }],
  };
}
LocalApi.now = () => new Date("2026-01-02T00:00:00Z");
LocalApi.fetch = async () => ({ ok: true, json: async () => ({ schema_version: 4, countries }) });
LocalApi.storage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };

test("country selection isolates colliding IDs and status", async () => {
  const fi = await LocalApi.request("/api/competitions?country_code=FI");
  const fr = await LocalApi.request("/api/competitions?country_code=FR");
  const ee = await LocalApi.request("/api/competitions?country_code=EE");
  assert.deepEqual(fi.items.map((row) => row.name), ["Finland"]);
  assert.deepEqual(fr.items.map((row) => row.name), ["France"]);
  assert.equal(fi.items[0].coords_suspicious, false);
  assert.equal(fr.items[0].coords_suspicious, false);
  assert.deepEqual(ee.items, []);
  assert.equal((await LocalApi.request("/api/status?country_code=FR")).last_run.status, "error");
  assert.equal((await LocalApi.request("/api/status?country_code=EE")).last_success_at, null);
  await assert.rejects(LocalApi.request("/api/competitions?country_code=XX"), (error) => error.status === 422);
});
