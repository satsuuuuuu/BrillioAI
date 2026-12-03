# BR-DP-003 - Overall Liking Semantic Mapping Specification

Version: 0.1
Checkpoint: TG-01.6
Status: Numerical source mapping verified

## Objective

Transfer complete Overall Liking statistical distributions
from QPSMR panel workbooks into standardized topline
templates.

## Mapping Identity

Every source and destination mapping must identify:

- Panel
- Complete question identifier
- Product code
- Banner hierarchy
- Response scale
- Response category
- Respondent base condition
- Statistical metric
- Value type

Source and destination table numbers may differ.

## Destination Layout

Panel > Product

Statistics are organized vertically and may include:

- Respondent base
- Individual response frequencies
- Individual response percentages
- Top Box and Bottom Box net frequencies
- Top Box and Bottom Box net percentages
- Mean score
- Standard deviation
- Standard error
- Significance indicators

The exact response scale and requested statistics
must be established from the approved project definition.

## Source Selection

Use Contents for table discovery.

Use Tables for frequencies and applicable bases.

Use Percents for percentages and statistical results.

Use Markers for exported significance results.

Resolve the approved overall product banner.

Validate equivalent records across source worksheets.

## Mandatory Mapping Rules

TG-O001: Resolve panel identity from destination headers.

TG-O002: Match the complete question identifier.

TG-O003: Do not require identical source and
destination table numbers.

TG-O004: Resolve the complete source banner hierarchy.

TG-O005: Match product identities independently
of source and destination column order.

TG-O006: Validate the approved response scale
and its orientation.

TG-O007: Extract the applicable respondent base
from the source question and product.

TG-O008: Identify individual response categories
independently of their physical row positions.

TG-O009: Extract response frequencies from RW rows.

TG-O010: Extract response percentages from the
corresponding PV rows.

TG-O011: Extract explicitly exported net frequencies
and net percentages.

TG-O012: Distinguish aggregate net scores from
individual response categories.

TG-O013: Extract the explicitly labeled Mean score.

TG-O014: Extract the explicitly labeled Standard deviation.

TG-O015: Extract the explicitly labeled Standard error.

TG-O016: Do not substitute standard deviation
for standard error or vice versa.

TG-O017: Preserve exported numerical precision
and statistical units.

TG-O018: Distinguish legitimate zero values from
missing, unavailable and suppressed values.

TG-O019: Reuse canonical statistical records across
destination worksheets when source identities match.

TG-O020: Validate common statistics across Hedonics
and Overall Liking destinations.

TG-O021: Validate exhaustive individual response
frequencies against the applicable respondent base.

TG-O022: Validate exhaustive response percentages
within the approved numerical tolerance.

TG-O023: Use calculated means and dispersion checks
only when the source methodology supports them.

TG-O024: Associate significance markers with their
actual response, statistic and comparison group.

TG-O025: Distinguish absent marker rows from
explicitly blank significance markers.

TG-O026: Report stale destination significance
markers without unauthorized replacement.

TG-O027: Preserve formulas, labels, formatting,
metadata and structural cells.

TG-O028: Retain source and destination coordinates
for every mapped value.

TG-O029: Require exactly one eligible source record
for each required numerical destination.

TG-O030: Report missing, ambiguous, incompatible
or conflicting mappings as REVIEW_REQUIRED.

## Canonical Statistical Record Policy

Extract each unique source statistic once.

The canonical identity must include the source panel,
question, product, banner, base condition, response
category, statistic and value type.

Reuse the same verified source record across multiple
destination worksheets when all identities match.

Do not create duplicate statistical observations
merely because a statistic has multiple destinations.

Retain independent source-to-destination audit records
for every populated destination cell.

## Response Distribution Policy

Transfer individual responses and exported net scores.

Do not include aggregate nets when summing the
individual response distribution.

Do not assume all projects use a seven-point scale.

Do not derive missing counts from rounded percentages.

Unsupported or incomplete response scales require review.

## Mean and Dispersion Policy

Preserve the exported Mean, Standard deviation and
Standard error values.

Use independent calculations only for validation
when the source weighting, respondent base and
statistical methodology are known.

Do not overwrite exported statistics with calculated
values unless an approved fallback rule exists.

Weighted studies require appropriate validation rules.

## Significance Policy

Resolve markers by semantic association with the
corresponding response or statistic.

Marker rows may differ between source tables
and destination templates.

Do not assume an absent marker row is equivalent
to a verified blank marker.

Do not copy markers from another banner group.

Do not automatically insert new marker rows,
shift existing cells or alter the workbook structure.

Report unmapped or stale markers for review.

Full significance transfer rules are established
in the separate significance specification.

## Existing Value Policy

Compare existing numerical values against their
corresponding source records.

Preserve existing values unless replacement has
been explicitly authorized.

Report inconsistent project identifiers and labels.

Do not automatically rewrite project metadata.

## Reference Acceptance Evidence

Three corresponding Overall Liking tables were inspected.

All 132 required numerical sources were located.

Six respondent bases were located.

Fifty-four frequency values and fifty-four percentage
values were located, including individual responses
and aggregate net scores.

Eighteen Mean, Standard deviation and Standard error
values were located.

Thirty-two legitimate zero values were identified.

All six individual response frequency distributions
summed to their corresponding Total Interviews bases
of 60. Their percentages summed to 100% within
floating-point tolerance.

The reference values are consistent with an unweighted
frequency-based calculation. Confirm weighting status
from project metadata before applying the same checks
to another study.

The exported means, standard deviations and standard
errors matched independent calculations using the
seven-point response coding and sample standard
deviation (n - 1). These checks are reference-specific
and do not establish a universal calculation rule.

Existing template values differed from the supplied
source exports in 88 numerical destinations.

Variable significance row structures were identified.

Common statistical records are required by both
the Hedonics and Overall Liking worksheets.

This establishes reference source coverage, not
executable engine or workbook writer acceptance.

## Required Future Tests

- Five-point and seven-point rating scales
- Reordered response rows
- Reordered product columns
- Different source and destination table numbers
- Frequency and percentage distinction
- Individual responses versus aggregate nets
- Conditional respondent bases
- Weighted and unweighted methodologies
- Mean, Standard deviation and Standard error
- Legitimate zero and missing values
- Repeated source records across destinations
- Cross-worksheet statistical consistency
- Variable significance row structures
- Absent versus explicitly blank markers
- Stale destination markers
- Existing-value protection
- Inconsistent project metadata
- Source-to-destination traceability

## Data Protection

Commit generalized specifications and synthetic
test fixtures only.

Actual client workbooks and project-specific numerical
results must remain in authorized local storage.
