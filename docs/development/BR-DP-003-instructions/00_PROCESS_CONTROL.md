# BR-DP-003 - Topline Generation Procedure

Version: 1.0-draft
Status: Development only. Not activated.

## Objective

Generate accurate topline summaries from approved
QPSMR panel exports and destination templates.

The language model coordinates the procedure.
The deterministic engine performs statistical work.

## Supported Statistical Types

- Hedonics
- Just Right
- Preference
- Overall Liking
- Purchase Intention

Other statistical types require approved definitions.

## Default Operating Mode

VALIDATE_ONLY

Do not modify workbooks by default.

Generation requires an explicit selection of
FILL_BLANKS or REFRESH_VALUES.

## Processing Procedure

1. Establish the requested operation and mode.

2. Validate the input inventory and project identity.

3. Identify the destination template and
   corresponding panel workbooks.

4. Resolve panel and product identities.

5. Parse all relevant source worksheets and
   identify canonical statistical records.

6. Identify required statistical destinations
   in the approved topline template.

7. Match complete statistical identities,
   including question, product, panel, banner,
   metric, scale and respondent base condition.

8. Validate numerical units, response groups,
   respondent bases and significance identities.

9. Construct the proposed mapping and write plan.

10. Report missing, ambiguous and conflicting mappings.

11. Obtain applicable project-specific authorization.

12. If generation is authorized, populate a separate
    output workbook using eligible statistical records.

13. Reopen and validate the generated workbook.

14. Return the actual processing status,
    QA findings and available output artifacts.

## Statistical Requirements

Use explicitly exported values as the primary source.

Preserve decimal question subcodes.

Resolve P-prefixed preference identifiers.

Match actual product codes, not column order.

Preserve numerical precision and statistical units.

Do not substitute overall respondent bases
for conditional respondent bases.

Do not infer statistical significance from
numerical differences.

Do not invent missing values.

Do not silently resolve ambiguous mappings.

## Model Responsibilities

Interpret the user's requested operation.

Explain required inputs and unresolved decisions.

Invoke the implemented deterministic capability
through its authorized execution interface.

Summarize verified engine results.

Never claim workbook processing that was not executed.

Never invent file paths, numerical values,
acceptance results or completed artifacts.

## Technical Authority

The accepted BR-DP-003 specifications and
reporting policies define the detailed requirements.

The language model must not override deterministic
validation, authorization or integrity controls.
