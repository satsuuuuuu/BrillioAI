from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any

import openpyxl
import pymupdf
from docx import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.services.ollama_client import generate_chat_with_usage


def _add_usage(totals: dict[str, Any], u: dict[str, Any] | None) -> None:
    if not u:
        return
    totals["prompt_tokens"] = int(totals.get("prompt_tokens", 0)) + int(u.get("prompt_tokens", 0))
    totals["completion_tokens"] = int(totals.get("completion_tokens", 0)) + int(u.get("completion_tokens", 0))
    totals["total_tokens"] = int(totals.get("total_tokens", 0)) + int(u.get("total_tokens", 0))
    totals["duration_ms"] = round(float(totals.get("duration_ms", 0.0)) + float(u.get("duration_ms", 0.0)), 1)


def estimate_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / 4))


def _split_text_with_overlap(
    text: str,
    max_chars: int = 5200,
    overlap_chars: int = 200,
) -> list[str]:
    clean = text.strip()
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]

    parts: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + max_chars)
        parts.append(clean[start:end])
        if end == len(clean):
            break
        start = max(0, end - overlap_chars)
    return parts


def _docx_table_to_markdown(table: Table) -> str:
    lines: list[str] = []
    for row_idx, row in enumerate(table.rows):
        cells = [" ".join(cell.text.split()) for cell in row.cells]
        if not any(cells):
            continue
        lines.append(" | ".join(c if c else "-" for c in cells))
    return "\n".join(lines)


def _count_docx_page_breaks(el: Any) -> int:
    breaks = 0
    for node in el.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "lastRenderedPageBreak":
            breaks += 1
        elif tag == "br":
            br_type = next((v for k, v in node.attrib.items() if k.endswith("type")), "")
            if br_type == "page":
                breaks += 1
        elif tag == "sectPr":
            breaks += 1
    return breaks


