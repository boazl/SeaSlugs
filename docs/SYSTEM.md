# SeaSlugs.org.il — System Reference

> This document is for Claude Code and any other developer working on the SeaSlugs site. It describes
> what the system is for, how it is built, the rules it follows, and how to change it safely. It contains
> enough detail to rebuild the system from scratch.
>
> Last verified against the code: 2026-11-04 (git `main` + the news & activity page, migration `0087`).
> Repository: `https://github.com/boazl/SeaSlugs` · Local copy: `/Users/boazliebes/SeaSlugs` (macOS)
>
> Companion files: `CLAUDE.md` (short working rules, read first), `TABLE-TRANSFER.md` (data-transfer
> procedure, Hebrew), `DIVE-TRIPS.md`, `RENDER.md`, `LOCAL-COMMUNITY.md`, `GALLERY-SAMPLES.md` (historical
> setup notes; some parts are outdated, and where they conflict with this file, this file is right).

---

## 1. Purpose

**SeaSlugs** ("חינניות ים") is a bilingual (Hebrew / English) website for researching and showing sea slugs:
nudibranchs and other opisthobranchs.

- **Content:** photos and YouTube videos of sea slugs from the owner's dives and from community members,
  organised by species, by taxonomy (order → sub-order → superfamily → family → genus → species) and by
  geographic area.
- **Scientific focus:** the Israeli Mediterranean, especially Lessepsian migration (species entering
  from the Red Sea) and species turnover as the Mediterranean becomes more tropical with global warming.
  The collection itself is international (mostly the Philippines, plus the Red Sea, Solomon Islands, Fiji
  and others), and the site must never describe it as mainly Israeli.
- **Community:** members register, add observations (תצפיות), manage dive trips, and find macro-diving
  partners.
- **Owner / sole administrator:** Boaz Liebes (`boazl`). Address him in Hebrew in the masculine form. He
  writes in Hebrew. Code, comments and commit messages are in English.
- **Inspiration:** the field-guide style of putsker.co.il, but for sea slugs only.

## 2. Environments, addresses and hosting

| | Local (development) | Production |
|---|---|---|
| Where | Boaz's Mac, `/Users/boazliebes/SeaSlugs` | Render web service, `seaslugs.onrender.com` |
| Public address | `http://127.0.0.1:8000/` | **https://seaslugs.org.il/** (custom domain; `www.` too) |
| Database | `./db.sqlite3` (not in git) | `/var/data/db.sqlite3` on a Render persistent disk |
| Media | `./media/` (not in git) | `/var/data/media/` |
| Backups | `./backups/` | `/var/data/backups/` (one is made automatically before each deploy) |
| `DEBUG` | True | False (`PRODUCTION=True`) |
| Python | 3.13 (`.venv`, `.python-version` = 3.13.15) | Render's Python 3 |

**The two databases are separate copies and never sync automatically.** Code moves through git; data
moves only through the admin transfer tools (§10).

### Render configuration (see `RENDER.md`)

- **Service:** one paid instance with a persistent disk mounted at `/var/data`. Branch `main`, empty
  root directory.
- **Commands:** build `bash build.sh` (pip install + `collectstatic`), start `bash start.sh`, health check
  path `/healthz`, no pre-deploy command (the disk is not available during that phase).
- **`start.sh`:**
  1. Checks that `/var/data` exists and is writable.
  2. Makes a verified SQLite backup (`backup` API + `PRAGMA integrity_check`) to
     `/var/data/backups/before-deploy-*.sqlite3`.
  3. Runs `migrate --noinput`.
  4. Starts `gunicorn config.wsgi --workers 1 --threads 8 --timeout 300`. One worker is deliberate:
     SQLite allows a single writer. 8 threads (was 2, until 20/12/2026): crawler bursts (a mobile-Chrome crawler on
     16/12/2026, OAI-SearchBot on 19/12/2026) took both threads, Render's 5-second `/healthz` check waited in the
     queue and Render restarted the service. Together with the `/catalog.js` cache and the robots.txt rule for the
     rating endpoints (below). Tests: `test_catalog_cache`.
     The 0.5-CPU instance still stalled ~30 s under a vulnerability scanner's burst (20-21/12/2026: Python runs one
     thread at a time, more threads add no CPU), so since 21/12/2026 a **per-IP request limit** guards it
     (`observations/throttle.py`, `ThrottleMiddleware` right after WhiteNoise): more than `THROTTLE_REQUESTS` (30)
     page requests in `THROTTLE_WINDOW_SECONDS` (10) -> 429 + Retry-After for `THROTTLE_BLOCK_SECONDS` (60), one
     `seaslugs.throttle` warning line in the Render log per block. Not counted: `/healthz`, `/robots.txt`, `/admin/`,
     static / media / file paths, an observation's photo / rating / viewed / local-video (`/catalog.js` and
     `/sitemap.xml` are counted). Search-engine crawlers (Googlebot, bingbot ...) are never blocked. Live site only
     (`THROTTLE_ENABLED = PRODUCTION`, off in tests). Client IP = the first X-Forwarded-For address
     (`activity.client_ip`). Tests: `test_throttle`.
     22/12/2026: a species page shared on Facebook (link-preview crawler + visitors from the app, many IPs) still
     saturated 0.5 CPU, so the service moved to the 1-CPU plan (`1c-2g`) and the public species / genus / family /
     order pages got a **short-lived copy for anonymous visitors** (`observations/page_cache.py`, wrapped in
     `config/urls.py`): GET, anonymous, no session / messages cookie; keyed by address + `get_lang` + the analytics
     opt-out cookie; fbclid / gclid / utm_* dropped before rendering; `PAGE_CACHE_SECONDS` (300, 0 in tests) in the
     `pages` local-memory cache (max 1500 entries); emptied by any catalogue save (`catalog_cache.invalidate` bumps
     the version); the CSRF token is stored as a placeholder and each served copy gets the visitor's own
     (`get_token`); only 200 answers. Tests: `test_page_cache`.
     28/12/2026 (1 CPU): a crawler walking the family / order pages one by one (each page new, so no page copy helps)
     hit 100% CPU: every page rebuilt `views.gallery_areas` (~half its cost). It is now kept with the catalogue
     (`catalog_cache.cached_value`, `CATALOG_CACHE_SECONDS`, emptied by any save; each call gets its own pickled copies):
     a family / order page costs about a quarter of before. Tests: `test_catalog_cache`.
- **Deploys:** auto-deploy on commit. A push to `main` deploys.
- **Environment variables:**
  - `DJANGO_ENV=production`
  - `DJANGO_SECRET_KEY`
  - `SEASLUGS_DATA_DIR=/var/data`
  - `DJANGO_ALLOWED_HOSTS=seaslugs.org.il,www.seaslugs.org.il` (Render adds `RENDER_EXTERNAL_HOSTNAME` itself)
  - `GOOGLE_SITE_VERIFICATION` (Search Console meta tag content)
  - `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`
  - `DEFAULT_FROM_EMAIL`
  - `OWNER_NOTIFICATION_EMAIL` (the owner's address for the site-activity e-mails, `owner_notify.py`; also the
    fallback recipient of the sign-up and support e-mails below)
  - `NEW_USER_NOTIFICATION_EMAIL` (recipient of the new-sign-up notice; blank = `OWNER_NOTIFICATION_EMAIL`)
  - Support (§7.7): `SUPPORT_ENABLED`, `PAYPAL_SUPPORT_URL`, `PAYPAL_WEBHOOK_ENABLED`, `PAYPAL_ENV`,
    `PAYPAL_CLIENT_ID`, `PAYPAL_CLIENT_SECRET`, `PAYPAL_RECEIVER_ID`, `PAYPAL_SUPPORT_ITEM_ID` (optional),
    `SUPPORT_NOTIFICATION_EMAIL` (blank = `OWNER_NOTIFICATION_EMAIL`)
- **Never** put secrets in the repository. `.secret_key`, `.env`, `*.sqlite3`, `media/`, `backups/`,
  `staticfiles/`, `*.docx` and Google Docs exports are in `.gitignore`. A Google Docs HTML export once
  leaked API keys into git and triggered a GitHub secret-scanning alert.

### Domain

- `seaslugs.org.il` was bought instead of the originally planned `seaslugs.co.il`.
- DNS points the domain at Render. The `django.contrib.sites` row (migration `0029`) is fixed to
  `seaslugs.org.il`, so the sitemap and robots.txt always use the real domain, whichever host served the
  request.
- Production forces HTTPS: `SECURE_SSL_REDIRECT`, secure cookies, HSTS for 3600 s, and the
  `X-Forwarded-Proto` proxy header.
- In October 2026 the Hebrew University network blocked `seaslugs.org.il` because of the reputation of
  Render's shared IP. The block was removed and the issue is closed. Cloudflare was considered and not
  adopted.

### Publishing code (the owner does this, never Claude)

- **Process:** Boaz runs `___Publish SeaSlugs.command`, which runs `scripts/publish.py`. The script:
  1. Checks that the branch is `main` and the remote is `boazl/SeaSlugs`.
  2. Refuses paths that look like a database, a backup or a secret.
  3. Fetches, and refuses if GitHub has commits the Mac lacks.
  4. Lists the files and asks for `YES`, then for a description.
  5. Runs `git add` on the listed files, commits and pushes. Render then deploys.
- **Your part:** leave changes uncommitted (or commit locally only if asked), tell Boaz which files will
  be published, and suggest a one-line English description.
- **Code only:** publishing never transfers data. Data moves through §10.

## 3. Technology stack

- **Django 5.2 LTS** (`Django==5.2.17`), a single app `observations`, project package `config`.
- **SQLite** in both environments (`OPTIONS: timeout 20`). No Postgres. Keep queries simple, and expect
  "database is locked" if two writers collide.
- **gunicorn** with **whitenoise** (static files, `CompressedManifestStaticFilesStorage`).
- **Pillow** for image validation, resizing and re-encoding. **pypdfium2** renders PDF pages to
  thumbnails.
- **Front end:**
  - Plain HTML/CSS/vanilla JS. No build step and no framework.
  - The public gallery is a hand-written single-page script in `dist/`.
  - Server-rendered pages use Django templates with inline CSS/JS.
  - YouTube videos are embedded from `youtube-nocookie.com`.
- **Analytics:** Google Analytics 4, tag `G-CPGTC09P2P`.
- **No other services:** no CDN, no queue, no cron, no external storage. Everything lives on the one
  Render disk.
- **Dependencies** (`requirements.txt`): asgiref, Django, sqlparse, gunicorn, whitenoise, Pillow,
  pypdfium2. Add new ones sparingly, pin exact versions, and remember Render installs them on every
  build.

## 4. Repository layout

```
config/
  settings.py        environment switch (PRODUCTION), DATA_DIR/MEDIA_ROOT, test-only temp MEDIA_ROOT,
                     whitenoise, logging of 500s to console, email, upload limits
  urls.py            all routes (public pages, admin tools, sitemap, robots, gallery files)
  views.py           gallery_file (serves dist/ files; renders dist/index.html as a Django template;
                     builds /catalog.js from the DB; its visitor-independent part is cached for
                     CATALOG_CACHE_SECONDS by observations/catalog_cache.py), healthz, robots.txt,
                     analytics opt-out cookie
dist/                the public gallery (home page), served by config/views.gallery_file
  index.html         home page template (Django template syntax inside; server-rendered SEO text)
  app.js             gallery SPA (~1,800 lines): filters, sorts, taxonomic drill-down, cards,
                     player dialog, language switch, history/back-button, "back to gallery" (?up=)
  catalog.js         HISTORICAL static list, import source only. The live /catalog.js is generated.
  styles.css, site-header.css (shared header for all pages), youtube-fallback.js, intro-photo.jpg
observations/
  models.py          all models (see §5)
  views.py           observation form/listing, species/genus/family/order pages, trips, profile,
                     partners, photo streaming, identification files
  forms.py           SampleForm (observation), taxon-file fields for managers, image validation
  admin.py           Django admin with custom actions, filters, editable changelists
  gallery_data.py    shared species→taxon resolution (TaxonResolver) and taxon_media()
  defining.py        which observation may be a taxon row's "defining sample"
  media_transfer.py  image storage (canonical names, legacy hash names)
  image_manager.py   /admin/images/: list, compare, transfer, delete images
  folder_import.py   /admin/images/folder/: reviewed bulk import from a folder + Excel
  video_check.py, video_check_views.py  /admin/video-check/: find YouTube videos that were deleted, fix the links
  ratings.py         ratings and views of an observation's photo / video (§7.2a)
  spotters.py        spotters: who found the animals, credited beside the photographer (§5.4, /?spotter=)
  photo_credit.py    photographer tracking: the credit and frame under a card's picture (mirrors app.js photoCredit)
  missing_descriptions.py  /admin/missing-descriptions/: gallery species with no description yet
  identification_issues.py  /admin/identification-issues/: the identification-issues worklist (+ identification_issue_transfer.py)
  views.trip_picker_context + _trip_picker.html / _trip_picker_script.html  the observation form's trip picker (country / region / site / year filters, initTripPicker), shared with the folder and video import tools
  video_import.py    /admin/local-videos/import/: attach a trip's video files to observations (Mac file, Drive copy, YouTube)
  drive_videos.py, drive_video_views.py  /admin/drive-videos/: re-read the Google Drive ids of the video copies
  drive_backup_views.py  /admin/drive-backup/ (Mac only): "check" = scripts/drive_backup_check.py report; "copy" = copy_to_drive in the background
  table_transfer.py, transfer_views.py, sample_transfer.py, taxon_transfer.py,
  account_transfer.py  /admin/table-transfer/: JSON export / preview / apply per table
  article_transfer.py, article_files.py, articles.py, article_render.py, article_import.py,
  article_thumbs.py  the article library (PDF and site-written articles) and genus identification files
  db_replace.py, maintenance.py, middleware.py   full DB replacement with a maintenance lock
  release_views.py   /admin/releases/: download DB + media ZIP
  sitemaps.py, seo_text.py, species_redirects.py  SEO
  home_text.py, home_content.py, home_defaults.py, home_markup.py  editable home page text
  i18n.py, templatetags/seaslugs_i18n.py  translation (the |t:lang filter, TRANSLATIONS dict, with_lang)
  names.py           scientific-name italics rule (mirrors setLatinName in app.js)
  counts.py          species/observation counter wording (mirrors app.js)
  trip_naming.py     suggested dive-trip name and code
  notifications.py   new-user email, forum participants' email
  owner_notify.py    e-mails to the site owner: forum comments, ratings, observations added / changed
  mail_failures.py   failed e-mails recorded for managers (/news/)
  activity.py        activity log (signals) and the visit counter middleware (§7.4)
  news.py            the /news/ page: activity feed, posts, progress chart, management data (§7.4)
  reference_links.py admin-only iNaturalist/WoRMS link per species
  management/commands/   one-off imports and maintenance commands (§9.3)
  migrations/        0001…0083 (many are data migrations that fix the catalogue; keep them)
  templates/observations/  page templates (base.html, species_page, genus_page, taxon_page, form,
                     list, trips, trips_manage, images, transfer, releases, db_replace,
                     article_files, articles, article_page, folder_import, home_text_edit …)
  test_*.py, tests.py   ~1,700 tests (§14)
scripts/publish.py   the reviewed publish script
scripts/drive_backup_check.py   monthly check that the Google Drive copy equals the site folder (§8.1)
*.command            macOS double-click launchers (publish, release manager, migrations, ref links)
docs/                notes on removed taxon texts; this file
```

Untracked local folders: `media/`, `backups/`, `staticfiles/`, `folder-import-staging/` (auto-cleaned
after one hour), `Claude outputs/`, and `_to_delete/` (files moved aside because Claude may not delete
without permission). Do not commit these.

## 5. Data model

Counts are from the local DB on 2026-10-30. Table names are Django's defaults unless shown.

### 5.1 Geography

| Model | Fields | Notes |
|---|---|---|
| `Country` (21) | `name` (he), `name_en` | |
| `Sea` (15) | `name`, `name_en`, `url_code` | e.g. "Indo Pacific - South China Sea", "Mediterranean". `url_code` is the short code in shareable gallery links (`med`; migration `0090`); permanent once links are out. |
| `Region` (22) | `name`, `name_en`, `country`, `sea`, `trip_code` | Dive region (Anilao, Romblon, Eilat…). A region belongs to one sea. `trip_code` is the letter(s) used in trip codes. |
| `Site` (50) | `name`, `name_en`, `region` | Dive site |

### 5.2 Catalogue and taxonomy

