# BR-DP-003 - Conditional Bases and Significance Specification

Version: 0.1
Checkpoint: TG-01.8
Status: Reference analysis completed; implementation pending

## Objective

Establish centralized respondent base and significance
validation rules for topline generation.

Apply these rules consistently across:

- Hedonics
- Just Right
- Preference
- Overall Liking
- Purchase Intention

Do not implement independent and conflicting validation
rules for each statistical mapping type.

## Respondent Base Identity

Every respondent base record must identify:

- Panel
- Complete question identifier
- Product or shared respondent group
- Complete banner hierarchy
- Respondent eligibility condition
- Base type
- Weighting methodology where available
- Source worksheet and coordinates

A matching numerical base does not establish
an equivalent respondent population.

## Conditional Base Rules

TG-B001: Extract the explicitly exported base
associated with the source question and banner.

TG-B002: Preserve complete question identifiers,
including decimal subcodes.

TG-B003: Resolve product identity independently
of source column position.

TG-B004: Preserve the respondent eligibility condition.

TG-B005: Resolve the complete banner hierarchy.

TG-B006: Distinguish overall respondent bases
from conditional and filtered bases.

TG-B007: Do not substitute an overall base for
a conditional respondent base.

TG-B008: Do not substitute a base from another
product, panel or question.

TG-B009: Distinguish respondent bases from
product evaluation counts.

TG-B010: Preserve shared respondent bases
where supported by the research design.

TG-B011: Do not add product bases to calculate
unique respondent counts without an approved rule.

TG-B012: Validate equivalent base records across
source worksheets when their identities match.

TG-B013: Validate complementary conditional bases
only when questionnaire routing establishes
mutually exclusive and exhaustive conditions.

TG-B014: Validate related conditional questions
against the approved eligibility definitions.

TG-B015: Do not require related questions to
have identical bases when valid item nonresponse
or additional filtering is permitted.

TG-B016: Distinguish zero bases from missing,
suppressed and unavailable bases.

TG-B017: A zero base must not produce an
invented percentage or statistical result.

TG-B018: Preserve the exported base type
and weighting methodology.

TG-B019: Do not assume that weighted bases
are integer respondent counts.

TG-B020: Apply distribution validation using
the correct denominator and methodology.

TG-B021: Preserve conditional base information
even when the destination has no dedicated base cell.

TG-B022: Report conditional values presented under
potentially misleading overall base headers.

TG-B023: Do not silently modify destination base
labels or workbook structure.

TG-B024: Classify unresolved base identity,
inconsistent base records or incompatible
eligibility conditions as REVIEW_REQUIRED.

## Conditional Base Reference Findings

The reference contains conditional rating questions
associated with aftertaste and lingering aroma.

Separate questions apply to respondents who noticed
and did not notice the relevant attribute.

The conditional question identities include
decimal question subcodes.

Strength questions use the applicable noticed
respondent groups in the supplied reference.

Thirty-six conditional product-level base records
were identified across the three panel workbooks.

The corresponding conditional bases agree between
the Percents and Markers worksheets.

For all six product-panel combinations:

- Complementary aftertaste bases sum to the
  applicable overall product base.

- The aftertaste strength base matches the
  noticed-aftertaste base.

- Complementary lingering aroma bases sum to
  the applicable overall product base.

- The lingering aroma strength base matches
  the noticed-lingering-aroma base.

These relationships are reference-specific.

Future projects require validated routing and
eligibility definitions before equivalent
relationships are enforced.

Do not hardcode reference question identifiers
or respondent counts into the engine.

## Significance Record Identity

Every significance record must identify:

- Panel
- Complete question identifier
- Response category or statistic
- Statistical measure
- Respondent base condition
- Complete banner hierarchy
- Comparison group
- Product receiving the marker
- Referenced comparison product or group
- Raw significance notation
- Applicable confidence legend
- Source worksheet and coordinates

Comparison letters are scoped identifiers,
not globally unique product identities.

## Significance Source Resolution

Resolve the statistical table and banner from CT.

Resolve the higher-level banner grouping from CI.

Resolve the comparison group from CH.

Resolve product identity from CL.

Resolve column comparison identifiers from JH
when present within the statistical table.

Preserve exported column flags from CF.

Resolve the applicable respondent base from RT.

Associate MK records with their corresponding
statistical response or metric.

Resolve confidence notation from the applicable
FT legend or another approved source definition.

Do not rely exclusively on physical row offsets.

## Significance Rules

TG-G001: Resolve the complete significance
record identity before transferring any marker.

TG-G002: Use the approved significance source.

TG-G003: Validate equivalent significance
records across source worksheets.

TG-G004: Do not duplicate equivalent significance
observations from multiple export worksheets.

TG-G005: Resolve comparison identifiers within
their specific statistical comparison group.

TG-G006: Do not treat comparison letters as
globally unique product identifiers.

TG-G007: Preserve the original marker case.

TG-G008: Preserve the original marker notation,
including supported nonalphabetical symbols.

TG-G009: Resolve confidence levels from the
applicable source legend.

