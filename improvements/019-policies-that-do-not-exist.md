# 019 - The Study Form Offers Policies That Do Not Exist

- **Status:** proposed
- **Version:** unassigned
- **Priority:** high
- **Created:** 2026-12-31
- **Related:** `fbf-core` 054

## Motivation

The list of allocation policies of `/study/edit` has CONSTANT, MIN_MAX, USER_DEFINED, and FIXED_REAL
(`templates/study/edit.html:73-76`), and all four send `ConstantAllocationPolicy`. The help of the page describes them too (lines 1085 and
1092-1097). Whoever chooses MIN_MAX gets a constant allocation, without a message. Core has a constant allocation, a glidepath, and
buy and hold.

## Proposal

Leave one option, and delete the text about the others. Offering buy and hold or a glidepath in the form is another feature.

## Risks

- The browser tests may choose an option by its text.

## Acceptance criteria

- [ ] The form offers only what it sends
- [ ] The help describes only what exists
