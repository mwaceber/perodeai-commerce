# Owner workspace

The same-origin entry point is `/`. Django serves three fixed assets from
`backend/apps/portal/public/`. This avoids a second service, third-party scripts
and a separate JavaScript build. Production still requires HTTPS at the proxy.
The shell contains no business data. It uses the existing session, obtains a
CSRF token for writes and clears old figures before changing businesses.
Requests from a previous view cannot repopulate the next view.

The login page is for activated accounts. A first-time owner can create a
Tanzanian retail business and its first branch. Owners and admins see today's
sales and gross profit, the past seven complete local days, stock, customer
activity, campaign performance, feedback, the trial balance and bilingual
catalogue lookup. Missing information is shown separately from zero. Monetary
strings retain their original precision. The dashboard reports recorded sales,
not independent payment verification.

## Design decisions

The market-stall mark links an everyday shop to the rising bars of a sales
chart. Deep green carries primary actions and net sales. A lime panel highlights
the one recommendation to consider. Coral is confined to the illustration.
A pale green-grey background separates white tables from the canvas. These
choices keep figures readable on a phone without relying on color alone.

| Text and background | Contrast ratio |
| --- | --- |
| Ink #142D28 over paper #F4F7F5 | 13.56 to 1 |
| Pine #154F42 over lime #CBFF68 | 8.09 to 1 |
| Muted #526761 over white | 6.05 to 1 |
| White over pine #154F42 | 9.42 to 1 |

Use system fonts, tabular numerals, explicit labels, visible keyboard focus,
native controls, horizontally scrollable tables and reduced-motion settings.
Only the active report is displayed. Figures stay in memory and no password,
transaction or customer record is stored in browser storage. Onboarding reuses
the same command key for unchanged retries within the current page session.
There is no offline write queue.

## Verification

Run `node --check backend/apps/portal/public/app.js`. On an isolated test
database configured with the repository CI flags, set TEST_CHROME and
TEST_CHROMEDRIVER to matching local binaries. Run
`python -m pytest -q tests/integration/test_workspace_browser.py` from backend.
The test starts a loopback WSGI server, creates synthetic businesses, checks a
desktop and a 375-pixel viewport, switches tenants and signs out. Never use
the development or recovered database for this test.