- **`Species`** (5,382 rows: a full checklist; only about 270 appear in the gallery)
  - `genus` + `species` + `author` are authoritative.
  - `name_source` (migrations `0109`–`0110`): for an undescribed "sp." species, the publication that numbered it
    (e.g. "NSSI-2 Gosliner, Valdés & Behrens, 2018", "NSSI-3 … 2026", "Martín-Hervás et al., 2021"). Shown where a
    described species shows its author, as "(Source: …)" / "(מקור: …)" (`Species.author_text`, the `author_text`
    filter, catalog.js `source`, app.js `authorText` -- keep in step). The owner's own marks (sp. A, or a number he
    gave) take the site observation that defines them: "SeaSlugs.org.il observation: <photographer>, <region>, <year>"
    (`Species.site_source`, the earliest published observation; migration `0111` for the letter marks, species admin
    action "מקור השם מהתצפית הראשונה באתר" for any). A bare "Genus sp." in the gallery is not left unmarked: migration
    `0113` gave each such card a letter (its variant letter, else the next free one) in place -- the card keeps its URL.
    On the species page the source links to its bibliography entry (`Species.source_article`, the `author_html` filter). `scientific_name` is derived as exactly
    "Genus species" (migration 0038).
  - Text taxonomy columns: `order`, `family`, `superfamily`.
  - `name_he`, `name_en`.
  - `is_migrant` marks a Lessepsian migrant. It is set when the species also occurs in tropical
    regions and does not depend on gallery records.
  - Records: `first_observed_year`, `last_observed_year`; size `size_from`, `size_to`, `size_max`;
    depth `depth_min`, `depth_max`.
  - Page texts in he/en: `description`, `identification`, `similar_species`, `habitat`, `food`,
    `native_range`, `introduction_route`, `med_status`, first/last record place; plus `sources`.
  - `reference_link` is an admin-only iNaturalist/WoRMS link. `articles` is M2M to `Article`.
  - Many legacy import columns exist (`source_id`, `accepted_*`, `formatted_author`, …).
- **`TaxonOrder`** (41): one table for orders, sub-orders and superfamilies.
  - Identity: `name` + `sub_order` + `superfamily` + `taxonomic_order`.
  - `rank` (order / suborder / superfamily) is computed on save.
- **`TaxonFamily`** (108): `order` FK, `name`, `sub_family`, `superfamily`.
- **`TaxonGenus`** (548): `family` FK, `name` (unique).
  - Identification files: `identification_file` / `identification_file_en` (PDF or image, ≤20 MB).
  - `identification_page` / `identification_page_en`: the PDF page used as the preview.
  - Auto-made previews: `identification_thumb` / `identification_thumb_en`.
  - `identification_caption` / `identification_caption_en` and `identification_source`.
- **Shared by all three taxon tables:** `name_he`, `name_en`, `taxonomic_order` (sort key),
  `defining_sample` FK→Sample, description/identification in he/en, `sources`, `link`, and M2M `articles`.
- **Reference tables:** `IdentificationQualifier` (cf., aff.), `LifeStage` (juv.) and `SampleKind`. The
  qualifier and life-stage tables are keyed by `code` and editable in the admin.

### 5.3 Observations and the gallery

- **`DiveTrip`** (table `dive_trips`, 49) -- may lie in the future (a planned trip, §7.6); `start_date()` / `end_date()`
  give its known dates (start day + duration, else the end of its month / year)
  - `summary_trip` (FK self, migration `0097`): a series of small trips / samplings documented separately is summed up
    by one trip (often with one video of all the species). One level: the summary trip has no summary trip, and a trip
    that sums up others has none. `trip_family()` = the trip + the trips it sums up; `series_end_date()` the last day of
    any of them. The summary trip's species are its own observations plus theirs: its trip page (with "המסע מסכם את
    המסעות" / "חלק מסדרת המסעות"), `display_species_count`, the public trips table and the gallery's trip filter
    (`/catalog.js` trips[id].sub_trips, app.js `tripFamily`). Chosen in the admin's trip form among the trips without a
    summary trip, with country / region / year filters (`DiveTripAdminForm`, `summary_trip_picker.js`); the form lists
    the trips a summary trip sums up.
  - `spotter` (FK→User, optional, migration `0161`): the trip's spotter, credited on all its observations that name
    none of their own (§5.4 Spotters).
  - `code` is the stable natural key, e.g. `V`, `I26Aug`. `kind` is dive or thematic.
  - `title`, `year`, `month`, `start_day`, `duration_days`.
  - `country`, `region`, `site`, plus source text columns.
  - A trip has **no sea field**: its sea is `region.sea`. It also has **no photographer**: the
    photographer is the observation's owner.
  - Taxon "library trips" `Genera`, `Families` and `Orders` hold genus/family/order observations
    (`TAXON_LIBRARY_TRIPS`).
- **`Sample`** (table `samples`, 486): **an observation**.
  - `kind`: `species` | `collection` (a dive-trip summary video) | `genus` | `family` | `order` | `planned` (a dive
    trip being planned: no media, future trip; §7.6).
  - `trip`: required except for taxon kinds. `owner`: the creator, who is the photographer.
  - `spotter` (FK→User, optional, migration `0161`): who found this animal; empty = the trip's spotter
    (`Sample.credited_spotter`).
  - Taxonomy by kind, as text: `order`, `family`, `genus`. `species` is an FK (species kind only).
    `sync_taxonomy()` fills the higher levels from the taxonomy tables.
  - `identification_qualifier` (cf./aff. code), `life_stage` (juv.).
  - `undetermined_variant`: a letter separating forms of one "Genus sp.".
  - Free text "other": `species_other` (species not yet catalogued) and `site_other`. Either blocks
    publication. On the observation form "אחר..." (first in the dive site list) no longer leaves free text: it asks
    for the new site's Hebrew and English names and the save adds the site to the trip's region (an existing site of
    that region with the same name is reused). `site_other` stays only on older rows.
  - Quick trip (new observations only): the box "יצירה אוטומטית של מסע מתצפית זו" under the trip field disables the
    trip list and requires the new trip's region, year and month; the save adds a one-dive trip (`trip_naming` name and
    code after the photographer, the observation's site and day) and puts the observation in it
    (`SampleForm.clean_new_place`). `views.edit` validates in a transaction rolled back when the form is invalid, so a
    failed save leaves no site or trip behind (`test_quick_trip.py`).
  - The observation form in English: `form_translations.py` (merged into `TRANSLATIONS`; values with a name in them
    via `FORM_PATTERNS`), `SampleForm.localize(lang)` / `localize_errors()` in `views.edit` (validation runs under
    `translation.override(lang)` for Django's own messages). Chosen values use `name_en` where it exists (sites,
    regions, countries, trip filters, photographers' English names, cf./juv. rows); trips show place and date
    (`trip_page.trip_title`). `test_observation_form_english.py`. The same in English for the pages it links to
    (trip, dive site + popup, species, guest photographer) and the trips management page: `forms.localize_fields` /
    `localize_errors`, `views._validate_localized` (`test_add_pages_english.py`).
  - Media: `image` (stored photo) and/or `video_url` (YouTube). `gallery_source` FK→Sample means
    "show another observation's photo", and the image follows its source.
  - `video_url_en` (optional): an English version of the same video. In the English view every place that plays or
    links the observation's video uses it when set (`Sample.video_url_for(lang)`, `show_language_video`;
    `taxon_media(sample, lang)` for the species / taxon / trip page heroes; catalog.js `video_id_en` and app.js
    `videoOf`); the Hebrew view keeps `video_url`. Needs a `video_url` and must differ from it. Travels with the
    samples table; a row from an older file keeps the target's value (`sample_transfer.KEEP_IF_MISSING`). Local / Drive
    copies, ratings and views stay one per observation.
  - `image_hash` (sha256).
  - `transfer_id`: a UUID that stays the same in both environments and is the transfer key.
  - Other fields: `site`, `day`, `depth`, `title`, `title_en`, `note_he`, `note_en`, `gallery_order`,
    `source_metadata`, `source_id`.
  - Lifecycle: `status` (pending / published); `created_at`, `updated_at`; soft delete via `deleted_at`
    and `deleted_by`; `approved_at`, `approved_by`.
- **`SpeciesArea`** (302): **a gallery card**. In site wording this is an "observation".
  - One row per species + country + sea (+ `undetermined_variant`).
  - `defining_sample` is the observation whose photo or video represents the card.
  - `slug` is the public page URL, generated once from species+variant+country+sea and **never changed
    afterwards**, because published links must keep working. Example:
    `phyllidia-ocellata-phillipines-indo-pacific-south-china-sea`, keeping the old spelling.
  - `note_he` / `note_en` hold a remark shown on that page.
  - `chosen_sample` is the main observation a manager picked on the species page ("הפוך לתצפית הראשית",
    `observation-make-main`). While it is still a published observation of the area with a photo or video,
    `pick_defining_sample` returns it, so publishes, transfers and `rebuild()` keep it; otherwise the automatic
    pick applies. It transfers with the `speciesareas` table.

### 5.4 Content, users and other

