# BR-DP-003 - Just Right Semantic Mapping Specification

Version: 0.1
Checkpoint: TG-01.4
Status: Numerical source coverage verified;
nonstandard scale approval pending

## Objective

Map Just Right and approved related five-response
scales from QPSMR panel exports into standardized
topline summary templates.

## Mapping Identity

Each mapping must identify:

- Panel
- Complete question identifier
- Product code
- Banner hierarchy
- Response scale definition
- Statistical metric
- Respondent base condition
- Value type

## Destination Layout

Panel > Product > Statistical group

Supported groups:

- JAR_4_5
- JAR_3
- JAR_1_2
- BASE
- SIGNIFICANCE

Do not reuse Hedonics column ordering assumptions.

## Source Selection

Use the Percents worksheet for numerical extraction.

Select the approved Total Product Tried banner group
for overall product summaries.

Validate the panel, table, question, product and
respondent base before selecting statistical values.

## Statistical Mapping

JAR_4_5:
Use the explicitly exported Top 2 Box net after
validating the scale direction.

JAR_3:
Use the approved middle response percentage.

JAR_1_2:
Use the explicitly exported Bottom 2 Box net after
validating the scale direction.

BASE:
Use the applicable product-specific RT row.

## Mandatory Mapping Rules

TG-J001: Resolve panel identity from destination headers.

TG-J002: Match complete question identifiers, including
decimal subcodes.

TG-J003: Resolve the approved banner hierarchy.

TG-J004: Match product codes independently of column order.

TG-J005: Identify destination groups independently
of source row positions.

TG-J006: Validate the complete five-response scale
and its orientation.

TG-J007: Prefer explicitly exported Top 2 Box nets.

TG-J008: Identify the middle response using the
approved scale definition.

TG-J009: Prefer explicitly exported Bottom 2 Box nets.

TG-J010: Do not rely exclusively on response wording
such as strong, weak, dark, pale, more or less.

TG-J011: Require an approved mapping for nonstandard
scales and non-JAR middle responses.

TG-J012: Do not assume both ends of a balance scale
represent the same attribute.

TG-J013: Extract the applicable respondent base from
the corresponding question and product.

TG-J014: Repeat product-specific conditional bases
across destination statistical groups where required.

TG-J015: Preserve exported numerical precision.

TG-J016: Distinguish legitimate zero values from
missing, unavailable or suppressed values.

TG-J017: Validate the consistency of net scores and
individual response percentages using an appropriate
numerical tolerance.

TG-J018: Validate that exhaustive response groups
sum to 100 percent within the approved tolerance.

TG-J019: Retain source and destination coordinates
for every mapped value.

TG-J020: Report missing, ambiguous, incompatible
or unapproved mappings as REVIEW_REQUIRED.

## Attribute-Specific Scales

Just Right response scales may describe:

- Color intensity
- Aroma intensity
- Taste intensity
- Sweetness
- Froth quantity
- Thickness
- Attribute balance

Use approved response labels and scale definitions.

Do not classify a response group solely through
keyword matching.

## Nonstandard Five-Response Scales

Some questions may use ordered five-response scales
without a genuine Just Right midpoint.

Support these through an explicit approved mapping
between the source scale and destination groups.

Keep the original response meaning in the source
record and audit trail.

Do not automatically relabel a positive or negative
rating as an attribute excess or deficiency.

Unapproved mappings must remain REVIEW_REQUIRED.

## Balance Scales

Opposite response groups may use similar wording
while referring to different attributes.

Preserve both attribute identities and validate
the direction of the scale before mapping.

## Conditional Bases

Use the RT row belonging to the applicable source
question and product.

Never replace a conditional respondent base with
the overall sample size.

Repeat the base only where required by the
destination layout.

## Numerical Validation

Use exported net values as the primary source.

Check consistency against the individual categories.

Do not replace exported nets with recalculated
values unless an approved fallback rule exists.

Use a tolerance appropriate to source precision.

Do not force rounded percentages to sum to 100.

Report invalid or incomplete distributions.

## Significance Policy

Preserve the source comparison identity and marker.

Do not calculate significance from percentage
differences alone.

Full significance transfer rules are defined in
a separate checkpoint.

## Reference Acceptance Evidence

Three panel workbooks were inspected.

Fourteen relevant questions were identified in
each panel.

All 42 question-panel tables were located.

All 252 numerical percentage sources were located.

All 84 question-product respondent bases were located.

Ten legitimate zero scores were identified.

The exported high, middle and low groups were
numerically consistent with the response categories.

One nonstandard response scale accounts for
18 destinations requiring reporting approval.

Two conditional questions require separate bases.

Reference source coverage is not equivalent to
executable parser or writer acceptance.

## Required Future Tests

- Standard Just Right scales
- Color and quantity scales
- Opposing attribute balance scales
- Non-JAR five-response scales
- Reversed scale orientation
- Decimal question identifiers
- Reordered product and statistic columns
- Conditional respondent bases
- Explicit zero and missing values
- Inconsistent net scores
- Incomplete response distributions
- Ambiguous source records
- Unapproved scale mappings
- Numerical precision
- Significance comparison identity

## Data Protection

Use generalized specifications and synthetic fixtures.

Do not commit confidential client workbooks or
project-specific numerical results.