def _extract_docx_units(file_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    doc = DocxDocument(str(file_path))
    units: list[dict[str, Any]] = []
    block_idx = 0
    para_count = 0
    table_count = 0
    current_page = 1

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            p = Paragraph(child, doc)
            txt = p.text.strip()
            if txt:
                para_count += 1
                block_idx += 1
                units.append({
                    "locator": f"docx:page_{current_page}:block_{block_idx}:p_{para_count}",
                    "page": current_page,
                    "kind": "paragraph",
                    "style": p.style.name if p.style else "",
                    "text": txt,
                })
            current_page += _count_docx_page_breaks(child)
        elif isinstance(child, CT_Tbl):
            t = Table(child, doc)
            md_tbl = _docx_table_to_markdown(t)
            if md_tbl.strip():
                table_count += 1
                block_idx += 1
                units.append({
                    "locator": f"docx:page_{current_page}:block_{block_idx}:t_{table_count}",
                    "page": current_page,
                    "kind": "table",
                    "style": "Table",
                    "text": md_tbl,
                })
            current_page += _count_docx_page_breaks(child)

    stats = {
        "file_name": file_path.name,
        "file_type": "docx",
        "estimated_pages": current_page,
        "non_empty_paragraphs": para_count,
        "tables": table_count,
        "total_units": len(units),
    }
    return units, stats


def _extract_xlsx_units(file_path: Path, rows_per_batch: int = 50) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    wb_val = openpyxl.load_workbook(str(file_path), data_only=True)
    wb_f = openpyxl.load_workbook(str(file_path), data_only=False)

    units: list[dict[str, Any]] = []
    total_non_empty_rows = 0
    sheet_summaries: list[dict[str, Any]] = []

    for sheet_name in wb_val.sheetnames:
        ws_val = wb_val[sheet_name]
        ws_f = wb_f[sheet_name]

        merged_lookup: dict[tuple[int, int], Any] = {}
        for m_range in ws_val.merged_cells.ranges:
            val = ws_val.cell(m_range.min_row, m_range.min_col).value
            if val is None:
                val = ws_f.cell(m_range.min_row, m_range.min_col).value
            for r in range(m_range.min_row, m_range.max_row + 1):
                for c in range(m_range.min_col, m_range.max_col + 1):
                    merged_lookup[(r, c)] = val

        non_empty_rows: list[dict[str, Any]] = []
        for r_idx in range(1, ws_val.max_row + 1):
            row_dict: dict[str, Any] = {}
            for c_idx in range(1, ws_val.max_column + 1):
                if (r_idx, c_idx) in merged_lookup:
                    v = merged_lookup[(r_idx, c_idx)]
                else:
                    v = ws_val.cell(r_idx, c_idx).value
                    if v is None:
                        v = ws_f.cell(r_idx, c_idx).value
                if v is not None and str(v).strip() != "":
                    row_dict[f"col_{c_idx}"] = v
            if row_dict:
                non_empty_rows.append({"row": r_idx, "cells": row_dict})

        total_non_empty_rows += len(non_empty_rows)
        sheet_summaries.append({
            "sheet": sheet_name,
            "non_empty_rows": len(non_empty_rows),
        })

        for start_i in range(0, len(non_empty_rows), rows_per_batch):
            batch = non_empty_rows[start_i : start_i + rows_per_batch]
            r_start = batch[0]["row"]
            r_end = batch[-1]["row"]
            units.append({
                "locator": f"xlsx:{sheet_name}:rows_{r_start}-{r_end}",
                "kind": "xlsx_rows",
                "sheet": sheet_name,
                "row_count": len(batch),
                "text": json.dumps(batch, ensure_ascii=False, default=str),
            })

    stats = {
        "file_name": file_path.name,
        "file_type": "xlsx",
        "total_sheets": len(wb_val.sheetnames),
        "sheet_names": wb_val.sheetnames,
        "sheets": sheet_summaries,
        "total_non_empty_rows": total_non_empty_rows,
        "total_units": len(units),
    }
    return units, stats


def _extract_pdf_units(file_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    doc = pymupdf.open(str(file_path))
    units: list[dict[str, Any]] = []
    low_text_pages: list[int] = []

    for idx in range(len(doc)):
        page_num = idx + 1
        page_text = (doc[idx].get_text("text") or "").strip()
        if len(page_text) < 25:
            low_text_pages.append(page_num)
        units.append({
            "locator": f"pdf:page_{page_num}",
            "kind": "pdf_page",
            "page": page_num,
            "text": page_text if page_text else "[LOW_OR_EMPTY_PAGE_TEXT]",
        })

    stats = {
        "file_name": file_path.name,
        "file_type": "pdf",
        "total_pages": len(doc),
        "low_text_pages": low_text_pages,
        "total_units": len(units),
    }
    return units, stats


def build_document_manifest(
    file_path: str | Path,
    max_chunk_chars: int = 5200,
    rows_per_batch: int = 50,
    pack_small_units: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")

    ext = path.suffix.lower()
    if ext == ".docx":
        units, stats = _extract_docx_units(path)
    elif ext in {".xlsx", ".xlsm"}:
        units, stats = _extract_xlsx_units(path, rows_per_batch=rows_per_batch)
    elif ext == ".pdf":
        units, stats = _extract_pdf_units(path)
    else:
        raise ValueError(f"Plan 1 currently supports .docx, .xlsx/.xlsm, and .pdf (got '{ext}')")

    atomic_pieces: list[dict[str, Any]] = []
    for unit in units:
        parts = _split_text_with_overlap(unit["text"], max_chars=max_chunk_chars)
        for part_num, part_text in enumerate(parts, start=1):
            piece_id = f"{unit['locator']}:c{part_num}"
            atomic_pieces.append({
                "piece_id": piece_id,
                "locator": unit["locator"],
                "page": unit.get("page"),
                "kind": unit["kind"],
                "text": part_text,
            })

    manifest: list[dict[str, Any]] = []
    if not pack_small_units:
        for idx, piece in enumerate(atomic_pieces, start=1):
            manifest.append({
                "chunk_id": f"chunk_{idx:04d}",
                "file_name": path.name,
                "locators": [piece["locator"]],
                "piece_ids": [piece["piece_id"]],
                "est_tokens": estimate_tokens(piece["text"]),
                "content": f"[{piece['piece_id']}]\n{piece['text']}",
            })
    else:
        buf_lines: list[str] = []
        buf_locators: list[str] = []
        buf_pieces: list[str] = []
        buf_chars = 0
        batch_num = 0

        for piece in atomic_pieces:
            formatted = f"[{piece['piece_id']}]\n{piece['text']}"
            add_len = len(formatted) + (2 if buf_lines else 0)
            if buf_lines and (buf_chars + add_len > max_chunk_chars):
                batch_num += 1
                joined = "\n\n".join(buf_lines)
                manifest.append({
                    "chunk_id": f"batch_{batch_num:04d}",
                    "file_name": path.name,
                    "locators": buf_locators,
                    "piece_ids": buf_pieces,
                    "est_tokens": estimate_tokens(joined),
                    "content": joined,
                })
                buf_lines = [formatted]
                buf_locators = [piece["locator"]]
                buf_pieces = [piece["piece_id"]]
                buf_chars = len(formatted)
            else:
                buf_lines.append(formatted)
                buf_locators.append(piece["locator"])
                buf_pieces.append(piece["piece_id"])
                buf_chars += add_len

        if buf_lines:
            batch_num += 1
            joined = "\n\n".join(buf_lines)
            manifest.append({
                "chunk_id": f"batch_{batch_num:04d}",
                "file_name": path.name,
                "locators": buf_locators,
                "piece_ids": buf_pieces,
                "est_tokens": estimate_tokens(joined),
                "content": joined,
            })

    stats["atomic_pieces"] = len(atomic_pieces)
    stats["manifest_chunks"] = len(manifest)
    return manifest, stats



MAP_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["chunk_id", "items", "unmapped"],
    "additionalProperties": False,
    "properties": {
        "chunk_id": {"type": "string"},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["locator", "summary"],
                "additionalProperties": False,
                "properties": {
                    "locator": {"type": "string"},
                    "kind": {"type": "string"},
                    "code_or_id": {"type": "string"},
                    "summary": {"type": "string"},
                },
            },
        },
        "unmapped": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
}


def _parse_json_lenient(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        if start != -1:
            cleaned = cleaned[start:]
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
        return {"items": parsed, "unmapped": []}
    except json.JSONDecodeError:
        repaired = cleaned
        # Strip trailing incomplete object inside an array if output hit token limit
        repaired = re.sub(r",\s*\{[^{}]*$", "", repaired)
        repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
        # Insert missing colons after keys
        repaired = re.sub(
            r'("[^"\r\n]+")\s+(?=["{\[\d\-]|true\b|false\b|null\b)',
            r"\1: ",
            repaired,
        )
        # Insert missing commas between adjacent objects/elements
        repaired = re.sub(r"\}\s*\{", "}, {", repaired)
        repaired = re.sub(r"\]\s*\[", "], [", repaired)
        repaired = re.sub(r'("\s*)\n(\s*")', r'\1,\n\2', repaired)
        repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
        if repaired.count('"') % 2 == 1:
            repaired += '"'
        open_braces = repaired.count("{") - repaired.count("}")
        open_brackets = repaired.count("[") - repaired.count("]")
        if open_brackets > 0:
            repaired += "]" * open_brackets
        if open_braces > 0:
            repaired += "}" * open_braces
        parsed = json.loads(repaired)
        if isinstance(parsed, dict):
            return parsed
        return {"items": parsed, "unmapped": []}


async def iter_zero_skip_map_pass(
    file_path: str | Path,
    extraction_goal: str = "Extract all facts, questions, codes, identifiers, and structured table entries accurately.",
    max_chunk_chars: int = 5200,
    rows_per_batch: int = 50,
    max_chunks: int | None = None,
    map_model: str | None = None,
    rescue_model: str | None = None,
    table_model: str | None = None,
):
    active_map_model = map_model or os.getenv("OLLAMA_MAP_MODEL", "qwen2.5:3b")
    active_rescue_model = rescue_model or os.getenv("OLLAMA_RESCUE_MODEL") or os.getenv("OLLAMA_CHAT_MODEL", "brillio-ai")
    active_table_model = table_model or os.getenv("OLLAMA_TABLE_MODEL") or active_map_model
    enable_table_pass = os.getenv("ZERO_SKIP_ENABLE_TABLE_PASS", "1").strip().lower() not in {"0", "false", "no"}
    map_num_predict = int(os.getenv("ZERO_SKIP_MAP_NUM_PREDICT", "192"))
    map_num_ctx = int(os.getenv("ZERO_SKIP_MAP_NUM_CTX", "2816"))
    effective_max_chars = int(os.getenv("ZERO_SKIP_MAX_CHUNK_CHARS", str(max_chunk_chars)))
    map_num_gpu = int(os.getenv("OLLAMA_MAP_NUM_GPU", "-1"))
    rescue_unmapped_threshold = int(os.getenv("ZERO_SKIP_RESCUE_UNMAPPED_THRESHOLD", "30"))

    manifest, parse_stats = build_document_manifest(
        file_path=file_path,
        max_chunk_chars=effective_max_chars,
        rows_per_batch=rows_per_batch,
        pack_small_units=True,
    )

    target_manifest = manifest[:max_chunks] if max_chunks is not None else manifest
    mapped_chunks: list[dict[str, Any]] = []
    review_flags: list[dict[str, Any]] = []
    rescue_conversations: list[dict[str, Any]] = []
    totals: dict[str, Any] = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "duration_ms": 0.0,
    }
    total_batches = len(target_manifest)

    system_msg = (
        "You are a fast, zero-skip primary reader for Brillio AI Companion. "
        "Return ONLY valid JSON with keys 'chunk_id', 'items', and 'unmapped'. "
        "For each item: "
        "1) 'locator' MUST match an exact locator in the chunk verbatim (never invent ':cN' or cell suffixes). "
        "2) 'kind' must be one of: question, code, option, table, rule, header, note. "
        "3) 'code_or_id' should capture explicit question/variable IDs (e.g., S1-S16, Q1-Q46, P1, VF1-VF5, SEC codes) or project/panel codes when present, else ''. "
        "4) 'summary' must be <=10 words and state what the piece/table contains (never claim a non-empty table is empty; do not treat 'ASK ALL [SA/MA]' alone as a question ID). "
        "5) Put a locator in 'unmapped' ONLY if its text is completely blank or corrupted."
    )

    for idx, chunk in enumerate(target_manifest, start=1):
        user_msg = (
            f"Goal: {extraction_goal}\n"
            f"Chunk ID: {chunk['chunk_id']}\n"
            f"Locators: {', '.join(chunk['locators'][:8])}\n"
            f"Content:\n{chunk['content']}"
        )

        parsed: dict[str, Any] | None = None
        primary_error: str | None = None
        last_usage: dict[str, Any] = {}
        raw_resp = ""

        try:
            call_out = await generate_chat_with_usage(
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg},
                ],
                temperature=0.0,
                response_format="json",
                model_override=active_map_model,
                num_ctx=map_num_ctx,
                num_predict=map_num_predict,
                num_gpu_override=map_num_gpu,
            )
            raw_resp = call_out.get("content", "")
            last_usage = call_out.get("usage") or {}
            _add_usage(totals, last_usage)
            parsed = _parse_json_lenient(raw_resp)
        except Exception as exc:
            primary_error = str(exc)

        raw_items = parsed.get("items") if isinstance(parsed, dict) and isinstance(parsed.get("items"), list) else []
        known_locs = list(dict.fromkeys(chunk.get("locators") or []))
        known_set = set(known_locs)
        chunk_has_text = bool((chunk.get("content") or "").strip())

        sanitized_items: list[dict[str, Any]] = []
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            loc_val = str(it.get("locator") or "").strip()
            base_loc = re.sub(r":c\d+$", "", loc_val)
            if loc_val not in known_set and base_loc in known_set:
                loc_val = base_loc
            elif not loc_val and known_locs:
                loc_val = known_locs[0]
            it_copy = dict(it)
            it_copy["locator"] = loc_val
            sanitized_items.append(it_copy)

        if isinstance(parsed, dict):
            parsed["items"] = sanitized_items

        table_locs = [
            loc for loc in known_locs
            if ":t_" in loc
        ]
        table_items_count = 0
        if enable_table_pass and table_locs and active_table_model and primary_error is None:
            table_blocks = [
                blk for blk in (chunk.get("content") or "").split("\n\n")
                if any(tloc in blk for tloc in table_locs)
            ]
            if table_blocks:
                t_sys = (
                    "You are the dedicated table reader for Brillio AI Companion. "
                    "Inspect ONLY the table blocks and extract codes, options, quotas, panel/SEC rules, routing/termination conditions, and row/column labels. "
                    "Return ONLY valid JSON: "
                    '{"chunk_id": "...", "items": [{"locator": "...", "kind": "table", "code_or_id": "...", "summary": "..."}], "unmapped": []}. '
                    "Never invent placeholder study or system IDs."
                )
                t_usr = (
                    f"Goal: {extraction_goal}\n"
                    f"Chunk ID: {chunk['chunk_id']}\n"
                    f"Table Locators: {', '.join(table_locs[:12])}\n"
                    f"Tables:\n" + ("\n\n".join(table_blocks))[:3600]
                )
                try:
                    t_out = await generate_chat_with_usage(
                        messages=[
                            {"role": "system", "content": t_sys},
                            {"role": "user", "content": t_usr},
                        ],
                        temperature=0.0,
                        response_format="json",
                        model_override=active_table_model,
                        num_ctx=max(map_num_ctx, 3072),
                        num_predict=256,
                        num_gpu_override=map_num_gpu,
                    )
                    t_usage = t_out.get("usage") or {}
                    _add_usage(totals, t_usage)
                    t_parsed = _parse_json_lenient(t_out.get("content", ""))
                    t_raw_items = t_parsed.get("items") if isinstance(t_parsed, dict) and isinstance(t_parsed.get("items"), list) else []
                    existing_keys = {
                        (str(x.get("locator", "")), str(x.get("code_or_id", "")), str(x.get("summary", "")).strip().lower())
                        for x in sanitized_items if isinstance(x, dict)
                    }
                    for tit in t_raw_items:
                        if not isinstance(tit, dict):
                            continue
                        tloc = str(tit.get("locator") or "").strip()
                        tbase = re.sub(r":c\d+$", "", tloc)
                        if tloc not in known_set and tbase in known_set:
                            tloc = tbase
                        elif not tloc and table_locs:
                            tloc = table_locs[0]
                        entry = {
                            "locator": tloc,
                            "kind": "table",
                            "code_or_id": str(tit.get("code_or_id") or "").strip(),
                            "summary": str(tit.get("summary") or tit.get("text") or "").strip(),
                            "source_pass": "table_ai",
                        }
                        dedup_key = (entry["locator"], entry["code_or_id"], entry["summary"].lower())
                        if entry["summary"] and dedup_key not in existing_keys:
                            existing_keys.add(dedup_key)
                            sanitized_items.append(entry)
                            table_items_count += 1
                    if isinstance(parsed, dict):
                        parsed["items"] = sanitized_items
                        parsed["table_pass_model"] = active_table_model
                        parsed["table_items_added"] = table_items_count
                except Exception:
                    pass

        raw_unmapped = parsed.get("unmapped") if isinstance(parsed, dict) and isinstance(parsed.get("unmapped"), list) else []
        unmapped_list = []
        for u_loc in raw_unmapped:
            u_str = str(u_loc or "").strip()
            u_base = re.sub(r":c\d+$", "", u_str)
            resolved = u_base if (u_str not in known_set and u_base in known_set) else u_str
            # Only retain as unmapped if the chunk itself has no usable text or no items were extracted
            if not chunk_has_text or not sanitized_items:
                if resolved and resolved not in unmapped_list:
                    unmapped_list.append(resolved)
        if isinstance(parsed, dict):
            parsed["unmapped"] = unmapped_list
        needs_rescue = (primary_error is not None) or (len(unmapped_list) > rescue_unmapped_threshold)

        if needs_rescue and active_rescue_model and active_rescue_model != active_map_model:
            trigger_reason = primary_error or f"High UNMAPPED count ({len(unmapped_list)} > {rescue_unmapped_threshold})"
            yield {
                "type": "batch_rescue",
                "batch_index": idx,
                "total_batches": total_batches,
                "chunk_id": chunk["chunk_id"],
                "primary_model": active_map_model,
                "rescue_model": active_rescue_model,
                "reason": trigger_reason,
            }

            rescue_sys = (
                "You are the helper/rescue reader for Brillio AI Companion when the primary extractor hits an error or heavy UNMAPPED items. "
                "Re-read the chunk carefully, resolve as many items as grounded in the text, and output compact valid JSON only: "
                '{"chunk_id": "...", "items": [...], "unmapped": [...]}'
            )
            rescue_usr = (
                f"Primary model ({active_map_model}) issue on {chunk['chunk_id']}: {trigger_reason}\n"
                f"Primary draft snippet: {raw_resp[:400]}\n"
                f"Goal: {extraction_goal}\n"
                f"Content:\n{chunk['content']}"
            )
            try:
                r_out = await generate_chat_with_usage(
                    messages=[
                        {"role": "system", "content": rescue_sys},
                        {"role": "user", "content": rescue_usr},
                    ],
                    temperature=0.0,
                    response_format="json",
                    model_override=active_rescue_model,
                    num_ctx=3072,
                    num_predict=640,
                )
                r_raw = r_out.get("content", "")
                r_usage = r_out.get("usage") or {}
                _add_usage(totals, r_usage)
                r_parsed = _parse_json_lenient(r_raw)
                r_unmapped = r_parsed.get("unmapped") if isinstance(r_parsed.get("unmapped"), list) else []

                conv_record = {
                    "chunk_id": chunk["chunk_id"],
                    "primary_model": active_map_model,
                    "helper_model": active_rescue_model,
                    "error_trigger": trigger_reason,
                    "primary_reply_preview": raw_resp[:220],
                    "helper_reply_preview": r_raw[:220],
                    "rescued": True,
                    "unmapped_before": len(unmapped_list),
                    "unmapped_after": len(r_unmapped),
                    "usage": r_usage,
                }
                rescue_conversations.append(conv_record)
                parsed = r_parsed
                unmapped_list = r_unmapped
                primary_error = None
                last_usage = r_usage

                yield {
                    "type": "batch_rescued",
                    "batch_index": idx,
                    "total_batches": total_batches,
                    "chunk_id": chunk["chunk_id"],
                    "helper_model": active_rescue_model,
                    "unmapped_after": len(unmapped_list),
                    "usage": r_usage,
                    "conversation": conv_record,
                }
            except Exception as r_exc:
                conv_record = {
                    "chunk_id": chunk["chunk_id"],
                    "primary_model": active_map_model,
                    "helper_model": active_rescue_model,
                    "error_trigger": trigger_reason,
                    "primary_reply_preview": raw_resp[:220],
                    "helper_error": str(r_exc),
                    "rescued": False,
                }
                rescue_conversations.append(conv_record)
                if primary_error is None:
                    primary_error = f"Rescue failed ({active_rescue_model}): {r_exc}"

        if primary_error is not None:
            err_flag = {
                "chunk_id": chunk["chunk_id"],
                "locators": chunk["locators"],
                "reason": f"Chunk processing error: {primary_error}",
                "unmapped": [],
            }
            review_flags.append(err_flag)
            yield {
                "type": "batch_error",
                "batch_index": idx,
                "total_batches": total_batches,
                "chunk_id": chunk["chunk_id"],
                "error": primary_error,
                "review_flag": err_flag,
            }
            continue

        flag_entry: dict[str, Any] | None = None
        if unmapped_list:
            flag_entry = {
                "chunk_id": chunk["chunk_id"],
                "locators": chunk["locators"],
                "reason": "Model reported UNMAPPED items",
                "unmapped": unmapped_list,
            }
            review_flags.append(flag_entry)

        mapped_entry = {
            "chunk_id": chunk["chunk_id"],
            "locators": chunk["locators"],
            "piece_ids": chunk["piece_ids"],
            "est_tokens": chunk["est_tokens"],
            "model": active_map_model,
            "usage": last_usage,
            "extracted": parsed,
        }
        mapped_chunks.append(mapped_entry)
        yield {
            "type": "batch_done",
            "batch_index": idx,
            "total_batches": total_batches,
            "chunk_id": chunk["chunk_id"],
            "locators": chunk["locators"],
            "est_tokens": chunk["est_tokens"],
            "unmapped_count": len(unmapped_list),
            "usage": last_usage,
            "mapped_chunk": mapped_entry,
            "review_flag": flag_entry,
        }

    expected_pieces = [pid for c in target_manifest for pid in c["piece_ids"]]
    covered_pieces = [pid for m in mapped_chunks for pid in m["piece_ids"]] + [
        pid for f in review_flags for c in target_manifest if c["chunk_id"] == f["chunk_id"] for pid in c["piece_ids"]
    ]
    missing_pieces = sorted(set(expected_pieces) - set(covered_pieces))

    coverage = {
        "parse_stats": parse_stats,
        "map_model": active_map_model,
        "rescue_model": active_rescue_model,
        "planned_batches": total_batches,
        "total_manifest_batches": len(manifest),
        "expected_pieces": len(expected_pieces),
        "covered_pieces": len(set(covered_pieces)),
        "missing_pieces": missing_pieces,
        "flagged_batches_count": len(review_flags),
        "rescued_batches_count": len(rescue_conversations),
        "zero_skip_complete": len(missing_pieces) == 0,
        "token_consumption": totals,
    }

    yield {
        "type": "complete",
        "result": {
            "coverage": coverage,
            "mapped_chunks": mapped_chunks,
            "review_flags": review_flags,
            "rescue_conversations": rescue_conversations,
        },
    }


