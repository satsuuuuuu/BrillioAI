# BR-DP-003 - Purchase Intention Semantic Mapping Specification

Version: 0.1
Checkpoint: TG-01.7
Status: Numerical source mapping verified; structural reporting approval pending

## Objective

Transfer Purchase Intention statistical distributions
from QPSMR panel workbooks into approved topline templates.

Reuse the canonical statistical record architecture
established for Overall Liking.

Purchase Intention requires semantic mapping rules,
not an independent statistical processing engine.

## Mapping Identity

Every source and destination mapping must identify:

- Panel
- Complete question identifier
- Product code
- Banner hierarchy
- Respondent base condition
- Response scale and orientation
- Response category
- Statistical metric
- Value type

Do not require identical source and destination table numbers.

Do not hardcode question identifiers, worksheet coordinates,
product counts or panel counts across projects.

## Source Selection

Use Contents for source table discovery.

Use Tables for explicitly exported frequencies
and respondent bases.

Use Percents for percentages and statistical measures.

Use Markers for exported significance results.

Resolve the complete source banner hierarchy.

Do not confuse overall product results with
product-tried-first or other subgroup results.

Validate equivalent records across source worksheets.

## Response Scale

The reference Purchase Intention scale contains
five ordered response categories:

- I definitely would buy it
- I probably would buy it
- I might or might not buy it
- I probably would not buy it
- I definitely would not buy it

The reference statistical values are consistent
with descending scores of 5 through 1.

Validate scale orientation and coding against the
approved project definition before processing.

Do not assume every Purchase Intention question
uses this exact wording or response scale.

## Required Statistical Measures

The approved destination may request:

- Respondent base
- Individual response frequencies
- Individual response percentages
- Top 2 Box net frequency
- Top 2 Box net percentage
- Bottom 2 Box net frequency
- Bottom 2 Box net percentage
- Mean score
- Standard deviation
- Standard error
- Significance indicators

The requested measures must be established
from the approved destination template.

## Mandatory Mapping Rules

TG-I001: Resolve the panel identity independently
of worksheet and column order.

TG-I002: Match the complete question identifier.

TG-I003: Resolve the full source banner hierarchy.

TG-I004: Match product identities independently
of physical column position.

TG-I005: Validate the response scale and orientation.

TG-I006: Extract the applicable respondent base.

TG-I007: Extract individual response frequencies
from explicitly exported RW records.

TG-I008: Extract response percentages from
the corresponding PV records.

TG-I009: Extract explicitly exported aggregate nets.

TG-I010: Distinguish response categories
from aggregate net records.

TG-I011: Validate the semantic definitions of
Top 2 Box and Bottom 2 Box.

TG-I012: Extract the explicitly labeled Mean score.

TG-I013: Extract the explicitly labeled
Standard deviation.

TG-I014: Extract the explicitly labeled
Standard error.

TG-I015: Preserve exported precision and units.

TG-I016: Do not substitute one statistical
measure for another.

TG-I017: Distinguish legitimate zeros from
missing, suppressed or unavailable values.

TG-I018: Validate exhaustive response distributions
against their applicable bases where supported
by the statistical methodology.

TG-I019: Exclude aggregate nets when validating
individual response distribution totals.

TG-I020: Validate aggregate nets against their
constituent categories when methodology permits.

TG-I021: Identify every source category that lacks
a corresponding destination.

TG-I022: Report omitted categories even when
their exported frequencies are zero.

TG-I023: Classify an unauthorized nonzero
category omission as REVIEW_REQUIRED.

TG-I024: Do not automatically combine an omitted
category with another individual response.

TG-I025: Do not insert, delete or shift template
rows without explicit structural authorization.

TG-I026: Associate significance markers with
their actual category, statistic and comparison group.

TG-I027: Preserve marker case and confidence notation.

TG-I028: Report significance records that lack
an approved destination.

TG-I029: Preserve existing destination values
unless replacement has been authorized.

TG-I030: Preserve formulas, formatting,
labels and workbook metadata.

TG-I031: Reuse canonical statistical source records
across destinations when all identities match.

