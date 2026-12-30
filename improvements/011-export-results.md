# 011 - Export Results with What Is Needed to Repeat Them (P14)

- **Status:** done
- **Version:** unassigned
- **Priority:** medium
- **Created:** 2026-12-30
- **Related:** ADR 005; `fbf export` in `fbf-cli`

## Motivation

The UI can export a study before it runs, but not its results. A saved chart or table does not say which study,
data, and version of Core it came from.

## Proposal

- **Package of a run**, from `/runs/{id}` and `/results/{id}`: a ZIP file with
  - `study.yaml`, the study that was run, which `/study/edit` can load again;
  - `summary.csv`, one row for each configuration, and `outcomes.csv`, one for each simulation;
  - `manifest.json`: the UUID and dates of the run, `definition_hash`, `data_hash`, the versions of Core and of the UI,
    the initial capital and its currency, and the SHA-256 of each file.
- **One chart:** its image as PNG and its figures as CSV, with the same identification in the file name or in the file.

The CSV files have the columns of `fbf export`.

## Risks

- The outcomes of the largest article study are 6.6 million rows. The file is written while it is read, page by page, and
  never held in memory.
- The service keeps the definition as JSON. The YAML must give the same `definition_hash`; if a study cannot, the package
  says so.

## Tests

Unit tests of the package. The real flow is in card 012.

## Acceptance criteria

- [x] Running `study.yaml` of a package again gives the same `definition_hash` and the same outcomes
- [x] The CSV files are equal to those of `fbf export`
- [x] The memory of the server does not grow with the size of the run
- [x] The export of an unfinished run is refused with a clear message
- [x] `CAPABILITY_MATRIX.md` is updated

## Resolution

D016. Every study of the repositories gives the same `definition_hash` through its exported YAML. With a real service, the CSV
files are equal to those of `fbf export`, and a run of 782,550 simulations raised the memory of the server from 87 to 100 MB.
A run with another initial capital is repeated with `fbf run --initial-capital`, and its package says so.
