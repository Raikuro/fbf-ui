# 008 - The Study Form Drops Settings without Warning

- **Status:** done
- **Version:** unassigned
- **Priority:** high
- **Created:** 2026-12-29
- **Related:** improvement 007; fbf-core card 032, closed

## Motivation
`StudyConfigDTO` in `src/fbf/ui/orchestration/study_service.py` holds the policies, rates, horizons, and
targets of a study, and nothing else. A YAML that is uploaded or pasted becomes this object, and
`/study/preview` and `/run/execute-config` rebuild the study from it. The other settings are lost and the
run gives results of another study, without an error. Checked on 2026-12-29 with the studies of Core:

| Study | Settings lost |
|---|---|
| All of these | Expense ratio |
| `ern_part2.yaml` | Horizon of the cohorts |
| `ern_part3_replication.yaml` | Horizon of the cohorts and experiments |
| `ern_grid_2016.yaml` | Data cutoff and future returns |
| `ern_part49.yaml` | Horizon of the cohorts and every debt setting |
| `ern_part42.yaml` | The extra year of work |

The withdrawal frequency is lost too, so an annual study runs as monthly, although Core refuses it.
`ern_part19.yaml` fails with an error. The route that runs the raw YAML is not affected.

## Proposal
Keep the whole study in the object: send the parsed YAML with it, and let the form change only the fields
that it shows. Until then, or if that is not worth it before 007, refuse a study with settings that the
form cannot hold, and name them.

## Risks
- 007 replaces the execution, but the form and its object stay, so 007 alone does not fix this.

## Tests
- Each shipped study of Core gives the same `StudyConfiguration` after the round trip, or is refused.

## Acceptance criteria
- [x] No setting of a study is lost without an error
- [x] Automated test

## Resolution
The form sends the text of the loaded YAML, and only the edited fields change in it (ADR 004 in
`docs/DECISIONS.md`). The form also sent every list empty, dropped zeros, and could not export; it was
corrected with this card. The 14 studies of Core give the same configuration and unit count as Core.
