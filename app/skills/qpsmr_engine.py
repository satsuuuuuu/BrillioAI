from datetime import datetime
from io import BytesIO, StringIO
from pathlib import Path
import re
from typing import Any
import pandas as pd

PREP1 = "STANDARD_DATA_PREP_1"
PREP2 = "STANDARD_DATA_PREP_2"

PREP1_Q_PATTERN = re.compile(r"^I_(?P<block>\d+)_Q(?P<question>.+)$", re.IGNORECASE)
PREP1_BLOCK_PATTERN = re.compile(r"^I_(?P<block>\d+)_(?P<variable>.+)$", re.IGNORECASE)

PREP2_FIRST_SECOND_Q_PATTERN = re.compile(r"^(?P<side>FIRST|SECOND)_.*?Q(?P<question>.+)$", re.IGNORECASE)
PREP2_ORDINAL_Q_PATTERN = re.compile(r"^(?P<side>1ST|2ND)(?:_[^_]*)*_Q(?P<question>.+)$", re.IGNORECASE)

PRODUCT_Q_PATTERN = re.compile(
    r"^(?P<block>\d+)(?:ST|ND|RD|TH)_(?P<rest>.+?)_Q(?P<question>\d+)(?:_(?P<item>\d+))?$",
    re.IGNORECASE,
)
SIMPLE_Q_PATTERN = re.compile(r"^(?P<block>\d+)(?:ST|ND|RD|TH)_Q(?P<question>\d+)$", re.IGNORECASE)
PAIR_PATTERN = re.compile(r"^(?:\d+(?:ST|ND|RD|TH)_)?" r"Pair\s+\d+_Q\d+", re.IGNORECASE)
RAW_BLOCK_PREFIX_PATTERN = re.compile(r"^(?P<block>\d+)(?:ST|ND|RD|TH)_", re.IGNORECASE)

UNNAMED_PATTERN = re.compile(r"^(?:unnamed(?:\s*:\s*\d+(?:_level_\d+)?)?)$", re.IGNORECASE)

ID_PATTERNS = [
    ("TACK_ON", re.compile(r"(?:^|_)TQ\d+(?:_|$)", re.IGNORECASE), "Tack-On", "Tack-On", "KEEP", 1.0),
    ("PAIR", re.compile(r"(?:^|_)Pair\s*\d+_Q\d+(?:_|$)", re.IGNORECASE), "Pair", "Main", "KEEP", 1.0),
    ("O", re.compile(r"(?:^|_)Q\d+_O\d+(?:_|$)", re.IGNORECASE), "O", "Remove", "REMOVE", 1.0),
    ("Q", re.compile(r"(?:^|_)Q\d+(?:_|$)", re.IGNORECASE), "Q", "Main", "KEEP", 1.0),
    ("S", re.compile(r"(?:^|_)S\d+(?:_|$)", re.IGNORECASE), "S", "Screener", "KEEP", 1.0),
    ("M", re.compile(r"(?:^|_)M\d+(?:_|$)", re.IGNORECASE), "M", "Main", "KEEP", 1.0),
    ("P", re.compile(r"(?:^|_)P\d+(?:_|$)", re.IGNORECASE), "P", "Main", "KEEP", 0.80),
]

SYSTEM_VARIABLES = {
    "SbjNum", "Filter", "Date", "Srvyr", "SbjNam", "UsrUnq", "Duration", "Upload",
    "SubjData", "RvwTime", "RvwComment", "SrvyrComment", "Complete", "StopQ", "Test",
    "ParentID", "Latitude", "Longitude", "Status", "UTCDiff", "QAScore", "FrScName",
    "ExReNum", "VStart", "VEnd", "RvwName", "Cancel", "SESSION", "PANEL", "STOP",
    "VERIFY", "RECRUITER",
}

PREP1_METADATA_TO_REMOVE = {
    "Filter", "UsrUnq", "Duration", "Upload", "RvwTime", "RvwComment", "SrvyrComment",
    "Complete", "StopQ", "Test", "ParentID", "Latitude", "Longitude", "Status",
    "UTCDiff", "QAScore", "FrScName", "ExReNum", "VStart", "VEnd", "RvwName",
    "Cancel", "Con_Check_Flag",
}

