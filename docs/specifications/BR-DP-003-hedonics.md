# BR-DP-003 - Hedonics Semantic Mapping Specification

Version: 0.1
Checkpoint: TG-01.3
Status: Numerical source mapping verified

## Objective

Map Hedonics topline destinations to the corresponding
statistics in individual QPSMR panel workbooks.

## Mapping Identity

Every mapping must uniquely identify:

- Panel
- Question code
- Product code
- Banner hierarchy
- Statistical metric
- Respondent base condition
- Value type

Question descriptions alone are insufficient.

Product codes alone are insufficient.

## Source Selection

For overall product summary destinations, select the
approved Total Product Tried banner group.

Use the Percents worksheet for numerical extraction.

Validate the question code, table identity, banner
hierarchy and product identity before extraction.

## Supported Statistical Metrics

TOP_BOX:
Use the highest approved response category.

TOP_2_BOX:
Use the explicitly exported Top 2 Box net.

MEAN:
Use the labeled Mean score statistical row.

BASE:
Use the applicable respondent base row.

SIGNIFICANCE:
Use the corresponding exported marker and comparison
group. Full transfer rules are specified separately.

## Hedonics Mapping Rules

TG-H001: Resolve the destination panel from its header.

TG-H002: Select the corresponding panel workbook.

TG-H003: Match the complete question identifier.

TG-H004: Preserve decimal question subcodes.

TG-H005: Select the approved banner hierarchy.

TG-H006: Match actual product codes independently
of source or destination column order.

TG-H007: Interpret the destination statistical metric.

TG-H008: Validate the source response scale before
extracting Top Box.

TG-H009: Extract the highest approved response
category from its percentage row.

TG-H010: Prefer the explicitly exported Top 2 Box net.

TG-H011: Extract the labeled Mean score result.

TG-H012: Preserve the numerical unit and source
precision. Do not round during extraction.

TG-H013: Extract each question-specific respondent base.

TG-H014: Repeat the applicable product base across
destination statistic groups where required.

TG-H015: Do not infer conditional bases from the
overall respondent count.

TG-H016: Require exactly one eligible numerical
source per destination.

TG-H017: Distinguish legitimate zero values from
missing, suppressed or unavailable values.

TG-H018: Preserve formulas and structural cells.
Do not overwrite existing values without authorization.

TG-H019: Retain source workbook, worksheet, table,
cell coordinate and destination coordinate.

TG-H020: Report missing, ambiguous or incompatible
mappings as REVIEW_REQUIRED.

## Response Scale Policy

The inspected reference contains a seven-response
Hedonics scale.

Other projects may use different response scales.

Never assume that the highest response is universally
code 5 or code 7.

Use an approved scale definition and the exported
response labels to resolve the correct Top Box.

If the scale cannot be established, require review.

## Conditional Base Policy

Each conditional question has its own respondent
base condition and product-specific base value.

Map conditional bases from the corresponding source
table rather than another question or general base.

Repeat each product-specific base across the required
statistical groups.

Do not assume conditional groups are complementary
unless the project definition confirms this.

## Numerical Precision

Preserve exported numerical values.

Do not recompute an explicitly exported net or mean.

Apply the destination workbook's approved display
format without prematurely rounding stored values.

Handle percentage units independently of mean scores.

## Significance Policy

Retain marker case, symbols and comparison identity.

Never infer statistical significance from differences
in percentages or mean scores.

If the source marker cannot be associated with the
correct comparison group, require review.

Full significance transfer acceptance remains pending.

## Acceptance Evidence

Three reference panel workbooks were inspected.

Twenty-two Hedonics questions were located in every
panel workbook.

All 66 question-panel tables contained the expected
seven-response Hedonics structure.

All 396 required score sources were located.

All 132 question-product bases were located.

No missing numerical sources or duplicate eligible
question-table matches were identified in this reference.

Four conditional questions were identified in the
destination template.

This evidence establishes reference source coverage,
not executable parser or workbook writer acceptance.

## Required Future Tests

- Different panel counts
- Reordered product columns
- Reordered statistical rows
- Decimal question subcodes
- Five-point and seven-point approved scales
- Repeated product codes across banners
- Conditional respondent bases
- Zero and missing numerical values
- Ambiguous source records
- Percentage and mean precision
- Significance comparison identity
- Protected formulas and existing numerical values

## Data Protection

Do not commit actual client workbooks or numerical
reference results.

Use generalized specifications and synthetic fixtures
for version-controlled development.
