# Landless daily run

December 18 active inventory rule: active qualifying listings stay in the catalog regardless of age. Original listing dates are recorded when supported, not an expiration or eligibility gate. Recheck age-only archived records and restore only with fresh active status, identity, price, photo, and all other eligibility evidence; use the original record ID and added date plus restored date. Never restore a sold or geographically excluded record solely due to age.

Use the full criteria saved in the two existing research tasks. Daily Finds covers all regions. Former Resorts covers Oregon, Washington and Northern California. Calendar dates use America/Los_Angeles.

Maine is outside the search and publication area. Skip Maine and its local listing sources in manual searches, automated discovery and retries. This supersedes any Maine criteria in earlier research tasks.

Geography update (December 7, 2026): Puerto Rico is the only Caribbean island search region. Exclude all other Caribbean island jurisdictions, including St. Croix/USVI and Sint Maarten, from discovery, retries and publication. Archive excluded listings as geography exclusions, not sold; retain private history and saved IDs. Mexico remains eligible, including its Caribbean coast. Prioritize the Pacific Northwest west of the Cascade crest, especially western Oregon and Washington. Concentrate on coastal areas, Coast Range, Willamette Valley, western Cascade foothills, southwest Washington, Olympic Peninsula and Puget Sound river valleys. Begin with original brokers and specialists in these areas; favor comparable properties there. Keep eastern Oregon/Washington, Northern California, other eligible US, PR, MX, ES and FR as secondary coverage. Maintain all evidence gates, budget and existing schedule.

1. Read main and the latest private checkpoints, review log, archive and watchlist. Run python3 scripts/daily.py --scope all (or --scope resorts). Pillow decodes preview images. Supply --leads FILE to use regional web research results as a JSON list of URL and region objects. Check site-specific inventories and historical records with search tools for queries returning empty, irrelevant or blocked results. Search engine results are leads. Checkpoints record URL-level outcomes as pages finish. Retry unfinished URLs independently. Commit checkpoints to the private repository with [skip netlify] when time is short.
2. Review the actual seller or MLS page, listing history, property-specific photo, terms, utilities and geographic criteria. Resolve cross-posts by address, parcel and MLS before creating a stable ID. Check earlier ads for relisting. Pending or blocked alone does not establish withdrawal. Keep unknown original dates for existing records. Record a supported original date when available; unknown age alone is not exclusionary. Track promising over-budget candidates privately.
3. Write dated, scope-specific observation JSON in research/pipeline. Use the December 1 observations as worked examples. Original dates need independent evidence. Never substitute added, updated, a crawl date or a photo timestamp. Include explicit status, previousPrice and currentPrice for a change. For a foreign dwelling, include residentialVerified, applicable advertisedUSD or fxSource/fxDate and the original currency/amount.
4. Apply decisions using scripts/publish.py OBSERVATIONS in an authenticated checkout. This reads fresh main, applies status and geography checks, updates the archive and watchlist, and pushes one commit with conflict retry. In a connector-only run, apply scripts/catalog.py locally to fresh connector reads, use update_watchlist for watch observations, and commit the files together to main using a Git tree based on current main and a fast-forward-only ref update. Refetch and replay after a conflict. Save scope-specific coverage and retries even on incomplete runs. Keep private-only commits out of Netlify builds with [skip netlify].
5. Fetch the deployed catalog from landless.netlify.app, compare exact IDs, removals and prices, and open Today and This Week. Record live verification separately from prepared results. Merge durable checkpoints from concurrent runs by query, URL and observation, preserving the other run. Keep validated changes moving when another source fails.

## Mandatory publication
Every manual and scheduled search must publish verified catalog changes and check the current production deploy. Never defer publication of validated changes because other leads remain unresolved. Report no qualifying changes explicitly. Never publish unverified leads.

## Executable daily searches

Use `python3 scripts/daily.py --scope all` for Daily Finds and `--scope resorts` for Former Resorts. Both existing tasks can use the same private main. For independent work select `--region OR --category "former campground"`. Use the category strings in scripts/regions.py. The executable checks direct source inventories, pages regional searches, writes immutable compressed checkpoints to private Git, retains active eligible listings regardless of age, then compares the Netlify release marker and live listings.json. Restore previous partial batches before fresh discovery. Verified batches can be published immediately with scripts/publish.py while other jobs run.

