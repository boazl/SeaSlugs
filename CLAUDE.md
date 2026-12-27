# CLAUDE.md — SeaSlugs.org.il

The full system reference is **`docs/SYSTEM.md`**. Read it before planning a feature or fixing a bug.

## What this is

- **Site:** a bilingual (Hebrew default, English with `?lang=en`) Django 5.2 + SQLite site about sea
  slugs ("חינניות ים").
- **Main parts:**
  - a public gallery (`dist/app.js`, data from the generated `/catalog.js`)
  - per-species, genus, family and order pages
  - a member community (observations, dive trips, partners)
  - a news & activity page (`/news/`): activity log, manager posts, planned trips, progress chart; visits,
    sign-ups and logins for managers (`activity.py`, `news.py`)
  - an observations forum (`/forum/`, `forum.py`): a discussion per observation (no general discussion), each
    message for everyone or for the discussion manager (the observation's owner) only; the conversations move between
    the Mac and the live site with the table transfer (table `forum`, `forum_transfer.py`)
  - admin tools for moving data between the Mac and production
- **Hosting:** Render (`seaslugs.onrender.com`), domain **https://seaslugs.org.il/**.
- **Owner:** Boaz Liebes. In Hebrew, address him in the masculine form.

## Commands

```sh
source .venv/bin/activate
python manage.py runserver 127.0.0.1:8000
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test observations                      # ~1,700 tests
python manage.py test observations.test_genus_page      # one module
node -e "new Function(require('fs').readFileSync('dist/app.js','utf8'))"   # app.js syntax check
```

## Hard rules

1. **Never `git push` or publish.** Boaz publishes with `___Publish SeaSlugs.command`, which pushes to
   `main` and auto-deploys to Render. Do not commit unless asked. Do not `git stash` or `git reset` his
   working tree. At the end, list the changed files and suggest a one-line commit description.
2. **Code only travels through git.** The local and production databases are separate. Data moves only
   through the admin transfer tools (`/admin/table-transfer/`, `/admin/images/`, `/admin/article-files/`, `/admin/identification-files/`).
   Tell Boaz what data he must transfer or set on the live site. Never suggest the cancelled "ZIP of
   observations and images" mechanism.
3. **Never commit** `db.sqlite3`, `media/`, `backups/`, `.secret_key`, `.env`, `*.docx` or Google Docs
   exports. Back up `db.sqlite3` to `backups/` before running migrations locally.
4. **Every change gets regression tests** in `observations/test_<feature>.py`, with the rule in the class
   docstring. Run the touched modules, then the whole suite. If a full run hangs in the Linux VM, run it
   module by module.
5. **Bilingual by default.**
   - Hebrew template literals go through `{{ "…"|t:lang }}` with an English entry in
     `observations/templatetags/seaslugs_i18n.py` (`test_template_translations` enforces this).
   - Internal links use `|with_lang:lang`.
   - Every page shows one language only, with the same header everywhere.
6. **Keep the mirrored logic in step** between Python and `dist/app.js`:
   - name italics (`names.py` ⇄ `setLatinName`)
   - count wording (`counts.py` ⇄ `countText`)
   - translations
7. **Published URLs never change:** `SpeciesArea.slug` is permanent. A rename needs a 301
   (`species_redirects.py`).
8. Ask before deleting files or rows, or before any irreversible data operation.
9. **Per-environment data:** the activity log (`ActivityEvent`), news posts (`NewsPost`), the visit counter and the
   photo / video ratings and views (`MediaRating`, the six rating fields on `Sample`, `ratings.py`) are
   written separately on the Mac and on the live site and never transfer. The owner's own visits and logins are never
   counted (superusers, `ACTIVITY_EXCLUDED_USERNAMES`, the `exclude_analytics` cookie).
10. **Backups:** the whole site folder is copied to the Google Drive folder `SeaSlugs.org.il` (`copy_to_drive`,
   `_Copy SeaSlugs to Google Drive.command`). Once a month a scheduled task checks the copy with
   `scripts/drive_backup_check.py` and updates the project's description files (`docs/SYSTEM.md` §8.1). Keep the
   script's exclusions equal to `copy_to_drive`'s.

## Domain rules (details in `docs/SYSTEM.md` §6)

- **Terms:**
  - "חינניות ים" = sea slugs; "חשופיות" = nudibranchs only.
  - "הוספת תצפית" / "Add an observation".
  - "תצפית" in the gallery = a SpeciesArea (species in an area); "מינים" = distinct species.
  - Counters show species only. The exception is "כל האזורים": "N מינים ב-M תצפיות".
  - On the news page "תצפיות חדשות" counts published observation records (repeat observations of a species in an
    area and trip collections included) -- deliberately more than the gallery's cards. "מינים חדשים" = species new to
    the site; "מינים חדשים לאזור" = new gallery cards.
- **Names:** scientific names are italic for genus + epithet only, never for cf./aff./sp./author/juv.
  Every full species needs an author; an undescribed "sp. N" has none -- it shows the publication that numbered it
  instead, "(Source: NSSI-2 Gosliner, Valdés & Behrens, 2018)" (`Species.name_source`); the owner's own marks (sp. A)
  cite the site observation: "SeaSlugs.org.il observation: <photographer>, <region>, <year>" A gallery "Genus sp." is always marked
  (sp. A, sp. B ...); the articles library is also the bibliography (guides / species descriptions / general papers). Merge duplicates into the WoRMS accepted name.
  Order of authority for names: WoRMS first, then the 3rd edition of Gosliner, Valdés & Behrens (2026), then the 2nd
  edition (2018) or other publications. "sp. N" numbers changed between the editions -- never carry one across unchecked.
  A species may keep its 2nd-edition "sp. N" name (neither numbering is better), but every text and source must say
  which edition it follows. When checking a
  list, fix the catalogue, not the list. Don't flag the labels burned into photos. Label rule (§6): a described species
  is one line, name + authority ("Thuridilla cf. gracilis (Risbec, 1928)"), no source; an undescribed numbered one
  adds "Source: Authors, Year" without NSSI code or parentheses ("Aegires cf. sp. 12" / "Source: Gosliner, Valdés &
  Behrens, 2026").
- **Taxonomy:** WoRMS ranks only:
  orders → sub-orders + Others → superfamilies + Others → families + Others → genera → species.
  All ranks behave alike: a defining photo, a page, a card and navigation buttons.
- **Gallery navigation:** a genus card opens the genus page. "Back to the gallery" goes one rank above
  the page's taxon (`/?restore=1&up=<rank>:<key>`). The browser Back button returns to the previous
  gallery view.
- **Publication:** a complete species observation publishes itself, and a manager's save publishes.
  Otherwise it stays pending. Publishing creates or updates the SpeciesArea and its defining sample.
- **Changing an observation's species** happens in place: same row, same `transfer_id` (routine tool:
  `/admin/species-change/`); an emptied card's address 301s to the new card on its own (`SpeciesRedirect`).
- **Spotters** (`spotters.py`): an observation's spotter is its own (`Sample.spotter`), else its trip's (`DiveTrip.spotter`),
  else none is mentioned -- nor when he is the photographer himself (= found on his own); credited beside the photographer everywhere. `/?spotter=<username>` = his gallery, alphabetical.
- **Summary trips** (`DiveTrip.summary_trip`, one level): the summary trip's species include those of the trips it
  sums up; a planning on it opens one for each of its trips.
- **Dive-trip planning** (kind `planned`, `planned_trips.py`): a future trip, no media, shown only in the forum and the
  dive trips page's planning section; closed after its date; becomes a collection when media is added.