async def run_zero_skip_map_pass(
    file_path: str | Path,
    extraction_goal: str = "Extract all facts, questions, codes, identifiers, and structured table entries accurately.",
    max_chunk_chars: int = 5200,
    rows_per_batch: int = 50,
    max_chunks: int | None = None,
    map_model: str | None = None,
    rescue_model: str | None = None,
) -> dict[str, Any]:
    final_res: dict[str, Any] = {"coverage": {}, "mapped_chunks": [], "review_flags": [], "rescue_conversations": []}
    async for ev in iter_zero_skip_map_pass(
        file_path=file_path,
        extraction_goal=extraction_goal,
        max_chunk_chars=max_chunk_chars,
        rows_per_batch=rows_per_batch,
        max_chunks=max_chunks,
        map_model=map_model,
        rescue_model=rescue_model,
    ):
        if ev.get("type") == "complete":
            final_res = ev.get("result") or final_res
    return final_res


async def run_zero_skip_reduce_pass(
    map_result: dict[str, Any],
    synthesis_goal: str = "Synthesize all extracted records accurately and list any UNMAPPED / REVIEW REQUIRED items.",
    reduce_model: str | None = None,
) -> dict[str, Any]:
    active_reduce_model = reduce_model or os.getenv("OLLAMA_CHAT_MODEL", "brillio-ai")
    mapped_chunks = map_result.get("mapped_chunks", [])
    review_flags = map_result.get("review_flags", [])
    rescue_conversations = map_result.get("rescue_conversations", [])
    coverage = dict(map_result.get("coverage") or {})
    totals = dict(coverage.get("token_consumption") or {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "duration_ms": 0.0,
    })

    compact_payload = {
        "coverage_summary": {
            "file_name": coverage.get("parse_stats", {}).get("file_name"),
            "planned_batches": coverage.get("planned_batches"),
            "total_manifest_batches": coverage.get("total_manifest_batches"),
            "expected_pieces": coverage.get("expected_pieces"),
            "covered_pieces": coverage.get("covered_pieces"),
            "missing_pieces": coverage.get("missing_pieces", []),
            "zero_skip_complete": coverage.get("zero_skip_complete"),
        },
        "mapped_chunks": [
            {
                "chunk_id": m["chunk_id"],
                "locators": m["locators"][:4],
                "extracted": {
                    "items": [
                        {
                            "locator": it.get("locator", ""),
                            "kind": it.get("kind", ""),
                            "code_or_id": str(it.get("code_or_id", ""))[:32],
                            "summary": str(it.get("summary", ""))[:64],
                        }
                        for it in ((m.get("extracted") or {}).get("items") or [])[:10]
                        if isinstance(it, dict)
                    ],
                    "unmapped": ((m.get("extracted") or {}).get("unmapped") or []),
                },
            }
            for m in mapped_chunks
        ],
        "review_flags": review_flags,
    }

    system_msg = (
        "You are a deterministic document synthesis & audit reducer for Brillio AI Companion. "
        "Combine extracted chunk JSON strictly from the provided map outputs. "
        "Never claim a chunk or table with extracted items is empty or missing; only list items in 'review_required' "
        "when explicitly present in 'review_flags' or 'unmapped'. "
        "Return valid JSON only with keys: "
        '{"executive_summary": "...", "consolidated_items": [...], "review_required": [...]}'
    )

    def _build_reduce_user_msg(limit_chars: int) -> str:
        serialized = json.dumps(compact_payload, ensure_ascii=False, default=str)
        if len(serialized) > limit_chars:
            serialized = serialized[:limit_chars] + "...}"
        return f"Synthesis goal: {synthesis_goal}\nMap & Coverage Data:\n{serialized}"

    try:
        r_call = await generate_chat_with_usage(
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": _build_reduce_user_msg(9000)},
            ],
            temperature=0.0,
            response_format="json",
            model_override=active_reduce_model,
            num_ctx=4096,
            num_predict=1024,
        )
    except RuntimeError as exc:
        if "context length" in str(exc).lower() or "400" in str(exc):
            r_call = await generate_chat_with_usage(
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": _build_reduce_user_msg(4500)},
                ],
                temperature=0.0,
                response_format="json",
                model_override=active_reduce_model,
                num_ctx=4096,
                num_predict=768,
            )
        else:
            raise
    reduced_raw = r_call.get("content", "")
    _add_usage(totals, r_call.get("usage"))
    coverage["token_consumption"] = totals

    try:
        reduced_json = _parse_json_lenient(reduced_raw)
    except Exception:
        reduced_json = {"raw_output": reduced_raw}

    return {
        "reduce_model": active_reduce_model,
        "coverage": coverage,
        "reduced": reduced_json,
        "review_flags": review_flags,
        "rescue_conversations": rescue_conversations,
        "token_consumption": totals,
    }


