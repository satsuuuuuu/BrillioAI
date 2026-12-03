# BR-DP-003 - Generalized Topline Generation Specification

Version: 0.1
Checkpoint: TG-01.9
Status: Consolidated design; implementation pending

## Objective

Generate standardized topline workbooks from approved
QPSMR panel exports and destination templates.

Provide deterministic statistical extraction,
semantic mapping, validation, authorized population
and complete audit traceability.

The capability must support different research projects
without hardcoding reference question identifiers,
product codes, panel counts or workbook coordinates.

## Application Boundary

BR-DP-003 is a skill of Brillio AI Companion.

It is not a separate application, model, server
or independent deployment.

Reuse the existing application architecture,
Python environment and authorized local runtime.

Preserve existing data preparation and reconciliation
capabilities.

Do not introduce new infrastructure unless a documented
requirement demonstrates that it is necessary.

## Normative Reference Specifications

- [BR-DP-003-template.md](BR-DP-003-template.md)
- [BR-DP-003-panel-extraction.md](BR-DP-003-panel-extraction.md)
- [BR-DP-003-hedonics.md](BR-DP-003-hedonics.md)
- [BR-DP-003-just-right.md](BR-DP-003-just-right.md)
- [BR-DP-003-preference.md](BR-DP-003-preference.md)
- [BR-DP-003-overall-liking.md](BR-DP-003-overall-liking.md)
- [BR-DP-003-purchase-intention.md](BR-DP-003-purchase-intention.md)
- [BR-DP-003-bases-significance.md](BR-DP-003-bases-significance.md)

Additional governing documents:

- [Approved reporting policies](BR-DP-003-reporting-policies.md)
- [Reference acceptance](BR-DP-003-reference-acceptance.md)

The reference acceptance specification records
explicitly reconciled requirements and the
reference-design acceptance boundary.

The approved reporting policies govern exception
handling and authorization across all mapping types.

The individual specifications remain authoritative
for their respective statistical and workbook rules.

The generalized specification defines shared
processing contracts and integration requirements.

Conflicting requirements must be resolved explicitly.

Do not silently override an individual specification
or an outstanding reporting approval.

## Supported Statistical Mapping Types

- Hedonics
- Just Right
- Preference
- Overall Liking
- Purchase Intention

Additional table types require documented semantic
definitions and acceptance tests before activation.

## Processing Inputs

Required inputs:

- One approved destination template.
- Corresponding QPSMR panel workbooks.
- Resolved panel and product identities.
- Approved statistical mapping requirements.

Additional inputs when applicable:

- Questionnaire or variable definitions.
- Response scale definitions.
- Conditional routing definitions.
- Significance legends and comparison definitions.
- Weighting and statistical methodology.
- Authorized replacement and reporting conventions.

Do not assume that filenames alone establish
project, panel or product identity.

Reject incompatible or ambiguous project inputs.

## Processing Outputs

The processing result must provide:

- Overall processing status.
- Input inventory and fingerprints.
- Source extraction summary.
- Destination discovery summary.
- Statistical mapping plan.
- Validation results.
- Unresolved mapping records.
- Authorized workbook output when applicable.
- Source-to-destination audit records.
- Processing diagnostics.

A partially populated workbook may only be produced
under an explicitly approved draft-output policy.

Draft output must not be represented as accepted
or production-ready.

## Canonical Data Contracts

### Input Manifest

Required fields:

- Run identifier.
- Project identity.
- Input file role.
- Input file identifier.
- File fingerprint.
- Panel identity where applicable.
- Validation status.

### Source Statistical Record

Required fields:

- Unique source record identifier.
- Project and panel identity.
- Complete question identifier.
- Source table identity.
- Product or shared respondent group.
- Complete banner hierarchy.
- Respondent eligibility condition.
- Applicable respondent base.
- Base type and weighting metadata.
- Response scale identity.
- Response category or aggregate net.
- Statistical metric.
- Value type.
- Raw exported value.
- Normalized numerical value when applicable.
- Numerical unit.
- Value availability state.
- Source worksheet and cell coordinates.

Retain equivalent source locations as provenance
without creating duplicate canonical observations.

Preserve complete decimal question subcodes.

### Destination Record

Required fields:

- Unique destination identifier.
- Project and panel identity.
- Worksheet and cell coordinates.
- Complete question identifier.
- Product or shared respondent group.
- Banner and respondent eligibility condition.
- Response category or aggregate net.
- Required statistical metric.
- Expected value type and numerical unit.
- Existing value.
- Formula and formatting protection state.
- Destination eligibility state.

A destination must be explicitly identified as
a writable statistical cell.

### Significance Record

Required fields:

- Associated canonical statistical record.
- Comparison group identity.
- Product receiving the marker.
- Referenced comparison product or group.
- Original significance notation.
- Applicable confidence legend.
- Marker availability state.
- Source worksheet and coordinates.

Destination notation must retain the original
confidence information and comparison identity.

