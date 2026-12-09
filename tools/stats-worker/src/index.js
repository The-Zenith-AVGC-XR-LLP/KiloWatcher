// Kilowatcher anonymous install counter: a Cloudflare Worker with a D1 database.
//
//   POST /ping   {"id": "<32 hex>", "version": "1.0.20", "channel": "exe|store|source"}
//                Sent by the app at most once a day, and only if the user said yes.
//   GET  /stats  Public totals for the website: installs, active PCs, versions.
//
// Stored per install: the random id, first and last day seen, version and channel.
// IP addresses, user agents and anything else about the request are NOT stored.

const ID = /^[0-9a-f]{32}$/;
const VERSION = /^\d{1,3}\.\d{1,3}\.\d{1,4}$/;
const CHANNELS = new Set(["exe", "store", "source"]);

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

function json(obj, status = 200, extra = {}) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json", ...cors, ...extra },
  });
}

function today() {
  return new Date().toISOString().slice(0, 10); // UTC day
}

function daysAgo(n) {
  return new Date(Date.now() - n * 86400000).toISOString().slice(0, 10);
}

export async function ping(db, body, day = today()) {
  if (!body || !ID.test(body.id) || !VERSION.test(body.version) || !CHANNELS.has(body.channel)) {
    return json({ error: "bad request" }, 400);
  }
  const prev = await db.prepare("SELECT last_day FROM installs WHERE id = ?").bind(body.id).first();
  const stmts = [
    db.prepare(
      `INSERT INTO installs (id, first_day, last_day, version, channel) VALUES (?1, ?2, ?2, ?3, ?4)
       ON CONFLICT(id) DO UPDATE SET last_day = ?2, version = ?3, channel = ?4`
    ).bind(body.id, day, body.version, body.channel),
  ];
  if (!prev || prev.last_day !== day) {
    stmts.push(
      db.prepare(
        `INSERT INTO daily (day, active, new) VALUES (?1, 1, ?2)
         ON CONFLICT(day) DO UPDATE SET active = active + 1, new = new + ?2`
      ).bind(day, prev ? 0 : 1)
    );
  }
  await db.batch(stmts);
  return json({ ok: true });
}

export async function stats(db, day = today()) {
  const one = async (sql, ...args) => (await db.prepare(sql).bind(...args).first()).n;
  const since7 = daysAgo(6), since30 = daysAgo(29);
  const versions = await db
    .prepare("SELECT version, COUNT(*) AS n FROM installs WHERE last_day >= ? GROUP BY version ORDER BY n DESC")
    .bind(since30).all();
  const channels = await db
    .prepare("SELECT channel, COUNT(*) AS n FROM installs WHERE last_day >= ? GROUP BY channel")
    .bind(since30).all();
  const history = await db
    .prepare("SELECT day, active, new FROM daily WHERE day >= ? ORDER BY day")
    .bind(daysAgo(89)).all();
  return json(
    {
      installs: await one("SELECT COUNT(*) AS n FROM installs"),
      active_today: await one("SELECT COUNT(*) AS n FROM installs WHERE last_day = ?", day),
      active_7d: await one("SELECT COUNT(*) AS n FROM installs WHERE last_day >= ?", since7),
      active_30d: await one("SELECT COUNT(*) AS n FROM installs WHERE last_day >= ?", since30),
      versions: Object.fromEntries(versions.results.map((r) => [r.version, r.n])),
      channels: Object.fromEntries(channels.results.map((r) => [r.channel, r.n])),
      daily: history.results,
      updated: new Date().toISOString(),
    },
    200,
    { "Cache-Control": "public, max-age=600" }
  );
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "OPTIONS") return new Response(null, { headers: cors });
    if (url.pathname === "/ping" && request.method === "POST") {
      if (Number(request.headers.get("Content-Length") || 0) > 1024) {
        return json({ error: "too large" }, 413);
      }
      let body;
      try {
        body = await request.json();
      } catch {
        return json({ error: "bad request" }, 400);
      }
      return ping(env.DB, body);
    }
    if (url.pathname === "/stats" && request.method === "GET") return stats(env.DB);
    return json({ error: "not found" }, 404);
  },
};
