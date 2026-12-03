# BR-DP-003 - QPSMR Panel Extraction Specification

Version: 0.1
Checkpoint: TG-01.2
Status: Source structure verified; semantic mapping pending

## Objective

Extract structured statistical records from complete
QPSMR panel workbooks for topline generation.

## Supported Worksheets

- Contents: table index and navigation.
- Tables: frequencies, percentages and statistics.
- Percents: percentages, bases and statistics.
- Markers: significance and comparison identifiers.

Inspect the complete workbook, not only the first sheet.

## QPSMR Structural Identifiers

JH - Project or comparison header
BL - Blank separator
TB - Table boundary
VT - Variable title
CT - Table number and banner
CI - Higher-level column grouping
CH - Column group header
CL - Column label
CF - Column flag
RT - Respondent base
CP - Percentage heading
RW - Frequency row
PV - Percentage value
RS - Statistical result
MK - Significance marker
FT - Table footer

Identifiers must be validated against their context.

## Source Extraction Rules

TG-S001: Read every relevant worksheet.

TG-S002: Use Contents as the primary table index.

TG-S003: Resolve internal table hyperlinks and validate
the corresponding table number and variable title.

TG-S004: Support structural table discovery when
hyperlinks are unavailable.

TG-S005: Preserve full question identifiers, including
decimal subcodes.

TG-S006: Resolve the complete banner hierarchy before
selecting product columns.

TG-S007: Match product codes rather than column order.

TG-S008: Extract respondent bases from the applicable
RT row within each source table.

TG-S009: Extract frequencies from RW rows and
percentages from their corresponding PV rows.

TG-S010: Extract explicit net scores when available.

TG-S011: Extract means, standard deviations and
standard errors from their labeled RS rows.

TG-S012: Associate MK rows with the correct preceding
statistic and comparison group.

TG-S013: Preserve significance marker case and symbols.

TG-S014: Preserve source numerical precision.
Do not round before destination formatting.

TG-S015: Distinguish zero, blank, unavailable and
suppressed values.

TG-S016: Require unique source identification.
Report ambiguous matches for review.

TG-S017: Support multi-level and split banner headers.

TG-S018: Validate response scales before assigning
top, middle and bottom response groups.

## Source Selection Policy

Use Contents for navigation.

Use Percents for percentage-based summary extraction.

Use Tables when frequency values are required.

Use Markers or the corresponding Tables marker rows
for significance extraction.

Do not count the same statistic from multiple
worksheets as separate observations.

When equivalent source records conflict, report the
conflict rather than selecting arbitrarily.

## Hedonics

Use the highest approved response category for Top Box.

Use the explicitly exported Top 2 Box net.

Use the labeled Mean score row.

Do not assume a five-point rating scale.

## Just Right and Related Scales

Use explicitly exported high and low response nets
when the approved scale supports them.

Identify the middle response using the approved
response scale.

Do not rely exclusively on words such as strong,
weak, easy, dark, pale, more or less.

Nonstandard scales require an approved mapping.

## Conditional Bases

Every question must retain its own base definition
and product-specific base values.

Questions with similar labels but different subcodes
or respondent conditions must remain distinct.

## Source Record Contract

Each extracted record must contain:

- Workbook identifier
- Panel identifier
- Worksheet name
- Table identifier
- Question identifier
- Question label
- Banner hierarchy
- Product code
- Respondent base definition
- Respondent base value
- Statistical metric
- Response label, if applicable
- Raw numerical value
- Value type and unit
- Significance marker, if applicable
- Source cell coordinate
- Mapping or validation status

## Acceptance Evidence

Three reference panel workbooks were inspected.

Each workbook contains 70 indexed tables.

All 630 internal table links were validated against
the corresponding source table identifiers.

All required unique question identifiers from the
reference template were located in every panel.

The existing populated template values are not an
accepted numerical ground truth for these exports.

## Pending Requirements

- Approve nonstandard response-scale mappings.
- Establish complete destination mapping rules.
- Approve existing-value replacement policy.
- Validate significance transfer and destination rows.
- Establish an approved completed reference topline.
- Implement and test the deterministic parser.

## Data Protection

Actual client workbooks and project-specific numerical
results must remain in authorized local storage.

Commit generalized rules and synthetic fixtures only.