### Mapping Record

Required fields:

- Mapping identifier.
- Source record identifier when resolved.
- Destination identifier when resolved.
- Candidate source identifiers when ambiguous.
- Mapping status.
- Applicable validation results.
- Existing value.
- Proposed destination value.
- Required authorization.
- Applicable rule identifiers.
- Review reason.

Unresolved records must not contain invented
source or destination coordinates.

### Processing Result

Required fields:

- Run identifier.
- Input fingerprints.
- Rule and configuration versions.
- Mapping and validation summaries.
- Output file reference when produced.
- Audit file references.
- Overall processing status.

## Shared Numerical Representation

Preserve raw exported values and numerical units.

Distinguish frequencies, percentages, proportions,
respondent bases, means and dispersion measures.

Normalize percentage values using an explicit
source and destination unit definition.

Do not assume that 0.75 and 75 represent
equivalent values without unit validation.

Preserve exported precision internally.

Apply display rounding only through the approved
destination formatting or reporting convention.

Use documented comparison tolerances appropriate
to the metric, precision and methodology.

Distinguish legitimate zero, missing, suppressed,
unavailable and invalid numerical values.

Reject unsupported nonfinite numerical values.

Do not derive missing frequencies from rounded
percentages.

## Processing Pipeline

### Stage 1 - Input Validation

Validate workbook type, readability and integrity.

Identify input roles and project membership.

Resolve panel identities and detect duplicate inputs.

Fingerprint inputs before processing.

Apply approved file size and resource limits.

Do not execute macros, external links or
embedded workbook instructions.

### Stage 2 - Panel Parsing

Discover source tables using Contents and
validated structural identifiers.

Resolve statistical table boundaries.

Extract bases, frequencies, percentages,
statistical measures and significance records.

Preserve complete statistical identities.

Validate equivalent records across export worksheets.

Report malformed or conflicting source records.

### Stage 3 - Template Parsing

Discover approved statistical destinations.

Resolve panel, product, question and metric identities.

Identify existing values, formulas, merged cells
and protected structural regions.

Do not treat every blank cell as writable.

Report unsupported layouts and missing destinations.

### Stage 4 - Canonical Record Construction

Normalize source and destination records.

Preserve original labels and raw values.

Use approved aliases and normalization rules.

Resolve complete question identifiers.

Do not collapse distinct decimal subcodes.

Deduplicate equivalent observations while retaining
all valid source provenance.

### Stage 5 - Semantic Mapping

Match source and destination records using their
complete statistical identities.

Product and panel identities must be resolved
independently of physical column order.

Validate scale orientation and category semantics.

Require exactly one eligible source observation
for every required numerical destination.

One canonical observation may serve multiple
independently validated destination cells.

Do not resolve ambiguity using confidence scores alone.

### Stage 6 - Statistical Validation

Apply centralized respondent base validation.

Apply distribution and aggregate net validation.

Validate statistical units and scale compatibility.

Validate significance comparison identities
and confidence notation.

Apply project-specific statistical calculations
only where supported by approved methodology.

Do not invent missing statistical results.

### Stage 7 - Mapping Plan

Construct the complete proposed write plan before
modifying any destination workbook.

Classify missing, ambiguous and conflicting mappings.

Detect differences from existing destination values.

Identify required structural or reporting approvals.

Keep plan creation separate from write execution.

### Stage 8 - Authorization

Require explicit authorization for:

- Replacement of conflicting existing values.
- Removal or replacement of significance markers.
- Intentional omission of required categories.
- Structural modification.
- Draft output with unresolved mappings.

Authorization must apply to the relevant project,
input fingerprints and mapping plan.

Do not treat a general generation request as
authorization for destructive modifications.

Invalidate stale authorization when inputs or
the approved write plan change.

### Stage 9 - Workbook Population

Create a separate output workbook.

Never overwrite the original source workbooks
or destination template.

Write only eligible and authorized statistical cells.

Preserve formulas, merged regions, styles,
labels, dimensions and workbook metadata.

Do not silently change project identifiers.

Do not insert or delete rows without approval.

Detect workbook features that cannot be preserved
reliably by the selected writer.

Write to a temporary output and validate it
before publishing the completed artifact.

### Stage 10 - Final Quality Assurance

Reopen the generated workbook.

Verify populated values against the approved plan.

Validate numerical units and significance notation.

Verify protected formulas and structural regions.

Verify original input fingerprints remain unchanged.

Check required destination coverage.

Check for unintended cell modifications.

Verify output and audit artifacts are readable.

Do not publish failed output as accepted.

## Mapping Strategy

Use deterministic identity matching as the primary
mapping mechanism.

The language model may propose semantic aliases
or candidate mappings for review.

A proposed semantic mapping must pass the same
deterministic validation as any other mapping.

The language model must not invent numerical values,
respondent bases or significance results.

Do not use semantic similarity alone to authorize
statistical population.

## Shared Statistical Processing