Use the connected free web search for every regional, specialist or domain query whose public search engine returns a block, irrelevant results or an empty page. Feed the actual links back through --leads. Search prior names and addresses independently, including earlier MLS numbers and changes of ownership. Review individual property pages, images and timelines before writing observations. Keep the complete query and source ledger private. Report unresolved cases separately. A home page, directory, syndicated copy or successful response alone cannot count as a reviewed property.

In connector-only environments use --connector. It restores local copies of Git checkpoints and verifies batches against production. It exits incomplete if reviewed changes still need publication. Fetch a consistent main tree, replay the observations against its catalog and archive with scripts/catalog.py, merge watchlist observations with scripts/publish.py, and use a fast-forward-only Git ref update. Transfer the immutable journal files after each batch. Run scripts/verify.py against the exact catalog and expected public commit, confirm Netlify reports the same published commit, and verify both tabs in the live UI. A private checkpoint-only commit may follow the latest public release. The public release must still match the catalog bytes on main.


## Source coverage receipt

Every full scheduled run must run the executable and save the dated
`YYYY-MM-DD-<scope>-coverage.json` receipt in the private research journal.
A scheduler run marked completed is not evidence that discovery finished. If
the receipt is missing, belongs to another date or scope, or says coverage was
incomplete, report **INCOMPLETE SEARCH**, not an unqualified "no new finds."
Report what was verified separately and do not hold up safely validated
publication because coverage has gaps. If necessary, save the receipt and
checkpoints before returning from a partial run.

Report counts by region and by the configured source groups for queries and
inventory: searched (listing leads surfaced), blocked or unavailable, not
reached, and unverified (such as an empty/unparseable result or a homepage
without verified inventory). A surfaced lead is not a reviewed listing.
Preserve first-page failures for the next pass, alongside fresh discovery.
When no changes qualify, say "no new verified finds from the sources reached"
and disclose any remaining gaps.

## Revised collector (shadow mode)

`python3 scripts/collect.py --scope all --seconds 240` collects from every named
source and a balanced set of regional queries in parallel. `--plan` prints
the exact source/query manifest without network; `--deep` opts into the full
long-tail query matrix. Access failures and unfinished pages remain in the day's
checkpoints. Run again to continue, rather than restarting successful pages.
Source hits and search hits are deduplicated into a private queue while retaining
which routes found them. A separate review queue removes URLs already in the catalog
or archive and prioritizes independently surfaced leads. The source plan is configuration, not evidence of a
visit. A configured page or deadline limit may leave coverage incomplete.

Look at `YYYY-MM-DD-all-daily-coverage.json` for the split between searched,
blocked, unverified, and unreached. Exit 2 means partial. The date, scope and
profile must match the run. A lead is not a qualified property. The collector
does not alter live listings. After assessing lead quality, use
`python3 scripts/discover.py --scope all --leads PATH` for page and current
catalog photo checks, then use the existing evidence and publication steps
above. Do not turn search-only evidence into an automatic publication.

Rollout gate: first validate that the scheduled execution environment can make
actual source requests and save a private receipt and review queue. Keep the
existing 8 a.m. task as the single reporting cadence. Do not enable billable
overage or move the source repository into public visibility to run a pilot.

## Hosted execution pilot (December 6, 2026)

The private GitHub Actions workflow `.github/workflows/landless-discovery.yml`
now runs the existing collector on an Ubuntu hosted runner, installs Pillow,
tests the pipeline, serializes runs, saves immutable private checkpoints, and
retains seven-day diagnostic artifacts even on collector exit 2. A separate
hosted catalog audit opens listing pages, decodes images, and verifies the
exact production catalog bytes and release hash. It makes no property decisions.

This removes the need for a scheduled chat to discover or attach a Dot computer.
No API key or paid search service is required. Repository visibility and billing
settings are unchanged; existing GitHub account usage limits still apply.

The execution schedule is migrated. On December 6, authenticated ChatGPT
Scheduled Tasks showed both Landless Daily Finds (exact automation ID
`6b00ec14b85881919deb9eda4cde5162`) and Landless Former Resorts as Paused.
The hosted workflow is the single active daily discovery schedule: 8:00 AM
in `America/Los_Angeles`, including daylight-saving changes. Manual dispatch
remains available. Enable the Deep input for the expanded search plan in a one-off run. There is no push trigger. GitHub scheduling can be delayed.

The hosted workflow now runs source review and the conflict-safe publisher after
collection, including when collection exits partial. It then fetches fresh main
for the production audit and writes an Actions summary. The discovery budget is
900 seconds, with a 35-minute overall job bound. No paid inference API is used.

