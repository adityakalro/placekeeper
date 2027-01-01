# Placekeeper

Placekeeper helps you pick up where you left off across Send to Kindle documents, an X4 running CrossPoint, and Libby audiobooks. It runs on Linux, including a Raspberry Pi Zero 2 W running DietPi, or on Android through Termux. Open the private web page and click **Sync now** whenever you want to transfer your place.

## Before you start

- A Linux host or an Android device with Termux. You need Git to clone the repository and Python 3.13 or newer to run it.
- An Amazon account with a **Send to Kindle** personal document and the matching EPUB uploaded to **Placekeeper**. Use the same ebook edition in both places.
- At least one sync destination. Use the sync account configured on your **CrossPoint X4**, an active **Libby audiobook loan**, or both.

Each installation uses one household’s accounts. The included Kindle catalog uses uploaded EPUBs to match editions; Readest is optional. Additional plugins can provide their own verified catalogs. Kindle positions are approximate to a location bucket, and Libby positions are approximate within matched chapters. Placekeeper can build maps for Send to Kindle documents and supported Kindle Store books. Store maps align named and numbered sections and estimate positions within each section.

## 1. Install Placekeeper

From a Linux or Termux shell, clone into your home directory and run the installer as your regular user:

```sh
cd ~
git clone https://github.com/adityakalro/placekeeper.git
cd placekeeper
bash install.sh
```

The installer creates a virtual environment in the checkout and stores configuration, credentials, and book maps in `~/.config/placekeeper/`. On Linux, Git and Python 3.13 or newer with venv and pip are prerequisites. If your distribution lacks them, ask an administrator to install them first. On Termux, install Git with `pkg install git`. The installer then uses Termux's package manager for the remaining prerequisites.

Edit `~/.config/placekeeper/web-config.json` as your regular user to change the web port or allowed networks. Restart Placekeeper after editing it. Existing checkouts with a `.private` directory or symlink continue to use it. To choose a different data directory, set `PLACEKEEPER_DATA_DIR` before both installation and startup.

## Upgrading an existing installation

Use the [upgrade guide](docs/upgrading.md) instead of pulling new code into a running
installation. `bash upgrade.sh` backs up private data and the old environment,
updates dependencies, checks startup, and rolls back on failure. Add `--service`
for systemd or `--termux-service` for a supervised Termux installation. The guide
includes a bootstrap command for older commits without this script.
Existing accounts, maps, progress, schedules and email duplicate protection are
preserved. Readest remains optional; Send to Kindle email is opt-in.

## 2. Start the private web page

```sh
.venv/bin/python -m placekeeper.web.app
```

