# BR-DP-003 - Topline Generation Trigger

Version: 1.0-draft
Status: Development only. Not activated.

## Skill Identity

BR-DP-003: Topline Generation

Generate a standardized topline workbook from
QPSMR individual panel tables and an approved
topline template.

## Standard User Prompt

Generate a consolidated topline using the attached
topline template and individual QPSMR panel tables.

## Recognized Intent

Recognize requests to:

- Generate a topline.
- Populate a topline template.
- Consolidate individual panel tables into a topline.
- Fill statistical values in a topline template.
- Refresh an existing topline from approved panel exports.
- Run BR-DP-003.

These examples are intent cues, not sufficient
authorization to perform workbook modifications.

## Routing Boundary

Use BR-DP-002 when the user requests reconciliation,
comparison or TRUE/FALSE checking of existing
topline values against individual panel tables.

Use BR-DP-003 when the user requests generation
or population of a topline.

Do not route requests using the word topline alone.

If the requested operation is ambiguous,
establish the intended operation before execution.

If the user requests an explanation only,
explain the procedure without executing it.

## Activation Boundary

These instructions describe a capability under
development.

Do not claim execution until the deterministic
generation engine is implemented and activated.

Do not substitute BR-DP-002 reconciliation
for unavailable BR-DP-003 generation.