`scripts/review.py --publish` assesses all current catalog entries and up to 40
candidate pages from the private queue. A price/status decision requires one
exact-subject structured offer, matching address or MLS, and corroborating
visible primary-page evidence. Related offers and ambiguous pending status fail
closed. New records additionally require supported geography, advertised full ownership,
specific address, supported land-area units, distinctiveness, deduplication,
a source-bound photographic gallery, and a decoded image passing local visual
screening. Archive checks also run in the existing publisher; original listing age is not a cutoff.

The current source-native adapter automates supported USD advertisements and
supported US new-record shapes. Other formats, foreign conversion changes,
missing original dates and uncertain identity/ownership remain unverified in
the private receipt. International discovery and all original criteria remain
in force. This is not a claim of complete source coverage or universal parser
support. Photo classification is screening, not proof of provenance or AI-image
detection; gallery identity is checked separately.

A captured public map key caused the first publication build to fail Netlify
secret scanning. Historical evidence was redacted and `evidence.redact` now
removes these tokens before storage. Secret scanning remains enabled.
The schoolhouse price change from $72,500 to $70,000 was verified live after
the corrected deployment.

Collector evidence is not publication evidence. The December 6 pilot surfaced
irrelevant search links as well as property inventory links; its raw lead count
must never be described as qualifying properties. Search-engine 429 responses,
timeouts, unresolved domains and unparseable inventories remain source gaps.
Use the original evidence-review and conflict-safe publication process above.
The hosted reviewer never treats "detected today" as original listing age,
changes favorites, or publishes raw leads. Unsupported evidence stays private.

## December 15 regional coverage correction

All-region discovery now alternates OR, PR, WA, MX, CA, ES, West, FR, US in the first pass; source inventories, queued leads and evidence reviews use regional round-robin scheduling rather than allowing many domains from one region to monopolize the budget. Fresh regional queries precede additional historical retries. Rate-limited or timing-out search providers cool down rather than consuming each subsequent query. The reviewer prioritizes unusual improved properties and homes and deprioritizes previously reviewed candidates, but never treats queue selection as eligibility. Foreign URL formats enter evidence review; unsupported original dates, currencies and ownership still require connected-web review. The morning task must independently cover remaining gaps and revisit missed inventory from the preceding seven dates. No fixed publication quotas, schedule changes, paid provider, public-site changes or weakened validation gates.

Direct inventory seeds were independently located on December 15 for FinditPR, Idealista, Leggett and Trinity County Properties. These are inventory starting points, not proof of complete coverage; the hosted runner may still be blocked. The historical Klamath-heavy shared portal query is no longer the default. The remaining non-PNW sources must still be searched independently.


### Supplemental public-web discovery

The existing daily workflow also runs Agent Reach 1.6.2 (pinned release
archive, SHA-256 checked), using only the public web channel in a separate
read-only job. No API key, paid service, social account or new schedule is
required. Search snippets are never proof of price, status, date or ownership.
Known direct broker/property URLs can enter the ordinary evidence queue;
other leads, including social posts and auctions, stay in the private
`*-reach-coverage.json` receipt for follow-up. The receipt also records
unavailable searches. If Reach is unavailable, normal collection still runs.
Existing catalog and publication gates remain in force.

### Cross-source verification (December 17)

The read-only Agent Reach job now looks up alternative listing URLs by MLS or
specific property location, including a rotating batch of previously
unverified subjects and fresh PNW leads. It supplies URLs, never search
snippet facts. The normal evidence job opens those pages separately, captures
their exact source evidence, and reserves up to ten of forty new review slots
for paired alternate leads without removing the remaining regional queue.
The first cross-source adapter supports Redfin and Coldwell Banker MLS
advertisements. Both source families must match MLS, actual address and
active asking price; conflicting status, identity or price remains private.
New OR/WA land listings additionally need matching original listing-history
events, parcel ID, acreage, distinctive description and a decoded,
source-specific photographic gallery screened by the existing visual gate.
An advertised full-parcel sale is not independent title verification; reject
leasehold, auction and other nonstandard transaction descriptions. Other
regions and listing formats retain the previous verifier and manual review.
The December 17 Trail property was manually checked against live source pages
and both MLS histories. The earliest current MLS date (Sept 17) is used;
historical ads were removed in 2020. The actual barn photo was downloaded and
visually checked. No new schedule, service key or paid search was added.
