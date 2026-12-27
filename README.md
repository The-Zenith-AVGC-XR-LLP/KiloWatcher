<p align="center">
  <img src="assets/banner.png" alt="Kilowatcher: see what your PC costs to run, app by app" width="100%">
</p>

<p align="center">
  <a href="https://github.com/The-Zenith-AVGC-XR-LLP/KiloWatcher/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/The-Zenith-AVGC-XR-LLP/KiloWatcher?style=for-the-badge&color=6a4ce2&label=release"></a>
  <a href="https://github.com/The-Zenith-AVGC-XR-LLP/KiloWatcher/releases"><img alt="Downloads" src="https://img.shields.io/endpoint?url=https%3A%2F%2Fkilowatcher.thezenithstudio.com%2Fdownloads.json&style=for-the-badge"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-00b894?style=for-the-badge"></a>
</p>

<p align="center">
  <b>Your PC's electricity bill, live, broken down by app, in your own currency.</b><br>
  Built for gamers, creators and anyone training AI at home, by <b>Zenith Avgcxr LLP</b>.
</p>

<p align="center">
  <a href="https://github.com/The-Zenith-AVGC-XR-LLP/KiloWatcher/releases/latest/download/KilowatcherSetup.exe">
    <img alt="Download for Windows" src="https://img.shields.io/badge/%E2%AC%87%20Download%20for%20Windows-KilowatcherSetup.exe-f47230?style=for-the-badge">
  </a>
  <img alt="Microsoft Store: coming soon" src="https://img.shields.io/badge/Microsoft%20Store-coming%20soon-0078d4?style=for-the-badge&logo=microsoft&logoColor=white">
</p>

---

<p align="center">
  <img src="assets/screens/overview-light.png" alt="Kilowatcher overview: live watts, today's cost, this month and the projected bill" width="92%">
</p>

## Why Kilowatcher?

That GPU running all night isn't free. Kilowatcher tells you **exactly what it costs**:
how many watts your PC is pulling right now, what today and this month have cost, what
the bill will be at month end, and **which app is responsible**.