TG-I032: Retain source and destination coordinates
for each eligible mapping.

TG-I033: Retain source coordinates and an explicit
review reason for unmapped statistical records.

TG-I034: Require exactly one eligible source record
for each required destination.

TG-I035: Classify missing, incompatible, ambiguous
or conflicting mappings as REVIEW_REQUIRED.

## Net Score Policy

Use explicitly exported net frequencies
and percentages as the primary source.

Validate Top 2 Box against the approved
two most favorable response categories.

Validate Bottom 2 Box against the approved
two least favorable response categories.

Do not assume that a net score is an individual
response category.

Do not replace exported net values with
calculated values without an approved fallback.

## Distribution and Statistical Validation

Validate complete individual response
distributions independently of the destination layout.

An incomplete destination does not establish
an incomplete source distribution.

Do not derive missing frequencies from
rounded percentages.

Use independent Mean, Standard deviation
and Standard error calculations for validation
only when the methodology supports them.

Preserve exported statistical values.

Confirm weighting, scoring, respondent bases
and dispersion methodology before applying
reference-specific calculation checks.

## Missing Category Policy

The reference destination omits one individual
response category present in the source exports.

The omitted category has a nonzero frequency
in at least one source product-panel combination.

The system must retain the omitted category
in its canonical statistical records.

Do not silently discard, merge or reinterpret it.

Do not consider the aggregate Bottom 2 Box
an equivalent individual category destination.

Flag the missing destination as REVIEW_REQUIRED.

Structural modification or intentional category
omission requires an approved reporting convention.

## Significance Policy

Transfer significance markers only when their
statistical identity and comparison group are resolved.

Do not transfer markers from unrelated banner groups.

Distinguish absent marker rows from explicitly
blank significance markers.

Preserve exported confidence notation.

The reference contains a significance result
without a dedicated destination marker row.

Retain such results in the audit records.

Require approval before changing the template
structure or introducing another marker representation.

Full significance handling is established
in the separate significance specification.

## Existing Value Policy

Compare existing numerical values against
their corresponding verified source records.

Preserve existing values unless replacement
has been explicitly authorized.

Do not assume repeated destination values
are placeholders.

Report inconsistent project metadata.

Do not automatically rewrite metadata.

## Reference Acceptance Evidence

Three corresponding Purchase Intention
source tables were inspected.

All 108 numerical source records were located:

- Six respondent bases
- Forty-two frequencies
- Forty-two percentages
- Eighteen statistical measures

Twelve legitimate numerical zero values
were identified.

All six complete individual response distributions
matched their corresponding respondent bases.

All six complete percentage distributions
summed to 100 percent within floating-point tolerance.

The exported net frequencies matched their
constituent response frequencies.

All eighteen Mean, Standard deviation and
Standard error values matched independent
reference-specific calculations using five-point
response coding and sample standard deviation.

The reference results are consistent with
unweighted frequency-based calculations.
Confirm weighting status from project metadata.

Ninety-six numerical destination cells were identified.

Sixty-one existing destination values differed
from their corresponding source records
using a numerical comparison tolerance.

Twelve source records lack individual
response category destinations.

At least one omitted response category
has a nonzero frequency.

A significance result without a dedicated
destination marker row was identified.

Numerical source coverage is verified.

Complete destination mapping acceptance
requires approval of the structural reporting convention.

This does not establish executable engine
or workbook writer acceptance.

## Required Future Tests

- Five-point and alternative response scales
- Reversed response scale orientation
- Reordered product columns
- Reordered response categories
- Different source and destination table numbers
- Complete and incomplete response distributions
- Individual categories versus aggregate nets
- Legitimate zeros and missing values
- Missing zero-frequency category destination
- Missing nonzero-frequency category destination
- Weighted and unweighted methodologies
- Conditional respondent bases
- Mean, Standard deviation and Standard error
- Missing significance destination
- Significance comparison group resolution
- Existing-value protection
- Unauthorized structural modification prevention
- Source-to-destination traceability

## Data Protection

Commit generalized specifications and
synthetic test fixtures only.

Actual client workbooks and project-specific
response distributions must remain in
authorized local storage.
