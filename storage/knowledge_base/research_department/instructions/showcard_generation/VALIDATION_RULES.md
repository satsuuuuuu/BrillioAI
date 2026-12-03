# Validation rules
Record PASS, FAIL, REVIEW REQUIRED or N/A for each check, with supporting source location or issue. N/A requires a reason. Fix known errors before export; never mark unverified work as fieldwork-ready.

| Check | Requirement |
|---|---|
| 01 Coverage | All in-scope explicitly marked questions accounted for in cards or issues. |
| 02 IDs | Correct question IDs and subquestion numbers. |
| 03 Wording | English labels match source apart from layout whitespace and authorized placeholder substitutions. |
| 04 Translation | Existing translation matches source; missing required translations flagged. |
| 05 Codes | Each label and translation retain original code. |
| 06 Order | Requested orientation and specified exceptions applied without recoding. |
| 07 Completeness | All displayable options included once per relevant card. |
| 08 Grouping | Grouped Hedonics have identical scales; individual JAR cards retained. |
| 09 BUMO | All and only verified eligible brand variants included. |
| 10 Rotation | All and only verified ordered product sequences included; response codes preserved. |
| 11 Exclusions | No hidden or non-displayable content. |
| 12 Layout | Every page inspected, no overflow/clipping/unexpected blank pages. |
| 13 Metadata | Current project, round, language and orientation on cover. |
| 14 Placeholders | No unresolved placeholders in completed cards. |

## Separate QA report
Include source files/version, scope, project and orientation, eligible question count, grouped question count, unique card count, BUMO variant count, preference variant count, excluded count and reasons, check results, unresolved issues and output file paths. Reconcile eligible question IDs against cards and issues; variant counts may exceed question counts. Verify exported files exist and are readable. State PASS only after content and layout checks; REVIEW REQUIRED if any necessary evidence or checks are missing. Do not print the report inside the respondent-facing cards.
