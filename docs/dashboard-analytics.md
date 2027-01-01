# Dashboard analytics

The existing consent loader sends GA4 events through GTM to G-JF7DRQGXV8. No additional GTM event tag is needed. The dashboard works without analytics. Actions taken before opt-in are discarded. Accepting while a dashboard is visible measures the current view once.

| GA4 event | Trigger |
| --- | --- |
| dashboard_view | Dashboard displayed with consent, once per document |
| dashboard_open | Click to the dashboard from the home page, footer, airport, directory or profile |
| dashboard_badge_view | A nonzero homepage update count appears, once per document |
| dashboard_follow | Successful watchlist addition, including airport and profile shortcuts |
| dashboard_unfollow | Successful removal via a shortcut, catalogue or followed item |
| dashboard_add | Jump from Following to the picker |
| dashboard_category | Select a different catalogue category |
| dashboard_search | Non-empty search after 600 ms without input |
| dashboard_show_more | Request another page of catalogue results |
| dashboard_item_open | Open evidence from the catalogue, followed items or update feed |
| dashboard_review | Save the visible updates as reviewed |

## Reporting

Use GA4 event names for totals. To break down results, register the following event-scoped custom dimensions if needed. No changes to the GA4 property are made by this release.

| Parameter | Meaning |
| --- | --- |
| dashboard_source | home, profile, airport, dashboard, catalogue, following, updates, footer or directory |
| record_type | airport, programme or aircraft where applicable |
| watchlist_size | Current size, after any change |
| update_count | Items with updates on view, badge, homepage click or review |
| result_count | Search matches |

Counts are grouped into 0, 1, 2–5, 6–10 and 11+ using ASCII hyphens. The dashboard events omit search text, record keys, registrations, serial numbers and raw watchlist contents. They use generic page context. Ordinary page views can still include the visited URL.

For activation, look for a first dashboard_follow with watchlist_size equal to 1. This also includes people rebuilding a cleared list. For recurring use, compare users who see a badge, open the dashboard from home, then open an item from updates or mark changes reviewed. Count unique users or sessions within the same interval. A dashboard_open measures a click, while dashboard_view includes direct visits.

## Verification

Run python scripts/check_google_tag.py with Playwright and Chrome installed. The probe intercepts collection requests before transmission, checks decline and opt-in and verifies event names and payloads against the configured GA4 destination.
