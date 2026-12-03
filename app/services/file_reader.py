from io import BytesIO, StringIO
from pathlib import Path
from typing import Any
import openpyxl
import pandas as pd
from docx import Document as DocxDocument

SUPPORTED_EXTENSIONS = {
    ".csv", ".tsv", ".xlsx", ".xlsm", ".xls",
    ".py", ".sql", ".js", ".ts", ".json", ".md", ".txt", ".docx",
}


def _read_delimited_bytes(raw_bytes: bytes, default_sep: str = ",") -> tuple[pd.DataFrame, str, str]:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin1"):
        try:
            text_data = raw_bytes.decode(enc)
            df = pd.read_csv(StringIO(text_data), sep=default_sep)
            return df, enc, default_sep
        except Exception:
            continue
    raise ValueError("Unable to decode delimited file.")


def _extract_clean_excel_sheet(raw_bytes: bytes, sheet_name: str | int | None = None) -> tuple[pd.DataFrame, list[str]]:
    wb_val = openpyxl.load_workbook(BytesIO(raw_bytes), data_only=True)
    wb_f = openpyxl.load_workbook(BytesIO(raw_bytes), data_only=False)
    sheets = wb_val.sheetnames

    if isinstance(sheet_name, int):
        target_name = sheets[sheet_name]
    elif isinstance(sheet_name, str) and sheet_name in sheets:
        target_name = sheet_name
    else:
        target_name = sheets[0]

    ws_val = wb_val[target_name]
    ws_f = wb_f[target_name]

    # Build merged-cell lookup so merged cells do not become empty/NaN
    merged_lookup: dict[tuple[int, int], Any] = {}
    for m_range in ws_val.merged_cells.ranges:
        top_val = ws_val.cell(m_range.min_row, m_range.min_col).value
        if top_val is None:
            top_val = ws_f.cell(m_range.min_row, m_range.min_col).value
        for r in range(m_range.min_row, m_range.max_row + 1):
            for c in range(m_range.min_col, m_range.max_col + 1):
                merged_lookup[(r, c)] = top_val

    grid: list[list[Any]] = []
    for r_idx in range(1, ws_val.max_row + 1):
        row_vals: list[Any] = []
        for c_idx in range(1, ws_val.max_column + 1):
            if (r_idx, c_idx) in merged_lookup:
                val = merged_lookup[(r_idx, c_idx)]
            else:
                val = ws_val.cell(r_idx, c_idx).value
                if val is None:
                    f_val = ws_f.cell(r_idx, c_idx).value
                    if f_val is not None:
                        val = f_val
            row_vals.append(val)
        if any(v is not None and str(v).strip() != "" for v in row_vals):
            grid.append(row_vals)

    if not grid:
        return pd.DataFrame(), sheets

    # Detect the real header row (row with highest non-empty string density among top 15 rows)
    best_header_idx = 0
    best_score = -1
    for idx, row in enumerate(grid[:15]):
        non_empty = [v for v in row if v is not None and str(v).strip() != ""]
        str_cells = [v for v in non_empty if isinstance(v, str)]
        score = len(non_empty) * 2 + len(str_cells)
        if score > best_score:
            best_score = score
            best_header_idx = idx

    raw_headers = grid[best_header_idx]
    seen: dict[str, int] = {}
    clean_headers: list[str] = []
    for i, h in enumerate(raw_headers):
        base = str(h).strip() if h is not None and str(h).strip() != "" else f"Column_{i + 1}"
        if base in seen:
            seen[base] += 1
            clean_headers.append(f"{base}_{seen[base]}")
        else:
            seen[base] = 1
            clean_headers.append(base)

    data_rows = grid[best_header_idx + 1 :]
    df = pd.DataFrame(data_rows, columns=clean_headers)
    df = df.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
    return df, sheets


def inspect_uploaded_file(
    file_name: str,
    raw_bytes: bytes,
    sheet_name: str | None = None,
) -> dict[str, Any]:
    ext = Path(file_name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file extension '{ext}'.")

    if ext in {".csv", ".tsv", ".xlsx", ".xlsm", ".xls"}:
        if ext in {".csv", ".tsv"}:
            df, _, _ = _read_delimited_bytes(raw_bytes, "\t" if ext == ".tsv" else ",")
            sheets = [file_name]
        else:
            df, sheets = _extract_clean_excel_sheet(raw_bytes, sheet_name=sheet_name)

        missing_counts = {
            str(col): int(df[col].isna().sum() + (df[col].astype(str).str.strip() == "").sum())
            for col in df.columns
        }
        return {
            "file_name": file_name,
            "kind": "spreadsheet",
            "sheets": sheets,
            "table_summary": {
                "rows": int(df.shape[0]),
                "columns": int(df.shape[1]),
                "column_names": [str(c) for c in df.columns],
                "missing_per_column": missing_counts,
                "sample_rows": df.head(15).fillna("").astype(str).to_dict(orient="records"),
            },
        }

    if ext == ".docx":
        doc = DocxDocument(BytesIO(raw_bytes))
        full_text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    else:
        full_text = raw_bytes.decode("utf-8", errors="replace")

    return {
        "file_name": file_name,
        "kind": "text",
        "char_count": len(full_text),
        "preview": full_text[:12000],
    }


def format_inspection_for_llm(inspection: dict[str, Any]) -> str:
    if inspection.get("kind") == "spreadsheet":
        ts = inspection["table_summary"]
        return (
            f"File: {inspection['file_name']} | Sheets: {inspection.get('sheets')} | "
            f"Rows: {ts['rows']} | Columns: {ts['columns']}\n"
            f"Columns: {ts['column_names']}\n"
            f"Missing Cells Per Column: {ts.get('missing_per_column', {})}\n"
            f"Sample Rows (up to 15): {ts['sample_rows']}"
        )
    return f"File: {inspection['file_name']}\nContent:\n{inspection.get('preview', '')}"