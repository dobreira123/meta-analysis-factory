import argparse
import concurrent.futures
import csv
import json
import os
import re
import time
import urllib.error
import urllib.request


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


def parse_llm_json(content: str):
    """Extract decision JSON from LLM output; return None if unparsable or empty."""
    if not content or not content.strip():
        return None
    m = re.search(r"\{[^{}]*\"decision\"[^{}]*\}", content, re.DOTALL)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        dec = str(obj.get("decision", "")).strip()
        if dec in ("Include", "Maybe", "Exclude"):
            return {"decision": dec, "reason": str(obj.get("reason", "")).strip()}
    except json.JSONDecodeError:
        return None
    return None


def call_llm(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 8192,
    retries: int = 3,
    timeout: int = 180,
) -> dict:
    """Call OpenAI-compatible chat completions with retry on empty/unparsable output.
    Never silently disguises parse/API failures as 'Maybe' — returns 'PARSE_ERROR' instead.
    """
    url = base_url.rstrip("/") + "/chat/completions"
    last_err = ""
    last_content = ""
    for attempt in range(1, retries + 1):
        payload = {
            "model": model,
            "temperature": 0.0,
            "max_tokens": max_tokens,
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
                "User-Agent": "MetaAnalysisFactory/2.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            content = (res["choices"][0]["message"].get("content") or "").strip()
            last_content = content
            parsed = parse_llm_json(content)
            if parsed is not None:
                return parsed
            last_err = f"unparsable/empty response on attempt {attempt}"
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
        if attempt < retries:
            time.sleep(2 * attempt)

    return {
        "decision": "PARSE_ERROR",
        "reason": f"LLM parse/API failure after {retries} tries ({last_err}): {last_content[:120]}",
    }


def screen_one(
    row: dict,
    year_from: int,
    year_to: int,
    criteria: str,
    base_url: str,
    api_key: str,
    model: str,
    max_tokens: int = 8192,
    retries: int = 3,
) -> dict:
    out = dict(row)
    title = (row.get("title") or "").strip()
    abstract = (row.get("abstract") or "").strip()
    year_str = str(row.get("year") or "").strip()

    try:
        y = int(year_str)
        if y < year_from or y > year_to:
            out["decision"] = "Exclude"
            out["reason"] = f"Out of year range ({year_from}-{year_to}): {y}"
            return out
    except ValueError:
        pass

    system_prompt = (
        "You are an academic meta-analysis screening assistant. "
        "Evaluate the paper strictly against the inclusion/exclusion criteria below.\n"
        f"{criteria}\n\n"
        'Return ONLY a compact JSON object with keys "decision" ("Include", "Maybe", or "Exclude") '
        'and "reason" (concise 1-sentence justification).'
    )
    user_prompt = (
        f"Title: {title}\n"
        f"Journal: {row.get('journal', '')}\n"
        f"Year: {year_str}\n"
        f"Abstract: {abstract if abstract else '(Missing abstract)'}"
    )
    res = call_llm(
        base_url,
        api_key,
        model,
        system_prompt,
        user_prompt,
        max_tokens=max_tokens,
        retries=retries,
    )
    out["decision"] = res["decision"]
    out["reason"] = res["reason"]
    return out


def main():
    parser = argparse.ArgumentParser(
        description="Batch screen papers using OpenAI-compatible LLM API (v2: max_tokens=8192, retries, explicit PARSE_ERROR)."
    )
    parser.add_argument("--input", required=True, help="Input raw papers CSV")
    parser.add_argument("--output", required=True, help="Output screened CSV")
    parser.add_argument("--prisma", required=True, help="Output PRISMA markdown summary")
    parser.add_argument("--env", default=".env", help="Path to .env file")
    parser.add_argument("--year-from", type=int, default=2023)
    parser.add_argument("--year-to", type=int, default=2026)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--max-tokens", type=int, default=8192)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--model", default="", help="Override LLM model name (e.g., Furen-max)")
    parser.add_argument("--criteria-file", default="", help="Optional path to UTF-8 text file with screening criteria")
    parser.add_argument("--rescreen-non-exclude", action="store_true", help="Only re-screen rows whose previous decision != Exclude")
    parser.add_argument("--rescreen-errors", action="store_true", help="Only re-screen rows marked PARSE_ERROR or legacy 'parse fallback'")
    parser.add_argument(
        "--criteria",
        default=(
            "STRICT INCLUSION CRITERIA:\n"
            "1. English empirical quantitative journal article within target year range.\n"
            "2. Investigates target technology adoption/continuance with quantitative survey/SEM/regression.\n"
            "STRICT EXCLUSION CRITERIA: systematic reviews, meta-analyses, opinion/editorial papers, "
            "purely qualitative studies, pure algorithm development without user study."
        ),
    )
    args = parser.parse_args()

    criteria = args.criteria
    if args.criteria_file and os.path.exists(args.criteria_file):
        with open(args.criteria_file, "r", encoding="utf-8") as cf:
            criteria = cf.read().strip()

    cfg = load_dotenv([os.path.join(os.path.expanduser("~"), ".env"), args.env])
    base_url = cfg.get("NKUST_BASE_URL") or os.environ.get("NKUST_BASE_URL") or "https://www.iai.nkust.edu.tw/aihub/v1"
    api_key = cfg.get("NKUST_API_KEY") or os.environ.get("NKUST_API_KEY") or ""
    model = args.model or cfg.get("NKUST_MODEL_FAST") or os.environ.get("NKUST_MODEL_FAST") or "Furen-max"

    if not api_key or "請在此貼上" in api_key:
        raise RuntimeError("NKUST_API_KEY is missing or not configured in ~/.env or .env")

    with open(args.input, "r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    screened = [None] * len(rows)
    to_screen = []
    for i, r in enumerate(rows):
        prev_dec = (r.get("decision") or "").strip()
        prev_rsn = (r.get("reason") or "").strip()
        if args.rescreen_errors:
            if prev_dec == "PARSE_ERROR" or "parse fallback" in prev_rsn.lower():
                to_screen.append((i, r))
            else:
                screened[i] = dict(r)
        elif args.rescreen_non_exclude and prev_dec == "Exclude":
            screened[i] = dict(r)
        else:
            to_screen.append((i, r))

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        fut_to_idx = {
            ex.submit(
                screen_one,
                r,
                args.year_from,
                args.year_to,
                criteria,
                base_url,
                api_key,
                model,
                args.max_tokens,
                args.retries,
            ): i
            for i, r in to_screen
        }
        done = 0
        total_task = len(to_screen)
        for fut in concurrent.futures.as_completed(fut_to_idx):
            idx = fut_to_idx[fut]
            screened[idx] = fut.result()
            done += 1
            if done % 20 == 0 or done == total_task:
                print(f"Progress: {done}/{total_task}", flush=True)

    order = {"Include": 0, "PARSE_ERROR": 1, "Maybe": 2, "Exclude": 3}
    screened.sort(key=lambda r: (order.get(r["decision"], 9), -int(r.get("cited_by_count") or 0)))

    base_fields = [k for k in rows[0].keys() if k not in ("decision", "reason")]
    fieldnames = base_fields + ["decision", "reason"]
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(screened)

    inc = [r for r in screened if r["decision"] == "Include"]
    may = [r for r in screened if r["decision"] == "Maybe"]
    err = [r for r in screened if r["decision"] == "PARSE_ERROR"]
    exc = [r for r in screened if r["decision"] == "Exclude"]
    inc_oa = sum(1 for r in inc if r.get("oa_pdf_url"))

    prisma_md = f"""# PRISMA 篩選統計摘要（階段 1-C）

- **使用模型**：`{model}`（`max_tokens={args.max_tokens}`, `retries={args.retries}`）
- **篩選年份限定**：{args.year_from}–{args.year_to}
- **進入標題與摘要篩選總篇數（Screened）**：**{len(screened)} 篇**
  - ✅ **Include（明確納入）**：**{len(inc)} 篇**（其中 **{inc_oa} 篇**直接附帶 PDF 連結）
  - 🟡 **Maybe（邊界案例待人工確認）**：**{len(may)} 篇**
  - 🔴 **PARSE_ERROR（模型回應空白／格式失敗，須重跑 `--rescreen-errors`）**：**{len(err)} 篇**
  - ❌ **Exclude（明確排除，每篇皆附理由）**：**{len(exc)} 篇**
"""
    with open(args.prisma, "w", encoding="utf-8") as f:
        f.write(prisma_md)

    print(f"DONE | Include: {len(inc)} (with PDF: {inc_oa}) | Maybe: {len(may)} | PARSE_ERROR: {len(err)} | Exclude: {len(exc)}")


if __name__ == "__main__":
    main()
