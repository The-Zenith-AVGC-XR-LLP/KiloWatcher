# Kilowatcher install counter

A small Cloudflare Worker that counts Kilowatcher installs whose users said yes. It
runs on Cloudflare's free plan.

- `POST /ping`: the app sends `{"id", "version", "channel"}` at most once a day. The id
  is a random number made by the app; see `kilowatcher/usage.py`.
- `GET /stats`: public totals, which the website can show. It returns installs ever
  counted, PCs active today, in the last 7 days and in the last 30 days, the versions
  and channels in use, and 90 days of daily numbers.

It stores no IP addresses or other request data. The table layout is in `schema.sql`.

## Set it up (publisher, once)

You need a free Cloudflare account and Node.js. Create the account yourself.

```powershell
cd tools\stats-worker
npx wrangler login
npx wrangler d1 create kilowatcher-stats      # copy the database_id into wrangler.toml
npx wrangler d1 execute kilowatcher-stats --remote --file schema.sql
npx wrangler deploy                           # prints https://kilowatcher-stats.<you>.workers.dev
```

Optional: give the Worker a custom domain such as `stats.kilowatcher.thezenithstudio.com`
(Cloudflare dashboard → Workers → kilowatcher-stats → Settings → Domains). This only
works if the domain's DNS is on Cloudflare.

Then tell the app where the Worker is. Add `stats_url` to `kilowatcher/release.json`:

```json
{
  "github_repo": "The-Zenith-AVGC-XR-LLP/KiloWatcher",
  "stats_url": "https://kilowatcher-stats.<you>.workers.dev"
}
```

Rebuild and release. Builds without `stats_url` never send anything and don't show the
question.

## Check it

```powershell
curl https://kilowatcher-stats.<you>.workers.dev/stats
```
