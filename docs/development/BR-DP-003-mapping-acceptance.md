# BR-DP-003 - Mapping Engine Acceptance

## 1. Acceptance baseline

- Milestone: TG-05.12
- Branch: feature/br-dp-003-topline-generation
- Implementation baseline: 3f7b92ddf18a
- Acceptance date: 2026-12-04
- Technical acceptance: PASS
- Statistical reporting readiness: REVIEW_REQUIRED
- Production activation: Not authorized

Acceptance results are based on the submitted Windows
regression and five-cycle reference validation logs.

## 2. Accepted implementation scope

- Canonical mapping contracts.
- Source identifier hardening and catalog indexing.
- Project, panel and product identity assessment.
- Banner, condition and respondent base assessment.
- Hedonics metric and scale candidate retrieval.
- Just Right response group candidate retrieval.
- Preference, Overall Liking and Purchase Intention mapping.
- Numerical unit and precision assessment.
- Significance and comparison assessment.
- Conflict, ambiguity and omission reconciliation.
- Integrated mapping and shared population optimization.
- Repeated technical acceptance validation.

Public execution interfaces:

- app.skills.topline_generation.mapping_engine.map_workbooks
- app.skills.topline_generation.mapping_engine.map_parsed

## 3. Regression and implementation integrity

| Criterion | Result |
|---|---|
| Tracked prerequisite files | 76/76 PASS |
| Unit tests | 593/593 PASS |
| Integration tests | 237/237 PASS |
| Total automated tests | 830/830 PASS |
| Unit test duration | 21.830 seconds |
| Integration test duration | 19.046 seconds |
| Dependency integrity | PASS |
| Initial and final working tree | Clean |

## 4. Reference mapping inventory

| Inventory | Count |
|---|---:|
| Canonical source records | 132213 |
| Physical destinations | 1738 |
| Numerical destinations | 1050 |
| Significance destinations | 688 |
| Physical candidate references | 21840 |
| Numerical candidate occurrences | 14496 |
| Significance candidate occurrences | 12192 |
| MATCHED | 0 |
| AMBIGUOUS | 1365 |
| UNMATCHED | 373 |
| CONFLICT | 0 |
| Omitted response records | 192 |
| Absent template marker positions | 74 |
| Present marker occurrences without slots | 50 |
| Authorized writes | 0 |

Reference counts are acceptance expectations, not
hardcoded production limits or required match counts.

Unapproved reference claims were used to exercise candidate
retrieval. They do not establish statistical equivalence.

## 5. Extended reference acceptance

Five consecutive full workbook-to-mapping executions
completed in one process.

| Evidence verification | Per cycle | Five cycles |
|---|---:|---:|
| Processing stages | 10 | 50 |
| Source numeric checks | 85845 | 429225 |
| Source marker checks | 29632 | 148160 |
| Candidate marker checks | 15680 | 78400 |
| Candidate numeric checks | 14496 | 72480 |
| Omission checks | 192 | 960 |
| Template cell snapshots | 1738 | 8690 |
| Template existing numbers | 294 | 1470 |
| Template style associations | 1738 | 8690 |
| Template existing markers | 9 | 45 |
| Template numeric coverage | 294 | 1470 |
| Template package parts | 18 | 90 |
| Total evidence checks | 149936 | 749680 |
| Evidence mismatches | 0 | 0 |

Repeated checks are verification occurrences, not
additional unique statistical records.

- Decision repeatability: PASS.
- Retained-evidence repeatability: PASS.
- Final workbook fingerprints: PASS.
- Tracked-object release: PASS.
- Unauthorized writes: 0.

Decision digest:

d15d19489cb761fa0805c4614457aff17cd3c7fbe1c50ee9e4dd7dfcb2422a31

Retained evidence digest:

dd4c6f08a2f062837d7be849814a5064dd20ff1bd0b583ab0399114f48a20248

## 6. Performance observations

| Run | Full mapping seconds | With audit and digest seconds |
|---|---:|---:|
| 1 | 22.956 | 53.457 |
| 2 | 23.700 | 53.733 |
| 3 | 23.919 | 54.681 |
| 4 | 23.258 | 53.129 |
| 5 | 23.636 | 55.400 |

Average full workbook mapping: 23.494 seconds.
Average complete validation cycle: 54.080 seconds.

TG-05.11 previously demonstrated full evidence equivalence
between the original and integrated mapping paths.

Observed mapping durations were 16.407 versus 6.300 seconds,
representing a 61.6 percent duration reduction in that
single comparison.

These observations are not sustained controlled benchmarks.

## 7. Memory observations

| Run | Loaded MiB | Released MiB | Lifetime peak MiB |
|---|---:|---:|---:|
| Initial | - | 49.57 | 81.44 |
| Claim preparation | - | 319.01 | 393.04 |
| 1 | 718.91 | 348.85 | 750.91 |
| 2 | 718.19 | 359.91 | 750.91 |
| 3 | 719.57 | 363.91 | 751.57 |
| 4 | 718.31 | 367.48 | 751.57 |
| 5 | 719.56 | 373.79 | 751.57 |

Validator-reported released RSS increase from Run 1
to Run 5: 24.93 MiB.

Excess tracked objects: none detected across 23 types.

Python allocation tracing was disabled. The observations
include validator, auditing and digest overhead.

Released process memory continued increasing over the
five cycles. No memory plateau or absence of leaks
has been established.

Extended allocation profiling, sustained execution,
resource limits and concurrent workload testing remain
outstanding for TG-09.

## 8. Outstanding statistical requirements

- Authenticated project and product equivalence decisions.
- Resolution of conflicting project title evidence.
- Explicit banner and respondent population definitions.
- Weighting and respondent eligibility metadata.
- Association of 144 unresolved matrix base positions.
- Approved hedonic and JAR scale and net definitions.
- Shared Preference respondent population equivalence.
- Numerical storage unit and precision approvals.
- Missing Purchase Intention category reporting decision.
- Review of absent significance destination positions.
- Authenticated significance comparison identities.
- Explicit existing-value and marker replacement approval.

Technical acceptance does not establish that all
TG-M reporting acceptance requirements are satisfied.

## 9. Population and release boundaries

TG-06 must establish verified statistical mapping and
fingerprint-bound authorization before permitting a
statistical value to be written.

A candidate preview, user-supplied equivalence claim,
or structurally complete mapping contract is not itself
sufficient authorization.

The default execution mode remains VALIDATE_ONLY.

The population engine must not select ambiguous candidates,
populate unresolved destinations, discard unapproved
omissions or alter original research workbooks.

Actual Excel round-trip precision and formatting preservation
remain subject to TG-06 and TG-07 validation.

Independent completed-topline reporting acceptance remains
assigned to TG-10.

The existing BR-DP-001 and BR-DP-002 behavior must be preserved.
The new generation skill remains inactive in production.

## 10. Acceptance decision

TG-05.1 through TG-05.12 are accepted within the
supported technical candidate-mapping scope.

Statistical reporting readiness remains REVIEW_REQUIRED.

TG-06 development may begin, but this acceptance does not
authorize workbook population, production activation or
merging the incomplete BR-DP-003 feature into main.
