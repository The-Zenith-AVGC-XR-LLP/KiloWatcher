// Tests the counter against a local SQLite stand-in for D1.  Run: node test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import worker, { ping, stats } from "./src/index.js";

function fakeD1() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("./schema.sql", import.meta.url), "utf8"));
  const prep = (sql) => {
    // D1 accepts ?1 ?2 numbered params; node:sqlite does too.
    const st = { sql, args: [] };
    st.bind = (...a) => ({ ...st, args: a, bind: st.bind, first: () => first(sql, a), all: () => all(sql, a), run: () => run(sql, a) });
    st.first = () => first(sql, []);
    st.all = () => all(sql, []);
    return st;
  };
  const first = async (sql, a) => db.prepare(sql).get(...a) ?? null;
  const all = async (sql, a) => ({ results: db.prepare(sql).all(...a) });
  const run = async (sql, a) => db.prepare(sql).run(...a);
  return { prepare: prep, batch: async (stmts) => { for (const s of stmts) await s.run(); } };
}

const id = (c) => c.repeat(32);
const db = fakeD1();
const body = (r) => r.json();

assert.equal((await ping(db, { id: "nothex", version: "1.0.20", channel: "exe" })).status, 400);
assert.equal((await ping(db, { id: id("a"), version: "1.0.20", channel: "evil" })).status, 400);
assert.equal((await ping(db, { id: id("a"), version: "<script>", channel: "exe" })).status, 400);

assert.equal((await ping(db, { id: id("a"), version: "1.0.20", channel: "exe" }, "2026-12-09")).status, 200);
await ping(db, { id: id("a"), version: "1.0.20", channel: "exe" }, "2026-12-09"); // same day again
await ping(db, { id: id("b"), version: "1.0.19", channel: "store" }, "2026-12-09");
await ping(db, { id: id("a"), version: "1.0.21", channel: "exe" }, "2026-12-10");

const s = await body(await stats(db, "2026-12-10"));
assert.equal(s.installs, 2);
assert.equal(s.active_today, 1);
const d9 = s.daily.find((d) => d.day === "2026-12-09");
assert.deepEqual([d9.active, d9.new], [2, 2]);
const d10 = s.daily.find((d) => d.day === "2026-12-10");
assert.deepEqual([d10.active, d10.new], [1, 0]);

// routing
const env = { DB: db };
assert.equal((await worker.fetch(new Request("https://x/nope"), env)).status, 404);
assert.equal((await worker.fetch(new Request("https://x/ping", { method: "POST", body: "{" }), env)).status, 400);
const ok = await worker.fetch(new Request("https://x/ping", { method: "POST", body: JSON.stringify({ id: id("c"), version: "1.0.20", channel: "source" }) }), env);
assert.equal(ok.status, 200);
assert.equal((await worker.fetch(new Request("https://x/stats"), env)).headers.get("Access-Control-Allow-Origin"), "*");
console.log("stats-worker tests passed");
