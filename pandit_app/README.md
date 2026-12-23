# ECLIPTIQ — Android app

Ad-free sidereal chart app. Swiss Ephemeris calculates positions; the interpretations, event fits and relationship scores are traditional heuristics, not validated predictions or medical advice.

## Live sky

`mobile/www/cosmos.js` draws one background behind every screen: a WebGL nebula and a star field that takes shapes and reacts to touch. During onboarding, one question at a time, the stars spell the name, draw the chosen figure, form a constellation from the birth date and place both cities on a globe. The sky brightens with the birth time. In chat, the stars stream outward while an answer is being prepared.

The date-only constellation approximates the Lahiri sidereal Sun for 1800–2100 on the device and names both signs near a boundary. The rising sign shown at the end comes from the server's Swiss Ephemeris calculation. Reduced-motion settings stop the animation, and devices without WebGL show the stars alone.

## Chat formats

`mobile/www/rich.js` renders sanitized Markdown plus highlights, shaded callouts, sortable tables, checklists, timelines, option cards, Mermaid diagrams with zoom, expandable detail and tappable next questions. Select any text in an answer to ask about it. `backend/visuals.py` holds the format instructions given to the model.

Charts use calculated values. The model places `{{pulse}}`, `{{outlook}}` or `{{chart}}`, and the app fills them from the engine's report, stored with the message in `meta.visuals`. A chart the model writes itself is removed if any value was not in the data it received. Numbers in ordinary text and tables are not checked this way.

Libraries are pinned in `mobile/www/vendor/`, so chat works without a CDN.

## Readings

**Brief** has Today, Week, Month and Year. Today includes the Panchang for the user's current city. **Matrix** has Portrait (personality and life areas), Timeline (Vimshottari periods), Chart (wheel, Shadbala, yogas, Sade Sati, Mangal Dosha, Kaal Sarp) and Account.

- `backend/insights.py` calculates each reading and returns a list of plain-word findings plus a summary built from them. `backend/chart_text.py` holds the trait text.
- `backend/readings.py` asks the model to write the findings up. `problem_with` rejects text containing a number, date, planet or sign that is not in the findings, a day level that contradicts them, or a banned word. If every model fails, the summary stays. These checks catch invented facts, not every change of emphasis.
- `GET /api/insights/{week|month|year|portrait}` answers at once; `POST /api/insights/write` returns the written version. Text is saved in `readings` until the findings change.
- `POST /api/report` stores a user's report of AI text in `ai_reports` and removes the saved reading. Google Play requires in-app reporting for AI-generated content. There is no review screen yet; read the table directly.

Weeks run Sunday to Saturday. A year is twelve months from the current month.

## Orbit

Add a person with permission. Use a unique name and a relationship (or Other with a custom label). Search for the birth town or enter its name and signed latitude/longitude manually. With no clock time, only the range of Moon signs and Nakshatras for that local date is shown. With a recorded time, add dated milestones for an optional comparison. The recorded time remains active unless you choose the estimate.

On both forms, Other milestones are saved without scoring by default. To score one, choose the closest existing rule under **Compare as**. Contact inputs and comparison results are stored together in the contact's `natal_summary_json.orbit` object; editing by ID replaces that snapshot. The pre-existing `dob_iso` holds the original birth date/time. Orbit comparisons use local note parsing, not the cloud extractor. Ask uses the selected chart, not the full contact list. Chat and topic memories have separate retention from Orbit; deleting a contact does not erase earlier chats.

Run `./.venv/bin/python -m unittest -v test_orbit test_rich_chat test_essence_memory test_readings` from `backend/` for the isolated integration tests. Keep development OTP preview local and use synthetic data until production authentication is configured.

---

## 1. Architecture Highlights

1. **Zero-Cost Email OTP Authentication (`backend/auth_service.py`):**
   - 6-digit hashed OTP + 90-day `HS256` JWT session.
   - Works immediately in local dev (with tap-to-fill OTP banner) and switches automatically to live email delivery when you paste free SMTP credentials (e.g., Gmail App Password, Brevo Free 300/day, or Resend Free 3,000/mo) in `backend/.env`.
