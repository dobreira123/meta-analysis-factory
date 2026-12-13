import argparse
import concurrent.futures
import csv
import json
import os
import re
import urllib.request
import fitz  # PyMuPDF


def load_dotenv(env_paths):
    cfg = {}
    for p in env_paths:
        if p and os.path.exists(p):
            with open(p, "r", encoding="utf-8-sig") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def extract_pdf_text_with_pages(pdf_path: str, max_chars: int = 42000) -> str:
    doc = fitz.open(pdf_path)
    chunks = []
    total = 0
    for i, page in enumerate(doc, 1):
        txt = page.get_text("text") or ""
        # Stop appending after References section if already past page 5 and references dominates
        if i > 5 and re.search(r"(?m)^\s*References\s*$", txt):
            # Keep only text before References on this page
            txt = re.split(r"(?m)^\s*References\s*$", txt)[0]
            if txt.strip():
                chunks.append(f"\n=== PAGE {i} ===\n{txt.strip()}")
            break
        block = f"\n=== PAGE {i} ===\n{txt.strip()}"
        if total + len(block) > max_chars:
            chunks.append(block[: max(0, max_chars - total)])
            break
        chunks.append(block)
        total += len(block)
    doc.close()
    return "\n".join(chunks)


def peterson_brown_convert(beta: float) -> tuple[float, str]:
    """Peterson & Brown (2005): r = beta + 0.05 * lambda for beta in [-0.5, 0.5]."""
    lam = 1.0 if beta >= 0 else 0.0
    if -0.5 <= beta <= 0.5:
        r = round(beta + 0.05 * lam, 4)
        return r, "beta_converted"
    # Outside [-0.5, 0.5]: compute clamped estimate but flag for manual check
    r = round(max(min(beta + 0.05 * lam, 0.99), -0.99), 4)
    return r, "beta_out_of_range_NEEDS_REVIEW"


def call_llm_extract(base_url: str, api_key: str, model: str, filename: str, pdf_text: str, allow_beta: bool, constructs: str = "") -> dict:
    url = base_url.rstrip("/") + "/chat/completions"
    beta_rule = (
        "Priority for effect size: (1) correlation_r from Correlation Matrix; "
        "(2) fornell_larcker_r from Fornell-Larcker Discriminant Validity table (off-diagonal values ONLY, never diagonal AVE square roots); "
        "(3) ONLY if neither (1) nor (2) exists for that pair, extract standardized path coefficient beta and mark value_type='beta'."
        if allow_beta
        else "Extract ONLY correlation_r or fornell_larcker_r (off-diagonal). Do NOT extract beta; if only beta exists, mark value_type='NEEDS_REVIEW'."
    )

    if constructs:
        target_block = (
            "Extract quantitative meta-analysis data from the paper text.\n"
            "Standard constructs (CODE=definition): " + constructs + "\n"
            "Extract EVERY pairwise effect among these standard constructs that the paper reports "
            "(for MASEM we need the full correlation matrix among them, not only structural paths). "
            "Write path as 'A <-> B' for correlations and 'A -> B' for structural betas. "
            "Map each original construct name to the closest standard code; if a construct does not fit any code, do NOT extract it. "
            "Also report outcome_type: 'CI' if the dependent variable is continuance/continued-use intention, "
            "'BI' if behavioral/use/adoption intention, 'BOTH' or 'OTHER'.\n"
        )
        extra_schema = '  "outcome_type": "CI | BI | BOTH | OTHER",\n'
    else:
        target_block = (
            "Extract quantitative TAM data from the paper text.\n"
            "Target standard paths (ONLY extract those actually reported in the paper): "
            "PU -> AT, PEOU -> AT, PU -> BI, PEOU -> BI.\n"
        )
        extra_schema = ""

    system_prompt = (
        "You are a rigorous academic meta-analysis coder. " + target_block +
        f"{beta_rule}\n"
        "STRICT RULES:\n"
        "1. NEVER fabricate or guess any number. If N or an effect size is missing/unclear, set value=null and value_type='NEEDS_REVIEW'.\n"
        "2. Do NOT conflate 'Actual Use Behavior' with 'Behavioral Intention (BI)' unless the paper explicitly measures intention; if only actual use is reported, note it clearly.\n"
        "3. Every extracted number MUST include exact page number (from === PAGE X ===) and table/section name.\n"
        "4. Return ONLY a valid JSON object matching this exact schema:\n"
        "{\n"
        '  "author_year": "e.g., Zhang et al. (2023)",\n'
        '  "country": "e.g., Germany",\n'
        '  "sample_type": "e.g., Pre-service teachers / University students",\n'
        '  "ai_technology": "e.g., ChatGPT / AI-based educational applications",\n'
        '  "N": 452,\n'
        '  "N_page": "p. 5, Section 3.1",\n'
        + extra_schema +
        '  "is_quantitative_tam": true,\n'
        '  "construct_mapping": [\n'
        '    {"original_name": "Perceived Usefulness", "standard_name": "PU"}\n'
        "  ],\n"
        '  "paths": [\n'
        "    {\n"
        '      "path": "PU -> BI",\n'
        '      "raw_value": 0.501,\n'
        '      "value_type": "correlation_r | fornell_larcker_r | beta | NEEDS_REVIEW",\n'
        '      "page_table": "p. 9, Table 4",\n'
        '      "notes": "short note in Traditional Chinese"\n'
        "    }\n"
        "  ],\n"
        '  "overall_note": "簡短繁體中文總結（含是否適合納入統合分析、有無缺漏）"\n'
        "}"
    )

    user_prompt = f"Filename: {filename}\n\nPaper text (with page markers):\n{pdf_text}"

    payload = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 8192,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "MetaAnalysisFactory/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    content = (res["choices"][0]["message"].get("content") or "").strip()

    # Extract outermost JSON object
    start = content.find("{")
    end = content.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(content[start : end + 1])
    raise ValueError(f"Could not parse JSON from LLM output: {content[:200]}")


