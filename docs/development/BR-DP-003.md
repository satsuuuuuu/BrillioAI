# BR-DP-003 - Topline Generation

## Development Objective

Extend Brillio AI Companion with a deterministic
processing skill that consolidates individual QPSMR
panel tables into standardized topline summary templates.

## Development Arrangement

This feature is being developed collaboratively in the
shared BrillioAI repository.

BrillioAI-Alternative is a local development clone,
not a separate application or product.

## Accepted Foundation

- TG-00.1: Repository data protection.
- Security baseline commit: a5b7277.
- Both developers synchronized.
- Dedicated local Python 3.12 environment.
- All 41 pinned dependencies installed.
- Dependency integrity check passed.
- Existing regression test passed.
- PostgreSQL and Ollama connectivity verified.

## Processing Architecture

- Python and openpyxl for deterministic processing.
- Template-driven variable and statistical mapping.
- Cell-level source traceability.
- Preservation of workbook formatting and formulas.
- No fabricated or estimated missing values.
- Explicit review status for unresolved mappings.
- Integration with existing BR-DP-002 checking.

## Development Milestones

- [x] TG-00.1 Repository protection
- [x] TG-00.2A Python environment setup
- [x] TG-00.2B Runtime availability verification
- [x] TG-00.3 Feature branch establishment
- [x] TG-01 Reference analysis (design baseline)
  - [x] TG-01.1 Template specification
  - [x] TG-01.2 Panel table analysis
  - [x] TG-01.3 Hedonics mapping
  - [x] TG-01.4 Just Right mapping specification
    - [x] Numerical source analysis
    - [x] Approve exception handling policy RA-001
  - [x] TG-01.5 Preference mapping
  - [x] TG-01.6 Overall Liking mapping
  - [x] TG-01.7 Purchase Intention mapping specification
    - [x] Numerical source analysis
    - [x] Approve exception handling policies RA-002 and RA-003
  - [x] TG-01.8 Conditional bases and significance
  - [x] TG-01.9 Generalized specification
  - [x] TG-01.10 Reference-design acceptance
- [x] TG-02 Processing instructions (development baseline)
  - [x] TG-02.1 Skill identity and trigger instructions
  - [x] TG-02.2 Operational processing procedure
  - [x] TG-02.3 Input, output and authorization contracts
  - [x] TG-02.4 LLM behavior and exception handling
  - [x] TG-02.5 Instruction routing compatibility review
  - [x] TG-02.6 Draft instruction documentation acceptance
  - Live activation deferred to TG-09.
- [x] TG-03 Panel table parser
  - [x] TG-03.1 Canonical data contracts
  - [x] TG-03.2 Workbook input validation
  - [x] TG-03.3 QPSMR table boundary discovery
  - [x] TG-03.4 Question, panel and product identification
  - [x] TG-03.5 Multi-level banner extraction
  - [x] TG-03.6 Respondent base extraction
  - [x] TG-03.7 Numerical statistical extraction
  - [x] TG-03.8 Significance extraction
  - [x] TG-03.9 Canonical record deduplication
  - [x] TG-03.10 Synthetic fixture and reference testing
  - [x] TG-03.11 Parser acceptance and version control
- [x] TG-04 Topline template parser
  - [x] TG-04.1 Canonical destination data contracts
  - [x] TG-04.2 Template workbook inspection
  - [x] TG-04.3 Worksheet and section identification
  - [x] TG-04.4 Question and variable identification
  - [x] TG-04.5 Panel and product header extraction
  - [x] TG-04.6 Metric and response label extraction
  - [x] TG-04.7 Destination cell identification
  - [x] TG-04.8 Existing values and formula protection
  - [x] TG-04.9 Significance and formatting inventory
  - [x] TG-04.10 Integrated template parser and reference testing
  - [x] TG-04.11 Template parser acceptance
- [x] TG-05 Variable mapping engine
  - [x] TG-05.1 Canonical mapping contracts and acceptance requirements
  - [x] TG-05.2 Source identifier hardening and catalog indexing
  - [x] TG-05.3 Project, panel and product equivalence
  - [x] TG-05.4 Banner, condition and respondent base matching
  - [x] TG-05.5 Hedonics metric and scale mapping
  - [x] TG-05.6 Just Right response group mapping
  - [x] TG-05.7 Preference, Overall Liking and Purchase Intention mapping
  - [x] TG-05.8 Numerical unit and precision resolution
  - [x] TG-05.9 Significance and comparison mapping
  - [x] TG-05.10 Conflict, ambiguity and omission reconciliation
  - [x] TG-05.11 Integrated mapping engine and reference testing
  - [x] TG-05.12 Formal mapping engine acceptance
- [ ] TG-06 Excel population engine
  - [x] TG-06.1 Population contracts and execution policies
  - [x] TG-06.2 Statistical equivalence and approval resolution
  - [x] TG-06.3 Fingerprint-bound execution authorization
  - [x] TG-06.4 Population planning and dry-run preview
  - [x] TG-06.5 Controlled numerical cell population
  - [x] TG-06.6 Existing values and formula protection
  - [x] TG-06.7 Significance marker population
  - [x] TG-06.8 Output isolation and transactional file handling
    - Windows acceptance: 1075 tests passed, 1 platform-specific
      symbolic-link test skipped, 0 failures. Reference validation PASS.
      Windows reparse-point coverage requires further verification
      before production activation.
  - [x] TG-06.9 Cell-level population audit trail
  - [x] TG-06.10 Integrated population engine and reference testing
    - Version 2 functional and storage acceptance PASS.
    - Windows regression: 1117 passed, 1 platform-specific
      symbolic-link test skipped, 0 failures.
    - Reference manifest size reduction: 92.86 percent.
    - Exact evidence reconstruction: PASS across all modes.
    - Average original audit duration: 20.347 seconds.
    - Average integrated audit duration: 22.443 seconds.
    - Processing duration reduction target not achieved.
  - [ ] TG-06.10A Population performance profiling and optimization
  - [ ] TG-06.11 Formal population engine acceptance
- [ ] TG-07 Formatting preservation
- [ ] TG-08 Quality assurance
- [ ] TG-09 Application integration
- [ ] TG-10 Acceptance testing
  - [ ] Resolve applicable project-specific reporting decisions
  - [ ] Establish independently approved reference topline
  - [ ] Validate complete generated workbook against approved reference
  - [ ] Verify all required statistical and integrity checks
- [ ] TG-11 Stable release

## Deferred Integration Requirements

- Verify database isolation and ownership.
- Verify exact Ollama model tags.
- Validate embedding dimensions.
- Review knowledge base ingestion authorization.
- Validate application startup.
- Review historical repository data exposure.

## Development Rules

- Test each component before committing.
- Commit and push every accepted milestone.
- Use synthetic or explicitly approved test data.
- Never commit credentials or confidential research files.
- Preserve existing processing capabilities.
- Coordinate integration with the original developer.
- Do not merge incomplete features into main.
