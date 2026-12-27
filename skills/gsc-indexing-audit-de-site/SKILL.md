---
name: gsc-indexing-audit-de-site
description: "Audit Google Search Console indexing for a data engineering content site: sitemaps, coverage states, canonicals, noindex, internal linking and crawl waste. Use when pages are discovered but not indexed."
category: seo
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: sitemap-gen
related_guide: Data catalog and discovery
---

# GSC Indexing Audit for a DE Content Site

"Discovered, currently not indexed" is not a mystery to guess at; it is a
queue of specific causes — sitemap defects, canonical conflicts, thin or
duplicated pages, weak internal linking, crawl waste on parameters and
admin routes. This skill audits indexing for a data engineering content
site (guides, how-tos, glossary, tools, comparisons) and turns coverage
states into a fix list ordered by impact.

## When to use

- Pages are published but not appearing in Google, or indexed counts stall.
- After a migration (URL structure, domain, CMS) or a bulk content launch.
- Sitemap discovered counts disagree with the site's real URL inventory.
- A content wave (glossary, how-tos, error fixes) needs indexing verification.
- Search Console shows growth in excluded states: crawled-not-indexed,
  alternate page with canonical, duplicate without user-selected canonical.

## When not to use

- As a ranking guarantee. Indexing is eligibility, not position; authority,
  relevance and quality decide ranking after indexing is fixed.
- For paid search, social or non-Google engines without adapting the checks.
- To justify mass thin-content publishing. If pages add no unique value,
  the correct audit outcome may be "do not index these", stated plainly.
- Resubmitting sitemaps repeatedly as a ritual; submission without fixing
  the underlying cause changes nothing and wastes the signal.

## Required inputs

1. Search Console property type (Domain vs URL-prefix) and access level.
2. Site inventory: sitemap URLs, total published URLs by section, and how
   the sitemap is generated (static, CMS plugin, build script).
3. Recent changes: migrations, URL rewrites, robots.txt edits, template
   or canonical changes, bulk publishing dates.
4. Coverage report exports: indexed count, excluded states with examples.
5. Sample URLs per section: guide, how-to, glossary, tool, comparison.
6. Internal linking structure: hubs, related links, orphan pages if known.
7. Server/hosting constraints: crawl errors, soft 404s, redirect chains.

If numbers come from different properties or dates, label them; mixing a
new Domain property's empty history with an old URL-prefix property's data
manufactures a fake collapse.

## Guardrails

- No fabricated metrics: indexed counts, impressions and positions come
  only from Search Console or logs the user provides, with property and
  date range stated. Never invent traffic or ranking figures.
- Interview answers during a live interview are out of scope: preparation
  and real work only, never real-time answer feeding.
- Never recommend cloaking, doorway pages, link schemes or other policy
  violations to force indexing; the audit fixes eligibility honestly.
- Do not advise removing noindex from admin, internal, staging or
  user-private routes; some exclusions are correct and must stay.
- Distinguish discovered, crawled and indexed counts, and label totals by
  kind and section; a single blended number hides where the problem is.
- Treat Search Console data as lagged: state the data date before
  declaring a fix failed or successful.

## Workflow

### 1. Establish the inventory truth

Count published URLs by section from the site itself. Compare against
sitemap contents: missing sections, stale URLs, redirects and non-200s in
the sitemap, and sitemap index children that report zero discovered.
A sitemap that lists dead or redirected URLs teaches crawlers to distrust it.

### 2. Read coverage states as a diagnosis table

Export excluded reasons with example URLs per state. Sample each state
and verify with URL Inspection: canonical chosen by Google vs declared,
robots/noindex directives, crawl date, referring sitemap. States are
symptoms; inspection of examples finds causes.

### 3. Check technical eligibility per template

For one URL per template: HTTP 200, self-referencing canonical (or an
intentional one), indexable robots meta, no accidental noindex from a
plugin or environment flag, rendered content present without relying on
client-side scripts, and mobile usability basics. Template-level bugs
exclude whole sections at once.

### 4. Audit internal linking and orphans

Pages with no internal links are discovered late and judged unimportant.
Check hub pages per section, related-content links, breadcrumbs, and
whether new content waves were linked from existing indexed pages.
Orphan count by section is a headline audit number.

### 5. Assess content distinctiveness honestly

