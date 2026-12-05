<p align="center"><img src="assets/kilowatcher-logo.png" width="120" alt="Kilowatcher"></p>

# Kilowatcher

**by Zenith Avgcxr LLP** · open source (MIT) · Windows 10/11

Kilowatcher is a small Windows app that runs in the background. It works out what your
PC costs in electricity, broken down **by app**. It can show **all your PCs in one place**,
at home, at the office or anywhere, through your Google account or over your home network.
It also estimates the API-equivalent cost of your local Claude Code usage (beta).
Nothing leaves your PC unless you sign in with Google, and then it goes only to
**your own** Google Drive.

## What it measures

| Part | Source |
|---|---|
| GPU | `nvidia-smi` board power (one long-lived `nvidia-smi -lms` process, not one spawn per sample) |
| CPU | Intel RAPL package power from the Windows "Energy Meter" counters; if those are missing, an estimate of idle W + utilisation × (TDP − idle) |
| Rest of the system | a baseline wattage you set (motherboard, RAM, disks, fans, monitor) |
| Wall power | (GPU + CPU) ÷ PSU efficiency + baseline |
| Per app | CPU energy split by each process's CPU share (PDH `Process V2`); GPU energy split by each process's GPU-engine use (`GPU Engine(*)\Utilization Percentage`, `pid_N` instances). Script hosts show their script, for example `python.exe (train_bpt.py)` |

It samples every 5 s, uses about 10 ms of CPU per sample, and writes to SQLite once a
minute. Time while the PC sleeps is not counted.

## Install