def process_pdf(pdf_path: str, base_url: str, api_key: str, model: str, allow_beta: bool, constructs: str = "") -> dict:
    fname = os.path.basename(pdf_path)
    try:
        text = extract_pdf_text_with_pages(pdf_path)
        if len(text.strip()) < 300:
            return {
                "filename": fname,
                "error": "PDF 文字過少（可能為掃描檔），需人工處理",
            }
        data = call_llm_extract(base_url, api_key, model, fname, text, allow_beta, constructs)
        data["filename"] = fname
        return data
    except Exception as e:
        return {"filename": fname, "error": str(e)}


def main():
    parser = argparse.ArgumentParser(description="Extract meta-analysis coding data from PDFs using NKUST Furen-max.")
    parser.add_argument("--pdf-dir", required=True, help="Folder containing PDF files")
    parser.add_argument("--output-dir", required=True, help="Output directory for coding sheets and audit report")
    parser.add_argument("--env", default=".env", help="Path to .env file")
    parser.add_argument("--model", default="Furen-max", help="LLM model name")
    parser.add_argument("--no-beta", action="store_true", help="Exclude beta coefficients (do not convert)")
    parser.add_argument("--workers", type=int, default=3, help="Concurrent workers")
    parser.add_argument("--constructs", default="", help="Custom standard constructs 'CODE=definition; ...' (extract all pairwise effects among them); default = TAM PU/PEOU/AT/BI paths")
    args = parser.parse_args()

    cfg = load_dotenv([os.path.join(os.path.expanduser("~"), ".env"), args.env])
    base_url = cfg.get("NKUST_BASE_URL") or os.environ.get("NKUST_BASE_URL") or "https://www.iai.nkust.edu.tw/aihub/v1"
    api_key = cfg.get("NKUST_API_KEY") or os.environ.get("NKUST_API_KEY") or ""
    if not api_key or "請在此貼上" in api_key:
        raise RuntimeError("NKUST_API_KEY missing in .env")

    pdfs = sorted(
        os.path.join(args.pdf_dir, f)
        for f in os.listdir(args.pdf_dir)
        if f.lower().endswith(".pdf")
    )
    if not pdfs:
        raise RuntimeError(f"No PDF files found in {args.pdf_dir}")

    os.makedirs(args.output_dir, exist_ok=True)
    allow_beta = not args.no_beta

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(process_pdf, p, base_url, api_key, args.model, allow_beta, args.constructs) for p in pdfs]
        for fut in concurrent.futures.as_completed(futs):
            res = fut.result()
            results.append(res)
            status = "ERR" if "error" in res else f"OK ({len(res.get('paths') or [])} paths)"
            print(f"Processed {res['filename']}: {status}", flush=True)

    results.sort(key=lambda x: x["filename"])

    coding_rows = []
    mapping_rows = []
    audit_lines = [
        "# 階段二：PDF 自動編碼稽核報告（`ma-extract-code`）\n",
        f"- **使用模型**：`{args.model}`（高科大 IAI 系統）",
        f"- **處理 PDF 總數**：**{len(pdfs)} 篇**",
        f"- **β 轉 r 規則**：{'允許（依 Peterson & Brown, 2005 轉換並標註）' if allow_beta else '嚴格排除 β，只收 r'}\n",
        "---\n",
    ]

    for idx, res in enumerate(results, 1):
        study_id = f"S{idx:03d}"
        fname = res["filename"]
        if "error" in res:
            audit_lines.append(f"## {study_id} | `{fname}`\n- ❌ **處理失敗**：{res['error']}\n")
            coding_rows.append(
                {
                    "study_id": study_id,
                    "filename": fname,
                    "author_year": "",
                    "path": "NEEDS_REVIEW",
                    "r": "",
                    "raw_value": "",
                    "N": "",
                    "source_type": "NEEDS_REVIEW",
                    "page_table": "",
                    "country": "",
                    "sample_type": "",
                    "ai_technology": "",
                    "status": "NEEDS_REVIEW",
                    "notes": res["error"],
                }
            )
            continue

        ay = res.get("author_year") or fname
        country = res.get("country") or "NEEDS_REVIEW"
        sample_type = res.get("sample_type") or ""
        ai_tech = res.get("ai_technology") or ""
        outcome_type = res.get("outcome_type") or ""
        n_val = res.get("N")
        n_page = res.get("N_page") or ""
        overall_note = res.get("overall_note") or ""

        audit_lines.append(f"## {study_id} | {ay}（`{fname}`）")
        audit_lines.append(f"- **國家**：{country} ｜ **樣本**：{sample_type}（`N = {n_val}`，出處：{n_page}） ｜ **AI 應用**：{ai_tech}")
        audit_lines.append(f"- **AI 總評**：{overall_note}\n")

        for cm in res.get("construct_mapping") or []:
            mapping_rows.append(
                {
                    "study_id": study_id,
                    "author_year": ay,
                    "original_name": cm.get("original_name", ""),
                    "standard_name": cm.get("standard_name", ""),
                }
            )

        paths = res.get("paths") or []
        if not paths:
            audit_lines.append("- ⚠️ 未檢出目標 TAM 路徑（標記為 `NEEDS_REVIEW`）\n")
            coding_rows.append(
                {
                    "study_id": study_id,
                    "filename": fname,
                    "author_year": ay,
                    "path": "NONE_FOUND",
                    "r": "",
                    "raw_value": "",
                    "N": n_val or "",
                    "source_type": "NEEDS_REVIEW",
                    "page_table": n_page,
                    "country": country,
                    "sample_type": sample_type,
                    "ai_technology": ai_tech,
                    "status": "NEEDS_REVIEW",
                    "notes": overall_note,
                }
            )
            continue

        audit_lines.append("| 路徑 | 原始值 | 來源類型 | 換算後 r | 出處頁碼／表號 | 狀態 | 備註 |")
        audit_lines.append("|---|---:|---|---:|---|---|---|")

        for p in paths:
            pname = (p.get("path") or "").strip()
            raw_v = p.get("raw_value")
            vtype = (p.get("value_type") or "NEEDS_REVIEW").strip()
            ptable = (p.get("page_table") or "").strip()
            note = (p.get("notes") or "").strip()

            final_r = ""
            status = "OK"
            if raw_v is None or vtype == "NEEDS_REVIEW" or n_val is None:
                status = "NEEDS_REVIEW"
            else:
                try:
                    rv = float(raw_v)
                    if vtype == "beta":
                        if allow_beta:
                            final_r, vtype = peterson_brown_convert(rv)
                            if "NEEDS_REVIEW" in vtype:
                                status = "NEEDS_REVIEW"
                        else:
                            status = "NEEDS_REVIEW"
                    else:
                        final_r = round(rv, 4)
                except ValueError:
                    status = "NEEDS_REVIEW"

            coding_rows.append(
                {
                    "study_id": study_id,
                    "filename": fname,
                    "author_year": ay,
                    "path": pname,
                    "r": final_r,
                    "raw_value": raw_v if raw_v is not None else "",
                    "N": n_val if n_val is not None else "",
                    "source_type": vtype,
                    "page_table": ptable,
                    "country": country,
                    "sample_type": sample_type,
                    "ai_technology": ai_tech,
                    "outcome_type": outcome_type,
                    "status": status,
                    "notes": note,
                }
            )
            audit_lines.append(
                f"| {pname} | {raw_v} | `{vtype}` | **{final_r}** | {ptable} | {status} | {note} |"
            )
        audit_lines.append("")

    # Save coding sheet CSV
    coding_csv = os.path.join(args.output_dir, "03_coding_sheet.csv")
    c_fields = [
        "study_id", "filename", "author_year", "path", "r", "raw_value", "N",
        "source_type", "page_table", "country", "sample_type", "ai_technology", "outcome_type", "status", "notes",
    ]
    with open(coding_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=c_fields, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(coding_rows)

    # Save construct mapping CSV
    map_csv = os.path.join(args.output_dir, "03_construct_mapping.csv")
    with open(map_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["study_id", "author_year", "original_name", "standard_name"])
        w.writeheader()
        w.writerows(mapping_rows)

    # Save audit markdown
    audit_md = os.path.join(args.output_dir, "03_extraction_audit.md")
    with open(audit_md, "w", encoding="utf-8") as f:
        f.write("\n".join(audit_lines))

    ok_cnt = sum(1 for r in coding_rows if r["status"] == "OK")
    rev_cnt = sum(1 for r in coding_rows if r["status"] == "NEEDS_REVIEW")
    print(f"\nDONE | Total rows: {len(coding_rows)} | OK: {ok_cnt} | NEEDS_REVIEW: {rev_cnt}")
    print(f"Coding sheet: {coding_csv}")
    print(f"Construct mapping: {map_csv}")
    print(f"Audit report: {audit_md}")


if __name__ == "__main__":
    main()