Open [Setup](http://127.0.0.1:8780/setup) in a browser on the host. If the host is a headless Pi, leave Placekeeper running and open a second terminal **on your computer**. Forward the port over SSH, substituting your own SSH username and Pi address:

```sh
ssh -N -L 127.0.0.1:8780:127.0.0.1:8780 YOUR_USER@YOUR_PI_HOST
```

Keep the tunnel open while using the same [local Setup address](http://127.0.0.1:8780/setup).

### Run in the background and start at boot

- **Linux and DietPi.** Run the command above as your regular user for a foreground session. For a system-wide service that starts at boot, install the included systemd service and run `sudo systemctl enable --now placekeeper-web.service` to start it now and at boot. See the [Linux service guide](docs/deployment.md#2-start-the-service-and-connect-accounts) for service installation and private network access.
- **Termux.** Install `termux-services`, register Placekeeper with its supervisor, and run `sv-enable placekeeper` to run it in the background. Install Termux:Boot and add the startup script to bring it back after an Android reboot. See the [Termux guide](docs/termux.md#run-in-the-background) for the exact commands.

## 3. Connect your accounts

| Service | What to do in **Setup** |
| --- | --- |
| Kindle | Approve device registration and start Amazon sign-in. Sign in on Amazon, then paste the full address of the completion page into Placekeeper and select **Complete connection**. |
| Readest | Select **Get Readest code**, open the approval link, and approve the reader in Readest. Return to Placekeeper and select **Check approval**. |
| CrossPoint | Enter the sync username and password configured on the X4. Approve saving the sign-in key and select **Connect CrossPoint**. |
| Libby | Select **Get Libby code**. In Libby, use **Menu → Copy To Another Device** and enter the code. Return to Placekeeper and select **Check connection**. |

Once Setup says **Ready to sync**, return to the **Sync** page. The credentials are saved with owner-only permissions in your Placekeeper data directory. **Disconnect** removes a connection from this installation. Manage remote device or reader grants in the provider’s account settings.

## 4. Sync your first book

1. Send the EPUB to Kindle with **Add to your library** enabled. Upload the same edition using **Upload book** on the Placekeeper Sync page.
2. Open the personal document on Kindle, turn a page, and sync Kindle. If you use an X4, add Placekeeper’s `/opds` catalog in the X4 OPDS settings, download the EPUB, enable **Send Metadata** in its sync settings, and run **Sync Progress** in the book. Keeping the supplied filename and filename-based matching also supports the legacy fallback. If you use Libby, open the matching audiobook loan, listen briefly, and sync your shelf.
3. In Placekeeper, click **Find new books** to discover the book and build its map. A long book can take a minute or more on a small Pi. When discovery finishes, click **Sync now** to transfer progress. Each job shows its own result.
4. On the destination, use **Sync Progress** on X4, **Sync to Furthest Page Read** on Kindle, or **Shelf → Actions → Synchronize Shelf** in Libby. Open the book or audiobook to pick up the saved position.

For future handoffs, sync the device you were using before clicking **Sync now**. Placekeeper compares mapped reading and listening positions and moves readers forward to the furthest position. It suppresses echoes from its own earlier writes. In **Setup**, you can enable automatic progress sync every 30 minutes. It starts off disabled, and the Sync page shows whether it is on. Both **Sync now** and the schedule use existing maps. Use **Find new books** when you add a title, or enable automatic discovery every six hours in Setup. Discovery validates chapter mappings and activates successful maps. If Libby has no saved position, the discovery result asks you to open and sync the audiobook once.

## How Find new books selects titles

With Libby and CrossPoint connected, Placekeeper starts with active Libby audiobook loans. It matches the title and author to the EPUB library catalog and checks for a saved X4 position by matching the EPUB title and author to CrossPoint’s document metadata, falling back to the mapped filename ID when metadata is unavailable. Then it checks the Kindle library for a matching personal document or Kindle store book. Run **Sync Progress** on the X4 once for a book to make it discoverable. Enable **Send Metadata** on the X4; keeping the downloaded filename preserves compatibility with older firmware and servers.

Discovery includes titles available to a pair of readers. Kindle–X4 and Kindle–Libby use the Kindle edition map. X4–Libby can use an uploaded EPUB directly when Kindle is absent or its edition cannot be mapped. The results also show Kindle mapping failures for review. When both copies map to the same EPUB, the verified personal document takes precedence. For Store editions, Placekeeper downloads chapter and location data using the connected Kindle device and a compatible Amazon voucher. If Amazon denies delivery or the chapter sequences disagree, the Store copy stays out of progress sync. If a mapped book is missing from Libby or the X4, the other two readers can still sync when both have saved positions.

## Using only some services

For the built-in catalog, Kindle and your EPUB library provide the book maps. Connect CrossPoint, Libby, or both. A book can sync between any two connected reading services with saved positions. A missing X4 position or an unread Kindle copy can be left out of an audio handoff. An audiobook loan without saved listening progress leaves Kindle and X4 on their normal ebook sync path. When fewer than two positions are available, the book is skipped.

If a connected service returns a connection or authentication error, Placekeeper reports it for that book. It can still process the other books in the job.

## If a book does not sync

An interrupted write may need a check on the destination. Run `.venv/bin/python -m placekeeper.sync.recovery` on the host using the Placekeeper service account and data directory. If the target landed, run **Sync now** to verify it. If the destination has settled and the write did not land, use `--clear JOURNAL_ID` and run **Sync now**. Placekeeper rechecks the readers before resuming a partial handoff.


- **Waiting for an EPUB:** Upload the matching edition to Placekeeper and the Kindle copy is in your Send to Kindle library.
- **Missing X4 progress:** Enable **Send Metadata**, then open the book on the X4 and select **Sync Progress**. For older firmware or servers, keep the mapped filename and filename matching mode. Duplicate metadata matches require a matching file hash or known filename binding; otherwise Placekeeper asks you to resolve the copies.
- **Libby title or chapters could not be matched:** Check that the active loan is the same book and author. Audio sync needs a compatible chapter sequence.
- **Connection failed:** Check **Setup**, your network, and your device’s cloud sync. The providers’ unofficial endpoints may change.

## Onboarding and maps

```sh
.venv/bin/python -m placekeeper.sync.onboarding
```

The page runs this step on demand. A separate `python -m placekeeper.sync.onboarding --watch` mode is available, but do not enable the old timed service alongside the manual page if you want fully on-demand behavior.

Titles narrow candidate EPUBs; metadata alone never establishes a match. Identical normalized reading text is verified in full and mapped by character index, followed by at least 95% of 40 coordinate round trips. Differing text uses distributed context checks and may qualify for the approximate chapter fallback. Quarantined books are retried when the catalog changes. Title metadata with no plausible candidate waits instead of bulk-downloading unrelated documents.

The X4 identity adapter reads CrossPoint’s document catalog once per progress job and matches normalized EPUB title and author. A unique match supplies the server document ID regardless of filename or hash mode. Duplicate matches use a verified EPUB partial-binary hash or an existing matching filename binding; unresolved duplicates are reported instead of guessed. Missing metadata or an older server retains the filename-MD5 fallback (legacy Readest downloads use `Title.epub`). Interrupted writes remain pinned to their original document ID. Title/author matching identifies the record; it does not replace edition validation or the position map.

Private output:

Paths below are relative to the Placekeeper data directory.

- `onboarding/ready-profiles.json`: the accepted-profile registry; do not glob old profiles.
- `onboarding/books/<document>/profile.json`: EPUB/KFX fingerprints and validation.
- `onboarding/state.json`: completed library cursor, jobs, retries, and cache fingerprints.
- `manual-sync/`: private before-write snapshots and verification records.
- `web-last-sync.json`: last manual job result.

Automatically generated profiles remain marked `ready_for_dry_run`; this records structural validation, not a per-book physical handoff test. The Sync page can apply handoffs on demand, and enabling automatic progress sync in Setup allows scheduled handoffs.

Library pagination must complete before the cursor is committed. Cache changes trigger rebuilds. Unchanged library EPUBs are reused, and successful audiobook chapter validation is cached by the EPUB fingerprint and chapter timings; changed inputs trigger revalidation. File fingerprints are streamed to avoid loading entire books just to hash them. Removed or newly ambiguous matches leave the ready registry. Only one manual job runs at a time, and every handoff rechecks the connected readers before writing.

To preview a handoff using the same planner as **Sync now**:

```sh
.venv/bin/python -m placekeeper.sync.preview
```

The preview uses the connected services and mapped books from your installation. The older `placekeeper.sync.dry_run` command is an alias for this preview and accepts the same `--data-root` option.

## Code layout

Service adapters live in `placekeeper/plugins/`. The sync jobs in `placekeeper/sync/` match books and decide which positions to update. Shared text and chapter maps live in `placekeeper/mapping/`, and the web server and templates live in `placekeeper/web/`. Tests and synthetic fixtures are under `tests/`, and systemd units and configuration examples are under `deploy/`.

The [memory efficiency notes](docs/performance.md) describe worker isolation, deferred map loading, shared indexes, and measured DietPi results.

Add a reader or catalog by installing a plugin package. The [plugin guide](docs/plugins.md) describes the contract and shows how to test a fourth reader.

## Tests and privacy

```sh
.venv/bin/python -m unittest discover -s tests -v
```

The [synthetic test EPUB](tests/fixtures/Placekeeper%20Progress%20Test.epub) contains synthetic test prose. Real books, reading history, credentials, personal host details, and account-specific experiments are excluded. Optional real-book checks require a local profile supplied through `PLACEKEEPER_TEST_PROFILE`.

See [sharing guide](docs/sharing.md) for the publication boundary. The implementation is a personal prototype, using unofficial service endpoints.

Protocol references: [Kindle registration research](https://github.com/mkb79/kindle), [personal-document KFX delivery](https://github.com/kafkasl/ksync), [Readest reader APIs](https://github.com/readest/readest/tree/main/apps/readest-app/src/app/api/crosspoint), and [CrossPoint Sync API](https://github.com/crosspoint-reader/crosspoint-sync/blob/main/docs/API.md).

### How sections line up across readers

The EPUB supplies a common text offset for CrossPoint, Kindle and Libby. For slightly different Send to Kindle editions, discovery verifies the text around each table-of-contents entry in both directions. Sync prefers an exact passage match and can estimate within the verified section if the surrounding text differs. Kindle Store maps use location ranges. Libby uses elapsed time within the corresponding section, so narration speed, introductions and omissions can affect precision.

The shared matcher keeps the parent story or part when available. It recognizes named sections, numbered series with subtitles, Roman numerals, and spoken chapter numbers. Repeated chapter numbers must occur in the same order. A small parent spelling difference needs a unique matching sequence of at least three distinct child headings. Ambiguous named sections remain unmapped. An unsupported destination is skipped so that the other readers can still sync.

After upgrading, run **Find new books** once or wait for scheduled discovery. Placekeeper checks old section maps against cached Kindle material, verifies the previous boundaries, and publishes the replacement using the same edition identity. Existing progress receipts remain usable. If verification fails, the original map remains active and discovery reports the pending upgrade. Full-text maps need no migration.

Expand **Discovered books** to see matched sections, EPUB text coverage, the matching method and a sample of missing headings. Discovery checks three positions in each matched audio section and reports when the saved listening position is outside the map. For a preview without changing progress, run `.venv/bin/python -m placekeeper.sync.preview`.

#### Correct a Libby track label manually

For an ambiguous name, look up the book’s `recording` value in `web-last-discovery.json` in the private data directory. Create `section-aliases/<recording>.json` there. Use exact, unique Libby track names as keys and the corresponding headings as values. Include the story prefix when it distinguishes repeated sections.

```json
{"The Orchard - Early Years": "The Orchard - Prologue"}
```

The correction applies only to the verified EPUB and that recording’s chapter list and timings. It goes through the same order and boundary checks. Preview before syncing, then run **Find new books** to refresh coverage. Delete the correction file to restore automatic matching.

## Pausing individual books

After a progress sync, the Sync page's **Your books** table lists mapped books.
Each book defaults to **Automatic**: Placekeeper pauses progress writes when any
available reader is at least 99.5% complete, or every available position with a
known completion fraction is within the first 0.1% and no position has unknown
completion. These are estimates from text position or audiobook elapsed time;
appendices and introductions can affect the result. Missing progress alone does
not establish that a book is unstarted.

Choose **Reading** to bypass automatic detection, or **Not started**, **Finished**,
or **Paused** to prevent syncing that book. These overrides apply to both manual
and scheduled progress sync. Automatic mode checks positions on later runs and
resumes when they leave the paused range. Manual pauses remain until changed and
skip reader sessions. Discovery keeps the book's mapping available. Settings are
stored privately in `book-status.json` under the configured data directory and
survive restarts and remapping of the same book key. Preview does not save status.

## Health, alerts, and automatic retries

Open **Setup → Health, alerts, and retries** to configure on-page alerts, retry
limits, and stale-job thresholds. Defaults are two extra attempts for failed
scheduled jobs, after 5 and 10 minutes. Delays double with each retry and are
capped at 60 minutes. Manual runs do not schedule automatic retries; they reset
that job's pending retry cycle. Regular scheduled runs begin a fresh retry cycle.
Disabling a schedule or automatic retries cancels its queued retries. Retry
budgets and due times survive a service restart.

Retries re-read service positions and retain the normal sync journal protections.
Unconfirmed writes, changed-during-sync results, and known recovery-required
states never queue an automatic progress retry. Book matching failures that need
manual review are reported without a fast retry. Discovery's per-book retry
eligibility (including Amazon delivery backoff) still applies.

The Sync page shows installation health, last successful jobs, queued retries,
and recent alerts. Health checks run every minute. Default stale thresholds are
90 minutes for scheduled progress sync and 18 hours for discovery; disabled
schedules do not trigger stale warnings. Repeated failures are grouped into an
incident, and successful recovery resolves it. The private history retains the
latest 50 incidents and displays the latest 10. Alerts are on-page only; nothing
is sent by email or to an external notification service. Use **Create test alert**
in Setup to verify the history without running a sync.

`GET /api/health` is available through the same private-network restrictions as
the page. It returns HTTP 200 when healthy and 503 when attention is needed.
Settings and history live in private `health-config.json` and `health-state.json`
files in the configured data directory.

## Removing books from sync

On the Sync page, choose **Remove from sync** beside a book in **Your books**.
It leaves the active list and is excluded from both manual and scheduled progress
sync before its map or readers are loaded. Open **Removed books** and choose
**Restore** to bring it back with its previous reading-status setting.

Removal is local to Placekeeper: it does not delete library books, loans, maps,
reading positions, or recovery journals. It survives restarts and rediscovery of
the same book. A separately imported edition can appear as another entry.
Discovery can still list a removed title found in your libraries, but it will not
restore it to active syncing. The discovery results list is collapsed by default;
use **Discovered books** to show or hide it. Polling does not reopen the list.

### Local EPUB library and X4 downloads

Readest is optional. On the Sync page, choose an EPUB and select **Upload book**.
Files are stored privately under `<data-root>/library`, with a 64 MiB upload limit.
Uploads stream to disk; expanded archives are limited to 256 MiB and 10,000 entries.
Identical uploads reuse the same library entry. Uploads do not change reading positions.

Add `http://<your-pi-address>:8780/opds` under your X4's **OPDS Servers** settings.
Open its OPDS browser and download the book. Enable **Send Metadata**, then open
the book and choose **Sync Progress**. Keep the supplied filename and filename-based
matching if you need compatibility with older firmware or servers.
Select **Find new books** in Placekeeper to build the matches and maps.
The catalog shows a short edition suffix to preserve a stable filename; title and author
inside the EPUB stay unchanged. The X4 must be able to reach the Pi; normally use its LAN address while at home.
The Placekeeper upload page remains accessible over your existing WireGuard VPN.
The OPDS feed and EPUB downloads use the same private-network restrictions as the app.

Kindle personal documents still need to be sent through Send to Kindle separately.
Existing Readest connections and maps continue to work; disconnecting Readest does
not delete uploaded EPUBs. For existing X4 books, downloading an uploaded copy with
its new filename can create a separate X4 progress identity, so sync the new copy
once. If multiple copies have the same metadata, keep only the intended copy or
retain the mapped filename so Placekeeper can disambiguate them.

### Send an uploaded EPUB to Kindle

New EPUB uploads automatically get an Xteink copy when resizing oversized
JPEG or PNG images to fit the X4 screen makes the file smaller. The OPDS
catalog offers that copy, and the library shows a **Download for Xteink**
action when one is available. Ordinary downloads and **Send to Kindle** use
the original EPUB. ACSM uploads and protected EPUBs are not optimized.

The Xteink copy preserves the spine, XHTML, chapter labels, and image paths.
Placekeeper recognizes both copies when CrossPoint uses content matching.
Kindle indexing and Libby chapter alignment continue to use the original EPUB.

In **Setup → Send to Kindle email**, save your SMTP server, port, TLS mode,
username/app password, approved sender email, and Kindle's `@kindle.com` address.
Use TLS on port 465 or STARTTLS on port 587 as required by your provider.
Add the sender to Amazon's **Approved Personal Document Email List** and enable
**Personal Document Archiving** if you want the resulting document discovered
and mapped by Placekeeper. Amazon may require an email verification step.

Uploading does not send anything. In **EPUB library**, press **Send to Kindle**
next to the book. The email attachment retains the EPUB filename; email delivery
supports EPUBs up to 20 MiB (your provider may impose a lower limit).
**Email sent** means the SMTP server accepted the message, not that Amazon has
finished processing it. Kindle library discovery remains a separate job.

Credentials are stored in `<data-root>/kindle-email.json`, mode 0600, and are
never returned to the browser. A blank password preserves the saved password.
Removing email settings removes the credentials but preserves delivery history.
`kindle-email-deliveries.json` prevents sending the same EPUB fingerprint twice
to the same Kindle address, including after restarting or re-uploading it.
Explicit SMTP rejections can be retried by pressing the button again. A crash
or lost delivery acknowledgement leaves the result uncertain and blocks resends;
check Kindle and your email provider before manually reviewing that ledger.
No scheduled job sends or retries email.

Email delivery runs in a short-lived process and exits after each button action,
so attachment buffers are not retained in the web server. A send has a three-minute
deadline; an interrupted or uncertain send remains protected against duplicates.

## Everand

Enable [manual Everand checkpoints](docs/everand.md) in Setup to keep separate ebook and audiobook positions on one uploaded EPUB. Preview a handoff and move there yourself in Everand. No sign-in or background access is required by Placekeeper.