async def run_zero_skip_on_bytes(
    file_name: str,
    raw_bytes: bytes,
    extraction_goal: str = "Extract all facts, questions, codes, identifiers, numbers, and table records accurately.",
    synthesis_goal: str = "Consolidate extracted findings across all chunks and report any UNMAPPED / REVIEW REQUIRED items.",
    max_chunk_chars: int = 5200,
    rows_per_batch: int = 50,
    max_chunks: int | None = None,
    map_model: str | None = None,
    reduce_model: str | None = None,
    rescue_model: str | None = None,
) -> dict[str, Any]:
    tmp_dir = Path("storage/workspace/.zero_skip_tmp")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file_name).name
    tmp_path = tmp_dir / safe_name
    tmp_path.write_bytes(raw_bytes)
    try:
        map_res = await run_zero_skip_map_pass(
            file_path=tmp_path,
            extraction_goal=extraction_goal,
            max_chunk_chars=max_chunk_chars,
            rows_per_batch=rows_per_batch,
            max_chunks=max_chunks,
            map_model=map_model,
            rescue_model=rescue_model,
        )
        reduce_res = await run_zero_skip_reduce_pass(
            map_result=map_res,
            synthesis_goal=synthesis_goal,
            reduce_model=reduce_model,
        )
        reduce_res["file_name"] = safe_name
        reduce_res["mapped_chunks_count"] = len(map_res.get("mapped_chunks", []))
        return reduce_res
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
