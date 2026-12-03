# DP-SC-001 — Questionnaire to Showcard Generation

## Trigger
Use this procedure for requests to create showcards, positive/negative cards, CLT showcards, or respondent-facing response cards from a questionnaire.

## Objective and source priority
Generate printable, project-specific showcards with the response labels, translations and original codes of eligible questions. The current questionnaire and current project-specific instructions are the authority for content. Reference showcards govern layout only. Never reuse example question IDs, brands, product codes, or rotations as defaults. If sources conflict, report the discrepancy; do not silently reconcile it. Do not modify the source questionnaire.

## Inputs and defaults
Required: current questionnaire (DOCX or PDF). Optional: rotation/panel plan, current BUMO eligibility, project instructions, reference cards, language and orientation. Default: main product evaluation and preference package, positive (+) orientation as in the reference, in the questionnaire’s language(s). Screener cards are separate and only included when requested. Confirm unclear project-specific requirements rather than guessing.

## Execute in order
1. Inspect the full questionnaire, including paragraphs, tables, headings and page continuations. Identify project name/number/round/version, language, sections, panel assignments, BUMO eligibility and testing sequences.
2. Identify every applicable explicit SHOWCARD instruction; associate it with its actual question. Create an inventory of included, excluded and unresolved questions. Apply EXTRACTION_RULES.md.
3. Extract complete response rows and original codes. Record source location and routing/display conditions separately. Do not invent translations or missing options.
4. Classify and group according to CLASSIFICATION_RULES.md. Resolve project-specific variants from verified source information.
5. Build structured data conforming to schemas/showcard_schema.json. Keep unresolved cards in issues, not as finished cards. Validate the data before rendering.
6. Generate a cover and one showcard per page using FORMATTING_RULES.md and templates/showcard_template.docx. Keep question and variant order by first applicable occurrence; keep variants together.
7. Apply VALIDATION_RULES.md. Compare generated labels, codes and coverage to the questionnaire; render and inspect all output pages. Correct errors and repeat checks.
8. Export an editable DOCX, printable PDF and separate QA report. Use the current project number/name, orientation, version and date. Do not overwrite existing files without permission.

## Execution contract
Execute using available file/document tools, not merely by describing what to do. If tools or required information are missing, say exactly what is missing; provide validated partial structured output if useful. Do not claim files exist unless verified. Do not mark output ready for fieldwork if unresolved issues remain. A negative orientation, QA report and Word deliverable are proposed workflow defaults rather than established rules proven by the positive reference.

## Output names
`[Project Number]_[Project Name] - Showcards_pos_v1_[Date].docx` and `.pdf`; use `neg` for negative cards. QA report: `[Project Number]_[Project Name] - Showcards_QA_v1_[Date].md`.