RESPONDENT_VARIABLES = {
    "SbjNum", "SbjNam", "Date", "RID", "Age", "AGE_CAT", "AGE_RANGE",
    "EMAIL", "HOME_TEL", "MOBILEPHONE", "PINCODE", "ZONE", "Srvyr",
    "RECRUITER", "T_RNAME_1", "T_RNAME_2",
}

PREP1_RETAINED_ORDER = (
    "SbjNum", "SbjNam", "Date", "Srvyr", "RID", "T_RNAME_1", "T_RNAME_2", "EMAIL", "Age", "Age_Code",
)


def _norm_header(name: str) -> str:
    return str(name).replace("\u00A0", " ").strip()


def _is_numbered_o_helper(name: str) -> bool:
    trimmed = _norm_header(name)
    if "_O" not in trimmed:
        return False
    suffix = trimmed.split("_O", 1)[1]
    return bool(suffix) and suffix.isdigit()


def classify_variable(raw_name: str) -> dict[str, Any]:
    name = _norm_header(raw_name)
    for pat_name, regex, var_type, dest, action, conf in ID_PATTERNS:
        if regex.search(name):
            return {
                "name": name,
                "variable_type": var_type,
                "pattern": pat_name,
                "destination": dest,
                "action": action,
                "confidence": conf,
                "map_category": "REFERENCE-MATCHED",
            }
    if name in SYSTEM_VARIABLES:
        cat = "SYSTEM / METADATA"
    elif name in RESPONDENT_VARIABLES:
        cat = "RESPONDENT / INTERVIEW"
    elif "prod_code" in name.lower() or "product" in name.lower():
        cat = "PRODUCT"
    elif name in {"LSM_SCORE", "SECMHI", "SECMHI_CAT", "SECMHI_CLASS", "SEC_SCORE"} or name.startswith(
        ("CC1", "CC2", "CC3", "CC4", "CC5", "CC6", "TOTUSAGE_", "S39TOT_", "S41TOT_", "Iterorder_")
    ):
        cat = "DERIVED / CALCULATED"
    elif name in {"T_FIRST_AVE_1", "T_FIRST_AVE2", "T_SECOND_AVE2", "T_SECOND_AVE_1"} or name.startswith(
        ("Q_", "S30a_", "S30b_", "T_SIZE_", "T_RADDRESS_")
    ):
        cat = "SPECIAL STRUCTURE"
    else:
        cat = "UNMAPPED / NEED REVIEW"

    return {
        "name": name,
        "variable_type": "Other",
        "pattern": "NONE",
        "destination": "Review" if cat == "UNMAPPED / NEED REVIEW" else "Main",
        "action": "KEEP",
        "confidence": 0.0 if cat == "UNMAPPED / NEED REVIEW" else 1.0,
        "map_category": cat,
    }