2. **Second-by-Second Astro-Plane Calibration (`backend/astro_generalizer.py`):**
   - Resolves exact historical timezone offsets (`TimezoneFinder` + IANA `ZoneInfo`) for any birthplace & date worldwide.
   - Compares chart groups against dated milestones, then samples shortlisted groups at one-second intervals using Pranapada and Kunda. The resolution of the comparison does not establish the true time to the second.
3. **3-Layer Continuous Essence Persistence & Fast Identifier Lookup (`backend/thematic_memory.py`, `backend/db.py` & Phone `IndexedDB`):**
   - **Layer 1 — Bounded 30-Day Raw Scrollback (`chat_messages` + `EcliptiqPhoneDB`):** Keeps raw chat scrollback for 30 days (`analyzed_at` + `essence_key` tracked per turn; older raw messages auto-pruned).
   - **Layer 2 — Continuous Chat Essence Ledger (`chat_essences`):** A serialized background analyzer distills every substantive exchange (and merges follow-ups on the same thread) into its **Crux, User Intent, Primary/Secondary Themes, Key Takeaway, Entities, and `#identifiers`**, surviving beyond the 30-day raw message prune.
   - **Layer 3 — Sub-Millisecond Query Identifier Index (`essence_identifiers` + FTS5 `chat_essences_fts` + 7 `thematic_memories` Buckets):** Maps `#tags`, places, people, dates, slugs, and Porter-stemmed terms so next-time queries and the Ask/Memory search bars retrieve exact prior essences in `<2 ms`.
4. **Native Android Project (`mobile/android/`):**
   - Generated via `@capacitor/android` (`appId: com.vedicpandit.seva`).

---

## 2. Run & Test Right Now (Browser / Mobile Preview)

```bash
./pandit_app/start_app.sh
```
Open **`http://127.0.0.1:8899`** for onboarding, OTP login, city search, birth-time comparison, Orbit, Ask and Memory.

---

## 3. Build and test the Android app

Capacitor 8, targeting Android 16 (API 36), which Google Play has required for new apps since 31 August 2026. Runs on Android 7 and later.

**Once per computer:** `brew install --cask android-studio android-commandlinetools` and `brew install openjdk@21`, then install `platform-tools`, `platforms;android-36` and `build-tools;35.0.0` into `~/Library/Android/sdk` with `sdkmanager`. In Android Studio, set the Gradle JDK to 21; its bundled Java 25 is too new for this Gradle.

**On a phone:** turn on Developer options, then USB debugging, and connect the cable. With the backend running on port 8899:

```bash
cd pandit_app/mobile
npm run phone
```

This syncs the web files, builds, installs and opens the app. It also forwards the phone's `localhost:8899` to this computer over USB; run it again after reconnecting the cable.

- Build output and Gradle's cache go to `~/.ecliptiq-android-build`, because cloud-sync folders corrupt them. `android/gradle.properties` holds that path.
- Debug builds may use plain http. Release builds may not, so a release needs the backend on a public https address.
- The daily alert is scheduled for the next six days and renewed each time the brief loads. Android delivers it between 7:00 and 8:00.
- `./gradlew bundleRelease` makes the `.aab` for Google Play. It is unsigned until a signing key is set up.

---

## 4. Server and publishing

The public source is at <https://github.com/ssin25/ecliptiq>. `python3 pandit_app/deploy/publish.py` copies the app into `~/ecliptiq` without family data; commit and push there to release. GitHub tests and builds it, and the server pulls the new version within a few minutes.

- **Server:** create it with `deploy/server-setup.sh` as its start-up script, then run `deploy/configure.sh SERVER_IP` once to enter the Gemini key and mail settings. They stay on the server.
- **Health:** `GET /healthz` and `GET /readyz`.
- **Data:** the `ecliptiq_data` Docker volume holds the database and the five latest backups. Keep a copy off the server as well.
- **Run the image by hand:** `docker build -f pandit_app/Dockerfile -t ecliptiq-api .` from the repository root (in the published copy, `docker build -t ecliptiq-api .`).

## Licence

AGPL-3.0-or-later, see [LICENSE](LICENSE). Swiss Ephemeris is used under its AGPL option, so every release and public server must come with its source. The publish step and the source link in Matrix → Account take care of that. Check `publish.py` output before each push.
