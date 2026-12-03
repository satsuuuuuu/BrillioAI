# Data Pipeline & Quality Reference (External Notes)

## Data Validation & Silent Failure Checks
- Verify assumptions about incoming files, schemas, and expected values before processing.
- Check row counts, missing/null fields, unexpected category values, and numeric ranges.
- Treat "silent failures" (no crash, but wrong or incomplete output) as failures that require review.
- Separate valid outputs from failed/flagged records so bad data does not silently reach final deliverables.

## Pipeline & File Handling Hygiene
- Make processing steps repeatable and idempotent so re-runs do not duplicate or corrupt outputs.
- Treat manually edited spreadsheets and files as high-risk inputs; validate structure and key totals explicitly.
- Keep clear logs, step summaries, and runbooks/notes so issues can be traced and re-run cleanly.
