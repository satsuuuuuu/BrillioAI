# BR-DP-003 - Input and Output Contract

Version: 1.0-draft
Status: Development only. Not activated.

## Required Inputs

- One approved XLSX topline template.
- Corresponding QPSMR XLSX panel workbooks.
- Resolved project, panel and product identities.
- Approved statistical mapping definitions.

Do not require a fixed number of panels or products.

Do not rely exclusively on filenames
to determine workbook identity.

## Additional Inputs When Applicable

- Questionnaire or variable definitions.
- Response scale definitions.
- Conditional routing definitions.
- Weighting and statistical methodology.
- Significance legends and comparison definitions.
- Project-specific reporting conventions.
- Scoped replacement authorization.

Request missing information only when necessary
to resolve a required processing decision.

## Operating Modes

VALIDATE_ONLY:

Discover sources and destinations.
Validate statistical mappings.
Report proposed changes and discrepancies.
Do not populate a workbook.

FILL_BLANKS:

Populate eligible blank statistical cells.
Preserve existing values and protected cells.
Require an explicitly selected generation mode.

REFRESH_VALUES:

Construct a proposed replacement plan.
Require explicit scoped authorization.
Replace only eligible authorized values.

## Result Contract

The deterministic engine must return:

- Run identifier.
- Actual execution status.
- Overall acceptance status when executed.
- Processing mode.
- Input inventory and fingerprints.
- Source extraction summary.
- Destination discovery summary.
- Mapping and validation summary.
- Unresolved records and review reasons.
- Authorization requirements.
- Output workbook reference when produced.
- QA and audit artifact references.

## User-Facing Result

Summarize the actual outcome.

Report the numbers of matched, unresolved,
conflicting and populated destinations
when available from the engine.

Provide output artifacts only when they exist
and the user is authorized to access them.

Do not describe VALIDATE_ONLY output
as a generated topline workbook.

Do not describe a draft workbook
as a fully accepted deliverable.

## Original Input Protection

Never overwrite the original panel workbooks
or destination template.

Always produce a separate workbook when
generation is authorized.

Keep processing and research data within
the approved local environment.