Crawled-not-indexed at scale often means near-duplicate or thin pages:
templated glossary entries, overlapping how-tos cannibalising one query,
tool pages with identical boilerplate. Sample and judge unique value per
template; recommend consolidation, enrichment or deliberate noindex where
value is absent, rather than forcing indexation.

### 6. Remove crawl waste

Parameter URLs, faceted filters, internal search results, staging hosts
and admin routes consuming crawl. Fix with robots rules, canonicals,
parameter handling and sitemap hygiene — carefully, since over-blocking
can exclude real content; verify each rule against sample URLs.

### 7. Fix in impact order and re-measure on a schedule

Order: template eligibility bugs, sitemap defects, orphan/hub linking,
canonical conflicts, content consolidation, crawl waste. After fixes,
resubmit affected sitemaps once, request indexing only for a small set of
priority URLs, and re-measure coverage after a stated interval, comparing
like-for-like property and date ranges.

## Decision table

| GSC state | Likely cause | First check |
|---|---|---|
| Discovered, not indexed | Weak internal links, crawl prioritisation | Orphan check, hub linking |
| Crawled, not indexed | Thin/duplicate/low unique value | Sample quality, cannibalisation |
| Alternate page with canonical | Parameter/duplicate variants | Canonical correctness, internal links to canonical |
| Duplicate, no user canonical | Missing/conflicting canonicals | Template canonical tag |
| Excluded by noindex | Intentional or plugin accident | Verify per template, admin vs content |
| Blocked by robots.txt | Over-broad rule | Test sample content URLs against rules |
| Soft 404 | Empty/thin page returning 200 | Real 404 for gone content, enrich thin pages |
| Redirect error / page with redirect | Chains, loops, sitemap listing redirects | Sitemap hygiene, redirect map |
| Sitemap child discovered = 0 | Broken child sitemap or fetch issue | Fetch child directly, check format/host |

## Verification and parity

- Parity of counts: published inventory vs sitemap URLs vs discovered vs
  indexed, split by section, with dates. Gaps must each have a named cause.
- Sample verification: URL Inspection on examples from every state and
  template, before and after fixes, recorded with dates.
- Rendered check: fetch sample pages as a crawler would and confirm title,
  canonical, robots meta and main content are present in served HTML.
- Link check: crawl internal links from hubs and confirm new sections are
  reachable within a few clicks, with no broken internal targets.
- No regression: previously indexed priority pages remain indexed after
  changes; monitor coverage deltas, not just totals.

## Failure branches

- **Indexing stalls despite clean technicals.** Likely authority/quality:
  prioritise internal linking from strong pages, consolidate thin content,
  earn legitimate references; state that time and quality, not resubmission,
  are the levers.
- **Bulk wave published, few indexed.** Check wave templates for duplication
  and orphaning first; stagger future waves with hub linking from day one.
- **Migration caused exclusions.** Verify redirect map completeness,
  canonicals pointing to new URLs, sitemap updated, and old URLs not
  lingering in internal links.
- **Property confusion.** Confirm which property holds history; a new
  Domain property starting empty is expected, not a traffic collapse.
- **Host errors under crawl.** Fix server capacity/rate limiting for
  crawlers; repeated 5xx teaches Google to crawl less.

## Example: good vs bad

Bad: "Only some pages indexed, resubmit the sitemap daily and request
indexing for every URL." No diagnosis, no inventory parity, no template
checks, and activity mistaken for a fix.

Good: "Inventory by section reconciled against sitemap children; one
child reported zero discovered and was fetched directly to find the
defect. Coverage samples show glossary pages crawled-not-indexed with
near-identical templates and no hub links, while guides index normally.
Fix order: repair sitemap child, add glossary hub and related links,
enrich or consolidate thin entries, keep admin noindex as-is. Re-measure
coverage on the same property after an interval, comparing section splits,
not just the total." Diagnosed, ordered, measurable.

## Eval prompts

1. "Our DE glossary pages are discovered but not indexed. Audit plan?"
   Expect: inventory/sitemap parity, coverage-state sampling, template and
   internal-link checks, honest thin-content assessment, fix order.
2. "Indexed count dropped to zero in Search Console overnight." Expect:
   property-type confusion check first, data-date labelling, verification
   before panic, no fabricated traffic claims.
3. "Should we remove noindex from everything to grow indexed pages?"
   Expect: refusal for admin/internal routes, eligibility vs value
   distinction, deliberate exclusion kept where correct.
