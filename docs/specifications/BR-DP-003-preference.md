# BR-DP-003 - Preference Semantic Mapping Specification

Version: 0.1
Checkpoint: TG-01.5
Status: Numerical source mapping verified

## Objective

Transfer product preference frequencies, percentages,
respondent bases and significance markers from QPSMR
panel tables into standardized topline templates.

## Mapping Identity

Every mapping must identify:

- Panel
- Complete question identifier
- Product code
- Banner hierarchy
- Response category
- Respondent base condition
- Statistical metric
- Value type

Source and destination table numbers may differ.
Table numbers must not be used as the sole mapping key.

## Destination Layout

Panel > Product

Statistics are organized vertically:

- Respondent base
- Preferred frequency
- Preferred percentage
- Preferred significance
- Not Preferred frequency
- Not Preferred percentage
- Not Preferred significance

Other preference response structures require
an approved mapping definition.

## Source Selection

Use Contents for table discovery.

Use Tables for exported frequencies.

Use Percents for exported percentages.

Use Markers for significance extraction.

Validate equivalent records across worksheets.

Resolve the complete CI and CH header hierarchy.

Select the approved overall product banner rather
than first-product or other respondent subgroups.

## Mandatory Mapping Rules

TG-P001: Resolve the destination panel identity.

TG-P002: Match the complete preference variable identifier,
including supported P-prefixed question identifiers.

TG-P003: Do not require source and destination
table numbers to be identical.

TG-P004: Resolve the complete banner hierarchy,
including CI and CH header levels.

TG-P005: Match product codes independently of
source and destination column order.

TG-P006: Identify Preferred and Not Preferred
as distinct response categories.

TG-P007: Use the applicable RT row for respondent bases.

TG-P008: Extract frequencies from labeled RW rows.

TG-P009: Extract percentages from their corresponding
PV rows without losing response-category context.

TG-P010: Use exported values as the primary source.

TG-P011: Validate frequencies against the applicable
respondent base using the approved count type.

TG-P012: Validate percentages against the exported
frequencies and bases when the weighting and
denominator definitions support this comparison.

TG-P013: Check exhaustive binary response groups
against the applicable respondent base.

TG-P014: Check exhaustive response percentages
against 100 percent within approved tolerance.

TG-P015: Do not sum repeated product bases when
the columns represent a shared respondent population.

TG-P016: Validate cross-product complementarity only
when an exclusive binary preference design is confirmed.

TG-P017: Associate significance markers with the
correct response, product and comparison group.

TG-P018: Preserve significance marker case and symbols.

TG-P019: Distinguish blank markers, suppressed results,
missing values and legitimate numerical zeros.

TG-P020: Require exactly one eligible canonical
source record for each required destination.

A verified canonical source may serve multiple
compatible and independently validated destinations.

TG-P021: Retain source coordinates and destination
coordinates for all transferred values.

TG-P022: Report existing numerical and marker
discrepancies before any authorized replacement.

TG-P023: Preserve formulas, labels, formatting
and structural cells.

TG-P024: Report ambiguous, unsupported or conflicting
mappings as REVIEW_REQUIRED.

## Respondent Base Policy

Preference tables may represent a shared respondent
population across multiple product columns.

Do not assume that each product base represents
an independent sample.

Do not aggregate panel results without an approved
aggregation and weighting definition.

The source question base and product-specific base
must be retained in the audit trail.

## Frequency and Percentage Policy

Transfer explicitly exported frequencies and percentages.

Do not derive frequencies from rounded percentages.

Do not replace exported percentages with calculations
unless an approved fallback rule exists.

Distinguish weighted frequencies from unweighted counts
where the source export supports this distinction.

Nonbinary, tied, no-preference and missing-response
categories require explicit project-specific handling.

## Significance Policy

Resolve comparison identifiers within their local
banner and product group.

Preserve marker case and symbols.

Never derive significance from percentage differences.

Report stale destination markers.

Remove or replace a stale marker only when its
source significance state has been established
and the change is explicitly authorized.

An absent source marker row alone does not
authorize removal.

Full significance transfer acceptance is defined
in the separate significance specification.

## Proposed Generation Modes

FILL_BLANKS:
Populate eligible blank cells without replacing
existing statistical values.

VALIDATE_ONLY:
Compare source and destination values without writing.

REFRESH_VALUES:
Replace approved statistical values and associated
markers only with explicit authorization.

The default mode must protect existing values.

## Reference Acceptance Evidence

Three corresponding preference tables were inspected.

All 30 required numerical sources were located.

All six respondent bases were located.

All twelve frequency values were located.

All twelve percentage values were located.

Twelve significance positions were inspected.

Four nonblank source significance markers were found.

All applicable binary preference distributions
were numerically consistent.

Existing template discrepancies were identified in
24 numerical cells and four significance markers.

The supplied populated template is not an approved
numerical ground truth for the current panel exports.

This establishes reference mapping coverage,
not executable engine acceptance.

## Required Future Tests

- Preference identifiers using a P prefix
- Different source and destination table numbers
- Split CI and CH banner hierarchies
- Repeated product codes across subgroups
- Reordered product columns
- Preferred and Not Preferred response mapping
- Frequency and percentage distinction
- Shared respondent bases
- Exclusive binary preference
- Nonbinary preference and tie responses
- Weighted and unweighted source values
- Missing and suppressed values
- Legitimate zero counts
- Significance marker case
- Existing-value discrepancies
- Explicit refresh authorization

## Data Protection

Commit generalized specifications and synthetic
fixtures only.

Do not commit confidential client workbooks or
project-specific numerical results.