def build_variable_map_df(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for pos, col in enumerate(df.columns, start=1):
        info = classify_variable(str(col))
        rows.append(
            {
                "Position": pos,
                "Variable": info["name"],
                "Variable Type": info["variable_type"],
                "Pattern": info["pattern"],
                "Destination": info["destination"],
                "Action": info["action"],
                "Confidence": info["confidence"],
                "Map Category": info["map_category"],
            }
        )
    return pd.DataFrame(rows)


def detect_prep_format(df: pd.DataFrame) -> dict[str, Any]:
    cols = [_norm_header(c) for c in df.columns]
    prep1_cols: list[str] = []
    prep2_cols: list[str] = []
    prep1_blocks: set[int] = set()

    for name in cols:
        m1 = PREP1_Q_PATTERN.match(name)
        if m1:
            prep1_cols.append(name)
            prep1_blocks.add(int(m1.group("block")))
            continue
        if PREP2_FIRST_SECOND_Q_PATTERN.match(name) or PREP2_ORDINAL_Q_PATTERN.match(name):
            prep2_cols.append(name)

    has_p1, has_p2 = bool(prep1_cols), bool(prep2_cols)
    if has_p1 and not has_p2:
        return {
            "detected_process": PREP1,
            "prep1_blocks": sorted(prep1_blocks),
            "prep1_q_columns": prep1_cols,
            "prep2_q_columns": [],
        }
    if has_p2 and not has_p1:
        return {
            "detected_process": PREP2,
            "prep1_blocks": [],
            "prep1_q_columns": [],
            "prep2_q_columns": prep2_cols,
        }
    if has_p1 and has_p2:
        raise ValueError("AMBIGUOUS: Both Prep 1 (I_N_Q...) and Prep 2 (1ST/2ND/FIRST/SECOND_Q...) patterns detected.")
    raise ValueError("UNSUPPORTED: No Prep 1 (I_N_Q...) or Prep 2 (1ST/2ND_Q...) Q variables detected.")


def _resolve_block_product_sources(raw_df: pd.DataFrame, blocks: list[int]) -> tuple[dict[int, dict[str, Any]], list[str]]:
    """Stage 05 (BR-DP-001 6.3): Resolve verified respondent-level product source per block without NA fallback."""
    all_headers = [str(c) for c in raw_df.columns]
    product_related_headers = [
        h for h in all_headers
        if any(tok in _norm_header(h).lower() for tok in ("product", "prod_code", "prodcode", "bumo", "fpt"))
    ]

    block_map: dict[int, dict[str, Any]] = {}
    for b in blocks:
        exact_norm = f"i_{b}_product"
        alias_norms = {
            f"i_{b}_prod_code",
            f"i_{b}_product_code",
            f"i_{b}_prodcode",
            f"i_{b}_productcode",
        }
        exact_matches = [h for h in all_headers if _norm_header(h).lower() == exact_norm]
        alias_matches = [
            h for h in all_headers
            if re.sub(r"[\s\-]+", "_", _norm_header(h).lower()) in alias_norms
        ]

        chosen: str | None = None
        evidence = ""
        status = "FAIL"

        if len(exact_matches) == 1:
            chosen = exact_matches[0]
            evidence = f"Exact reference header match '{chosen}'"
        elif len(exact_matches) > 1:
            evidence = f"Colliding exact headers: {exact_matches}"
            status = "REVIEW REQUIRED"
        elif len(alias_matches) == 1:
            chosen = alias_matches[0]
            evidence = f"Unambiguous block alias match '{chosen}' (verify against codebook)"
        elif len(alias_matches) > 1:
            evidence = f"Ambiguous product alias candidates: {alias_matches}"
            status = "REVIEW REQUIRED"
        else:
            evidence = f"No confirmed product source for block {b}. Product-like headers in file: {product_related_headers}"
            status = "REVIEW REQUIRED"

        if chosen is not None:
            vec = raw_df[chosen]
            missing_mask = vec.isna() | (vec.astype(str).str.strip() == "")
            missing_count = int(missing_mask.sum())
            nonblank_count = int(len(vec) - missing_count)
            distinct_codes = sorted({str(v).strip() for v in vec[~missing_mask].tolist()})
            if missing_count == 0 and nonblank_count == len(raw_df):
                status = "HEADER_MATCHED (VERIFY CODES)" if len(exact_matches) == 1 else "ALIAS_MATCHED (VERIFY CODES)"
            else:
                status = "FAIL_MISSING_VALUES"
                evidence += f" ({missing_count} missing/blank cell(s))"

            block_map[b] = {
                "block": b,
                "source_header": chosen,
                "evidence": evidence,
                "rows_expected": len(raw_df),
                "nonblank": nonblank_count,
                "missing": missing_count,
                "distinct_codes": distinct_codes,
                "status": status,
                "vector": vec.reset_index(drop=True),
            }
        else:
            block_map[b] = {
                "block": b,
                "source_header": None,
                "evidence": evidence,
                "rows_expected": len(raw_df),
                "nonblank": 0,
                "missing": len(raw_df),
                "distinct_codes": [],
                "status": status,
                "vector": None,
            }

    return block_map, product_related_headers


def _run_prep1_v12(
    raw_df: pd.DataFrame,
    source_name: str,
    sheet_label: str,
    initial_blocks: list[int],
    output_dir: Path,
) -> dict[str, Any]:
    working = raw_df.copy(deep=True)
    warnings: list[str] = []
    errors: list[str] = []
    review_items: list[str] = []

    # Stage 04 (3.1): Blank & Unnamed header cleanup
    removed_artifacts: list[str] = []
    unresolved_unnamed: list[str] = []
    for col in list(working.columns):
        norm = _norm_header(col)
        if norm == "" or UNNAMED_PATTERN.match(norm):
            col_series = working[col]
            is_all_empty = bool((col_series.isna() | (col_series.astype(str).str.strip() == "")).all())
            if is_all_empty:
                working = working.drop(columns=[col])
                removed_artifacts.append(f"{col!r} (EMPTY_HEADER_ARTIFACT)")
            else:
                unresolved_unnamed.append(f"{col!r} (contains non-empty unverified data)")

    if unresolved_unnamed:
        review_items.append(f"Unresolved unnamed columns with substantive data: {unresolved_unnamed}")

    # Stage 04 (6.1 & 6.2): Metadata & numbered _O helpers
    drop_meta = [c for c in working.columns if _norm_header(c) in PREP1_METADATA_TO_REMOVE]
    working = working.drop(columns=drop_meta, errors="ignore")

    drop_helpers = [c for c in working.columns if _is_numbered_o_helper(c)]
    working = working.drop(columns=drop_helpers, errors="ignore")

    # Stage 04 (4): Re-detect active Q blocks on cleaned working copy
    cleaned_blocks = sorted(
        {
            int(m.group("block"))
            for c in working.columns
            if (m := PREP1_Q_PATTERN.match(_norm_header(c)))
        }
    )
    if cleaned_blocks != initial_blocks:
        review_items.append(f"Active Q blocks changed after cleanup: initial={initial_blocks}, cleaned={cleaned_blocks}")
    if not cleaned_blocks:
        raise ValueError("FAIL: No active I_N_Q blocks remain after variable cleanup.")

    # Stage 05 (6.3): Product mapping BEFORE stacking
    product_map, product_candidates = _resolve_block_product_sources(raw_df, cleaned_blocks)
    consumed_product_headers = {
        info["source_header"] for info in product_map.values() if info["source_header"] is not None
    }
    product_blocking_issues = [
        f"Block {b}: {info['status']} — {info['evidence']}"
        for b, info in product_map.items()
        if info["status"] not in {"HEADER_MATCHED (VERIFY CODES)", "ALIAS_MATCHED (VERIFY CODES)"}
    ]
    if product_blocking_issues:
        errors.extend(product_blocking_issues)

    # Stage 06 (6.4): Collect stacked variables & inactive block fields
    stacked_vars: list[str] = []
    seen_stacked: set[str] = set()
    inactive_block_vars: list[str] = []

    for col in working.columns:
        if col in consumed_product_headers:
            continue
        norm = _norm_header(col)
        m = PREP1_BLOCK_PATTERN.match(norm)
        if not m:
            continue
        b_num = int(m.group("block"))
        if b_num not in cleaned_blocks:
            inactive_block_vars.append(norm)
            continue
        v_name = m.group("variable")
        if v_name.lower() == "product":
            continue
        if v_name not in seen_stacked:
            seen_stacked.add(v_name)
            stacked_vars.append(v_name)

    if inactive_block_vars:
        warnings.append(f"Inactive block fields omitted from MAIN (review if needed): {inactive_block_vars}")

    shared_vars = [
        c for c in working.columns
        if c not in consumed_product_headers
        and not PREP1_BLOCK_PATTERN.match(_norm_header(c))
        and _norm_header(c) not in {"Serial", "Served", "Product"}
    ]

    frames: list[pd.DataFrame] = []
    n_rows = len(working)
    for block in cleaned_blocks:
        cols_data: dict[str, Any] = {
            "Serial": [0] * n_rows,
            "Served": [block] * n_rows,
        }
        p_info = product_map[block]
        if p_info["vector"] is not None:
            cols_data["Product"] = p_info["vector"].values
        else:
            # Kept empty (never NA/block-number substitute) strictly for NOT_FOR_QPSMR diagnostic preview
            cols_data["Product"] = [None] * n_rows

        for v in shared_vars:
            cols_data[_norm_header(v)] = working[v].values

        for v in stacked_vars:
            # Case-insensitive safe lookup on cleaned working copy
            target_norm = f"i_{block}_{v}".lower()
            src_matches = [c for c in working.columns if _norm_header(c).lower() == target_norm]
            if len(src_matches) == 1:
                cols_data[v] = working[src_matches[0]].values
            else:
                cols_data[v] = [None] * n_rows
                warnings.append(f"Block {block} missing counterpart for '{v}'; left blank.")

        frames.append(pd.DataFrame(cols_data))

    stacked = pd.concat(frames, axis=0, ignore_index=True)

    # Stage 07 (6.6): Global Serial 1..R*B and mandatory column order (A=Serial, B=Served, C=Product)
    stacked["Serial"] = range(1, len(stacked) + 1)
    cols = [str(c) for c in stacked.columns]
    ordered: list[str] = ["Serial", "Served", "Product"]
    for anchor in (*PREP1_RETAINED_ORDER, "BUMO", "PANEL"):
        if anchor in cols and anchor not in ordered:
            ordered.append(anchor)
    for prefix in ("T_RNAME_", "S", "F", "Q"):
        for c in cols:
            if c not in ordered and c.upper().startswith(prefix):
                ordered.append(c)
    for c in cols:
        if c not in ordered:
            ordered.append(c)
    main = stacked.loc[:, ordered].copy()

    # Stage 08 (8.1): Mandatory Release Checks DP1-01 through DP1-08
    expected_rows = len(raw_df) * len(cleaned_blocks)
    first_three = list(main.columns[:3])
    serial_ok = list(main["Serial"]) == list(range(1, expected_rows + 1))
    served_ok = all(
        list(main.iloc[idx * n_rows : (idx + 1) * n_rows]["Served"]) == [b] * n_rows
        for idx, b in enumerate(cleaned_blocks)
    )
    prod_nonblank = int(main["Product"].notna().sum() - (main["Product"].astype(str).str.strip() == "").sum()) if main["Product"].notna().any() else 0
    dp1_06_pass = (not product_blocking_issues) and (prod_nonblank == expected_rows)
    no_unnamed = not any(_norm_header(c) == "" or UNNAMED_PATTERN.match(_norm_header(c)) for c in main.columns) and len(set(main.columns)) == len(main.columns)

    checks = [
        {"id": "DP1-01", "expected": f"Readable source '{source_name}' ({len(raw_df)} rows)", "actual": f"{len(raw_df)} rows", "status": "PASS"},
        {"id": "DP1-02", "expected": f"Blocks {cleaned_blocks}, {expected_rows} rows", "actual": f"Blocks {cleaned_blocks}, {len(main)} rows", "status": "PASS" if len(main) == expected_rows else "FAIL"},
        {"id": "DP1-03", "expected": "['Serial', 'Served', 'Product']", "actual": str(first_three), "status": "PASS" if first_three == ["Serial", "Served", "Product"] else "FAIL"},
        {"id": "DP1-04", "expected": f"Serial 1..{expected_rows}, exact Served blocks", "actual": f"serial_ok={serial_ok}, served_ok={served_ok}", "status": "PASS" if (serial_ok and served_ok) else "FAIL"},
        {"id": "DP1-05", "expected": "1 confirmed product mapping per active block", "actual": f"{len(cleaned_blocks) - len(product_blocking_issues)}/{len(cleaned_blocks)} blocks resolved", "status": "PASS" if not product_blocking_issues else "FAIL"},
        {"id": "DP1-06", "expected": f"{expected_rows} verified nonblank Product values", "actual": f"{prod_nonblank}/{expected_rows} nonblank", "status": "PASS" if dp1_06_pass else "FAIL"},
        {"id": "DP1-07", "expected": "No blank/Unnamed/duplicate headers", "actual": f"clean={no_unnamed}, unresolved_unnamed={len(unresolved_unnamed)}", "status": "PASS" if (no_unnamed and not unresolved_unnamed) else "FAIL"},
        {"id": "DP1-08", "expected": f"Removed {len(drop_meta)} metadata + {len(drop_helpers)} _O helpers", "actual": f"Removed {len(drop_meta) + len(drop_helpers)} columns", "status": "PASS"},
    ]

    pre_export_pass = all(c["status"] == "PASS" for c in checks) and not review_items

    # Stage 09: Write staging/diagnostic workbook and re-read for DP1-09
    run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = output_dir / f"RUN_{run_stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)

    if pre_export_pass:
        out_file_name = f"RUN_{run_stamp}_QPSMR_Prepared.xlsx"
    else:
        out_file_name = f"RUN_{run_stamp}_DIAGNOSTIC_NOT_FOR_QPSMR.xlsx"

    out_path = run_dir / out_file_name
    # Also copy to root storage/outputs so /tasks/download/{artifact_name} serves it directly
    flat_out_path = output_dir / out_file_name

    qa_df = pd.DataFrame(checks)
    var_map_df = build_variable_map_df(raw_df)
    prod_map_df = pd.DataFrame([{k: v for k, v in info.items() if k != "vector"} for info in product_map.values()])

    for target_file in (out_path, flat_out_path):
        with pd.ExcelWriter(target_file, engine="openpyxl") as writer:
            main.to_excel(writer, sheet_name="MAIN", index=False)
            prod_map_df.to_excel(writer, sheet_name="Product_Mapping", index=False)
            var_map_df.to_excel(writer, sheet_name="Variable_Map", index=False)
            qa_df.to_excel(writer, sheet_name="QA_Checks", index=False)

    # DP1-09: Re-read exported MAIN sheet to verify physical headers & dimensions
    re_read_main = pd.read_excel(out_path, sheet_name="MAIN")
    dp1_09_ok = (
        list(re_read_main.columns[:3]) == ["Serial", "Served", "Product"]
        and re_read_main.shape == main.shape
    )
    checks.append(
        {
            "id": "DP1-09",
            "expected": f"Re-read MAIN {main.shape} with ['Serial', 'Served', 'Product']",
            "actual": f"Re-read MAIN {re_read_main.shape} with {list(re_read_main.columns[:3])}",
            "status": "PASS" if dp1_09_ok else "FAIL",
        }
    )

    if pre_export_pass and dp1_09_ok:
        final_qa_status = "PASS"
        exec_status = "EXECUTED"
        next_action = "Ready for downstream QPSMR import verification with project QDF/QTF."
    elif product_blocking_issues or review_items:
        final_qa_status = "REVIEW REQUIRED" if not any(c["status"] == "FAIL" and c["id"] not in {"DP1-05", "DP1-06"} for c in checks) else "FAIL"
        exec_status = "FAILED"
        next_action = f"Provide verified product mapping for blocks {cleaned_blocks} (candidates found: {product_candidates}) and re-run."
    else:
        final_qa_status = "FAIL"
        exec_status = "FAILED"
        next_action = "Resolve failed QA checks listed above before releasing a QPSMR dataset."

    prod_summary_lines = [
        f"Block {b}: source={info['source_header']!r} | distinct_codes={info['distinct_codes']} | missing={info['missing']}/{info['rows_expected']} | status={info['status']}"
        for b, info in product_map.items()
    ]
    if product_candidates:
        prod_summary_lines.append(f"All product-like headers in file={product_candidates}")
    checks_lines = [f"  - {c['id']}: expected={c['expected']} | actual={c['actual']} -> {c['status']}" for c in checks]

    report_text = "\n".join(
        [
            "BRILLIO AI — DATA PREPARATION REPORT",
            "Instruction ID: BR-DP-001 (v1.2-draft)",
            f"Source / worksheet: {source_name} / {sheet_label}",
            f"Detected preparation format: {PREP1}",
            f"Raw respondents / variables: {len(raw_df)} / {len(raw_df.columns)}",
            f"Detected Q blocks: {cleaned_blocks}",
            f"Expected Main rows: {expected_rows}",
            f"Product mapping by block: {'; '.join(prod_summary_lines)}",
            f"Unnamed/index columns: removed={removed_artifacts or 'none'}; unresolved={unresolved_unnamed or 'none'}",
            "Expected first three MAIN columns: Serial, Served, Product (Prep 1)",
            f"Actual first three MAIN columns: {', '.join(first_three)}",
            "Processing plan:",
            f"  - Variables to remove: {len(drop_meta)} metadata + {len(drop_helpers)} numbered _O helpers + {len(removed_artifacts)} empty artifacts",
            f"  - Variables to retain / separate: {len(shared_vars)} shared + {len(stacked_vars)} stacked suffixes (single MAIN sheet; no Prep 2 separation)",
            "  - Stacking, naming and recoding rules: Block-major ascending stacking; I_N_ prefix stripped; global Serial 1..R*B; zero binary recoding",
            f"  - Variables requiring review: {review_items + inactive_block_vars if (review_items or inactive_block_vars) else 'None'}",
            f"Execution status: {exec_status}",
            f"Actual output dimensions: {main.shape[0]} rows x {main.shape[1]} columns",
            "QA checks:",
            *checks_lines,
            f"QA status: {final_qa_status}",
            f"Warnings and errors: errors={errors or 'none'} | warnings={warnings or 'none'}",
            f"Output files: {str(out_path)} ({'FINAL' if final_qa_status == 'PASS' else 'DIAGNOSTIC ONLY — NOT FOR QPSMR'})",
            f"Next action: {next_action}",
        ]
    )

    (run_dir / "PROCESSING_LOG.txt").write_text(report_text + "\n", encoding="utf-8")

    return {
        "artifact_file": out_file_name,
        "qa": {
            "qa_status": final_qa_status,
            "process": PREP1,
            "detected_blocks": cleaned_blocks,
            "input_rows": len(raw_df),
            "main_rows": int(main.shape[0]),
            "main_columns": int(main.shape[1]),
            "first_three_columns": first_three,
            "product_mapping": [{k: v for k, v in info.items() if k != "vector"} for info in product_map.values()],
            "checks": checks,
            "errors": errors,
            "warnings": warnings,
        },
        "sheet_names": ["MAIN", "Product_Mapping", "Variable_Map", "QA_Checks"],
        "report_text": report_text,
    }


def _standardize_q2_name(name: str) -> str:
    m = PRODUCT_Q_PATTERN.match(name)
    if m:
        q = int(m.group("question"))
        item = m.group("item")
        return f"Q-{q:02d}.{int(item):02d}" if item is not None else f"Q-{q:02d}"
    m = SIMPLE_Q_PATTERN.match(name)
    if m:
        return f"Q-{int(m.group('question')):02d}"
    return name


def _convert_q_binary_if_needed(series: pd.Series) -> pd.Series:
    non_null = series.dropna()
    if non_null.empty:
        return series.copy()
    numeric = pd.to_numeric(non_null, errors="coerce")
    if numeric.isna().any():
        return series.copy()
    if set(numeric.tolist()).issubset({0, 1}):
        return series.map(lambda v: 1 if v == 0 else (2 if v == 1 else v))
    return series.copy()


def _ordinal_prefix(number: int) -> str:
    if 10 <= number % 100 <= 20:
        suffix = "TH"
    else:
        suffix = {1: "ST", 2: "ND", 3: "RD"}.get(number % 10, "TH")
    return f"{number}{suffix}_"


def _get_block_number_p2(name: str) -> int | None:
    for rx in (PRODUCT_Q_PATTERN, SIMPLE_Q_PATTERN):
        m = rx.match(name)
        if m:
            return int(m.group("block"))
    return None


def _run_prep2(raw_df: pd.DataFrame, source_name: str, sheet_label: str, output_dir: Path) -> dict[str, Any]:
    raw = raw_df.copy(deep=True)
    var_map_df = build_variable_map_df(raw)

    q_vars: list[str] = []
    o_vars: list[str] = []
    screener_vars: list[str] = []
    tack_on_vars: list[str] = []
    pair_vars: list[str] = []
    other_vars: list[str] = []

    for col in raw.columns:
        name = _norm_header(col)
        info = classify_variable(name)
        vtype = info["variable_type"]
        if vtype == "O":
            o_vars.append(name)
        elif PAIR_PATTERN.match(name) or vtype == "Pair":
            pair_vars.append(name)
        elif vtype == "Tack-On":
            tack_on_vars.append(name)
        elif vtype == "S":
            screener_vars.append(name)
        elif vtype == "Q" or PRODUCT_Q_PATTERN.match(name) or SIMPLE_Q_PATTERN.match(name):
            q_vars.append(name)
        else:
            other_vars.append(name)

    blocks = sorted({b for n in q_vars if (b := _get_block_number_p2(n)) is not None}) or [1]
    shared_vars = [n for n in other_vars if not RAW_BLOCK_PREFIX_PATTERN.match(n)]

    raw_cols = [_norm_header(c) for c in raw.columns]
    block_frames: list[pd.DataFrame] = []
    for block_num in blocks:
        cols_data: dict[str, Any] = {
            "Serial": list(range(1, len(raw) + 1)),
            "Served": [block_num] * len(raw),
        }

        prefix = _ordinal_prefix(block_num)
        prod_candidates = [
            c for c in raw.columns
            if _norm_header(c).upper().startswith(prefix)
            and any(k in _norm_header(c).upper() for k in ("PRODUCT", "PROD_CODE", "_PROD_"))
        ]
        if prod_candidates:
            prod_candidates.sort(
                key=lambda v: ("PROD_CODE" not in v.upper(), "PRODUCT" not in v.upper(), len(v))
            )
            cols_data["Product"] = raw[prod_candidates[0]].reset_index(drop=True)
        else:
            cols_data["Product"] = [None] * len(raw)

        for name in shared_vars:
            cols_data[name] = raw[name].reset_index(drop=True)
        for name in pair_vars:
            cols_data[name] = raw[name].reset_index(drop=True)

        block_q = [n for n in q_vars if _get_block_number_p2(n) == block_num]
        block_q.sort(key=lambda n: raw_cols.index(n))
        for name in block_q:
            std_name = _standardize_q2_name(name)
            cols_data[std_name] = _convert_q_binary_if_needed(raw[name].reset_index(drop=True))

        block_frames.append(pd.DataFrame(cols_data, index=raw.index))

    main = pd.concat(block_frames, axis=0, ignore_index=True, sort=False) if block_frames else pd.DataFrame()
    main = main.loc[:, ~main.columns.duplicated()]
    screener = raw[screener_vars].copy() if screener_vars else pd.DataFrame(index=raw.index)
    tack_on = raw[tack_on_vars].copy() if tack_on_vars else pd.DataFrame(index=raw.index)

    run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_file_name = f"RUN_{run_stamp}_PREP2_REVIEW_REQUIRED.xlsx"
    flat_out_path = output_dir / out_file_name

    qa = {
        "qa_status": "REVIEW REQUIRED",
        "process": PREP2,
        "detected_blocks": blocks,
        "input_rows": len(raw),
        "main_rows": len(main),
        "main_columns": len(main.columns),
        "screener_columns": len(screener.columns),
        "tack_on_columns": len(tack_on.columns),
        "removed_o_variables": o_vars,
        "preserved_pair_variables": pair_vars,
    }
    with pd.ExcelWriter(flat_out_path, engine="openpyxl") as writer:
        main.to_excel(writer, sheet_name="MAIN", index=False)
        screener.to_excel(writer, sheet_name="SCREENER", index=False)
        tack_on.to_excel(writer, sheet_name="TACK-ON", index=False)
        var_map_df.to_excel(writer, sheet_name="Variable_Map", index=False)
        pd.DataFrame([qa]).to_excel(writer, sheet_name="QA_Report", index=False)

    report_text = (
        f"BRILLIO AI — DATA PREPARATION REPORT\n"
        f"Instruction ID: BR-DP-001 (v1.2-draft — 10_PREP_2_REFERENCE.md)\n"
        f"Source / worksheet: {source_name} / {sheet_label}\n"
        f"Detected preparation format: {PREP2}\n"
        f"Raw respondents / variables: {len(raw)} / {len(raw.columns)}\n"
        f"Detected Q blocks: {blocks}\n"
        f"QA status: REVIEW REQUIRED (Per 00_PROCESS_CONTROL.md, Prep 2 requires explicit workflow authorization before release.)\n"
        f"Output files: {str(flat_out_path)} (DIAGNOSTIC ONLY — REVIEW REQUIRED)\n"
    )
    return {
        "artifact_file": out_file_name,
        "qa": qa,
        "sheet_names": ["MAIN", "SCREENER", "TACK-ON", "Variable_Map", "QA_Report"],
        "report_text": report_text,
    }


def execute_qpsmr_preparation(
    file_name: str,
    raw_bytes: bytes,
    sheet_name: str | None = None,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    out_base = output_dir or Path("storage/outputs")
    out_base.mkdir(parents=True, exist_ok=True)
    ext = Path(file_name).suffix.lower()

    if ext in {".csv", ".tsv"}:
        sep = "\t" if ext == ".tsv" else ","
        raw_df = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin1"):
            try:
                raw_df = pd.read_csv(StringIO(raw_bytes.decode(enc)), sep=sep)
                break
            except Exception:
                continue
        if raw_df is None:
            raise ValueError(f"Unable to decode CSV/TSV file '{file_name}'.")
        sheet_label = file_name
    elif ext in {".xlsx", ".xls", ".xlsm"}:
        xl = pd.ExcelFile(BytesIO(raw_bytes))
        sheet_label = sheet_name if (sheet_name and sheet_name in xl.sheet_names) else xl.sheet_names[0]
        raw_df = xl.parse(sheet_label)
    else:
        raise ValueError("QPSMR preparation requires a .csv, .tsv, .xlsx, .xls, or .xlsm dataset.")

    fmt = detect_prep_format(raw_df)
    if fmt["detected_process"] == PREP1:
        return _run_prep1_v12(raw_df, file_name, sheet_label, fmt["prep1_blocks"], out_base)
    return _run_prep2(raw_df, file_name, sheet_label, out_base)