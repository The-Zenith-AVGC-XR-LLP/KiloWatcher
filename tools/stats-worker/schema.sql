-- Kilowatcher install counter (Cloudflare D1). No IP addresses or other request data.
CREATE TABLE IF NOT EXISTS installs (
  id TEXT PRIMARY KEY,      -- random number made by the app (uuid4 hex), not linked to the PC
  first_day TEXT NOT NULL,  -- UTC 'YYYY-MM-DD'
  last_day TEXT NOT NULL,
  version TEXT NOT NULL,
  channel TEXT NOT NULL     -- exe | store | source
);
CREATE INDEX IF NOT EXISTS installs_last_day ON installs(last_day);
CREATE TABLE IF NOT EXISTS daily (
  day TEXT PRIMARY KEY,     -- UTC 'YYYY-MM-DD'
  active INTEGER NOT NULL DEFAULT 0,  -- installs that checked in that day
  new INTEGER NOT NULL DEFAULT 0      -- first check-in that day
);
