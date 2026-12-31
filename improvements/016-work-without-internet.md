# 016 - Draw the Charts Without Internet

- **Status:** done
- **Version:** unassigned
- **Priority:** low
- **Created:** 2026-12-31
- **Related:** 014, D012

## Motivation

Chart.js and its plugin load from a CDN, without an integrity check, so the charts and the browser tests need the internet.

## Proposal

Keep both files in `static/`, with their licence.

## Acceptance criteria

- [x] The browser tests pass without internet

## Resolution

Both files are exact copies from npm, in `static/vendor/`. The browser tests pass in a network without internet.
