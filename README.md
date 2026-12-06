# Landless

The Landless property shortlist. Mobile-friendly, static website deployed by Netlify.

## Data publishing

- `index.html`: Website interface and offline fallback catalog.
- `listings.json`: **Source of truth for published listings.** Update this file to publish new findings.
- `netlify.toml`: Netlify publish directory and listing cache policy.

The interface requests `listings.json` whenever visitors load the page. New listings in the JSON appear after Netlify rebuilds from the linked GitHub repository. A failed data request falls back to the built-in initial list rather than showing an empty page.

Each record needs a unique stable `id`, valid direct source URL, price at or below $250,000, positive acreage, and `categories` and `features` arrays. Keep the same ID when changing price/status to preserve favorites and notes. `added` is the first date it was put in this catalog; `updated` is the last date the price and listing were verified. Use actual verified dates. Never fabricate current listing status or water rights.

Favorites and private notes are stored only in the visitor's browser, not in GitHub or Netlify.

## Property photos

- Every new listing should include an `image` field with an actual photo of **that exact property**, ideally its primary listing photo. Use a direct HTTPS image URL from the original agent/broker/listing or a matching cross-listed property; verify address or MLS ID before using cross-listed photos.
- Verify the image URL resolves to an image and displays as a preview on Landless. Do not use stock landscapes, nearby properties, map screenshots, unrelated images, or guessed image URLs.
- If no trustworthy photo is available, leave `image` empty rather than inserting an inaccurate image, and report missing/blocked previews so they can be researched.
- Preserve verified existing image URLs when refreshing price, source, status or listing details. Replace them only if they are broken or no longer match the property. Some listing providers block external image hotlinks, so check rendering after publishing.

## Connect to existing Netlify site

**Do not create another Netlify project.** Connect the existing `landless` site to this private repository through Netlify's GitHub continuous deployment integration. Choose the `main` branch, no build command, and publish directory `.`. Connecting or manually deploying may replace the current published site, so preserve the existing deploy and verify previews first.

## Daily discovery automation

The single active daily workflow is `.github/workflows/landless-discovery.yml`, scheduled at 8 AM America/Los_Angeles. It collects privately, runs source-bound evidence review, publishes validated decisions with conflict retry, audits photos, and verifies the exact production catalog. Legacy ChatGPT Landless tasks remain paused. Unsupported evidence stays private and incomplete coverage is reported as incomplete. See `research/pipeline/RUN.md` for adapter limits and durable receipts.

## Cost

The static site requires no database or subscription. Usage remains subject to GitHub and Netlify plan limits.