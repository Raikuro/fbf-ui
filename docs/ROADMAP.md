# Roadmap — fbf-ui

The plan by version and the pending phases. Completed phases are not listed: the code and
[`DECISIONS.md`](DECISIONS.md) describe their result.

## Versions

The owner decides which version each pending phase or
[improvement](../improvements/README.md) enters.

| Version | Contents | Status |
|---|---|---|
| 0.1 | Current development version (`0.1.0.dev0`); not published | in progress |
| Unassigned | P13 to P15 | proposed |

## Pending Phases

Each phase is an independently reviewable delivery that must pass the quality gate.

### P13 — Multi-Strategy Comparator
- Side-by-side strategy comparator for multiple persisted database experiments.

### P14 — Result Exporter & Reproducibility Package
- Export study results and charts to CSV, JSON, and YAML packages with full reproducibility envelopes.

### P15 — Hardening & E2E Validation
- High-value end-to-end integration tests (Import YAML -> Run -> View Results).