- **`Article`**
  - `slug`, he/en titles, subtitles, bylines and editorial notes, `link`.
  - `pdf_he`, `pdf_en` (≤20 MB) and auto previews `thumb_he`, `thumb_en`.
  - `published_on`, `show_on_home`.
  - **Bibliography** (migrations `0112`–`0113`): `kind` -- `guide` (identification guides), `description` (papers in
    which species were described or numbered: the bibliography for a species' original description), `general`;
    `citation` (the full reference, as shown) and `short_ref` (the short form species cite it by: an undescribed
    species whose `name_source` equals it links to the entry). `/articles/` lists the three kinds in sections, each
    entry with its reference, link and the species it is the source of. An entry may be a **reference only** (a book,
    a paper not kept on the site): no PDF, no sections, but a reference or a link. The two editions of Gosliner, Valdés
    & Behrens are such entries (`nssi-2-…`, `nssi-3-…`). The fields travel with the article transfer.
  - **Original descriptions** (migration `0114`, `observations/data/original_descriptions.json`): the publication in
    which each described gallery species was described (WoRMS "original description" sources, read 2026-11-20; for a
    species moved to another genus, its original combination), one reference-only entry per publication
    (`od-<author>-<year>-<WoRMS source id>`), picked by its species. The JSON also keeps each species' page and
    original name -- the starting point for checking an identification against the original description. 214 of 221
    species; missing: Dendrodoris tuberculosa, Phyllidiella nigra, P. zeylanica, Sagaminopteron psychedelicum,
    Samla bicolor, S. riwo, Verconia varians.
  - **Guides linked to their species by their sources** (migrations `0116` (emptied) / `0117`, `guide_citations.py`):
    like the original descriptions, a publication is picked by a species through the species' sources only -- its
    `name_source` (every gallery "sp. N" was named by the **2nd edition**: the photo labels say 2018; `0117` moved back
    the 14 that `0110` had given NSSI-3) and the names it has in publications (`SpeciesPublicationName`: species,
    article, the name used there, pages; admin inline on the species form). The 3rd edition is linked only to the 33
    species it has a name for (`0117`, from the 3rd-edition accounts of `0107`; 14 same name, 19 renamed), and the
    link says so: "מופיע בו בשם <name>, עמ׳ N" / "מופיע בו באותו שם" on the species page, "(בשם … / באותו שם)" in the
    library. A citation in a species' texts does not link. Saving a species in the admin adds the links; links are
    never removed automatically. In the library a species whose name the guide is the source of is listed once (under
    "מקור השם של:"). The names travel with the article transfer (`species_names`).
  - Migration `0118`: the open `book_edition` issues carry the source of the 3rd-edition name in `corrected_name`
    ("Aegires sp. 13 (NSSI-3 Gosliner, Valdés & Behrens, 2026)"); a change of number only (same genus) is low
    priority, a move to another genus keeps its priority. Species with the same name in both editions have no issue.
  - Migration `0122` (owner's decision on the genus moves, issues #19, 26-28, 33): a species that the 3rd edition moves
    to another genus takes its 3rd-edition name **in place** (as in `0113`: same species row, observations with the
    same transfer ids and their genus updated, the card keeps its slug, so no redirect): Dermatobranchus sp. 6 → Armina
    sp. 10, Haminoea sp. 5 → Liloa sp. 9, Marionia sp. 6 / sp. 24 → Marioniopsis sp. 11 / sp. 22, Tritonia sp. 4 →
    Marioniopsis sp. 6. Name source NSSI-3; the texts give the 2nd edition's name; sources cite the new genus in WoRMS
    and the 3rd edition; the genera's defining samples are repaired (`0071`'s rule); the issues become "decided" with
    the catalogue done and the photo label (and video) to fix. A number change in the same genus keeps the 2nd-edition
    number.
  - Migration `0123` (issues #34-36): a 2nd-edition number since described takes the WoRMS accepted name -- Thecacera
    sp. 8 → Thecacera pikachu (renamed in place), Goniodoridella sp. 8 → Murphydoris cobbi, Eubranchus sp. 26 →
    Longibranchus putnami (the catalogue row "Eubranchus putnami" takes the accepted combination; genus Longibranchus
    added to Eubranchidae). When the name has a row, the observations and the card move to it (same rows, transfer ids
    and slug) with the numbered row's texts, guide names and guides; migration `0124` then deletes the empty numbered rows
    (owner's approval; only while nothing points at them; their issues point at the described species). Author set, no name
    source, texts for a described species, sources: WoRMS, original description, both editions.
  - Migration `0125` (issue #37): the Romblon observation of Aegires sp. 7 (2nd ed.) keeps its species with "cf." and a
    note (white tubercles where the book's are orange); the species gets its 3rd-edition name Aegires sp. 12 (pp. 28-29;
    the 3rd edition's own "Aegires sp. 7" is another animal), identification texts from both editions and the 3rd
    edition in its sources.
  - Migration `0126` (issues #38, #39; Martín-Hervás et al. 2021, the paper that numbers Thuridilla sp. 1-10): its
    numbers are not the book's. The book's "Thuridilla sp. 7" row becomes the paper's Thuridilla sp. 7, source the paper; the Solomon
    Islands observation filed as T. ratna moves to it with its card; both, and the Romblon Thuridilla sp. 4, get
    cf. and a note; sp. 2 / sp. 4 / sp. 7 get identification texts from the paper and cite it by its real
    title. Photo labels of numbered species carry a "Source: ..." line, never an author (the label rule in §6).
  - Migration `0127` (owner's rule, correcting `0126`): "(2021)" never appears in a name -- the paper's species are
    plain "Thuridilla sp. 4" / "Thuridilla sp. 7" with "(Source: Martín-Hervás et al., 2021)"; texts drop it for the
    site's paper species and say "of the paper" for other paper numbers. Observation #195 (deleted, no media) moves
    from the sourceless "Thuridilla sp. 4" to T. gracilis, and the emptied row is deleted.
  - Migration `0128` (owner's decision): the two Thuridilla sp. 7 observations (#241, #471) drop cf.; the Solomon note
    keeps why it is not T. ratna.
  - Migration `0129` (owner's decision, issue #38): observation #234 (Romblon) is Thuridilla gracilis, not the paper's
    sp. 4: it moves there without cf., joins T. gracilis's Philippines card, and its emptied card is deleted with a 301
    (historical_species_redirects.json); the paper's Thuridilla sp. 4 stays in the catalogue without observations.
  - Migration `0143` (issues #46, #47): Coryphellina sp. 1 and Tenellia sp. 17 get their WoRMS family, superfamily
    and order (Flabellinidae / Trinchesiidae, Fionoidea, Nudibranchia); the issues are fixed.
  - Migration `0142` and `Sample.hand_over_gallery_image()`: deleting an observation whose photo a collection shows
    (gallery_source) hands the collection the photo of another active species observation of the trip (none when there
    is no other) -- a reference to a deleted observation's photo left it with no media and the samples transfer refused
    it. `0142` repairs the Lady Elliot Island 1998 collection (trip Z1), which pointed at the deleted A. dactylomela.
  - Migration `0141` (owner's decision from the re-captioned photos, after `0137`): Romblon #67 is Goniodoridella
    unidonta again (its card back under its own address; `0137`'s redirect withdrawn), #66 is G. savignyi (its old photo
    was an Anilao 2023 picture, now an observation of its own, Goniodoridella sp., which keeps the sp. card), #65 is
    "G. cf. geminae" with a note; issue #10 fixed.
  - Migration `0135` (issue #10): the Romblon Goniodoridella savignyi (#66) is marked cf. with a note on the species complex
    (Paz-Sedano et al. 2023).
  - Migration `0134` (issue #9): the Anilao "Hypselodoris carnea" (#240) is H. skyleri, joining its Philippines card;
    the emptied H. carnea card is deleted with a 301 (historical_species_redirects.json).
  - Migration `0133` (issues #7, #8): the Papua New Guinea observation filed as Phyllidia rueppelii (Red Sea only) is
    Phyllidia picta (moved in place with its card, same slug); the P. alyta one (Indian Ocean only) is marked cf.
  - Migration `0132` (issues #40, #89): Tritonia sp. 3 (2nd ed., p. 257) is Marioniopsis sp. 23 (3rd ed., p. 284), renamed
    in place; the site then has no Tritonia species, and the genus observation #336 (genera-tritonia.jpg) is deleted
    (soft), so Tritonia leaves the gallery (its genus row and catalogue species stay).
  - Migration `0130` (owner's decisions): "Aegires sp. 7" (2nd ed.) takes its 3rd-edition name Aegires sp. 12 with the
    3rd edition as source (same row and slug; the Romblon observation keeps cf.); observation #234 is Thuridilla cf.
    gracilis.
  - **The book at the species' page** (`book_links.species_book_url`, `/admin/book/<edition>/<lang>/find/?name=`): for
    the owner on the Mac (a superuser, the PDFs in `BOOK_PDF_DIR`), a species' link to an edition (the entry's
    `short_ref` code NSSI-2 / NSSI-3) opens the page viewer at the species' page in that edition -- its known pages
    (`SpeciesPublicationName`; migration `0119` records the known 2nd-edition pages), else the first PDF page whose
    text names it (found once per process; the whole PDF when none does); in the page's language, else the other. On
    the species page the article's title and picture open it; in the library a "בספר" link after the species. Everyone
    else and the live site keep the library link.
  - Migration `0120`: a task row (kind `other`) in the identification-issues worklist lists the species named by the
    2nd edition that have no 3rd-edition name (7 at the time), to find by photograph in the 3rd edition and record in
    the species form's "שם המין בפרסומים" (or note that the 3rd edition left it out).
  - It is either a PDF article or an article **written on the site**, made of `ArticleBlock` sections
    (heading, subheading, paragraph, figure → Sample, table, list, notice) plus `ArticleReference`
    entries. A table block is one row per line with cells separated by `|`, or a table copied from Excel and pasted as
    is (tab-separated; quoted cells may hold line breaks; `article_render.table_rows`). Excel files themselves are not
    uploaded.
  - **Side-by-side figures:** a figure block marked `side_by_side` ("לצד האיור הסמוך", admin section row) shares one
    row with the next marked figure (`article_render.pair_figures` → `<div class="figure-row">`, two per row, stacked
    on a phone); a lone marked figure and the third of three stay full width. In imported HTML it is
    `<figure class="pair">`; the flag travels with the article transfer (older files read as False).
  - **Edited on the site** (`article_edit.py`, `/articles/<slug>/edit/`) by the organizer of a dive trip that picks the
    article (the owner of the trip's planning / collection observation) and the managers: titles, subtitles and the
    sections (add, delete, kind, order, he/en text); figures stay (admin). The article page's "עריכת מאמר" leads there
    for the organizer and to the admin for staff. An article without a picture is listed without a thumbnail box.
  - Picked from the library by species, taxa and dive trips through their `articles` M2M.
- **`Profile`**: `user` 1:1. `must_change_password` (migration `0098`): a temporary password a manager set -- the
  member is sent to `/observations/password/` (`views.password_change`, `PasswordChangeRequiredMiddleware`) from every
  page until they choose their own (logout passes); ticked on the user's admin page; per environment (passwords and
  this mark never travel). Every member can change their password from the profile page.
  - English name, `phone`.
  - `macro_diver` and `visible_to_members` control the partners directory.
  - `bio` and `bio_en` ("about me" in Hebrew / English, migration `0100`; the partners page shows the page's
    language, else the other; both travel with the profiles table -- an older file without `bio_en` keeps the
    destination's), `trip_code` (the photographer letter), and M2M `regions` and `countries`.
- **`HomeText`**: (`key`, `lang`) → editable home-page section text.
- **`SiteImage`**: (`key`) → home intro photo.
- **`ActivityEvent`**, **`NewsPost`**, **`DailyPageView`**, **`DailyVisitor`**: the activity log, the manager's
  news posts and the visit counter (§7.4). Per environment; none of them travels between the Mac and the site.
- **`IdentificationIssue`** (table `identification_issues`, migrations `0103`–`0104`): a row in the identification-issues
  worklist (§9.2): corrections, errors and disputes about an observation's species identification or classification.
  - `kind`: `duplicate` (two observations / the same photo identified as different species → `second_observation`,
    `second_species`), `range` (outside the species' range → `native_range`), `misidentified` (→ `corrected_species`),
    `worms_name` (a WoRMS name change → `corrected_name`), `classification` (differs from WoRMS by other research →
    `research_link`), `book_edition` (a name to update by the 3rd edition of Gosliner, Valdés & Behrens 2026 -- an
    undescribed "Genus sp. N" renumbered or moved since the 2nd edition → `corrected_name`), `other` (a report).
  - `status` open / checking / fixed / rejected; `priority` 1 high / 2 medium / 3 low; `opened_on`, `fixed_on` (filled
    with today when marked fixed); `reporter`, `notes`; `observation`, `species` (follows the observation when empty).
  - All references SET_NULL: a deleted or merged observation / species leaves the issue in place.
  - `transfer_id` (UUID, the transfer key); `created_at` / `updated_at` (the transfer keeps the later edit).
  - Migration `0104` added Claude's findings of 2026-11-17 (16 rows; fixed transfer ids, so the same rows on both sides).
  - Migration `0106` added the comparison of the 2nd (2018) and 3rd (2026) editions of Gosliner et al. with WoRMS
    (71 rows: renumbered / moved "sp. N", species described since, catalogue names WoRMS no longer accepts, photos
    to check, catalogue gaps) and 18 topics for discussion; an empty catalogue (a new or test database) gets nothing.
  - Migration `0107` writes identification texts (he / en) for 36 gallery "Genus sp. N" species, in Claude's own words
    from the book's accounts, each ending with the book, edition, page and the name used there (both editions where
    the 3rd renamed the species); only where both identification fields are empty.
- **`DiscussionTopic`** (table `discussion_topics`, migration `0105`): a row in the "topics for discussion" table
  (`/admin/discussion-topics/`): a taxonomic question on which the sources disagree -- above all where the 3rd edition
  of Gosliner et al. departs from WoRMS. `topic`, `rank` (order / family / genus / species / other), `status` (open /
  decided / closed), `priority` (as the issues), `opened_on`, `book_treatment`, `worms_treatment`, `site_treatment`,
  `decision`, `sources`, `worms_link`, `notes`, `created_at` / `updated_at`, `transfer_id`. It documents only; the
  catalogue changes go to the identification issues. **The site's order of authority: WoRMS first, then the 3rd
  edition, then the 2nd edition or other publications.**
- **`ForumMessage`** (migration `0094`): a message in the observations forum (§7.5): `observation` FK→Sample (required),
  `created_at`, `user`, `manager_only`, `subject` (optional), `text`, soft delete `deleted_at`/`deleted_by`, and
  `transfer_id` (UUID, the transfer key). Travels with the table transfer (table `forum`, §10.2).
- **Users:** Django `auth.User` with groups created by `setup_community` (migration `0099` deleted the unused New user,
  Subscriber and Artist):
  - **Macro diver** -- the partners list (`views.partners`, `test_partners.py`) shows members who ticked "interested in
    finding macro diving partners" (`Profile.macro_diver`) and "show my profile to members" **and** are in this group.
    Tick and group follow each other both ways (`models._sync_macro_diver`, an `m2m_changed` signal; the profile form
    adds / removes the group): a manager removes someone from the list by removing them from the group.
  - **Macro photographer** -- the photographers (below). **Scientist** / **Administrator** -- admin permissions (species /
    all observation tables except delete) for staff members.
  - **Photographers** (`photographers.py`, `test_guest_photographers.py`): an observation always belongs to a
    user, its photographer. The photographers are the **"Macro photographer" group** -- not every member (divers
    only are not). A member joins it with the bilingual "אני צלם/ת" / "I am a photographer" box on the sign-up
    or profile form (unticking leaves it; locked on with observations -- `test_photographer_checkbox.py`), by a
    manager (the admin's user page) or with his first observation; migration
    `0093` added everyone who had observations. A **guest photographer** (no account of their own) is an inactive
    user in the group (migration `0092` put the existing inactive users there). A manager sets one up on
    `/observations/photographers/new/` (no password; username from the English name) and can later make them
    active. On the observation form a manager chooses the photographer (`photographer_users()`: the group, plus an
    edited observation's current owner; `?photographer=` preselects, and the add-trip / species / photographer links keep it); the quick trip
    form's photographer (it names the trip) offers the same users.
  - **Spotters** (`spotters.py`, `test_spotters.py`): the person who finds the animals and points them out. A user in
    the **"Spotter" group** (migration `0162`), usually an inactive one without a password; a manager sets one up on
    `/observations/spotters/new/` (family name optional; the English name makes the username, his permanent gallery
    address). An existing member becomes a spotter by joining the group in the admin.
    - An observation's spotter is its own (`Sample.spotter`), else its trip's (`DiveTrip.spotter`), else none is
      mentioned. Set on the observation form, the quick trip form and the trip's admin page.
    - Every photographer can be a spotter too (the lists offer both groups) but is credited as one only on someone
      else's pictures. An observation the photographer found on his own, on a trip with a spotter, names the
      photographer himself as its spotter: then none is mentioned. For many at once: the samples admin actions
      "נמצא על ידי הצלם עצמו" and "ספוטר לפי מסע הצלילה".
    - Credited beside the photographer wherever he is named ("צילום: … · ספוטר: …"): the gallery, species / taxon /
      trip pages, the trips list, news, the observations list -- also on a signed-in photographer's own pictures
      (`_card_credit.html`, `_spotter.html` ⇄ app.js `creditLine`). His phone is shown to nobody but in the admin.
    - Gallery: the sidebar's "ספוטר" filter and the link `/?spotter=<username>` (any letter case; unknown names are
      skipped), alphabetical unless `sort=` says otherwise (`defaultSort`); catalog.js `spotters` = username → name.
    - Transfer: by username in the `trips` and `samples` tables; transfer `groups` and `users` (and `profiles` for the
      English names) first. A file without the field keeps the destination's value.

## 6. Core domain rules (the logic most bugs touch)

1. **Publication** (`Sample.save_reviewed`, `is_complete`, `publication_reasons`)
   - An observation is *complete* when:
     - its trip has a year (not needed for taxon kinds);
     - a species-kind observation has a catalogued species;
     - there is no `species_other` or `site_other`.
   - A complete species observation is **published automatically**.
   - Collections need a manager's approval, except when a manager saves them.
   - A manager's save of a complete observation, including a taxon observation, publishes it.
   - Incomplete observations stay `pending`. The admin actions are approve / soft-remove / restore.
2. **The gallery card (`SpeciesArea`)**
   - Publishing a species observation calls `update_or_create` on its SpeciesArea and picks a defining
     sample (`SpeciesArea.pick_defining_sample`).
   - When an observation is deleted, unpublished or moved, the area it leaves gets a new defining sample,
     or none.
   - The automatic pick always prefers an observation with a video (owner's rule, 1/2027): video and photo, then video
     only, then photo only; the oldest among equals (`test_main_observation_video.py`).
   - A manager's chosen main observation (`SpeciesArea.chosen_sample`) wins over the automatic pick while it is valid.
   - On the species page an "other observation" card shows its region next to the year when it differs from the
     main observation's region.
   - Only published, non-deleted defining samples that have a photo or video are shown
     (`gallery_data.taxon_media`).
3. **Defining samples for taxon rows** (`defining.py`): a row is represented by an observation one level
   below it.

   | Row | Represented by |
   |---|---|
   | SpeciesArea | a species-kind observation of that species in that area |
   | genus | a species of the genus |
   | family | a genus-kind observation |
   | order / sub-order / superfamily | a family-kind observation |

   - If the level below has nothing, the next level down is used.
   - A taxon's *own-kind* observation (for example a genus-kind observation of Phyllidia) is shown
     first on its page (`display_sample`).
   - `Sample.save` repairs the affected rows.
4. **Taxonomy follows WoRMS only**
   - Real ranks only. Informal groups are removed.
   - Gallery hierarchy: orders → sub-orders + "Others" → superfamilies + "Others" → families +
     "Others" → genera → species.
   - Every order holds *all* its species. A rank that a group lacks entirely is skipped.
   - Hebrew group names translate the Latin names; they are not separate groups.
   - All ranks behave alike: each has a defining photo, a page, a gallery card and navigation buttons.
5. **Changing an observation's species** (`test_species_change`)
   - The change is made in place: the same row and the same `transfer_id`.
   - The species it leaves stops showing it.
   - The photo is replaced by the re-labelled one or kept on purpose, and name collisions are handled.
   - After saving, the user lands on a page that exists.
6. **One observation per species per trip**: submitting the same species on the same trip folds into
   the existing observation (`views.edit`).
7. **Counting words** (`counts.py`, mirrored in app.js)
   - "תצפית" = a SpeciesArea; "מינים" = distinct species.
   - Every counter shows species only.
   - The one exception is the gallery's "כל האזורים" button: "266 מינים ב-301 תצפיות".
   - The news page (§7.4) is the other exception, decided by the owner: "תצפיות חדשות" counts published observation
     records, including repeat observations of a species in an area and trip collections (411 records = 351 cards
     + 46 repeats + 14 collections on 2026-11-04). "מינים חדשים" = species new to the site, "מינים חדשים לאזור" = new
     cards.
8. **Scientific names** (`names.py` and `setLatinName` in app.js)
   - Only genus + epithet are in italics. cf./aff., "sp. 7", the variant letter, the author and the
     life stage are upright.
   - Every fully named species must have an author; `sp.` rows are exempt.
   - Merge duplicate species into the accepted WoRMS name.
   - When checking a species list against the catalogue, fix the catalogue, not the list.
   - The name labels burned into photos (Photoshop) are a deliberate design and must **not** be flagged. The owner's
     uniform rule (2026-11-22), for new and corrected labels:
     - A described species: one line, the name and its taxonomic authority -- "Thuridilla gracilis (Risbec, 1928)";
       with an uncertain identification "Thuridilla cf. gracilis (Risbec, 1928)". No source line (the source used to
       identify the animal may go on the species page instead).
     - An undescribed species with a number from a publication: the name -- "Aegires sp. 12", or "Aegires cf. sp. 12" --
       and a second line "Source: Authors, Year" (the number depends on the publication), without the "NSSI-2/3" code
       and without parentheses: "Source: Gosliner, Valdés & Behrens, 2026", "Source: Martín-Hervás et al., 2021".
     - The authority in parentheses means the species was first described in another genus; it is part of the name.
       "Source:" is the publication the identification relies on, not part of the name.
     - Type: the name in Arial Italic 28 pt; author / authority in Arial Regular, same size; the source line in Arial
       Regular 16 pt; white with a soft black shadow. (Older labels: Helvetica Neue faux italic, fully slanted.)
     - The site follows the same rule: a species' name source is shown as "Source: Authors, Year" -- "Source:" in Hebrew
       too, as on the labels; no parentheses (they belong to a taxonomic authority); on the species page on its own line
       under the name --
       without the library's edition code (`Species.source_display`; `name_source` keeps the code, the library entry's
       `short_ref`, and the link still opens that entry).
     - **"as <name>"** (since 2026-12-28): when the source publication names the species differently (its
       `SpeciesPublicationName` for the source's library entry), the source adds it -- Phestilla sp. 91 (the owner's
       genus for the 3rd edition's Tenellia sp. 91, migration 0163): "Source: Gosliner, Valdés & Behrens, 2026, as
       Tenellia sp. 91"; catalog.js `source` carries the same text. Photo label: the same second line.
   - Scientific names on the site (species and taxon pages, cards, trips, news) are set in Helvetica Neue (then
     Helvetica, Arial) with normal letter spacing -- the name in italics, author / authority / source upright. The
     site-wide h1 rule tightens letters (-1.5px), which made the species title look cramped; name headings reset it.
   - **Names as identified:** a card and the species page heading name the defining observation as identified -- its
     cf./aff. and life stage, as on the photo label ("Phyllidia cf. alyta juv. Yonow, 1996"; `SpeciesArea.display_name`,
     catalog.js `title`); the life stage follows the name, before the author. An extra observation on the species page
     shows its own heading only when it differs from the main one.
   - **Parentheses of the authority (ICZN):** none while the species stays in the genus it was described in; in
     parentheses once it stands in another genus -- they mark a change of genus, never doubt. `Species.original_genus`
     records the original genus (migration `0131`, from WoRMS's "original combination" and
     `original_descriptions.json`: `observations/data/original_genera.json`), `Species.author_parentheses_ok()` checks
     the parentheses against it, and `python manage.py check_author_parentheses` lists the disagreements and the
     gallery species without an original genus. `original_genus` travels with the species table transfer.
9. **Language** (§7.3)
   - Each page shows exactly one language.
   - The choice persists across pages.
   - Every page has the same header.
10. **Dive-trip planning** (`planned_trips.py`, §7.6): a `planned` observation has a title, a trip with a year and a
    month, no media; it publishes itself; never in the gallery. Species and collection observations cannot be added to
    a trip that has not started (`Sample.clean`).
11. **Hebrew terms**
    - "חינניות ים" (singular "חיננית ים") = sea slugs, the umbrella term. "חשופיות" = nudibranchs only.
      Never use "חשופיות ים" as the umbrella term.
    - Adding: "הוספת תצפית" / "הוסיפו תצפית" ("Add an observation"), never "תרמו".

## 7. Public site

### 7.1 Pages and URLs

| URL | What |
|---|---|
| `/` (`?lang=en`) | Home page + gallery. `dist/index.html` is rendered server-side with home texts, SEO text, sections in both languages as JSON, and articles; then `app.js` runs the gallery. `/index.html` → 301 `/`. |
| `/catalog.js` | `window.SEASLUGS = {species, collections, areas, regions, sites, trips, taxa, viewer, my_ratings}`, built from the DB (`no-store`). The visitor-independent part is kept 60 s, already serialised (`catalog_base_text`: the JSON without its closing brace; the per-visitor keys are appended) (`CATALOG_CACHE_SECONDS`, `observations/catalog_cache.py`, 0 in the test suite); any save / delete of an observations model empties it at once, except the visit and rating logs (ActivityEvent, DailyPageView, DailyVisitor, MediaRating), so ratings and view counts may lag up to 60 s. `viewer` and `my_ratings` are per request. Per process: the Mac and the live site never share it. |
| `/species/<slug>/` | Species-in-area page: hero video or photo, facts, all observations of that SpeciesArea, articles, note, share link (and, with a video, a second link with `?play=1`: the page opens and the main YouTube video starts by itself, muted, as browsers require). An extra observation's card ("תצפיות נוספות") opens its edit page for a visitor who may edit it (manager: any; owner: their own), with "צפייה בתמונה" / "צפייה בסרטון" links for the lightbox; for everyone else the card opens the photo or video on the page. |
| `/genus/<name>/` | Genus page: description, identification text, identification file (preview of a chosen PDF page in a box; the box opens the PDF at that page; he/en file with fallback), species cards, sources.  Species cards are one per species like the gallery (`gallery_data.group_area_cards`): the Mediterranean card, else the one with the most observations, with an "N areas" button that opens the others (also on family / order pages). |
| `/trip/<code>/` | Dive-trip page (`trip_page.py`, keyed by the permanent `DiveTrip.code`): the trip's collection observation -- video, photo, for managers the local / Google Drive copy and an edit button -- the trip's place, date, description and articles, then one card per species observed on the trip (a species is observed at most once per trip, so no count), each linking to that observation on its species page (`#obs-<pk>`). 404 without a published collection observation that the gallery shows. The gallery's collection card and the trips page's video card open it; listed in the sitemap. |
| `/family/<name>/`, `/order/<pk>/` | Taxon pages (template `taxon_page.html`). An order's base-row page holds the whole order. Old Nudibranchia group pages `/order/14,16,17` → 301. An order's own page shows a dichotomous key to its families, a family page a key to its genera, and the Nudibranchia page the sea-slug tree (every order, then Doridina / Cladobranchia with their superfamilies and icons) -- `taxon_keys.py`, data `observations/data/taxon_keys.json`. A name in a key or the tree links only to a page that exists. ✱ = the split rests on internal anatomy, ⚠ = not yet confirmed in the literature. |
| `/genus/<name>/identification/[<lang>/]`, `…/<lang>/preview.jpg` | Identification file stream and its page preview |
| `/articles/`, `/articles/<slug>/`, `/articles/<slug>/<lang>.pdf` and `.jpg` | Article library |
| `/observations/` | Members' listing (filters, sort). Owners also see their pending observations; managers see everything. |
| `/observations/new/`, `<pk>/edit/`, `<pk>/remove/`, `<pk>/action/`, `<pk>/photo/` | Observation form and actions. `photo/` is the **only** way images are served in production (access-controlled). Addresses come from `photos.photo_url()`: `?v=<image hash>` (a new photo gets a new address) and, for the gallery's cards, `&size=thumb` -- an 800 px copy made once under `media/cache/thumbs/` (skipped by the image manager). A public photo at its current version is sent `public, max-age=1 year, immutable` with an ETag (304 on repeat); a non-public one `private, no-store`. Share images (og:image) use the full photo. |
| `/observations/trips/` | Public dive trips, a switch between the trips that took place (default) and trip planning (`?view=planning`, `_planning_section.html` only): trip videos, then a sortable table with expandable species rows; a species picture opens that observation on its species page (`#obs-<pk>`) |
| `/observations/trips/manage/`, `trips/add/`, `trips/suggest/` | Trip management for members (suggested name/code, see `trip_naming.py`); a state switch (`?state=held` default / `planned` = not started yet, `views.future_trips_q`; never both) with counts, kept by the filters and sort links; a series is one entry (`views.group_series`): the trips whose `summary_trip` is listed follow it by date, indented (`in-series`, ↳), and counts once (`views.series_count`, in the state counts and the total); no "add observation" link on planned trips; the observations column does not count a dive-trip planning |
| `/observations/signup/`, `login/`, `logout/`, `profile/`, `partners/` | Community (sign-up asks the name in Hebrew and in English) |
| `/observations/home-text/` | Manager editor for home-page sections |
| `/sitemap.xml`, `/robots.txt`, `/healthz` | SEO and health. `/sitemap.xml` is kept 300 s (`SITEMAP_CACHE_SECONDS`, `catalog_cache.cached_sitemap`, 0 in tests) and emptied with the catalogue cache. robots.txt also disallows `/observations/*/rating/` and `/observations/*/viewed/` (the gallery script's per-observation calls, which a rendering crawler fired by the dozen). |
| `/analytics/exclude/`, `/analytics/include/` | Owner's GA opt-out cookie (not linked anywhere); also stops the site's own visit counter |
| `/observations/trips/#planning` | The dive trips page's "תכנון מסעות צלילה" section (§7.6) |
| `/planning/`, `/planning/<trip code>/` | The open plannings; one planning's page (§7.6) |
| `/forum/trip/<trip code>/` | One dive trip's discussion to send to people, without the forum's picker; a summary trip's page holds its series (§7.5) |
| `/webhooks/paypal/` | PayPal IPN listener for support payments (§7.7, POST only, CSRF-exempt, verified with PayPal; 503 while `PAYPAL_WEBHOOK_ENABLED` is off) |
| `/admin/support/` | The owner's support page (superuser): all contributions, filters, sorting, monthly / yearly totals, CSV (§7.7) |
| `/support/`, `/support/thank-you/` | Voluntary financial support (§7.7): the support page (404 while `SUPPORT_ENABLED` is off) and PayPal's auto-return thank-you page (always reachable, noindex) |
| `/news/` | News & activity (§7.4): public activity feed, posts, planned trips, progress chart; management data for staff |
| `/forum/` (`?kind=…`, `?obs=<pk>`), `/forum/new/`, `/forum/<pk>/delete/` | Observations forum (§7.5) |

### 7.2 The gallery (`dist/app.js`)

- **Data:** `/catalog.js` (species with samples, areas, taxa dictionaries, `order_pages`).
- **State object:** `area`, `regions`, `sites`, `photographers`, `years`, `observations` (multi filter),
  `level`, `drill`, `order`…`genus`, `collection`, `sort`, `sortChosen`.
- **Area buttons:** all areas, species from multiple areas, Mediterranean exotic (migrants), and
  per-sea buttons. Sidebar filters: region, site, photographer, year, several observations.
- **Photographer filter:** each photographer's name heads three boxes with counts -- **מינים** (his species
  observations), **אוספים** (his dive-trip collections) and **אקסקלוסיבי** (species no other photographer has observed,
  over all areas; an unmarked "Genus sp." card counts on its own). Each box is `<name>::<kind>` in
  `state.photographers` and in the link (`photographer=<name>::species|collections|exclusive`); a bare name (older
  links and saved views) means species + collections (`normalizePhotographerKeys`). Ticking only the species hides his
  collections and the other way round.
- **Photographer tracking** (`photo_credit.py` ⇄ `photoCredit` in app.js; catalog.js carries each observation's
  `owner`, each species' `defining_sample_id` and the signed-in `viewer` = id + his species keys): under a card's
  picture an anonymous visitor always sees "צילום: <name>"; a signed-in member sees it only for someone else's
  picture, which then gets a thin frame (`viewer-has` white = he has a live observation of that species + variant
  letter, published or pending; `viewer-new` green = he has none; colours in styles.css); his own pictures get
  neither. Collection cards follow the name rule without a frame. The same tag (`{% photo_credit %}`) is on the
  species cards of the trip, genus, family/order and species ("more observations") pages.
  Managers, under the alphabetical sort only: photo / video filters (`media`: video with no photo, photo with no
  video, video with no Google Drive copy -- the page carries the Drive ids as `#drive-videos`).
- **One card per species** (`groupSpeciesByArea`, `test_gallery_area_groups.py`): among the species cards on screen,
  a species' cards from several areas (`sameSpeciesKey`; a bare "Genus sp." never groups) become one card with a yellow
  "N אזורים" button in place of the count. The card shown is the Mediterranean one (area code `med`) when there is one,
  else the one with the most observations; the group stands where its first card was. Only cards that pass the filters
  count, so a species left with one card is an ordinary card. The button opens the other area cards right after it
  (dashed yellow frame) and closes them; open groups live in `state.openGroups` (history entry and saved view, not the
  link), and opening one updates the current history entry rather than adding a view.
- **Collection cards** open the trip page (`/trip/<code>/`); its "This trip in the gallery" button (`/?sort=alpha&trip=<id>`)
  filters the gallery to the trip.
- **Sorts:** taxonomic (default), alphabetical, observation year (only under the migrant filter), number
  of observations (only under the multi filter).
- **Taxonomic drill-down**
  - Cards per rank, framed by rank colour: order `#5555ff` 8px … genus `#ffffff` 2px; species cards are
    unframed.
  - A taxon card's picture drills in (a genus card's picture shows its species in the gallery); its name is the link to the taxon's page (no separate "לדף ↗" link).
  - Clicking an order, sub-order, superfamily or family card drills in (`state.drill={level,id}`,
    `nextLevel()` skips ranks that add nothing, but never the genus: when one genus is left, even with one species, its genus card is shown).
  - **A genus card's name opens the genus page** (its picture shows the genus's species in the gallery).
    In a filtered view (trip, region, site, photographer, year, area, search…) the card carries the filter:
    `/genus/<name>/?areas=<area ids>&samples=<matching observation ids>&trip=<trip id>` (`genusPageHref`).
    The genus page (`views.genus_page_focus`) then lists those species first, each card with the matching
    observation's photo and count, a link to all the species, and the genus's other species as small cards.
  - "Others" cards collect species missing the shown rank.
- **Player dialog:** opens a video or photo. `youtube-fallback.js` swaps a video that cannot be embedded
  (IFrame API `onError`, for example error 150) for the photo, with a "Watch on YouTube" link. The same
  happens on the species, genus and taxon pages.
- **History**
  - Each view change is a `history.pushState` entry, so the browser Back button returns to the previous
    gallery view. The view and scroll position live in `history.state`; search typing replaces the entry
    instead of adding one.
  - The view is also kept in `sessionStorage` (`seaslugs-gallery-view`) for `?restore=1`.
- **Shareable links** (`galleryQuery` / `galleryUrl` / `applyGalleryQuery`, `test_gallery_links.py`)
  - The address bar always holds the view on screen, e.g. the Mediterranean species alphabetically:
    `/?area=med&sort=alpha`. Opening such a link draws that view.
  - Parameters: `area` (a sea's `url_code`, or `sea-<id>` without one; `multi`, `migrant`), `sort` (only when
    chosen by hand), `level`, `in=<rank>:<key>` + `others=<ranks>` (taxon drilled into), `region`, `site`,
    `photographer`, `spotter` (a username), `year` (repeated per ticked box), `obs=multi`, `trip`, `trips=hide` (the sidebar's "Dive trip
    collections" unticked: no collection cards; not offered in the taxonomic view), `q`. `lang` is kept. Unknown values
    are skipped.
  - On load: `?restore` / `?up` first, then the history entry's view, then the link's parameters.
  - A manager's gallery has a "copy a link to this view" button (`#copyLink`; `is_manager` in the page context).
- **Mediterranean bounty banner** (`test_bounty_banner.py`): beside the controls panel (`index.html` `.controls-row`,
  `[data-bounty]`; one line with the panel on a computer -- the same height from 1300px -- and above it on a phone),
  "₪200 for a photo of a Mediterranean species not among the N observations on the site" + a line that the photos
  are for scientific publication and the photographer is credited. N is the live species count of the area with
  code `med` (`fillBountyBanners`); hidden without one. It opens `/?area=med&sort=alpha&trips=hide` in place.
- **"Back to the gallery" on pages:** `/?restore=1&up=<rank>:<key>` (built by `views.gallery_up_url`).
  The gallery opens one rank above the page's taxon, among its siblings:

  | Page | `up` value | Gallery shows |
  |---|---|---|
  | species | `genus:<pk>` | the genera of its family |
  | genus | `genus:<pk>` | the genera of its family |
  | family | `family:<pk>` | the families of its superfamily or sub-order |
  | order / sub-order / superfamily | `order:<name>`, `suborder:<value>`, `superfamily:<value>` | the rank above |

  - It keeps the visitor's filters unless they would hide the taxon, and scrolls to its card.
- **Duplicated logic:** the italics rule, the count wording and the translations are duplicated
  server-side and in `app.js`. **Change both** (tests check some of this).

### 7.2a Ratings and views of photos and videos (`ratings.py`, `test_media_ratings.py`)

- **Six fields on every observation** (`Sample`): `photographer_image_rating` / `photographer_video_rating` (1-5, the
  owner rating his own observation), `audience_image_rating` / `audience_video_rating` (a Bayesian average:
  `(PRIOR_MEAN*PRIOR_WEIGHT + sum) / (PRIOR_WEIGHT + n)`, prior 3.0 x 3 ratings; null while unrated) and
  `image_views` / `video_views`. The audience's individual stars are `MediaRating` rows (sample, media, stars, user
  or guest `visitor` id); the average is recomputed from them on every change.
- **Who rates:** anyone. A signed-in member as himself; a guest by the random id in his `seaslugs_rater` cookie
  (2 years, httponly). The owner's stars go to the photographer field, never into the audience average. One rating
  per rater, observation and medium: shown again whenever he opens it, changed by another star, cleared by clicking
  the same star again (`stars=0`).
- **Where:** five stars (`_media_rating.html`) under the hero photo / video of the species page and the trip page,
  and in the lightbox under whatever photo or video it opened (`window.seaslugsMedia` in `_species_lightbox.html`).
- **Views:** opening a photo in the lightbox, or playing a video (the lightbox player, or the hero's embedded player
  -- `youtube-fallback.js` fires a `youtube-playing` event on its first PLAYING state). One per medium per browser tab
  session (`sessionStorage`); not counted for the observation's photographer, the site owner
  (`activity.is_excluded_user`), the `exclude_analytics` browser or bots.
- **Endpoints:** `GET/POST /observations/<pk>/rating/` (`media`, `stars`), `POST /observations/<pk>/viewed/`
  (`media`); published, live observations with that medium only (404 / 400 otherwise).
- **Written with `queryset.update()`:** never changes `updated_at`, never logs an activity event, never invalidates a
  transfer preview. **Per environment:** not in `table_transfer.TABLES`, and a samples transfer, which rebuilds each
  observation from the file, carries the six fields over from the target's own row (`ratings.SAMPLE_FIELDS`,
  `sample_transfer.sample_plan`); `python manage.py refresh_audience_ratings` recomputes every audience average from
  the stored ratings (a full DB replacement, `/admin/db-replace/`,
  does replace them with the Mac's). Read-only in the Sample admin.
- **Gallery:** not shown, but four sorts -- users' rating of the video / photo, views of the video / photo (`sort=
  rating_video|rating_image|views_video|views_image`, `MEDIA_SORTS`): a species card by its best observation among
  those the filters leave; unrated (or unviewed) cards last; ties in taxonomic order. Collections keep their own
  order (country, then year). catalog.js carries `rating_image`, `rating_video`, `views_image`, `views_video` per
  observation.
- **"My rating" sorts** (`sort=my_rating_video|my_rating_image`): the visitor's own stars -- catalog.js `my_ratings`
  (`ratings.my_rating_map`: a member's MediaRating rows plus his photographer stars on his own observations, a
  guest's rows by his rating cookie; sample id -> {image, video}). Same rules as above (best observation of the
  card, unrated last); each option is offered only once he has rated something of that medium.

### 7.3 Language

- Hebrew is the default (`/`, RTL). English is `?lang=en`.
- `LanguagePreferenceMiddleware` stores an explicit `?lang=` in the `seaslugs_lang` cookie (1 year).
  The `language` context processor exposes `lang`.
- **Which language a page is in** (`i18n.get_lang`, `test_browser_language.py`): `?lang=` first, then the
  cookie (so a chosen language stays from page to page), then on a first visit the browser's language
  (`i18n.browser_lang`, Accept-Language): Hebrew only when the browser's first choice is Hebrew (`he`/`iw`),
  English otherwise. No header, crawlers and link-preview fetchers get Hebrew. Responses without `?lang=` vary
  on `Cookie, Accept-Language`.
  - `/` is only ever served in Hebrew: an English visitor (cookie or browser) gets a 302 to `/?lang=en`, the
    other parameters kept. `?lang=he` never redirects.
  - The manager's "copy link" button in the gallery drops `lang`, so a recipient gets their own language.
- **Server strings:** templates write Hebrew literals through `{{ "…"|t:lang }}`. English values live in
  `TRANSLATIONS` in `templatetags/seaslugs_i18n.py`.
  - **`test_template_translations` fails if a `|t` literal has no English entry**, so add one with every
    new Hebrew UI string.
  - `with_lang` adds `?lang=en` to internal links.
- **Gallery strings:** `app.js` has its own lookup and swaps both languages without a reload.
- The header (`dist/site-header.css`, `account_menu.html`) is identical on all pages: brand, credit
  line, icon menu, language button and opening panel.
  The brand's Hebrew name is the project's name, "חינניות הים" (English "Sea slugs"); in running text the
  umbrella term stays "חינניות ים".

### 7.4 News & activity page and the activity log (`activity.py`, `news.py`, migrations `0086`–`0087`)

- **Activity log (`ActivityEvent`)** is written by model signals, so every path is covered (form, admin, table/image
  transfer, scripts). **Each environment keeps its own log**: on the live site an observation enters the log when it
  is transferred there; the log itself is never transferred.
  - `observation_added` (species or collection observation becomes public for the first time, once per `transfer_id`),
    `video_added` (once per YouTube id), `species_new` (a new SpeciesArea; `detail.new_to_site` / `new_to_sea`),
    `species_changed` (species / cf. / variant of a public observation; old and new names), `observation_updated`
    (photo hash, notes, site, depth, day, titles, life stage; folded into one line per 24 h; saves within 10 minutes
    of adding are part of adding), `signup` and `login` (private).
  - Not logged: pending observations, taxon-kind observations, `SpeciesArea.rebuild()` (`activity.suppressed()`),
    accounts with an unusable password (table transfer) or inactive guests, and the owner (superusers and
    `ACTIVITY_EXCLUDED_USERNAMES`, default `boazl`).
  - Migration `0087` back-fills the log from existing data (`detail.backfill`).
- **Visit counter** (`activity.VisitCounterMiddleware`): views of public HTML pages per page per day
  (`DailyPageView`) and visitors per day (`DailyVisitor`, a salted daily hash of IP + browser; no cookie). Skips
  `/admin/`, bots, the owner, and the `exclude_analytics=1` cookie. Counting can never break a page.
  Every browser the owner signs in on gets that cookie automatically (`activity.mark_owner_browser`,
  `test_owner_browser_uncounted.py`), so it stays uncounted -- here and in GA -- after signing out.
- **`/news/`** (public, in the sitemap, linked from the main menu as "חדשות ופעילות"):
  - **Posts** (`NewsPost`, written in the admin of each site, simple markup like the home texts) and **planned dive
    trips** (`NewsPost` kind `trip`, shown until `trip_end`; `DiveTrip` cannot hold a future year).
  - **Period:** "last week" by default (the month list then shows the current month); otherwise a month and/or year
    from two lists, which offer only years and months with activity. "All months" = the whole chosen year. A sea
    (area) filter applies to the feed and the chart.
  - **Tiles** (a tile whose value is 0 is hidden): new observations (records, see §6.7), new videos, new species
    (species new to the site), new species in an area (new cards), identification changes, updated observations,
    new forum comments (a link to the list below).
  - **Forum comments** (`news.forum_activity`, `test_news_activity.ForumActivityTests`): the forum messages written in
    the period that the visitor may read (`forum.visible_messages`: not deleted; manager-only ones only for those who
    may see them), sea-filtered; a table per observation -- name (link to its discussion), count, last comment's date
    and time -- newest discussion first.
  - **Feed:** new species = species new to the site, each once, with a small photo, date and name only; new videos as
    cards that open the observation (its species page); new observations as small picture cards; identification
    changes (old ← new); updated observations. Only lines whose observation / card is still public.
  - **Progress chart** (since the first observation, follows the sea filter): one bar a day across a fixed width,
    the running totals at the end of the day; the observations bar behind the species bar, same width, no gaps, solid
    colours; the species number written upright and bold inside its bar only on days it changes; y axis from 0 with
    a faint grid every 20, labelled with the observation totals the bars reach (close values nudged apart, a crowded
    one left out); x axis month names with the year under its months.
  - **Slideshow** (`/news/slideshow/`, open to everyone): a red ▶ above the new-videos tile opens it with the same
    period and sea. The new videos play oldest first, in a loop, from YouTube through the IFrame player API embedded
    from `www.youtube.com` (the owner checked: no ads), moving on when a video ends; one that cannot be embedded is
    skipped. Nothing passes through Render. A manager on the Mac plays the offline copy instead wherever this computer
    has one (`local_videos.statuses` = `ok`, `/observations/<pk>/local-video/`), so it also works without internet
    (YouTube-only videos are then skipped); `?source=youtube` makes a manager use YouTube for everything. The caption
    and buttons sit under the video; full screen shows the video alone; previous/next arrows exist only in full screen, as
    clear strips down each side that show the arrow on hover and for 2.5 s after entering full screen or changing video
    (faintly visible on touch screens). YouTube's own full-screen button is off (`fs: 0`): it would hide the arrows. Where the browser has no element full screen (iPhone Safari) the stage fills the
    window instead, with a ✕ to close. After a click inside the YouTube player the keyboard focus returns to the page,
    so the keys keep working: arrows, space, `f`, Esc.
  - **Managers** also see visits (today / 7 / 30 days, a daily chart, top pages), sign-ups, the users table (joined,
    last login, logins in 30 days, observations), visitors by country over 30 days with each country's last visit (`DailyVisitor.last_seen`, migration `0101`;
    older rows show the day only) (`test_visitor_countries.py`),
    recent logins and, last, the photographers table (the photographer group, and anyone with a published
    observation; 0 for none yet; guests marked: name, email, phone, published observations;
    `test_news_photographers.py`).
  - **Countries:** `DailyVisitor.country` (code only) and `.views`, set by `geo.country_of`: the `CF-IPCountry`
    header if present, else the DB-IP Country Lite database (CC BY 4.0) at `geoip/country.mmdb`, downloaded on every
    deploy by `build.sh` → `scripts/fetch_geoip.py` (never fails the build; not in git). On the Mac the visitors are
    local addresses, so their country is unknown.

### 7.5 Observations forum (`forum.py`, `forum.html`, `_forum_observation.html`, `_forum_message.html`, `test_forum.py`)

- **What:** members write criticism, remarks, plans and discussion about observations. **Every discussion belongs to one
  observation** (a Sample of any kind); there is no general discussion.
- **The page `/forum/`:** filters (`forum.observation_filters`) that narrow the observation picker and the discussions:
  kind (`?kind=species|collection|planned|genus|family|order`, `KIND_FILTERS`), photographer, country, region, year and,
  by kind (`TAXON_FACETS`), genus + species (species observations) or the genus / family / order of a taxon
  observation. Each list offers the values among the observations matching the other filters; a change resubmits and
  clears the chosen observation (a kind change also the taxon filters). The picker lists the matching observations
  with a discussion first (with their message count), then the others, alphabetically. With `?obs=<pk>`: the
  observation (photo, name, place, date, discussion manager, a link to its page -- the species/taxon page, the
  dive-trip page of a collection, the planning section for a planned trip), its whole discussion oldest first, and the
  writing box (`#write`). Without one (the landing page): the matching observations that have a discussion, the most
  recently active first, 30 groups a page (`forum.discussion_groups`). Each is a row (photo, name, place, date,
  discussion manager, the latest message's time and writer, the message count; it opens the discussion) with its
  messages open beneath and a +/- button that folds them (open by default). A series of dive trips is one group: the
  summary trip's discussion, then its trips' discussions by date, indented; its +/- folds the whole series.
  A dive trip's row (its planning or collection observation) opens the trip's own page `/forum/trip/<code>/`. In the main menu as "פורום" and in the sitemap.
- **A trip's own discussion page** `/forum/trip/<trip code>/` (`forum.forum_trip`), to send to people: no filters,
  picker or headings. The trip's discussion (its planning, else its collection observation) and, for a summary trip,
  its trips' discussions by date, indented, all open with +/-; one writing box (a choice of trip in a series) that
  returns here (`next`). The address in the browser is the link to send (no copy button); "לדיון בפורום" in the planning section and
  page leads here. The forum page itself has no headings (the page title stays).
- **A closed dive-trip planning** (its date has passed): gone from the forum for everyone but its owner and the site
  managers, and nobody can write in it ("הדיון נסגר").
- **Discussion manager** = the observation's owner (photographer).
- **Reading:** a message "for everyone" is public (no account needed). A "manager only" message is seen by its writer, the
  discussion manager and the site managers (`views.is_manager`). A discussion of a pending or deleted observation is
  seen only by its owner and the site managers (404 for others).
- **Writing** needs an account. "הוספת תגובה" / "Add a comment" buttons: the species page (the main observation in the
  top button row, each other observation on its card, with "תגובות (N)" = the messages this visitor can read), the
  dive-trip page (its collection observation) and the home page's gallery head. They go to `/forum/new/?obs=<pk>`
  (from the home page without `obs`: to the picker, `#choose`); a visitor who is not signed in goes to the login page
  (`?next=` back there), which then offers sign-up (only when there is a `next`), and sign-up honours a safe `next`.
- **Deleting** (button on the message): its writer, the discussion manager or a site manager; marks `deleted_at`.
  Messages' text is never edited; in the admin (`ForumMessageAdmin`) a manager may change only the writer (a
  message posted on someone's behalf) and the deletion mark -- on each site separately (the transfer does not rewrite
  an existing message).
- **Email** (`notifications.notify_forum_message`, migration `0095`): a message written in the forum emails the
  observation's owner and the discussion's other writers who ticked "שליחת מייל כשמגיעה תגובה חדשה בפורום" on their
  profile (`Profile.forum_email`, off by default, per environment -- not in the profiles transfer); never the writer; a
  manager-only message goes to the owner alone. Transferred messages send nothing. A failure is logged and recorded
  for managers (see "E-mails to the site owner" below).
- **E-mails to the site owner** (`owner_notify.py`, to `OWNER_NOTIFICATION_EMAIL`): every forum comment (manager-only
  ones too; not when the owner's address already gets it as a participant), every audience rating of a photo or video
  (not the photographer's own, not a cleared rating; one mail per rater, observation and medium per 10 minutes), and
  every observation added or changed on the observation form (status, changed fields, a link to its edit page for
  approval; also when a new submission is folded into an existing observation). Never for the owner's own actions
  (`activity.is_excluded_user`), transfers or imports. Sent in a background thread (synchronously under the test
  suite's in-memory backend); `EMAIL_TIMEOUT` 20 s.
- **Failed e-mails** (`mail_failures.py`, migration `0160`): any site e-mail that fails (owner, sign-up, forum,
  support) is recorded as an `ActivityEvent` of kind `mail_failed` (never public: subject, recipient, error) and listed
  for managers at the top of the management section of `/news/` ("מיילים שלא נשלחו", last 30 days).
- **Transfer:** table `forum` in `/admin/table-transfer/` (`forum_transfer.py`), in both directions; additive, deletion
  wins, nothing removed; skips a message whose observation or writer is missing at the destination (TABLE-TRANSFER.md).

### 7.6 Dive-trip planning (`planned_trips.py`, `test_planned_trips.py`, migration `0096`)

- **Kind `planned`** ("תכנון מסע צלילות"): an observation of a dive trip that has not happened yet. Its DiveTrip holds
  the future date (year and month required; start day and duration optional); the observation has a title (and may have
  notes and a site) and **no media**. Any member adds one with the observation form (kind "תכנון מסע צלילות";
  `/observations/new/?kind=planned` preselects it; the form hides the media, day and depth fields); it publishes itself.
- **Shown** only in the forum (its owner manages the discussion) and in the "תכנון מסעות צלילה" section at the top of
  the dive trips page (`views.planning_rows`): title, dates, place, organizer, notes, links to the discussion, "add a
  comment" and, for its owner / managers, edit; a "תכנון מסע חדש" button. Never in the gallery, the species / taxon /
  trip pages, the sitemap or the news log (they select their kinds explicitly).
- **Closing:** after the trip's last day (`Sample.planning_open` False) the planning leaves the section and the forum,
  and its discussion is closed. The form refuses to save a planning whose trip has ended (`SampleForm.clean`); the
  model does not (the table transfer must still carry a closed one).
- **Becoming a dive trip:** its owner or a manager edits it, chooses "אוסף מינים / מסע צלילה" and adds a video or photo:
  the same row (same `transfer_id`, same discussion) becomes a regular collection (a member's waits for approval).
- **Transfer:** travels with the samples table (natural key: trip + title, like a collection; no media needed).
- **Addresses:** `/planning/` (the open plannings, the same section as on the dive trips page) and
  `/planning/<trip code>/` (keyed by the trip's permanent code): dates, place, organizer, notes, the trip's articles,
  the series links, the discussion with "add a comment". One planning per trip (`Sample.clean`). A closed planning's
  page answers its owner and the managers only (404 for others); once the planning became a dive trip with a page, the
  address answers 301 → `/trip/<code>/`. In the sitemap (the list and each open planning); the planning section, the
  forum and the series links point there.
- **A series** (DiveTrip.summary_trip): a planning on the summary trip opens a planning (discussion) for each trip of the
  series that has not ended (`sync_sub_plannings`: when the series planning is saved, and when a trip joins the summary
  trip in the admin); same owner, the trip's title. The series stays open until its last trip ends; the planning
  section shows the trips' plannings inside the series card (full width) with the trip's articles (e.g. a schedule);
  the forum links the series and its trips' discussions and shows the trip's articles.

### 7.7 Voluntary financial support (`support.py`, `support.html`, `support_thank_you.html`, `test_support.py`)

- **Payment happens on PayPal only:** the button links to the PayPal payment link in `PAYPAL_SUPPORT_URL` (payer picks
  the amount, ILS). No API, SDK or webhooks; no amount field on the site; no table, nothing about supporters is stored.
  A URL that is not `https://` on a PayPal host counts as no link.
- **Switch:** `SUPPORT_ENABLED` (env). Unset = off in production, on locally. Off (or no valid link): `/support/` is
  404, no menu / footer link, no sitemap entry. The link is in the shared main menu (`account_menu.html`, context
  `support_link` from `support.context`) and the gallery footer (`dist/index.html`, `[data-support-link]` swapped by
  `app.js`), never under `/admin/`.
- **Thank-you page** `/support/thank-you/` = PayPal's auto-return URL: always reachable, `noindex, follow` (meta and
  `X-Robots-Tag`), never in the sitemap, no amount / transaction id / "verified" -- reaching it proves nothing. Its
  language comes from the `seaslugs_lang` cookie set when the visitor opened `/support/?lang=…`.
- **Picture:** the defining photo of a published Mediterranean gallery observation (nudibranch first, Israel first,
  best rated, then oldest), linked to its species page with the photographer's credit; none if there is no such photo.
- **GA4** (the existing tag only): `support_page_view`, `support_paypal_click` (with `currency: ILS`),
  `support_thank_you_view`; params `language`, `payment_provider`. Never `purchase` or a value.
- The site is not a registered charity and support gives no tax benefit (Section 46): the page says so.

**Receiving payments automatically** (app `contributions`, `test_support_payments.py`; Sandbox findings 2026-11-25/26):

- The payment link sends **IPN only**: PayPal creates no REST webhook events for Payment Links & Buttons. PayPal's
  IPN settings (account settings, Notifications, Instant payment notifications) point at
  `https://seaslugs.org.il/webhooks/paypal/`.
- **Switch:** `PAYPAL_WEBHOOK_ENABLED` (env, separate from `SUPPORT_ENABLED`). Unset = off in production, on locally,
  off in the test run. Off: the listener answers 503 (PayPal keeps retrying for days), no news section, no menu count.
- **Per message** (`contributions/views.paypal_ipn`, `processing.process`): the raw body goes back to PayPal
  (`cmd=_notify-validate`, `paypal.verify_ipn`); only `VERIFIED` continues (else 400). Then `receiver_id` must be
  `PAYPAL_RECEIVER_ID` and `test_ipn` must match `PAYPAL_ENV`; the capture is read through the REST API
  (`PAYPAL_CLIENT_ID` / `PAYPAL_CLIENT_SECRET`): payee = the receiver, and its order's item id = the payment link's id
  (`PAYPAL_SUPPORT_ITEM_ID`, default: the last part of `PAYPAL_SUPPORT_URL`). A genuine message that is not ours is
  acknowledged (200) and recorded as ignored; PayPal unreachable = 502, a missing setting = 503, nothing saved.
- **Duplicates:** `SupportEvent.event_key` = txn_type | payment_status | txn_id | case_id (unique). `ipn_track_id` is
  not unique (a dispute's two messages share it). A repeated message changes nothing and sends no second e-mail.
- **Order:** a refund / reversal / dispute arriving first creates the contribution from the API.
- **Money** (Decimal, never estimated; missing = "not available"): gross, fee and net from the API's
  `seller_receivable_breakdown`. Refunds: `payment_status=Refunded`, negative `mc_gross`, `parent_txn_id`; PayPal
  returns part of the fee (`mc_fee`). Net after refunds = net − (refunded − fee returned) − reversed. A dispute sends
  `Reversed` (amount on hold) and `new_case` (case id); `Canceled_Reversal` lifts the hold.
- **Message:** the cart option "Leave a message" (`option_selection1_1`), decoded with the IPN's `charset`
  (windows-1255 for Hebrew); also in the order (`item_option_selections`).
- **E-mail** (existing SMTP, to `SUPPORT_NOTIFICATION_EMAIL`): a completed payment ("SeaSlugs – התקבלה תמיכה כספית
  חדשה"), a refund, a reversal. Sent after saving; `notified_at` only on success; a pending e-mail is retried after the
  next IPN, from `/admin/support/` and by `python manage.py support_retry_notifications` (not again within 5 minutes).
- **Owner only** (superuser, checked on the server): the news page section `_support_news.html` (unseen count,
  totals per currency, this month, latest date, latest five with messages, "seen" buttons), a count on the menu's news
  item, the admin link, and `/admin/support/` (CSV with a UTF-8 BOM). Opening a page never marks anything seen.
- **Storage:** its own SQLite file `<DATA_DIR>/support.sqlite3` (`DATABASES['support']`, `contributions/router.py`).
  Never in table transfers; a full database replacement does not touch it (`db_replace.migration_mismatch` ignores
  the app's migrations); `start.sh` backs it up (`support-before-deploy-*`) and runs `migrate --database support`;
  the releases page's backup ZIP includes it. Locally run `python manage.py migrate --database support` once.
- Nothing personal is stored (no name, e-mail, address, card) and nothing personal or secret is logged. GA4 gets no
  amounts or transaction data. No refunds, receipts or tax documents from the site.


## 8. Storage of media and documents

All uploads live under `MEDIA_ROOT` (`media/` locally, `/var/data/media/` in production). **Production
never serves `MEDIA_ROOT` directly.** Every file goes through a view that checks visibility and sends
`ETag` with `Cache-Control: public, no-cache`, so a replaced file shows at once.

| Folder | Contents | Served by |
|---|---|---|
| `observations/` | Observation photos, **canonical names**: `<trip code>-<identity>.jpg` (`Sample.canonical_image_name`): species = genus+epithet, collection = title, taxon kinds = library trip (`genera-`, `families-`, `orders-`). `-2`, `-3` on collision. Legacy content-hash names still exist. | `/observations/<pk>/photo/` |
| `articles/`, `articles/thumbs/` | Article PDFs and first-page JPEG previews (pypdfium2, 200 px) | `/articles/<slug>/<lang>.pdf` and `.jpg` |
| `identification/genera/`, `identification/thumbs/` | Genus identification files (PDF/JPG/PNG/WebP/GIF ≤20 MB) and previews of the chosen page (600 px, `<genus>-<lang>-p<N>.jpg`) | `/genus/<name>/identification/…` |
| `site/` | Home intro photo (`SiteImage`) | `/site-image/<key>.jpg` |

- **Uploads:** JPEG/PNG/WebP, ≤10 MB and ≤25 MP. They are resized to ≤1600 px and re-encoded as JPEG
  without metadata. Originals are not kept.
- **Videos:** never stored. Only YouTube URLs are kept, embedded via `youtube-nocookie`. Thumbnails come
  from `i.ytimg.com`.
- **Local (offline) video copies** (`local_videos.py`): the Mac keeps the exported files that were uploaded to
  YouTube. `DiveTrip.local_video_folder` = the absolute Mac folder, `Sample.local_video_file` = the bare file name in
  it. Both travel through table transfer (an older row without them keeps the target's value). Only the Mac can
  reach the files.
  - Status per video observation: `ok`, `missing` (not set), `not_found` (folder here, file not), `unreachable`
    (folder not on this machine -- the live site), `none` (no YouTube video).
  - Manager only: the gallery page carries `{sample id: status}` (`<script id="local-videos">`); `app.js` marks the
    ▶ red for `missing`/`not_found`/`unreachable` (no copy that plays here; `drive` and `ok` are not red). The species page shows a local `<video>` box (main observation) and a "local
    video" link (other observations), or a red "no local copy" note.
  - `/observations/<pk>/local-video/` serves the file to managers with HTTP Range (Safari needs 206).
  - Filling: `python manage.py match_local_videos` (dry run; `--apply`, `--trip/--folder/--set ID=FILE`; launcher
    `_Match local videos.command`) and the page `/admin/local-videos/`. Matching is by species name without the
    author (cf./sp. N/variant/juv. as written, optional place word like "RedSea"); `.mov` wins over a second export.
  - **Live site:** `copy_to_drive` (launcher `_Copy SeaSlugs to Google Drive.command`) copies the site (without
    `.venv`, `.git`, `.env`, `.secret_key`; the DB as an online backup) and every local video to the Google Drive
    folder `SeaSlugs.org.il`, videos under `Videos/<path under home>` (mirrored). It copies only what changed: the
    record `.drive_copy_manifest.json` (site folder, never copied or committed) keeps each file's size and modification
    time at its last copy, so an unchanged file whose copy is there is skipped without reading the Drive copy (Drive
    refuses the details of files kept online only -- OSError 35 -- which made every run copy everything again); unknown
    files are compared with their copy (size, time within 2 s); the DB backup only when the DB changed. Inside the site's sub-folders and inside `Videos` the copy mirrors the source (files no longer there are deleted; a video copy under an old file name too); a Drive folder or file whose details Drive refuses while it syncs (OSError 35) is skipped for that run, with a note, instead of stopping it. Only `Videos` is shared
    ("anyone with the link"). `fill_drive_video_ids` (launcher `_Fill Drive video ids.command`) reads each copy's
    Drive id (xattr `com.google.drivefs.item-id#S`) into `Sample.drive_video_id` (new ids replace old ones, ids of copies that are gone are emptied; also the page `/admin/drive-videos/`), which travels with the samples
    table. Where the Mac file is unreachable but a Drive id exists (status `drive`), a manager sees Drive's player
    (`/file/d/<id>/preview`) instead of the red mark.
- **Cleanup of replaced or cleared files**
  - The `_delete_replaced_files` pre-save signal deletes the old file unless another row still uses it.
    It applies to Article PDFs and thumbs and to all TaxonGenus file fields.
  - The observation form deletes the old photo itself.
- **Orphans:** removed deliberately in the admin (image manager "redundant", article-files page) or with
  `cleanup_deleted_and_orphaned_images`. The image manager protects every file a TaxonGenus field
  references (`IDENTIFICATION_FIELDS`).
- **Tests** use a throw-away `MEDIA_ROOT` (set in settings when `argv[1]=='test'`). Never let tests write
  into `media/`.

### 8.1 Backups and the monthly Google Drive copy (`scripts/drive_backup_check.py`, `test_drive_backup_check.py`)

- **Where the site is kept.** Code: GitHub (`boazl/SeaSlugs`). Live data: Render's disk (`/var/data`), with a
  verified backup before each deploy (§2). Mac: the site folder, its `backups/` and a full copy of the folder in
  Google Drive, folder `SeaSlugs.org.il` in "My Drive"
  (`~/Library/CloudStorage/GoogleDrive-boaz.liebes@mail.huji.ac.il/האחסון שלי/SeaSlugs.org.il`).
- **What the Drive copy holds.** Everything in the site folder except `.venv`, `.git` (in GitHub), `__pycache__`,
  `*.pyc`, `.DS_Store`, the copy record, and the secrets `.env` / `.secret_key` (these two are in no backup).
  `db.sqlite3` is a verified online backup. `Videos/` holds the observations' video files (§8, `copy_to_drive`).
  Documents kept by hand at the top of the Drive folder (invoices, the project document) are left alone.
- **Monthly check.** On the 1st of every month, a Claude scheduled task (on the Mac through the desktop app) runs
  `python3 scripts/drive_backup_check.py <site> <drive> --apply`. The script uses only the standard library,
  needs no Django and uses the same exclusions as `copy_to_drive` (the test enforces this). It reports and copies
  every missing file and every file that differs (size, or time beyond 2 s), with times kept so a later
  `copy_to_drive` skips them. It writes each file under a temporary name and renames it over the old copy, because
  Drive refuses to rewrite an online-only file in place (errno 35). A file Drive still refuses is reported and left
  for the next run. It writes a fresh verified DB backup when the Mac DB is newer, and lists the leftovers:
  files in Drive's site sub-folders that the site no longer has. Since 2026-12-28 (owner's decision) the task runs
  `--apply --delete`: it removes the leftovers too, after asking once for delete permission on the Drive folder
  (declined -> `--apply` only, leftovers listed in its report). The same run updates the project's description files in the claude.ai project
  ("SeaSlugs.org.il": `claude/CLAUDE.md`, and this file split in three parts `claude/SYSTEM.md`,
  `claude/SYSTEM-part2.md`, `claude/SYSTEM-part3.md`) from `CLAUDE.md` and this file. Videos are copied only
  by `_Copy SeaSlugs to Google Drive.command`.
- **By hand at any time:** `_Copy SeaSlugs to Google Drive.command` or `/admin/drive-backup/` "copy" (site + videos; mirrors the
  sub-folders, so leftovers go too), or the script above.
- **The live site's own data** (rule 9 data, members' uploads made on the live site) is not in the Drive copy until it
  is transferred to the Mac. For a full copy of the live data, download the ZIP from `/admin/releases/` on the live site.

## 9. Management tools

### 9.1 Django admin (`/admin/`, staff)

- **Samples:** editable changelist, cascading dropdowns, a dive trip found by photographer, country, place and year
  (each list offers what the others leave; `TripFacetFilter`, `test_sample_trip_filters.py`), status/pending filters, and actions approve /
  soft remove / restore. Restore explains itself when the observation has no media.
- **Species:** editable columns (`is_migrant`, names, author, family, order, observed years), a
  reference-link column, and "view on site" buttons for each SpeciesArea page.
- **TaxonOrder / TaxonFamily / TaxonGenus**
  - Two taxonomy filters: order by name, then sub-order/superfamily, with gallery counts.
  - Defining-sample choices limited to rows that fit, a "view on site" button, and the genus action
    "refresh defining samples".
- **SpeciesArea:** defining-sample choice and the action "rebuild all".
- **DiveTrip:** inline samples. **Region:** `trip_code`. **Article** (with sections). **Users:** with
  Profile.
- **Reference tables:** qualifiers, life stages, countries, seas, regions, sites.

### 9.2 Custom admin pages (superuser)

| URL | Purpose |
|---|---|
| `/admin/images/` | Image manager: every media image with the observations using it, sort by file/alpha/taxonomy, kind groups, redundant-image detection, safe delete, rename. **Compare with the other environment** (export a list, upload it on the other side) and **transfer images** (up to 150 photos / 300 MB per upload). A downloaded photo carries every live observation that shows it (owner first, then gallery-image users such as a trip collection); the upload creates/updates all of them and links the others to the owner's file. An observation that shows **another file name** in each environment (e.g. a photo re-captioned and saved under its new species name) is listed under "different image": an exact copy can take the other side's name with one button; otherwise a button marks this environment's files in the gallery, and downloading them and uploading them there with "replace" makes them that observation's image there too. A replace upload deletes the files it replaced (no backup) when no active observation shows them any more and they are neither the homepage photo nor a genus identification file (`remove_replaced_files`; a soft-deleted observation's reference is cleared), and names them in the message. |
| `/admin/images/folder/` | Folder import: reviewed bulk import of a folder of images with an Excel sheet. One species selector per image (≤500). Staging in `folder-import-staging/`, auto-cleaned. New observations are opened under the trip's **photographer** (owner of most of the trip's observations, else the letter that starts the trip code = `Profile.trip_code`, else the site owner; changeable on the preview); existing ones keep theirs. When the trip has no collection yet, the import can end by creating its **collection observation** (kind `collection`) under the photographer, titled "<region> - <year>" (editable), whose picture is one of the imported photos chosen on the preview (`gallery_source`); a manager's save publishes it. |
| `/admin/book/<edition>/<lang>/` | The owner's PDF of Gosliner, Valdés & Behrens (edition 2 / 3, `he` / `en`), superusers only and only on the Mac (`settings.BOOK_PDF_DIR`, `book_links.py`). Page references to the book in species identification texts, issue notes and discussion topics get small links (`{% book_cited %}`, `seaslugs_books`) that open a page viewer (`/admin/book/<edition>/<lang>/<pdf page>/`: the page as an image rendered with pypdfium2, previous / next, the other language, the whole PDF; each edition opens in its own named tab, `seaslugs-book-2` / `-3`, so the two can be compared side by side) at the right PDF page (2nd ed. book page + 1, 3rd ed. book page // 2 + 2) -- a reader like the Acrobat extension ignores `#page=N`; the edition is the nearest edition mark before the page. Nobody else, and never the live site, sees or gets the files. |
| `/admin/discussion-topics/` | Topics for discussion (`discussion_topics.py`, `DiscussionTopic`, §5.4): where the sources disagree (above all the 3rd edition of Gosliner et al. vs WoRMS) -- the book's, WoRMS's and the site's treatment and the decision. List with filters (state -- default open --, rank, search), sorted by priority then topic; priority / state change in place; add / edit form, delete with confirmation. Travels with the table transfer (table `discussions`). |
| `/admin/missing-descriptions/` | Species without a description: every species shown in the gallery (a SpeciesArea with a live published defining observation) whose `description_he` / `description_en` is empty -- either language, Hebrew only, English only or both; newest first or by name; observation count, first/last observation date, gallery pages, edit link. Read-only; per environment (descriptions travel with the species table). |
| `/admin/identification-issues/` | Identification issues (`identification_issues.py`): the manager's worklist of corrections, errors and disputes about species identification and classification (`IdentificationIssue`, §5.4). List with filters (state -- default open + checking --, kind, priority, search by names / notes / observation number), sorted by priority (closed rows last); each row shows the observation(s) with photo, species-page and edit links (an issue about a species alone shows the species' gallery observation), and changes priority / state in place. Add / edit form (observations by number, species by scientific name from a list; the kind's own fields are highlighted; `?observation=<id>&kind=` prefills), delete with confirmation. Travels with the table transfer (table `identissues`). |
| `/admin/table-transfer/` | Table transfer (§10.2) |
| `/admin/local-videos/import/` | Video import by dive trip (Mac only): pick the trip and its Mac video folder; each video file gets a row with its observation (the one holding the file, else the match by species name, else a new species or trip-collection observation with species/cf./juv. guessed from the file name plus site, day, depth), the existing observation's fields, the Mac path, the Drive copy path and id, and a required YouTube link. Only rows of files that belong to a live observation and are not attached to it yet are selected and shown; the others (new observation, deleted observation, already attached) sit in a closed list below with their counts. A file of a deleted observation of the trip (no live one) is offered with it; choosing it restores the observation. Saving (backup, one transaction; nothing saved if any selected row is invalid; a link YouTube reports deleted is refused) sets the trip's folder, writes video_url / local_video_file / drive_video_id, creates the new observations (a manager's save publishes), then copies missing files into Drive and reads their ids (not yet uploaded -> `/admin/drive-videos/` later). Then transfer the samples table. |
| `/admin/drive-backup/` | Google Drive copy of the site (Mac only; superusers): **check** shows `scripts/drive_backup_check.py`'s comparison (missing / different / leftover / unreadable files, database backup current or stale), changes nothing; **copy** runs `copy_to_drive` (as `_Copy SeaSlugs to Google Drive.command`: changed files only, the observations' videos, a verified database backup) in a background thread, one run at a time, the page refreshing every 5 s with its output; **copy videos** runs `copy_to_drive --videos-only` the same way (also a button on `/admin/drive-videos/`, which shows the progress and then saves the Drive ids). New videos: then `/admin/drive-videos/` (update ids) and the samples transfer. Tests: `test_drive_backup_page`. |
| `/admin/species-change/` | Species change in an observation (`species_change.py`, superusers): pick the observation (#), type the new name (an existing catalogue name, or a new one added on the spot when its genus is known: an author for a described species, or for "sp. N" the source of its number and its pages there, recorded as its publication name), optional cf./aff. and a variant letter (only for several undescribed forms not in any book), a new photo with the updated label or the current one kept under the new species' file name. One backup, one transaction, in place (same row and transfer id); a trip that already has the new species is refused (the edit form merges/removes). The emptied card's address leads to the new card (`SpeciesRedirect`). The log (`SpeciesChange`, per environment) lists each change with the steps for the other environment: species (if the name was new), samples, speciesareas, the photo with the image tool, and the label to change when the photo was kept. |
| `/admin/drive-videos/` | Google Drive video ids (Mac only): rescans the Drive copies' ids (`drive_videos.py`, the same scan as `fill_drive_video_ids`). A replaced file is a new Drive file, so the stored id showed the old preview and did not play. Sorts each observation into same / update (new id) / clear (copy gone, or no local file) / waiting (copy not uploaded yet: id kept) / missing (no copy); one button backs up and saves update + clear. The scan sees only observations with a local file name, so the page first lists the video observations without one (`local_videos.pending_local_files`): those whose file is in their trip's Mac folder are matched by name with the "match" button (same matching as `match_local_videos`, empty names only, after a backup); the rest are listed as no file of that name / no folder for the trip. Then transfer the samples table. |
| `/admin/video-check/` | YouTube video check: a scan asks YouTube's oEmbed about every live observation's video (200 ok, 404/400 deleted, 401/403 private or embedding blocked, no answer = check failed; parallel, no API key). The problem ids are kept in the session; each observation still using one gets: update the link (re-uploaded video: must exist and be unused; local/Drive copies kept; not logged as a new video), remove the link (only with a photo; clears the local/Drive copy fields) or delete the observation (only without a photo; soft delete). Per environment: transfer the samples table or scan on both sides. |
| `/admin/local-videos/` | Local (offline) video copies: per-trip Mac folder, each video observation's file (auto-match pre-selected), automatic fill, local playback (§8) |
| `/admin/article-files/` | Article files ("קבצי מאמרים"): article PDFs and previews -- which row uses each, open, delete orphans and unused library articles, and the article transfer between environments. |
| `/admin/identification-files/` | Genus identification files ("קובצי זיהוי של סוגים", a separate tool since 2026-12-08, same view code with its own folder): the **identification-file transfer** (`identification_transfer.py`): export a list of every genus's identification files (fingerprint, stored name, preview page per language), compare it on the other side (missing here / only here / different file or page), download the ticked genera (`<genus>.identification.json` + `<genus>-identification-he|en.<ext>`) and upload them there together -- the genus must exist, the file keeps its source name, the preview page follows, a different existing file is replaced only when confirmed, nothing is deleted; an upload's error shows under its form and the page scrolls to it. Also the identification files on the server, with orphans to delete. The image manager links here (these files are not observation images). |
| `/admin/releases/` | Download a ZIP of a verified DB backup plus all media (and the count and size of the backups folder; automatic `table-transfer-*` backups are kept 7 days, always at least the newest 5, hand-named ones never pruned) (contains private data; never upload it to GitHub). Mac launcher: `Release Manager.command`. |
| `/admin/db-replace/` | Full DB replacement: back up → lock the site (flag file, `MaintenanceModeMiddleware`; staff, `/admin/` and `/healthz` pass) → download live DB → upload replacement + missing images → review → apply → release |
| `/observations/home-text/` | Edit home-page sections, per language, in a small markup (`home_markup.py`: `#`, `##`, lists, `**bold**`, `[text](link)` with keywords `contribute`, `gallery`, `migrant`, and `[[text]]` for the green button). Clearing a section restores the default. |

### 9.3 Management commands (`python manage.py …`)

- **Maintenance**
  - `backup_database`: verified online backup.
  - `assign_genus_defining_samples`: fix every taxon row's defining sample.
  - `backfill_species_area_slugs`.
  - `build_taxonomy_tables`: build TaxonOrder, TaxonFamily and TaxonGenus from Species.
  - `rename_images_to_canonical`.
  - `cleanup_deleted_and_orphaned_images`.
  - `fill_reference_links`: iNaturalist/WoRMS lookups, resumable. Launcher:
    `_Fill species reference links.command`.
  - `test_email`.
  - `setup_community`: groups and geography seed; repeatable.
  - `apply_issue_reviews`: writes the reviews of identification issues kept in
    `observations/data/issue_reviews.json` (recommendation / decision only into empty fields; a state only while under
    review). Dry run by default, `--apply` backs up first.
- **Imports** (local only; most were one-off migrations from the owner's Excel workbook)
  - `import_species_catalog`, `import_species_science`, `import_gallery_species`.
  - `import_gallery_samples`, `import_dive_trips`, `import_missing_no_video_samples`.
  - `fill_philippines_trip_gaps`, `redistribute_philippines_samples`, `reconcile_defining_samples`.
  - `import_genus_texts` (CSV), `import_article_html` (two HTML files → site-written article).
  - `plan_philippines_2027`: the planned Visayas series of Feb–Mar 2027 (sea, regions, liveaboard sites, summary trip +
    3 trips, plannings, opening forum messages, schedule article). Run on the Mac on 2026-11-10; refuses to run twice.
  - All of them default to a dry run, need `--apply`, and back up first.

## 10. Moving data between the Mac and the site

The owner curates data mostly on the Mac and moves it to production. Rules that hold for every tool:

- Rows are matched by **natural keys**, never by database ids: trip `code`, `Sample.transfer_id`,
  species `source_id` or scientific name, location names with their parent, taxon identity, article
  slug, username.
- Every apply step **previews** the changes, makes a **verified SQLite backup**, and applies in **one
  transaction**.
- Approvals expire after 30 minutes and are bound to the user.
- **Both environments must run the same code version** when a transfer format changes.
- The "ZIP of observations and images" mechanism was **cancelled**. Never suggest it again.

### 10.1 Order of a full sync (`TABLE-TRANSFER.md`)

1. Users (accounts without passwords or sessions).
2. Countries, seas, regions, sites. Optionally a **full location sync** with merges and deletions.
3. Qualifiers, life stages, species.
4. Trips.
5. Orders, families, genera (page texts only; rows must already exist; matched by identity).
6. Samples. Images move separately in the image manager, and **image files through the samples table
   are blocked**.
   - Deleted observations travel with a `deleted` mark.
   - Optional "permanent delete" removes deleted observations that are missing from the file.
7. SpeciesArea (needs Samples; the slug of an existing row is never overwritten).
8. Taxonomy tables again, to apply defining samples now that the samples exist.
9. Forum (`forum`): the conversations, in both directions (needs Users and Samples).
10. Identification issues (`identissues`), in both directions (needs Samples and species).
11. Topics for discussion (`discussions`), in both directions (no references).

### 10.2 Table transfer details

- Export a single table as JSON. Import up to 20 MB and 10,000 rows. The preview shows additions and
  before/after values.
- The format is checked strictly: "fields do not match" means the two environments run different code.
- **Identification issues** (table `identissues`, `identification_issue_transfer.py`): matched by `transfer_id`,
  observations by Sample `transfer_id`, species by scientific name (a row whose reference is missing is skipped with a
  reason); an existing row is updated only by a copy with a later `updated_at`; nothing is removed.
- **Topics for discussion** (table `discussions`, `discussion_topic_transfer.py`): matched by `transfer_id`, no
  references; an existing row is updated only by a copy with a later `updated_at`; nothing is removed.
- **Forum messages** (table `forum`, last): matched by `transfer_id`, observation by Sample `transfer_id`, users by
  username; only new messages and deletions travel (see §7.5).
- **Trips** carry `summary_trip` by code; a summary trip that is new in the same file is linked after all rows are
  saved; a file from before the field keeps the destination's value.
- Some fields are **not** transferred and are set per environment by migration or admin: `Region.trip_code`,
  `Profile.trip_code`, taxon files and the identification preview pages.

### 10.3 What does not travel through table transfer

- `Sea.url_code` (gallery link codes): set by migration `0090` on each site, else in the admin on each site.

- Article PDFs travel through the article transfer on `/admin/article-files/`.
- Genus identification files and their preview page numbers travel through the identification-file transfer on
  `/admin/article-files/` (§9.2); their caption and source travel with the `genera` table.

## 11. SEO and Google

Done between 2026-09-26 and 2026-10-11:

1. **`/sitemap.xml`** (`django.contrib.sitemaps`, `SITEMAPS` in `observations/sitemaps.py`): the home
   page, the news page, plus species, genus, family and order pages. It lists **only pages that answer 200**, applying
   the same rule as the page views. HTTPS on the Site domain.
2. **`/robots.txt`**
   - Disallows `/admin/`, `/analytics/`, the members-only listing (`/observations/$`), and the forms,
     autocomplete, login, profile, partners, trip-management and home-text pages.
   - Keeps `/observations/trips/` and `/observations/<pk>/photo/` crawlable; the photo is every page's
     `og:image`.
   - Points to the sitemap.
3. **Canonical, hreflang and Open Graph** (`_share_meta.html`)
   - The canonical is the page's own URL.
   - hreflang: he = `/x/`, en = `/x/?lang=en`, x-default = he.
   - Open Graph: `og:title`, `description`, `image`, `locale` and `locale:alternate`; Twitter
     `summary_large_image`.
   - **One address per language.**
4. **SEO phase 1** (`test_seo_phase1`)
   - Genus sitemap = page rule; `/index.html` → 301 `/`.
   - `?lang=en` kept in navigation links.
   - Species `<title>` includes the place.
   - Meta descriptions are built from the data when no text exists (`seo_text.py`).
5. **SEO phase 2:** the home page's language, title, description, canonical and hreflang are rendered
   by the server, not by JS.
6. **SEO phase 3** (`test_home_content`): the home page's readable content is server-rendered in the
   URL's language: hero, "what are sea slugs", the Mediterranean project, how to contribute, the numbers
   line, the footer invitation, and a collapsed block of crawlable links to groups and Israeli species.
   Both languages are embedded for the JS switch.
7. **Google Search Console**
   - Ownership is verified with the HTML meta tag. The content comes from the `GOOGLE_SITE_VERIFICATION`
     environment variable; blank means no tag.
   - After the GSC audit on 2026-10-08, **historical species URLs got verified 301 redirects**
     (`species_redirects.py`). The manifest pairs exact old→new URLs, keyed by an observation's
     `transfer_id` so a reused slug can never redirect to an unrelated population.
   - Retired URLs (the Philippines spelling fix, old Nudibranchia group pages) also return 301.
   - **Recorded redirects (`SpeciesRedirect`, since 0158):** whenever an observation's species changes in place
     (edit form, `/admin/species-change/`, the collision merge/remove, or the samples table transfer) and its old
     card is left with no published observation, `species_redirects.record_move` records the old address as
     leading to the new card. Earlier addresses that led to the emptied card are repointed (no chains); a card that
     comes back to life loses its redirect. Each environment records its own when the change reaches it (the
     samples transfer does it in `table_transfer.apply`), so the redirects never travel. `redirect_target` tries the
     manifest first, then the recorded ones (a few steps).
   - **Retired family pages** (`species_redirects.FAMILY_REDIRECTS`, since 2026-12-24): a family with no live page
     whose genera moved answers 301 to their family now (Unidentiidae -> Piseinotecidae). GSC 404 report of
     2026-12-24: 5 more old Philippines addresses added to the manifest; the rest get no 301 (deleted
     observations, see the genus fallback below; `test_gsc_404_dec2026`).
   - **Genus fallback (302, since 2026-12-24, owner's decision):** a species address with no live card and no 301
     (manifest or recorded) leads for now to its genus page -- the slug's first word is the genus -- or, when the
     genus has no page, to its family page (`species_redirects.taxon_fallback_redirect`, `?lang=` kept,
     `Cache-Control: no-cache`); nowhere to go -> 404. Temporary on purpose: when an observation brings a card back
     to the address, the species page answers again. Tests: `test_species_genus_fallback`.
8. **Google Analytics 4** (`G-CPGTC09P2P`)
   - On every public page, **not** on `/admin/` tools.
   - Skipped when the `exclude_analytics=1` cookie is set (the owner's personal opt-out via
     `/analytics/exclude/`).
   - `test_analytics` guards this.
9. **Slugs never change once published.** A rename must keep the old URL working with a 301.

When adding a public page type: add it to the sitemap only for the rows that answer 200, give it
canonical/hreflang/OG meta via `_share_meta.html`, put the GA snippet (with the opt-out check) in it,
make all text go through `|t:lang`, and add an English translation.

## 12. Security and privacy

- **Roles:** members edit and delete only their own non-deleted observations. Managers (staff with
  `change_sample`) see and edit everything. Superusers get the custom admin pages.
- **Images and private records:** photos of pending or deleted observations are not served to the
  public. Production never exposes `MEDIA_ROOT`.
- **Partners directory:** members only and opt-in (`visible_to_members`). No email addresses are
  exposed.
- **Transfers:** no passwords, sessions or permissions are transferred. Release ZIPs and backups hold
  private data.
- **Error logging:** errors (500) are logged to the console with a traceback (Render logs). There is no
  email to admins.
- **Uploads:** content is validated (Pillow format checks, PDF/extension validators, size limits).
  An HTML file in the article folders is only ever shown as plain text.

## 13. How to work on this project (rules for Claude Code)

1. **Never push and never publish.** Boaz publishes. Do not run `git push`, `git stash` or `git reset`
   on his working tree, and do not commit unless asked.
   - Cowork's Linux VM cannot delete files in the connected folder without permission. A git command
     there can therefore leave `.git/index.lock` behind. Remove only a lock you created yourself.
2. **Look before you change.** Read the relevant module docstring and the tests named after the feature.
   Most modules start with a docstring that explains the *why*.
3. **Keep the mirrored logic in step:** names italics, counts, translations, the drill-down rules
   (`app.js` ⇄ Python).
4. **Data changes:**
   - Write **migrations** for schema and catalogue fixes. Data migrations are the normal way to fix the
     catalogue, and they must be safe to run in both environments.
   - Back up `db.sqlite3` to `backups/` before you migrate locally.
   - Remember production runs the migration on the next deploy.
5. **Bilingual by default:** every new user-facing string goes through `|t:lang` with an English entry,
   or into `app.js`'s language table. Every page shows one language. Add `?lang=en` to internal links.
6. **Respect the wording and catalogue rules** in §6.
7. **Ask before deleting** files or rows, or making irreversible data operations.
8. **Every feature or fix gets regression tests** in a `test_<feature>.py` module. Explain the rule in the
   class docstring.
9. **Before saying "done":**
   - `python manage.py check`
   - `python manage.py makemigrations --check --dry-run` (should only fail when you meant to add a
     migration)
   - the test modules you touched, plus the full suite (§14)
   - for UI changes, a look in the browser at `http://127.0.0.1:8000/` in both languages
10. **Tell Boaz what to publish:** the list of changed files and a suggested commit description, plus any
    data he must transfer or set on the live site (§10.3).

## 14. Tests

Run everything: `python manage.py test observations` (about 1,700 tests, 2–4 minutes). Single module:
`python manage.py test observations.test_genus_page`.

- Settings switch tests to a temporary `MEDIA_ROOT` and plain static storage.
- Email uses Django's in-memory backend.
- In Cowork's Linux VM, one long run of the whole suite sometimes hangs. Run module by module instead
  (a loop over `observations/test_*.py` plus `observations.tests`). Every module passes on its own.

Catalogue of test modules (test count) and what each guards:

| Module | # | Guards |
|---|---|---|
| `tests` | 67 | Core workflow: registration privileges, first/repeat/Other publication, moderation completeness, owner-only edit/delete, hidden deleted records, image resizing, language cookie, listing defaults/filters |
| `test_sample_taxonomy` | 65 | Sample order/family/genus/species by kind, cf./aff./juv., full name, image file name, form, transfer format compatibility |
| `test_genus_page` | 58 | Genus page: identification file, captions, back/edit buttons, taxon pages' buttons, save messages |
| `test_genus_page_filter` | 8 | The gallery's filter carried to the genus page: filtered species first with their matching observations, the others as small cards, stale parameters ignored |
| `test_media_transfer` | 57 | One observation per species per trip; image storage, canonical names, replacing photos, environment image comparison and transfer |
| `test_trip_species_links` | 2 | Trip page species pictures open the observation on its species page |
| `test_summary_trips` | 14 | Summary trips: one-level rules, admin choices and filters, species of the series (trip page, count, trips table, gallery filter), trips transfer, series planning (sub-plannings, joining later, open until the last trip, planning section and forum), Excel-pasted tables, the plan_philippines_2027 command |
| `test_planned_trips` | 16 | Dive-trip planning: no media, title + year/month, self-publishing, no media observation on a future trip, trip dates, form (?kind=planned, past trip refused, conversion to a collection keeps the discussion), trips page section, not in the gallery, forum open/closed |
| `test_forum` | 39 | Observations forum: per-observation discussions only, kind / photographer / place / year / taxon filters and picker, grouped view, who reads public / manager-only messages, writing needs an account, login → sign-up → back, delete rights, species/trip/home buttons, sitemap/robots, the `forum` table transfer |
| `test_news_activity` | 31 | Activity log events, visit counter exclusions, /news/ page, posts, backfill |
| `test_article_table_icon` | 2 | An article without a picture shows a table icon (library and article links), never an empty image |
| `test_articles` | 73 | Article library, sections on pages, PDFs, previews, site-written articles, home articles |
| `test_article_figure_pair` | 6 | Side-by-side figures: import (`class="pair"`), one row per two marked figures, lone / third stay full width, admin field, transfer (old files → False) |
| `test_english_video` | 8 | English version of an observation's video: model choice and validation, species page (main, cards, ?obs), genus page and trip hero, catalog.js + app.js `videoOf`, observation form field, samples transfer (older file keeps the value) |
| `test_home_content` | 47 | SEO phase 3: server-rendered home content in both languages, editable home texts |
| `test_gallery` | 37 | `/observations/` filters, manager-only owner filter, sort, dropdown options |
| `test_trip_manage` | 33 | Trip management page, filters, suggested name and code |
| `test_trips` | 31 | Public trips page, profile/sign-up translations, trip lists |
| `test_species_areas` | 28 | Trip sea = region sea, site lookup, SpeciesArea behaviour |
| `test_taxonomy` | 28 | Taxonomy tables, resolver |
| `test_canonical_image_naming` | 26 | `canonical_image_name()` rules and collisions |
| `test_species_change` | 25 | Changing an observation's species in place |
| `test_seo_phase1` | 25 | Sitemap rules, `/index.html` 301, lang in links, species titles and descriptions |
| `test_observation_form_english` | 6 | The observation form in English: labels, values by English name, errors, messages; Hebrew page unchanged |
| `test_add_pages_english` | 6 | The add pages (trip, site, species, guest photographer) and the trips management page in English |
| `test_quick_trip` | 14 | "אחר..." dive site added to the region, one-dive trip created from the observation, rollback when invalid |
| `test_taxon_files_form` | 24 | Manager-only taxon texts/articles/identification file on the observation form |
| `test_db_replace` | 21 | Full DB replacement and the maintenance lock |
| `test_species_redirects` | 20 | Historical 301 redirects |
| `test_species_admin` | 17 | Editable species changelist |
| `test_order_page_whole_order` | 17 | Order page holds the whole order; back-to-gallery `?up=` links |
| `test_species_play_and_taxon_cards` | 6 | Species page `?play` (muted autoplay) and its share link; gallery taxon card: picture drills, name opens the page; migration 0155 (sub-order / superfamily descriptions, only where blank) |
| `test_taxon_keys` | 12 | Keys to families / genera and the sea-slug tree on the taxon pages; links only to existing pages; one language per page; data-file consistency; migration 0154 (WoRMS renames Acochlidiacea → Acochlidiimorpha and Rhodopemorpha → Mesoneura, Hebrew names, texts filled only where blank) |
| `test_folder_import` | 16 | Folder import |
| `test_folder_import_photographer` | 10 | Folder import: new observations under the trip's photographer (owner / code letter / site owner / chosen), the trip's collection observation with a chosen imported photo, one collection per trip |
| `test_photo_credit` | 11 | Photographer tracking (credit / white / green frame, server cards and catalog viewer, app.js photoCredit) and the photographer filter's species / collections / exclusive boxes |
| `test_media_ratings` | 18 | Photo / video ratings and views: Bayesian average, members / guests / photographer, change and clear, view exclusions, updated_at and transfer untouched, the page's stars, catalog values, gallery sorts (audience, views, my own) |
| `test_book_links` | 5 | Book page links: PDF page per edition, superuser and files only, edition from the nearest mark, page language first, text escaped, PDF view superusers only |
| `test_discussion_topics` | 12 | Topics for discussion: superuser page, filters / search / order, quick priority and state, add / edit / delete, required topic; `discussions` transfer (export, round trip, newer copy wins, strict format); the `book_edition` issue kind; the editions-comparison migration (rows once, missing species skipped, corrected species linked, empty catalogue gets nothing) |
| `test_sp_identification_texts` | 3 | Migration 0107: writes only empty identification fields, cites the edition (both editions for a renamed species), reversible; every text bilingual and sourced |
| `test_taxon_page_area_groups` | 2 | Genus / family / order pages: one card per species with an "N areas" button, Mediterranean card first; single-area species and bare sp. stay ordinary |
| `test_bibliography` | 5 | Articles as a bibliography: sections by kind, references, reference-only entries (admin), cited species, the species page's source link, article transfer of the new fields; migration 0113 (bare sp. marks, guides, 2nd-edition sources); migration 0114 (original descriptions) |
| `test_book_edition_genus_moves` | 4 | Migration 0122: a species moved to another genus by the 3rd edition renamed in place (texts, sources, name source, observations' genus, same slug and transfer id), the old genus's defining sample repaired, the issue decided with its actions; runs once; skipped when the new name exists |
| `test_described_book_species` | 3 | Migration 0123: a described 2nd-edition number takes the accepted name -- renamed in place, or observations / card / texts / guide names moved to the existing row (same slug and transfer ids), new genus added, defining samples repaired, issue decided; runs once; migration 0124 deletes the empty numbered row (repointing its issues) only while unused |
| `test_aegires_sp7_cf` | 3 | Migration 0125: cf. and a note on the observation, the 3rd-edition name and pages, texts and sources on the species, the issue decided; existing values kept; runs once; migration 0130: renamed Aegires sp. 12 (NSSI-3 source, cf. kept), #234 cf. gracilis |
| `test_thuridilla_2021_numbers` | 4 | Migration 0126: book sp. 7 → Thuridilla sp. 7 (2021) with the paper as source, the T. ratna observation and card moved to it (same slug), cf. and notes, paper texts only where empty, real citation, issues decided; runs once; migration 0127: plain numbers (no "(2021)"), texts adjusted, #195 to T. gracilis and the emptied row deleted; migration 0128: the sp. 7 observations without cf. (notes the owner changed kept); migration 0129: #234 to T. gracilis, its emptied card deleted |
| `test_species_extra_observation_link` | 2 | Species page: an extra observation's card opens its edit page for a manager or its owner (photo / video in the lightbox from separate links); other visitors keep the lightbox |
| `test_sp_name_source` | 7 | Source of an undescribed sp. species' name shown instead of an author (species page, catalog, app.js), species transfer, migration 0110; the site's own marks (site_source, migration 0111, admin action) |
| `test_original_genus` | 3 | Species.original_genus and the ICZN parentheses rule (author_parentheses_ok); migration 0131 fills only empty values and gives three authors WoRMS's parentheses; check_author_parentheses lists the disagreements |
| `test_tritonia_sp3` | 1 | Migration 0132: Tritonia sp. 3 → Marioniopsis sp. 23 in place (texts, publication name, observation genus, slug), the Tritonia genus observation deleted, issues #40 decided and #89 fixed; runs once |
| `test_phyllidia_png_reviews` | 1 | Migration 0133: P. rueppelii observation and card to P. picta (same slug), P. alyta observation cf. with a note, issues #7/#8 decided; runs once |
| `test_hypselodoris_skyleri` | 2 | Migration 0134: the H. carnea observation to H. skyleri's card, the emptied card deleted, issue #9 decided; runs once; migration 0135: the Goniodoridella savignyi observation cf. with a note |
| `test_species_title_qualifier` | 3 | The species page heading, gallery card title and genus card show the main observation's cf. and life stage (before the author); an extra observation's own heading when it differs; migration 0136 records #502's juv. |
| `test_photo_missing_file` | 1 | An observation's photo whose file is not in this environment's storage answers 404, not a server error |
| `test_identification_transfer` | 5 | Genus identification files between environments: manifest, comparison, download, receive (new / same / replace only when confirmed / unknown genus / bad files), page section and the image manager's link |
| `test_thuridilla_source_migration` | 1 | Migration 0108: the Thuridilla article's author line accents |
| `test_identification_issues` | 16 | Identification issues: species follow the observations, fixed date, duplicate needs a second one, SET_NULL; superuser page, filters / search / order, quick priority and state, add / edit / delete, form errors, prefill; `identissues` transfer (export, round trip, newer copy wins, missing references skipped, strict format); the findings migration |
| `test_missing_descriptions` | 6 | Gallery species without a description: per language, whitespace, only gallery species, order, superuser page, admin link |
| `test_existing_image` | 15 | Reusing another observation's gallery image (`gallery_source`) |
| `test_reference_links` | 15 | iNaturalist/WoRMS matching |
| `test_taxon_transfer`, `test_transfer` | 15+15 | Table transfer of taxon texts and reference tables |
| `test_article_files` | 13 | Article/identification files page |
| `test_analytics` | 12 | GA tag on public pages only, opt-out cookie |
| `test_seo` | 12 | Canonical/hreflang/OG, robots |
| `test_photographer_users` | 12 | Photographer = observation owner, guest users |
| `test_location_sync` | 9 | Full location (region/site) sync |
| `test_names` | 9 | Italics rule server and JS |
| `test_species_page_edit_buttons` | 9 | Edit observation/species buttons |
| `test_speciesarea_transfer` | 9 | SpeciesArea transfer |
| `test_taxon_order_filter` | 8 | Admin taxonomy filters |
| `test_cleanup_deleted_and_orphaned_images` | 8 | Orphan cleanup command |
| `test_collection_title_en` | 7 | English collection titles, trip-filter years |
| `test_species_add`, `test_species_observation_counts` | 7+7 | Adding species; counters wording |
| `test_assign_genus_defining_samples`, `test_import_genus_texts`, `test_signup_email`, `test_sitemap`, `test_genus_placeholder_migration` | 6 each | as named |
| `test_genus_identification_bilingual` | 5 | he/en identification files, preview page, fallback, image as own preview |
| `test_guide_citations` | 11 | Guides linked by the species' sources only (name source, names in publications -- not texts); "appears in it as" on the species page and in the library; admin save; article transfer of the names; migration 0117 (NSSI-3 sources back to NSSI-2, 3rd-edition names, text links removed); migration 0118 (book-edition issues: source, low priority for a number change); the book at the species' page for the owner (known page / first page naming it), migration 0119 (2nd-edition pages); migration 0120 (task: species not yet found in the 3rd edition) |
| `test_account_transfer`, `test_releases`, `test_card_media_marks` | 5 each | as named |
| `test_gallery_order_media_source`, `test_gallery_others_source`, `test_taxon_card_frames`, `test_listing_filter_layout`, `test_species_list_check_migration` | 4 each | gallery card media, "Others" cards, rank frames, listing CSS, catalogue fix |
| `test_listing_genus_filter`, `test_manager_auto_publish`, `test_sample_changelist_form`, `test_taxon_samples_stay_published`, `test_trip_sea_removal`, `test_library_image_repair`, `test_coryphellina_merge_migration`, `test_worms_suborders_migration` | 3 each | as named |
| `test_superfamilies_into_orders_migration`, `test_names_and_fossils_migration`, `test_sample_status_filter` | 2 each | as named |
| `test_trip_picker_tools` | 3 | The import tools pick the trip like the observation form (filters, labels, add-trip link, no library trips) |
| `test_video_import` | 13 | Video import: matching and guesses, required YouTube link, save/create/copy to Drive, all-or-nothing, duplicates; an observation whose recorded file is gone from the folder (renamed species) is matched by name again |
| `test_backup_retention` | 4 | Automatic backups pruned: 7 days, at least the newest 5, hand-made ones kept; releases page summary |
| `test_drive_backup_check` | 8 | Monthly Drive check: missing/different/leftover files, same exclusions as `copy_to_drive`, copy keeps times through a temporary name, a refused file (errno 35) reported without stopping, verified DB backup, leftovers removed only with `--delete` |
| `test_drive_video_matching` | 4 | Local-videos trip list (trips with a video, not empty trips); drive-videos page matches unnamed video observations, then the scan finds their copies |
| `test_drive_video_ids` | 6 | Drive id rescan: same/update/clear/waiting/missing, page and command save, nothing without the Drive folder |
| `test_video_check` | 12 | YouTube video check: status mapping, scan lists only problems, remove link / delete / update rules |
| `test_template_translations`, `test_error_logging`, `test_samples_follow_taxonomy_migration`, `test_species_name_migration`, `test_worms_family_cleanup_migration` | 1 each | every `\|t` literal has English; 500s are logged; data migrations |

**Browser checks** (no automated JS test runner):

- Open the local site and use the browser's JS console. `state`, `render()`, `history.state` and
  `window.SEASLUGS` are global.
- Verify both languages, mobile width, and the Back button.
- `node -e "new Function(require('fs').readFileSync('dist/app.js','utf8'))"` is a quick syntax check
  for `app.js`.

## 15. Debugging playbook

| Symptom | Where to look |
|---|---|
| A species is missing from the gallery | Its SpeciesArea `defining_sample` (published? not deleted? has media?), trip has year/country/region→sea, no `species_other`/`site_other`. Admin action "rebuild all" on SpeciesArea. |
| A taxon card or page shows the wrong or no photo | `defining.py` rules, the row's `defining_sample`, `assign_genus_defining_samples`, the genus admin action |
| A page answers 404 but should exist | Page views 404 when no live species/media exists; the sitemap applies the same rule |
| "This video is unavailable" in a player | The YouTube video blocks embedding (error 150/101, often a copyright claim). The site now falls back to the photo. The fix is in YouTube Studio (Restrictions, Allow embedding). |
| An English page shows Hebrew | Missing `TRANSLATIONS` entry (run `test_template_translations`) or the `app.js` table |
| Language lost between pages | Links must use `with_lang`; check the `seaslugs_lang` cookie |
| Transfer: "fields do not match" | The environments run different code. Publish first. |
| Transfer blocked: "missing reference" / "sample missing" | Transfer the parent table or Samples first (§10.1) |
| 500 on Render | Render logs (traceback on console). Reproduce locally with a copy of the DB from `/admin/releases/` or `/admin/db-replace/` |
| "database is locked" | A long write overlaps another; SQLite with one gunicorn worker. Keep writes in short transactions. |
| A file shows the old version | Views send `no-cache` + ETag; check the file was really replaced and the old one deleted (`_delete_replaced_files`) |
| A Render deploy fails at start | `start.sh` refuses if `/var/data` is missing or the backup's integrity check fails |

## 16. Rebuilding from scratch (outline)

1. **Project:** Django 5.2 project `config` and app `observations`. Settings as in §3, with
   `PRODUCTION` from the environment, `DATA_DIR` (and so the DB and MEDIA) on `SEASLUGS_DATA_DIR`,
   whitenoise, logging, and the test-only temporary `MEDIA_ROOT`.
2. **Models of §5**, in this order:
   1. geography
   2. Species
   3. taxonomy tables
   4. DiveTrip
   5. Sample with `transfer_id`, soft delete and status
   6. SpeciesArea with stable slugs
   7. Article / ArticleBlock / ArticleReference
   8. Profile
   9. HomeText / SiteImage
   10. reference tables
3. **Domain logic of §6:** `save_reviewed`, `pick_defining_sample`, `defining.py`, `sync_taxonomy`,
   canonical image names, `_delete_replaced_files`. Write the tests together with the logic.
4. **Public pages of §7.1**, with `_share_meta.html` and the `|t:lang` filter. Photo, file and PDF
   streaming views with ETag/no-cache.
5. **The gallery:**
   - `dist/index.html`, rendered as a Django template, with the home sections.
   - `/catalog.js` generated from the DB.
   - `app.js` with state, filters, sorts, the drill-down, history and `?up=`.
   - `youtube-fallback.js`.
6. **Community:** sign-up/login (Django auth), profile, partners, observation form with image
   processing, trips management.
7. **Admin:** model admins and the custom pages of §9.2. Transfer tools of §10, all with preview, backup,
   transaction and natural keys.
8. **SEO of §11:** sitemap, robots, redirects, GA with opt-out, Search Console tag.
9. **Deploy of §2:** Render with a disk, `build.sh`, `start.sh` (backup → migrate → gunicorn), the custom
   domain, and the publish script.

## 17. Open items and ideas

- The scientific focus (Lessepsian migration, species turnover) is shown only as a filter (migrants,
  first/last seen years) and a home-page section. Analysis pages are a future goal.
- Article on *Phyllidia ocellata* (one species or a species complex?) as a bilingual site article.
- Email verification, password recovery and member messaging are not implemented.
- `config/views.py` still has its own inline copy of the species→taxon resolution. It should use
  `gallery_data.py`.
- Storage quotas and retention for uploaded images are not defined.

## 18. Facts to confirm with the owner (not visible in the code)

- Domain registrar and DNS provider for `seaslugs.org.il`, and the exact DNS records.
- Render plan name, disk size and region.
- Search Console property type (domain vs URL-prefix) and whether the sitemap was submitted there.
- The SMTP provider used for `EMAIL_HOST`.