|  |  |
|---|---|
| ⚡ **Live power** | GPU, CPU and the rest of the system in real watts, read from the hardware's own sensors. |
| 🌍 **Works worldwide** | Pick your country, state and provider (90+ countries) or just type in your last bill for an exact rate. Slabs, fixed charges, duties and taxes, all editable. |
| 🔍 **Cost per app** | See that `python.exe (train.py)` used 71% of today's energy and what it cost, down to the script name. |
| 🌱 **CO₂ footprint** | The CO₂ your PC's electricity puts out, per day, month and app, from your country's grid (or your supplier's own figure). The PC emits nothing itself; the power stations do. |
| 🖥️ **All your PCs** | Home, office, studio: one combined view through your Google account, or over your local network with no account. |
| 🤖 **AI tokens** *(beta)* | Claude Code usage per account, chat, model and project: 5-hour and weekly limits, which account to use first, chats that got too big, and the API-equivalent cost. |
| 🔒 **Private by design** | Runs on your PC; your measurements never leave it. No tracking. An anonymous install count is sent only if you say yes. Synced data goes only to *your own* Google Drive. |
| 🔄 **Self-updating** | New versions install themselves quietly, and only if they carry Zenith's digital signature. |
| 🪶 **Featherweight** | Samples every 5 s using about 10 ms of CPU. You won't notice it's there. |

## See it in action

<table>
  <tr>
    <td width="50%"><img src="assets/screens/apps.png" alt="Energy and cost by app"><p align="center"><b>Energy by app</b>: every process, its kWh and its cost</p></td>
    <td width="50%"><img src="assets/screens/pcs.png" alt="All your PCs in one place"><p align="center"><b>My PCs</b>: every machine you own, one total</p></td>
  </tr>
  <tr>
    <td width="50%"><img src="assets/screens/tariff.png" alt="Tariff settings with slabs"><p align="center"><b>Your tariff</b>: slabs, duties and taxes, fully editable</p></td>
    <td width="50%"><img src="assets/screens/overview-dark.png" alt="Dark mode"><p align="center"><b>Dark mode</b>: follows your Windows theme</p></td>
  </tr>
</table>

## Get started in a minute

1. **[Download `KilowatcherSetup.exe`](https://github.com/The-Zenith-AVGC-XR-LLP/KiloWatcher/releases/latest/download/KilowatcherSetup.exe)**. No admin rights, no Python, nothing else to install.
2. Double-click it. If Windows SmartScreen appears, click **More info → Run anyway**
   (the app isn't code-signed yet).
3. Answer three quick questions: a name for the PC, your electricity tariff and whether it
   starts with Windows. Signing in with Google for multiple PCs is optional.

Kilowatcher installs itself for your Windows account (no admin needed) into
`%LOCALAPPDATA%\Programs\Kilowatcher`, adds itself to the Start menu and keeps itself up to
date. You can delete the downloaded file afterwards. Closing the window keeps it measuring
in the tray; **Quit** is in the tray menu.

## How it works

```mermaid
flowchart LR
    GPU["🎮 GPU<br/>nvidia-smi"] --> S
    CPU["🧠 CPU<br/>Intel RAPL counters"] --> S
    BASE["🔌 Rest of system<br/>your baseline watts"] --> S
    PROC["📋 Per-process<br/>CPU time + GPU engine use"] --> S
    S(("Kilowatcher<br/>every 5 s")) --> DB[("SQLite<br/>on your PC")]
    DB --> UI["📊 App window<br/>watts · kWh · cost"]
    DB -. optional .-> G["☁️ Your Google Drive<br/>small summary only"]
    DB -. optional .-> L["🏠 Other PCs on your LAN"]
```

| Part | Where the number comes from |
|---|---|
| GPU | `nvidia-smi` board power, from one long-lived process rather than one per sample |
| CPU | Intel RAPL package power via the Windows "Energy Meter" counters; without them, an estimate from utilisation × TDP |
| Rest of the system | a baseline wattage you set for motherboard, RAM, disks, fans and monitor |
| Wall power | (GPU + CPU) ÷ PSU efficiency + baseline |
| Per app | CPU energy split by each process's CPU share; GPU energy split by its GPU-engine use. Script hosts show their script, like `python.exe (train.py)` |

Time while the PC sleeps isn't counted.

## All your PCs in one place

**PCs in different places: sign in with Google.**
On each PC open **My PCs → Sign in with Google** and pick the same account. Each PC shows up
on the others within about 5 minutes. Each PC saves one small summary (name, watts, kWh,
cost, top apps) to a hidden Kilowatcher folder in *your own* Drive. Kilowatcher can't see
your other files. AI-token totals are added only if you turn that on (see below). **Sign out and remove this PC**
deletes its file again.

**PCs on the same network: no account needed.**
On the PC you want to watch, open **My PCs → Share this PC** (Windows Firewall will ask:
allow it on *private* networks). On your main PC click **Scan network** and enter the
pairing token it shows. PCs on one network share one meter, so their combined cost uses
your slabs on the total.

<details>
<summary><b>Tariff and settings in detail</b></summary>

* On first run Kilowatcher picks a preset from your Windows region and asks
  "Is this your electricity tariff?" until you confirm or change it.
* **Country & provider picker**: 90+ countries with flags, plus states/provinces for India,
  the US, Canada, Australia and the UK, and providers such as MSEDCL, BSES, BESCOM, Torrent,
  PG&E, TEPCO and DEWA. **Use my bill** turns your bill total and units into an exact rate.
* **Detailed presets**: Indian state tariffs, including **Maharashtra MSEDCL** LT-I residential
  slabs, fixed charge, wheeling and 16% electricity duty, plus US, UK, DE, FR, CA, AU, JP,
  AE, SG, CN and BR. Presets are *approximate*, so check them against your bill.
* Everything is editable: slabs (telescopic or not), per-kWh extras (wheeling, FAC,
  levies), fixed charge, duty %, tax %, currency code and symbol.
* **Rest of household kWh/month**: slabs apply to the whole meter, so the PC's kWh are
  priced *on top of* the rest of your home's use.
* **Count fixed charge as PC cost**: off by default.
* **Power model**: baseline W, PSU efficiency, CPU TDP and idle W (used only without RAPL),
  and the sample interval.
</details>

<details>
<summary><b>AI tokens: accounts, limits, chats and cost (beta)</b></summary>

Kilowatcher reads `%USERPROFILE%\.claude\projects\**\*.jsonl` incrementally and keeps
**only** token counts, the model name, ids, times, the project folder name, chat titles,
the kind and size of tool results, and limit messages' times. It also reads which account
a chat ran on, and the limit percentages the Claude desktop app recorded. An account is
stored as a short one-way hash; mail addresses and sign-in data are not. **Message text is
never stored or sent.**

* **Which account to use:** the one whose week resets soonest and still has room.
* **Limits:** when each account hit its 5-hour or weekly limit, and what was left at a
  reset. An unused 5-hour window counts as lost only if the week still had room.
* **Estimates:** Claude shows exact percentages only for the account signed in at that
  moment. For the others Kilowatcher keeps the last known value and estimates from there;
  estimates say "about". Weekly resets are often known only to within a time range.
* **Chats:** written, new and re-read tokens per chat, with a warning above 200,000 tokens.
* **Several PCs:** tick **Share token totals with my other PCs** on each one (off by
  default). Totals per account, the names you gave them, percentages and limit times are
  then included in the PC summary; chats, titles and projects are not.
* **Export CSV** for any period.

The result is an **estimated API-equivalent cost**: what the tokens would cost at
pay-as-you-go prices, not what you're billed. Prices per 1M tokens are editable; a cache
read costs 0.1× input (0.05× for Opus and Sonnet 5.5/5.6, 0.025× for Fable 5.1/5.2), a 5-minute cache write 1.25× and a 1-hour cache write 2×. You can
add manual entries for other AI tools and a monthly subscription to compare against.
</details>

<details>
<summary><b>Updates and security</b></summary>

Kilowatcher checks GitHub Releases once a day, or when you click **Check for updates**
(Tariff & settings → Updates). An update installs **only if** its manifest carries a valid
Ed25519 signature from Zenith's private key **and** the download matches the signed
SHA-256. A hijacked download or account alone can't push a fake update.

In the tray it updates and restarts by itself; with the window open you get a
**Restart and update** banner instead. Untick **Install updates automatically** to only be
notified. Settings, data and autostart are kept.
</details>

<details>
<summary><b>Privacy</b></summary>

* The interface is served only on `127.0.0.1:8787` inside the app window; requests with a
  foreign `Host` or `Origin` are refused.
* No internet connections except: update checks to GitHub, and Google only after you
  click **Sign in with Google**. LAN sharing is off by default, read-only, token-protected
  and answers private addresses only.
* The Google sign-in token is encrypted with Windows DPAPI, usable only by your Windows
  user on that PC.
* Your data lives in `%LOCALAPPDATA%\Kilowatcher\data`: `kilowatcher.db`, `settings.json`, `kilowatcher.log`.
</details>

<details>
<summary><b>Uninstall</b></summary>

Windows **Settings → Apps → Installed apps → Kilowatcher → Uninstall**. You'll be asked
whether to keep your history (in `%LOCALAPPDATA%\Kilowatcher\data`) in case you reinstall.
If you signed in with Google, use **My PCs → Sign out and remove this PC** first, or remove
Kilowatcher at <https://myaccount.google.com/connections>.

A copy next to a `portable.txt` file (or run from a `dist` folder) doesn't install itself and
keeps its data next to the exe.
</details>

## For developers

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

`build.ps1` creates a `uv` venv (Python 3.12), installs dependencies, regenerates the icons,
runs the tests and builds `dist\Kilowatcher.exe` with PyInstaller. Run from source with
`.venv\Scripts\python -m kilowatcher`; useful flags are `--hidden` (start in the tray) and
`--headless` (no window, for testing). `KILOWATCHER_DATA` and `KILOWATCHER_PORT` override the
data folder and port.

<details>
<summary><b>Publishing a release (maintainers)</b></summary>

One time: `tools\release.py keygen` creates the signing key in
`%USERPROFILE%\.kilowatcher-release\` (**back it up, never share it**: without it existing
installs can't be updated, and anyone holding it could), and `tools\release.py repo OWNER/NAME`
sets the repository the app checks.

Each release:

```powershell
.venv\Scripts\python tools\release.py bump 1.0.1
```

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

```powershell
.venv\Scripts\python tools\release.py sign --notes "What changed"
```

Then create GitHub release `v1.0.1` and upload `Kilowatcher.exe`, `latest.json` and
`latest.json.sig` from `release\v1.0.1\`. Google sign-in for official builds is a one-time
setup described in [docs/GOOGLE_SIGNIN_SETUP.md](docs/GOOGLE_SIGNIN_SETUP.md).
</details>

## Support Kilowatcher

Kilowatcher is free, with no ads and no tracking. If it helps you cut your bill:

- ⭐ [Give it a star on GitHub](https://github.com/The-Zenith-AVGC-XR-LLP/KiloWatcher), it helps other people find it
- ♥ [Donate with PayPal](https://paypal.me/raj1920)

## License

The code is open source under the [MIT license](LICENSE). The Zenith name and eagle logo
are trademarks of Zenith Avgcxr LLP and are not covered by it, so forks need their own
name and logo.

<p align="center">
  <a href="https://www.thezenithstudio.com"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/zenith-logo.png">
    <img src="assets/zenith-logo-dark.png" alt="The Zenith" height="44">
  </picture></a><br>
  <sub>Made with ⚡ by Zenith Avgcxr LLP</sub>
</p>