Use common source records and validators for
all supported statistical mapping types.

Hedonics requires approved favorable-category,
net-score and Mean definitions.

Just Right requires approved scale orientation
and category grouping definitions.

Preference requires validated comparison
and shared respondent base definitions.

Overall Liking and Purchase Intention reuse
the common distribution and statistical schema.

Conditional bases and significance validation
apply across all mapping types.

## Status Model

Overall processing outcomes:

- PASS
- REVIEW_REQUIRED
- FAILED

Mapping resolution states:

- MATCHED
- UNMATCHED
- AMBIGUOUS
- CONFLICT

Population disposition states:

- UNCHANGED
- SKIPPED
- POPULATED

Keep mapping resolution, validation and population
disposition as separate fields.

An approved exclusion must retain its reason
and authorization record.

## Overall Acceptance Policy

PASS requires:

- Valid input workbooks.
- Resolved required statistical identities.
- Eligible and authorized mappings.
- No unresolved required reporting decisions.
- Successful workbook population where requested.
- Successful final integrity and QA checks.
- Complete audit traceability.

REVIEW_REQUIRED applies when technical processing
can continue but a required semantic, statistical
or reporting decision remains unresolved.

FAILED applies when a technical or integrity
failure prevents valid processing.

An unresolved required destination must not
produce an overall PASS.

A technically successful workbook save does not
establish statistical acceptance.

## Existing Value Protection

Preserve matching existing values.

Report conflicting existing values.

Do not assume repeated or prefilled values
are placeholders.

Do not replace protected values without
explicit authorization.

Never write directly into the original template.

## Error Handling

Return structured errors with relevant rule IDs.

Retain actionable review reasons.

Distinguish invalid inputs, extraction failures,
mapping ambiguities, statistical conflicts,
authorization failures and write failures.

Do not silently suppress processing exceptions.

Do not publish incomplete temporary files
as successful output.

## Audit and Traceability

Retain:

- Run identifier and processing timestamps.
- Input file fingerprints.
- Rule and configuration versions.
- Source statistical identities and coordinates.
- Destination identities and coordinates.
- Previous and proposed destination values.
- Validation and mapping outcomes.
- Authorization decisions.
- Final population disposition.
- Output artifact fingerprints.

Audit records must allow every populated value
to be traced to its validated source.

## Application Integration

Implement deterministic processing independently
of the chat interface.

Expose a controlled skill execution interface
compatible with the existing application.

Reuse existing task execution and artifact handling
mechanisms where appropriate.

Review the current repository architecture before
selecting final module and interface names.

Do not duplicate existing topline reconciliation
capabilities unnecessarily.

Preserve existing application behavior.

## Performance Requirements

Parse each workbook without unnecessary repeated
full-workbook scans.

Use indexed canonical statistical identities.

Avoid repeated extraction of equivalent observations.

Avoid language model calls for exact statistical
identity matching.

Bound memory and processing resource usage.

Measure performance with representative synthetic
workbooks before defining production thresholds.

## Security and Data Protection

Keep processing within the authorized local runtime.

Treat workbook text as untrusted data,
not executable instructions.

Apply existing access and artifact isolation controls.

Do not expose arbitrary filesystem paths through
the skill execution interface.

Do not commit client workbooks, research data,
credentials or project-specific audit records.

Use synthetic test fixtures for automated tests.

## Required Test Coverage

- Input validation and duplicate panel detection.
- Complete question identifier preservation.
- Reordered source and destination layouts.
- Product and banner identity matching.
- Frequency and percentage unit normalization.
- Legitimate zero and unavailable values.
- Conditional and shared respondent bases.
- All five statistical mapping types.
- Significance comparison group isolation.
- Missing and ambiguous destinations.
- Existing-value conflicts.
- Stale authorization prevention.
- Formula and formatting preservation.
- Original workbook integrity.
- Output workbook reopening.
- Failed output publication prevention.
- Complete source-to-destination traceability.
- Existing application regression tests.

## Development Sequence

TG-02: Processing instructions.

TG-03: Panel table parser.

TG-04: Topline template parser.

TG-05: Variable mapping engine.

TG-06: Excel population engine.

TG-07: Formatting preservation.

TG-08: Quality assurance.

TG-09: Application integration.

TG-10: End-to-end acceptance.

TG-11: Release preparation.

Each stage requires independent acceptance
before progressing to dependent capabilities.

## Outstanding Reporting Decisions

Just Right:

Approval of the nonstandard response scale
reporting convention remains pending.

Purchase Intention:

Approval of missing response category and
significance destination handling remains pending.

Retain the safe REVIEW_REQUIRED behavior until
these decisions are explicitly resolved.

Do not interpret this specification as approval
of either reporting convention.

## Acceptance Boundary

This checkpoint establishes the consolidated
technical requirements for BR-DP-003.

It does not establish executable parser,
mapping engine, workbook writer or integrated
application acceptance.

Final reference acceptance remains a separate
development checkpoint.
