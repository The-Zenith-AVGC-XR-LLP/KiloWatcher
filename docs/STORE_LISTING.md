# Microsoft Store listing: Kilowatcher

Text and answers to paste into Partner Center → Kilowatcher → Submission.

## Pricing and availability
- Markets: all
- Pricing: **Free**
- Visibility: public

## Properties
- Category: **Utilities & tools**. Subcategory: none, or "Other".
- Privacy policy URL: https://kilowatcher.thezenithstudio.com/privacy.html
- Website: https://kilowatcher.thezenithstudio.com/
- Support contact: https://github.com/The-Zenith-AVGC-XR-LLP/KiloWatcher/issues
- Product declarations: none needed. It doesn't depend on Kinect, a pen, etc.
- System requirements: Windows 10 version 2004 or later, x64. An NVIDIA GPU or Intel CPU gives
  the best readings but isn't required.

## Age ratings (IARC questionnaire)
- Category: **Utility, productivity, communication or other app**
- No violence, sex, gambling, drugs or user-to-user chat
- No user-generated content is shared
- Shares location: **No**
- Collects personal info: **No** (optional Google sign-in stores data only in the user's
  own Drive)
- Expected rating: **3+ / Everyone**

## Store listing (English)

**Product name:** Kilowatcher

**Short description (up to 100 characters):**
See what your PC costs to run: live watts, kWh, cost and CO₂, app by app.

**Description:**
Kilowatcher shows what your PC really costs to run, in your own currency, on your own electricity tariff.

• Live power: GPU, CPU and the rest of your system in watts, read from the hardware's own sensors.
• Your real bill: today, this month and the month-end projection, using your home or office tariff, slabs and taxes included.
• Cost per app: see which game, render or script used the power, and what it cost.
• CO₂ footprint: the CO₂ your PC's electricity puts out, per day, month and app, based on your country's power grid.
• Works worldwide: pick your country, state and provider from 90+ countries, or enter your last bill for an exact rate.
• All your PCs: see home, office and studio PCs in one view, over your network or through your own Google account.
• AI tokens (beta): Claude Code usage per account and chat, limits, which account to use first, and what it would cost at API prices.

No tracking, no ads, no account needed. Everything stays on your PC. Kilowatcher is free and open source under the MIT license.

**What's new in this version:**
First Microsoft Store release.

**Features (one per line, up to 20):**
Live GPU, CPU and system power in watts
Today's and this month's electricity cost
Month-end bill projection
Energy and cost per app
CO₂ footprint per day, month and app
90+ countries, regions and providers
Exact rate from your own bill
Several PCs in one view
Light and dark themes
No tracking, no account, open source

**Keywords (up to 7):**
electricity, power usage, energy monitor, watt meter, electricity bill, carbon footprint, GPU power

**Screenshots** (1440 × 900 PNGs, the Store needs at least 1366 × 768):
1. `assets/screens/overview-dark.png`: Overview, live power and month projection
2. `assets/screens/apps.png`: Energy and cost by app
3. `assets/screens/pcs.png`: All your PCs
4. `assets/screens/tariff.png`: Tariff settings
5. `assets/screens/overview-light.png`: Light theme

**Store logo:** `assets/kilowatcher-logo.png` (1024 × 1024; the Store asks for a 1:1 image of
at least 300 × 300)

**Copyright:** © 2026 The Zenith AVGC-XR LLP

## Package
`release/store/Kilowatcher-<version>.msix`, built by `python tools/make_msix.py` once
`store/identity.json` has the Product identity values.

## Notes for certification (submission options → Notes for certification)
Kilowatcher is a full-trust desktop app (Python + WebView2). It needs runFullTrust to read
power sensors (NVIDIA nvidia-smi, Windows energy counters) and to serve its own UI on
127.0.0.1. No sign-in is needed to test it. All features work offline except optional
Google Drive sync between PCs. When installed from the Store, the app's own updater is
turned off; updates come from the Store.