TG-G010: Do not assume confidence notation
is identical across projects.

TG-G011: Associate each marker with the
correct response category or statistical metric.

TG-G012: Do not transfer category significance
to an aggregate net or Mean score.

TG-G013: Do not transfer significance between
different respondent base conditions.

TG-G014: Do not transfer significance between
unrelated banner or comparison groups.

TG-G015: Do not transfer significance between
independent panels without an approved
cross-panel comparison design.

TG-G016: Resolve the destination product identities
before rendering comparison notation.

TG-G017: If destination comparison letters differ
from source letters, require an unambiguous
semantic comparison mapping.

TG-G018: Preserve confidence information when
rendering approved destination notation.

TG-G019: Retain original source notation and
the resulting destination notation in audit records.

TG-G020: Distinguish a verified blank marker
from an absent marker row.

TG-G021: Distinguish suppression, unavailable
significance and unresolved significance state.

TG-G022: Preserve exported column flags and
resolve their meanings from approved definitions.

TG-G023: Do not assume the meaning of an
unrecognized column flag.

TG-G024: Do not infer significance from numerical
differences between products.

TG-G025: Do not recalculate significance without
approved statistical methodology and inputs.

TG-G026: Do not assume a significance result
is applicable after changing its denominator.

TG-G027: Require an approved destination for
each significance result intended for reporting.

TG-G028: Retain unmapped significance results
in the audit records.

TG-G029: Report stale destination markers.

TG-G030: Preserve existing destination markers
unless replacement or removal is authorized.

TG-G031: Do not clear an existing marker based
solely on an absent source marker row.

TG-G032: Do not automatically insert marker rows,
shift cells or alter template formatting.

TG-G033: Preserve source and destination coordinates
for every significance mapping.

TG-G034: Classify ambiguous, incompatible,
unsupported or conflicting marker mappings
as REVIEW_REQUIRED.

## Significance Reference Findings

The reference exports explicitly define:

- Lowercase notation or + at 90 percent.
- Uppercase notation or ++ at 95 percent.

The same comparison identifiers can occur within
different banner comparison groups.

The reference Markers worksheets contain
457 MK rows associated with Q-prefixed
question tables.

Across their overall product columns,
104 nonblank significance marker cells
were identified.

These counts establish source discovery coverage,
not destination eligibility or final reporting coverage.

Equivalent markers also appear in the Tables exports.

Marker rows may be present in a statistical table
without a nonblank marker in the overall product group.

The absence of a marker row and the absence of
a marker value must remain distinguishable.

## Destination Eligibility Policy

Numerical and significance mappings must each
pass their applicable validation independently.

A valid numerical record does not automatically
establish valid significance mapping.

A missing significance destination must not cause
the loss of its original source record.

A valid conditional statistic must retain its
actual respondent eligibility condition.

When an approved reporting convention is missing,
retain the affected mapping for review.

Do not publish unresolved results as fully accepted.

Do not alter an original template without
explicit authorization.

## Shared Validation Architecture

Use centralized base and significance
validation components across mapping types.

Keep the following responsibilities separate:

- Source record extraction
- Statistical identity resolution
- Respondent base validation
- Significance validation
- Destination eligibility determination
- Workbook population
- Audit record generation

The language model may assist with identifying
potential semantic mappings.

Deterministic validation must establish
eligibility for numerical population.

The language model must not invent respondent
bases, confidence levels or significance results.

## Required Audit Information

Retain sufficient information to reconstruct:

- Source panel and worksheet
- Source table and question identity
- Product and banner identity
- Source statistical value
- Actual respondent base and condition
- Weighting metadata when available
- Comparison group
- Original marker notation
- Confidence legend
- Destination worksheet and coordinates
- Destination notation when applicable
- Mapping and validation status
- Review reason
- Applicable rule identifier

Record unresolved mappings without inventing
a destination coordinate.

## Required Future Tests

- Decimal question identifier preservation
- Different conditional respondent bases
- Complementary and noncomplementary conditions
- Additional filters and item nonresponse
- Shared respondent bases
- Zero and missing bases
- Weighted and unweighted bases
- Conflicting cross-worksheet base records
- Conditional statistics under overall headers
- Repeated comparison identifiers
- Reordered product comparison columns
- Uppercase and lowercase markers
- Plus-sign significance notation
- Alternative confidence legends
- Unknown column flags
- Marker rows with blank product cells
- Absent marker rows
- Conflicting cross-worksheet markers
- Significance for individual categories
- Significance for aggregate nets
- Significance for Mean scores
- Missing destination marker rows
- Stale destination significance
- Unauthorized marker replacement
- Cross-banner transfer prevention
- Cross-panel transfer prevention
- Complete audit traceability

## Acceptance Boundary

This checkpoint establishes shared statistical
requirements and reference source coverage.

It does not establish executable validator,
mapping engine or workbook writer acceptance.

Project-specific reporting conventions
remain subject to approval.

## Data Protection

Commit generalized specifications and
synthetic test fixtures only.

Keep actual respondent data, client workbooks,
project-specific statistical values and audit
records in authorized local storage.
