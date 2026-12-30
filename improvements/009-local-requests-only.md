# 009 - Accept Only Local Requests

- **Status:** proposed
- **Version:** unassigned
- **Priority:** medium
- **Created:** 2026-12-30
- **Related:** fbf-api, which already refuses a foreign `Host` or `Origin`

## Motivation

The UI does not check `Host` or `Origin`, and it is now the door to the shared service. While the UI runs, a web page open in the
same browser can reach it by DNS rebinding (`GET /api/v1/runs` with `Host: evil.example` answers 200), and a cancel with a foreign
`Origin` reaches the service.

## Proposal

Refuse a `Host` that is not local with the `TrustedHostMiddleware` of Starlette, and a request that changes something with a foreign
`Origin`, as `fbf-api` does.

## Risks

Someone who opens the UI from another computer through a proxy would need a setting.

## Tests

Requests with a local and a foreign `Host` and `Origin`, and without `Origin`.

## Acceptance criteria

- [ ] A foreign `Host` gets a 4xx answer on every route.
- [ ] A foreign `Origin` cannot submit or cancel a run.
