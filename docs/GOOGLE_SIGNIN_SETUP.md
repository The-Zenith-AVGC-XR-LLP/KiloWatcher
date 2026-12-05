# Turning on "Sign in with Google" (one-time, for the publisher)

End users never do this. Zenith Avgcxr LLP does it **once**, and every official build
of Kilowatcher then has a working **Sign in with Google** button.

Allow about 15 minutes. You need a Google account, and no billing is required.

1. Open <https://console.cloud.google.com/> and create a project, for example **Kilowatcher**.
2. **APIs & Services → Library**: enable the **Google Drive API**.
3. **Google Auth Platform → Branding** (the OAuth consent screen):
   - App name **Kilowatcher**, support email, and the Kilowatcher logo (`assets/kilowatcher-logo.png`).
   - Home page, privacy policy and terms links (a GitHub README section is fine to start).
4. **Data access → Add scopes**: `openid`, `.../auth/userinfo.email` and
   `.../auth/drive.appdata`. All three are *non-sensitive*, so no security audit is needed.
5. **Audience**: set the publishing status to **In production**. Google then asks for a short
   brand verification of the name, logo and links, which usually takes a few days. Until it's
   verified, users see an "unverified app" notice they can click past, and that's fine for testing.
6. **Clients → Create client → Application type: Desktop app**, name **Kilowatcher**.
   Click **Download JSON**.
7. Save that file as `kilowatcher\oauth_client.json` in this project, then run `build.ps1`.
   The build bundles it automatically.

## Notes

* For desktop apps, Google treats the client secret as *not confidential*, so shipping it
  inside the exe is the standard practice for installed apps. Keep it out of the public
  repo (it's in `.gitignore`), so forks register their own client and don't appear as
  "Kilowatcher by Zenith" on Google's consent screen.
* Users' data goes only to their **own** Drive, in the hidden app folder. Zenith runs no
  server and can't see anyone's data.
* Forks without the file get a build where the Google section says sign-in isn't
  included. LAN monitoring still works.
