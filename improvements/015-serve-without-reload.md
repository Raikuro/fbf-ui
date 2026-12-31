# 015 - Serve Without the Development Mode

- **Status:** done
- **Version:** unassigned
- **Priority:** medium
- **Created:** 2026-12-31
- **Related:** 014

## Motivation

`main.py` always starts uvicorn with `reload=True`. While idle it uses about 32 % of a processor, and almost nothing without
it. Killing the parent leaves a child on the port, and editing any file cuts an export.

`run_service.py` also calculates a mean wealth and drawdown statistics that no page reads, and that the service already gives.

## Proposal

Remove the argument; `README.md` already has the command for development. Delete those statistics.

## Acceptance criteria

- [x] `fbf-ui` uses almost no processor while idle
- [x] No page changes

## Resolution

Without the reload, idle use went from 68 % of a processor to 0 % (8 seconds measured).
