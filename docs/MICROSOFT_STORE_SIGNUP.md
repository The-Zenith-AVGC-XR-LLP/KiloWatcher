# Microsoft Store: create the Zenith developer account

Goal: publish Kilowatcher in the Microsoft Store so users get no SmartScreen warning.
The Store signs the app and delivers updates. Registration is **free** for companies and
individuals (Microsoft dropped the $99 company fee in May 2026).

Source: Microsoft Learn, "Open a developer account" (updated 29 Oct 2026), and the Windows
Developer blog post of 7 May 2026.

## Before you start: have these ready

| What | Notes |
|---|---|
| **A work email on the company domain** | For example `apps@thezenithstudio.com`. **Gmail, Yahoo and similar addresses are refused** for company accounts. If the email domain doesn't match the company, Microsoft may ask for proof that you own the domain, such as the domain invoice or a registrar record. |
| **The LLP's exact legal name and registered address** | Copy them exactly from the Certificate of Incorporation. Changing them later restarts verification. |
| **A DUNS number** (optional, fastest) | With a 9-digit DUNS number, verification can finish in minutes. Without one, you upload documents and the review takes about 2–5 business days. Indian companies can get a DUNS number free from Dun & Bradstreet India. |
| **Business documents** (if no DUNS) | Any one of: the LLP Certificate of Incorporation (MCA), a government business registration or licence (for example the GST certificate), an official company-registry record (the MCA master data), or tax filings. Have a PDF ready. |
| **Store support contact** | An email (and, if you like, a website) that will be shown publicly on the Store listing. `https://kilowatcher.thezenithstudio.com` works as the website. |

## Which sign-in to use

- Use **either** a personal Microsoft account (Outlook/Hotmail/MSA) **or** a Microsoft 365 /
  Entra work account.
- With a work (Entra) account, the **whole organisation's tenant** is onboarded. Only the
  person who completes sign-up becomes Owner, and others are added later in Partner Center →
  Account settings → User management.
- An **Individual** account can't be converted into a Company account later. Choose
  **Company** from the start, so the app is published under the LLP's name.
- Use a sign-in that the company will keep long term, not one tied to a single person
  who might leave.

## Steps

1. Go to **https://storedeveloper.microsoft.com**. Microsoft says this is the only supported
   way to start company onboarding; other routes lead to the older process.
2. Choose **Company** → **Get started**.
3. Sign in with the Microsoft account chosen above.
4. **Due diligence check**: this runs automatically and must pass before anything else.
5. **Business verification**: enter the **DUNS number**, or upload **one business document**.
   Check the company details it shows and confirm them.
6. **Employment / contact verification**: enter the **company-domain work email** and
   confirm the code sent to it. If asked, upload proof that you own the domain.
7. Enter the **Store support contact details**.
8. Read and **accept the App Developer Agreement**.
9. Wait for verification: automatic checks take seconds, and a manual review takes about
   2–5 business days. You can appeal up to 3 times if a check fails. After approval it can
   take up to 30 minutes to show up in Partner Center.
10. In Partner Center → Apps and games → **New product → MSIX or PWA app** → reserve the
    name **Kilowatcher**.

## Then send Claude

- Confirmation that the account is verified, and that the name "Kilowatcher" is reserved.
- From Partner Center → the app → **Product identity**, copy these three values (they are not
  secret):
  - **Package/Identity/Name**
  - **Package/Identity/Publisher** (starts with `CN=`)
  - **Publisher display name**

Claude will then build the MSIX package with those values. In that build the app's own
installer and updater are switched off, because the Store does both. Claude also adds a
"Get it from Microsoft Store" button to the website. The free GitHub download stays as well.

## Not confirmed yet

- Microsoft's sign-up pages don't list supported countries. India is expected to work,
  but the sign-up form will show whether it does.
- Microsoft says MSIX packages get **free signing** through the Store. People who install
  from the Store therefore get no SmartScreen warning. The exe on GitHub stays unsigned
  and keeps the warning until there is a code-signing certificate.
