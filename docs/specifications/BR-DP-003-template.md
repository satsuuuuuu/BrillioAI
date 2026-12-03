# BR-DP-003 - Topline Template Specification

Version: 0.1
Checkpoint: TG-01.1
Status: Template analysis complete; source mapping pending

## Objective

Interpret standardized topline workbooks and identify
the statistical data required from individual QPSMR
panel tables.

## Initial Supported Categories

- Hedonics / Liking Questions
- Just Right Questions
- Product Preference
- Overall Liking
- Purchase Intention

Additional categories may be introduced through approved
processing specifications.

## Supported Layout Patterns

### Layout A - Hedonics

Panel > Statistic > Product

Required metrics may include:

- Top Box
- Top 2 Box
- Mean Score

The rating scale must be confirmed from the source.
Do not assume a universal five-point rating scale.

### Layout B - Just Right

Panel > Product > Statistic

Initial response groups:

- Much/Somewhat too strong: codes 4-5
- Just Right: code 3
- Much/Somewhat too weak: codes 1-2

Response group definitions must match the approved
project scale.

### Layout C - Detailed Statistical Tables

Panel > Product

Statistics are organized vertically and may include:

- Respondent base
- Response frequency
- Response percentage
- Top and Bottom Box nets
- Mean score
- Standard deviation
- Standard error
- Significance indicators

## Mandatory Processing Rules

TG-R001: Identify the worksheet processing category.

TG-R002: Resolve merged headers without altering them.

TG-R003: Match actual product codes, not column order.

TG-R004: Preserve complete question codes, including
decimal subcodes.

TG-R005: Identify the required statistic independently
of the question code.

TG-R006: Distinguish counts, percentages, means,
dispersion statistics and significance indicators.

TG-R007: Identify conditional respondent bases.

TG-R008: Distinguish legitimate zero values from
missing or unavailable data.

TG-R009: Protect existing formulas, labels, formatting,
merged cells and workbook structure.

TG-R010: Require explicit authorization before
overwriting existing numerical values.

TG-R011: Maintain source-to-destination traceability
for every populated cell.

TG-R012: Flag ambiguous or missing mappings instead
of estimating or fabricating values.

## Destination Mapping Contract

Every destination record should identify:

- Worksheet
- Cell coordinate
- Panel identifier
- Question code
- Product code
- Statistical metric
- Banner or subgroup
- Applicable respondent base
- Numerical representation
- Existing cell state
- Mapping status

## Safety Requirements

- Never modify the original input workbook.
- Never populate protected cells.
- Never infer statistical significance from scores alone.
- Never combine panel percentages without an approved
  aggregation and weighting rule.
- Never treat a missing source value as zero.
- Never treat existing template values as verified
  without comparison against the source.

## Acceptance Criteria

- All recognized worksheets are categorized.
- Panel and product headers are correctly interpreted.
- Question subcodes remain distinct.
- Statistical destinations are identified.
- Conditional bases are represented separately.
- Existing numerical cells are classified for review.
- Unsupported layouts are reported.
- Source workbook mappings remain unresolved until
  verified against the actual panel tables.

## Pending Reference Validation

Individual QPSMR panel tables are required to establish:

- Source table boundaries
- Source variable identifiers
- Banner identification
- Statistical row mappings
- Conditional respondent bases
- Significance marker extraction
- Numerical precision and rounding rules

An approved completed topline is required for full
reference-based acceptance testing.

## Data Protection

Commit only generalized specifications and approved
synthetic test fixtures.

Actual client workbooks, respondent data and populated
project references must remain in authorized local
storage outside Git.
