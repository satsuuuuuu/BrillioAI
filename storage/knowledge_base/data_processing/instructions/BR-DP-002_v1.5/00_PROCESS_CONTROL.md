# BR-DP-002 — Topline checking
Version: 1.5

## Task
Check the consolidated topline against the individual panel tables. The topline tells you which questions and scores to check. The individual panel tables supply the corresponding values.

## What to compare
Only compare these six types of scores:

| Question type | Score in topline and individual table |
|---|---|
| Hedonics (liking) | Top Box Score (TB) |
| Hedonics (liking) | Top 2 Box Score (T2B) |
| Hedonics (liking) | Mean Score |
| Just Right (JAR) | Much/Somewhat too strong (4-5) |
| Just Right (JAR) | Just Right (3) |
| Just Right (JAR) | Much/Somewhat too weak (1-2) |

Skip other question types and statistics. Do not compare bases, counts, individual rating categories or significance letters. Use them only as context if needed to identify the correct score.

## Follow this procedure
1. Open the topline and the individual panel workbooks. Start with the topline, not the panel files.
2. Find all Hedonics and Just Right questions and their score cells in the topline. Check all relevant sheets, panels and products unless the user asks for a narrower scope.
3. For each score, find the individual workbook for the same panel. Find the same question (Q number and wording/attribute), actual product code and applicable subgroup or base. Match labels, not row positions or equal-looking numbers.
4. In a QPSMR workbook, `Tables` or `Contents` may list table names and locations. Search the complete list. Follow the relevant table reference into the sheet containing the scores, such as `Percents`. Use the actual workbook structure; do not assume fixed cell addresses.
5. Copy the corresponding existing score from the individual table. Do not calculate replacement scores from individual rating categories. Compare the same statistic in the same units. Equal = TRUE; different = FALSE; missing or uncertain = REVIEW REQUIRED. A real zero is not a blank.
6. In a new copy of the topline, place the individual scores beside their corresponding topline values and add TRUE/FALSE comparison formulas. Leave the original workbooks unchanged. Report mismatches and unresolved scores. See 03_COMPARE_AND_REPORT.md for output details.

## Important
A preview is not the full workbook. If a question is not visible in the first few rows, search the remaining rows and relevant sheets before deciding that it is missing. If you cannot access the full workbook, say that the check could not be completed. Never invent data or claim a comparison was performed without reading the values.

## Result
PASS only if all required scores were checked, all match, and the output was verified. Report FAIL for any confirmed mismatch, REVIEW REQUIRED for unresolved checks without a confirmed mismatch, or NOT EXECUTED if no checking was performed. Return the checking file even if mismatches exist, when it can be created.
