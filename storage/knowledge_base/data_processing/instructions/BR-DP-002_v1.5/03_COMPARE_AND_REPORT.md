# 03 — Compare and return the checking file
Version: 1.5

Compare only the three Hedonics and three Just Right score types defined in 00_PROCESS_CONTROL.md. Verify the question, panel, product and subgroup before comparing.

## Comparison
- TRUE: the two numeric values match in the same units.
- FALSE: the two numeric values differ in the same units.
- REVIEW REQUIRED: missing, unreadable or uncertain score or mapping.

A blank is not zero. Convert percentage units only if their equivalence is confirmed (35% = 35 percentage points). Do not round values to hide a difference. Allow only floating-point noise (absolute tolerance 1e-8 in the common units).

## Output
1. Create a new copy of the topline. Keep its original values and layout.
2. Place the individual table values beside the corresponding topline values, aligned by question, panel and product. Label the copied values and comparison columns.
3. Use TRUE/FALSE Excel formulas. Example: if D8 is the topline and K8 is the copied score in the same units, use `=IF(AND(ISNUMBER(D8),ISNUMBER(K8)),ABS(D8-K8)<=1E-8,"REVIEW REQUIRED")`. Use a verified unit conversion in the formula when needed. Unresolved mappings receive REVIEW REQUIRED instead of a guessed value.
4. Highlight FALSE in red. Continue checking the other scores after a mismatch.
5. Add a CHECK RESULTS sheet listing each required score with question, panel, product, metric, topline and individual workbook/sheet/cell references, values, result and reason (if unresolved or different).
6. Evaluate the actual values, not just the presence of formulas. Verify that the new file opens and preserves the original data. Return the file and totals for TRUE, FALSE and REVIEW REQUIRED. Do not claim spreadsheet recalculation unless it was performed.

Final status: PASS only if every required score matches and output is verified; FAIL if any score differs; REVIEW REQUIRED if no confirmed difference but checks or output verification are incomplete (including no applicable scores confirmed); NOT EXECUTED if no checking ran. Return a verified checking file even if there are mismatches. Never change the source scores to force a match.