1. Copy `dist\Kilowatcher.exe` anywhere, for example `D:\PowerCost\dist\`.
2. Run it. The window opens and a tray icon appears.
   * Closing the window keeps Kilowatcher running in the tray. **Quit** is in the tray menu.
   * Running the exe again brings the window back.
3. Autostart at login (per user, no admin): use the tray menu **Start at login**, or run
   ```powershell
   .\Kilowatcher.exe --install-autostart
   ```
   This adds `Kilowatcher.lnk` to your Startup folder, which starts the app in the tray (`--hidden`).

### Uninstall autostart

Untick **Start at login** in the tray menu, or run:

```powershell
.\Kilowatcher.exe --uninstall-autostart
```

You can also delete `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Kilowatcher.lnk`
by hand. To remove the app completely, quit it, then delete the exe and the `data` folder.

## Updates

Kilowatcher checks for a new version once a day, plus whenever you click **Check for updates**
(Tariff & settings → Updates). It downloads updates in the background and installs them
**only if their digital signature is valid**: each release is signed with Zenith's private
Ed25519 key, and the app also checks the file's SHA-256. If the app is in the tray, it
updates and restarts by itself. If the window is open, a **Restart and update** banner
appears instead, and the update installs when you close the window. Untick **Install
updates automatically** to only be notified. Your settings, data and autostart stay as
they are.

## Settings (Tariff & settings tab)

* On first run Kilowatcher guesses a preset from your Windows region. The Overview asks
  "Is this your electricity tariff?" until you confirm or change it.
* **Preset**: Indian state tariffs (including **Maharashtra MSEDCL** LT-I residential
  slabs, fixed charge, wheeling and 16% electricity duty) and country presets (US, UK,
  DE, FR, CA, AU, JP, AE, SG, CN, BR). The presets are *approximate*, so check them
  against your bill.
* Every part of the tariff can be edited: slabs (telescopic or not), per-kWh extras
  (wheeling, FAC, levies), fixed charge, duty %, tax %, currency code and symbol.
* **Rest of household kWh/month**: slabs apply to the whole meter, so the PC's kWh are
  priced *on top of* the rest of your home's use.
* **Count fixed charge as PC cost**: off by default.
* **Power model**: baseline W, PSU efficiency, plus CPU TDP and idle W (used only without
  RAPL), and the sample interval.

The Overview tab shows cost today, this month and the month projection. The projection
uses your measured average draw and uptime.

## All your PCs in one place (My PCs tab)

### Option 1: Google account (PCs in different places)

1. Install Kilowatcher on each PC.
2. On each PC, open **My PCs** and click **Sign in with Google**. Pick the same Google
   account on every PC and click **Allow**.
3. That's it. Each PC appears on the others within about 5 minutes and keeps updating.

What gets synced: each PC saves one small summary to a private Kilowatcher folder in your
own Google Drive (Drive's hidden *app data* folder). The summary holds the PC name, live
watts, today/month/projected kWh and cost, the last 60 days of daily kWh, and the top 5
apps. Kilowatcher can't see your other Drive files, AI-token data is never uploaded, and
Zenith runs no server, so nobody else sees your data. To stop syncing, click **Sign out**.
**Sign out and remove this PC from my account** also deletes that PC's file from your Drive.
You can also remove Kilowatcher from <https://myaccount.google.com/connections>.

Costs: PCs at other locations keep **their own tariff** (they're on a different meter).
If a PC uses another currency, its cost is listed separately.

### Option 2: Same network, no account

1. On each PC you want to watch, open **My PCs → Share this PC**, tick it and save.
   That PC then shows its IP, port (default **8788**) and a **pairing token**.
   On first use, Windows Firewall asks whether to allow Kilowatcher. Allow it on
   **private** networks only.
2. On your main PC, click **Scan network**, or type the IP. Enter the token and click **Add PC**.

PCs on the same network share one meter, so their combined cost uses the main PC's
tariff with the slabs applied to the total.

Security: sharing is **off by default**. When it's on, the LAN service is read-only and
needs the token. It answers only private/link-local addresses, and discovery replies
carry only the PC name and port. **New pairing token** revokes the old token.

## AI token cost (beta)

Kilowatcher reads `%USERPROFILE%\.claude\projects\**\*.jsonl` incrementally. From each
line it keeps **only** `message.usage` (input, output, cache write 5 m/1 h, cache read),
`message.model`, the message and request ids (to remove duplicates), the timestamp and
the project folder name. **Message text is never stored or sent.**

The cost is an **estimated API-equivalent**: what the tokens would cost at
pay-as-you-go prices, not what you're billed. Prices are per 1M tokens and editable.
A cache read costs 0.1× input, a 5 min cache write 1.25× input, and a 1 h cache write
2× input. You can add manual entries for other agents and a monthly subscription cost
to compare against.

## Privacy

* The UI runs inside the app window and is served only on `127.0.0.1:8787`. Requests
  with a foreign `Host` or `Origin` header are refused.
* Kilowatcher makes no internet connections unless you click **Sign in with Google**.
  Then it talks only to Google (sign-in plus your Drive's app data folder). The other
  network option is the LAN sharing described above. Both are off by default.
* The Google sign-in token is encrypted with Windows DPAPI, so only your Windows user on
  that PC can use it.
* Data lives in the `data` folder next to the project: `kilowatcher.db`, `settings.json`
  and `kilowatcher.log`.

## Build from source

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

`build.ps1` creates a `uv` venv (Python 3.12), installs the dependencies, regenerates the
icons (`tools\make_logo.py`), runs the tests and builds `dist\Kilowatcher.exe` with
PyInstaller. To run from source:

```powershell
.venv\Scripts\python -m kilowatcher
```

Useful flags: `--hidden` (start in the tray), `--headless` (no window or tray, for testing).
`KILOWATCHER_DATA` and `KILOWATCHER_PORT` override the data folder and the UI port.

## Publishing a release (publisher)

One time:

```powershell
.venv\Scripts\python tools\release.py keygen
```

```powershell
.venv\Scripts\python tools\release.py repo OWNER/NAME
```

`keygen` creates the signing key in `%USERPROFILE%\.kilowatcher-release\`. **Back it up and
never share it.** Without it you can't update existing installs, and anyone who has it can.
`repo` sets the GitHub repository the app checks. Each release:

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
`latest.json.sig` from `release1.0.1\`. The `sign` step prints the exact
`gh release create` command.

## Publishing builds with Google sign-in

See [docs/GOOGLE_SIGNIN_SETUP.md](docs/GOOGLE_SIGNIN_SETUP.md). It's a one-time setup by the
publisher, and after that users only click **Sign in with Google**.

## License

The code is under the MIT license. The Zenith name and eagle logo are trademarks of
Zenith Avgcxr LLP and are not covered by the MIT license (see `LICENSE`).
