# Branch status — fix/homeport-card-rename-check

Purpose: fix the stale "antigravity local" card (repo renamed to homeport,
old Pages URL 404s) and harden the weekly liveness checker so a repo
rename can never slip past it again.

## Done
- index.html: card renamed to Homeport — data-repo, title, live link
  (/homeport/), source link, and description updated to the site's own
  current wording.
- scripts/check_live_sites.py: a card whose repo was renamed on GitHub
  is now a FAIL (the API follows renames silently; the checker now
  compares the API-returned repo name against the card's data-repo).
- Homeport repo description on GitHub updated to match the new card
  (done via API, outside this branch).

## Verified
- Hardened checker vs the OLD page: exit 1 — flags both the 404 and the
  rename (antigravity-local → homeport).
- Hardened checker vs the FIXED page: exit 0, no problems.
- tests/thunder-guard.smoke.js: 58 passed, 0 failed.

## Pending
- Veeresh's merge word (draft PR).
- After merge: dispatch "Live sites liveness check" manually once to
  watch the hardened checker run in Actions (the Mon Dec 7 scheduled
  run never fired — GitHub-side; run history shows only the Dec 4
  manual test).
