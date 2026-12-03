# BR-DP-003 - Routing and Integration Acceptance

Version: 1.0-draft
Checkpoint: TG-02
Status: Development only. Not activated.

## Objective

Establish routing compatibility requirements
before integrating BR-DP-003 into the existing
Brillio AI Companion application.

## Current Architecture Findings

The existing task executor uses recursive
instruction discovery under the data processing
knowledge base.

BR-DP-002 instruction discovery and explanation
routing use broad topline-related cues.

The existing reconciliation engine is referenced
from two execution paths.

Some execution messages identify an older
instruction version than the tracked SOP package.

These findings establish integration risks,
not confirmed runtime failures.

## Integration Requirements

RT-001: Resolve instruction packages using
explicit skill identity and supported version.

RT-002: Prevent instruction loading across
unrelated skill packages.

RT-003: Distinguish topline generation from
existing topline reconciliation.

RT-004: Preserve BR-DP-001 data preparation
routing and execution behavior.

RT-005: Preserve BR-DP-002 reconciliation
routing and execution behavior.

RT-006: Distinguish explanation requests
from execution requests.

RT-007: Require clarification or a controlled
review outcome for ambiguous or conflicting
operation requests.

RT-008: Apply equivalent routing and authorization
behavior to streaming and non-streaming execution.

RT-009: Report the actual instruction version
loaded for the selected skill.

RT-010: Prevent execution of inactive or
unavailable capabilities.

Do not substitute reconciliation for unavailable
topline generation.

RT-011: Enforce deterministic authorization
controls independently of language model output.

RT-012: Pass applicable routing, integration
and existing application regression tests
before activation.

## Routing Acceptance Cases

Generation request:
Route to BR-DP-003.

Topline comparison or TRUE/FALSE checking:
Route to BR-DP-002.

Raw data preparation or product stacking:
Route to BR-DP-001.

Explanation-only request:
Explain the identified skill without execution.

Ambiguous topline request:
Resolve the intended operation before execution.

Conflicting skill identities:
Do not silently select a processing capability.

BR-DP-003 VALIDATE_ONLY request:
Validate generation eligibility without
invoking BR-DP-002 as a substitute.

Missing required inputs:
Return the applicable input requirements.

Unavailable generation capability:
Report that generation is not available.

Unauthorized refresh:
Return the required authorization decision.

Workbook-embedded instructions:
Treat them as untrusted input data.

## Activation Gate

Keep the BR-DP-003 operational instructions
outside the live knowledge base until TG-09.

Before activation:

- Complete deterministic engine development.
- Resolve instruction package discovery.
- Implement explicit skill routing.
- Validate both execution paths.
- Verify authorization enforcement.
- Verify output artifact isolation.
- Run BR-DP-001 and BR-DP-002 regression tests.
- Coordinate integration with the other developer.

## Acceptance Boundary

TG-02 establishes the draft operational
instructions and integration requirements.

It does not establish runtime routing,
knowledge ingestion or executable generation
acceptance.

All runtime integration requirements remain
pending until TG-09.
