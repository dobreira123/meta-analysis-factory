import argparse
import concurrent.futures
import csv
import json
import os
import re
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


def call_llm(base_url: str, api_key: str, model: str, system_prompt: str, user_prompt: str) -> dict:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 2048,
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
    with urllib.request.urlopen(req, timeout=60) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    content = (res["choices"][0]["message"].get("content") or "").strip()
    # Extract JSON block if wrapped in markdown or reasoning tags
    m = re.search(r"\{[^{}]*\"decision\"[^{}]*\}", content, re.DOTALL)
    if m:
        return json.loads(m.group(0))
    return {"decision": "Maybe", "reason": f"LLM output parse fallback: {content[:120]}"}


def screen_one(row: dict, year_from: int, year_to: int, criteria: str, base_url: str, api_key: str, model: str) -> dict:
    out = dict(row)
    title = (row.get("title") or "").strip()
    abstract = (row.get("abstract") or "").strip()
    year_str = str(row.get("year") or "").strip()

    try:
        y = int(year_str)
        if y < year_from or y > year_to:
            out["decision"] = "Exclude"
            out["reason"] = f"年份超出範圍 ({y} 不在 {year_from}-{year_to})"
            return out
    except ValueError:
        pass

    sys_prompt = (
        "You are a strict academic meta-analysis screener. "
        "Return ONLY a single-line JSON object with keys: "
        '{"decision": "Include"|"Exclude"|"Maybe", "reason": "簡短繁體中文理由(30字內)"}. '
        "Rules:\n"
        "- Include ONLY if clearly matching ALL inclusion criteria based on title/abstract.\n"
        "- Exclude if clearly violating any criterion (e.g., review/meta-analysis/bibliometric, non-English, wrong domain, wrong model, purely qualitative/conceptual).\n"
        "- Maybe if abstract is missing or ambiguous, yet title looks potentially relevant."
    )
    user_prompt = (
        f"Criteria:\n{criteria}\n\n"
        f"Title: {title}\n"
        f"Journal: {row.get('journal', '')}\n"
        f"Year: {year_str}\n"
        f"Abstract: {abstract[:1800] if abstract else '(Missing abstract)'}"
    )

    try:
        ans = call_llm(base_url, api_key, model, sys_prompt, user_prompt)
        dec = ans.get("decision", "Maybe")
        if dec not in ("Include", "Exclude", "Maybe"):
            dec = "Maybe"
        out["decision"] = dec
        out["reason"] = str(ans.get("reason", "")).strip()
    except Exception as e:
        out["decision"] = "Maybe"
        out["reason"] = f"API 呼叫失敗需複審: {e}"
    return out


def main():
    parser = argparse.ArgumentParser(description="Batch screen papers using OpenAI-compatible LLM API (e.g., NKUST AI Hub).")
    parser.add_argument("--input", required=True, help="Input raw papers CSV")
    parser.add_argument("--output", required=True, help="Output screened CSV")
    parser.add_argument("--prisma", required=True, help="Output PRISMA markdown summary")
    parser.add_argument("--env", default=".env", help="Path to .env file")
    parser.add_argument("--year-from", type=int, default=2020)
    parser.add_argument("--year-to", type=int, default=2023)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--model", default="", help="Override LLM model name (e.g., Furen-max)")
    parser.add_argument("--rescreen-non-exclude", action="store_true", help="Only re-screen rows whose previous decision != Exclude")
    parser.add_argument(
        "--criteria",
        default=(
            "STRICT INCLUSION CRITERIA:\n"
            "1. English empirical quantitative journal article (2020-2023).\n"
            "2. Target technology MUST explicitly be Artificial Intelligence (AI) or AI-based applications "
            "(e.g., AI, ChatGPT, Generative AI, AI Chatbot/T-bot, Intelligent Tutoring System, AI robots, AI voice assistants). "
            "STRICTLY EXCLUDE general ICT, e-learning, m-learning, Quizizz, DingTalk, Moodle, Zoom, digital storytelling, VR/AR without explicit AI focus.\n"
            "3. Domain MUST be Education (students, teachers, pre-service teachers, schools, higher education, language learning).\n"
            "4. Must investigate technology acceptance, adoption, intention to use, or attitude (e.g., TAM: PU, PEOU, AT, BI; or UTAUT).\n"
            "STRICT EXCLUSION CRITERIA: systematic reviews, meta-analyses, bibliometric analyses, conceptual/editorial papers, purely qualitative studies, pure algorithm/model development papers without user acceptance survey.\n"
            "HANDLING MISSING ABSTRACTS: If abstract is missing, judge carefully from the title and journal. "
            "If title clearly indicates AI + Education + Acceptance/Adoption/TAM/Attitude/Intention, mark 'Include' and note '(缺摘要，依標題高度符合，建議進入全文評估)'. "
            "If title clearly is about non-AI tech, review, or algorithm/performance evaluation only, mark 'Exclude'. "
            "Only mark 'Maybe' if genuinely ambiguous."
        ),
    )
    args = parser.parse_args()

    cfg = load_dotenv([os.path.join(os.path.expanduser("~"), ".env"), args.env])
    base_url = cfg.get("NKUST_BASE_URL") or os.environ.get("NKUST_BASE_URL") or "https://www.iai.nkust.edu.tw/aihub/v1"
    api_key = cfg.get("NKUST_API_KEY") or os.environ.get("NKUST_API_KEY") or ""
    model = args.model or cfg.get("NKUST_MODEL_FAST") or os.environ.get("NKUST_MODEL_FAST") or "Furen-std"

    if not api_key or "請在此貼上" in api_key:
        raise RuntimeError("NKUST_API_KEY is missing or not configured in .env")

    with open(args.input, "r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    screened = [None] * len(rows)
    to_screen = []
    for i, r in enumerate(rows):
        if args.rescreen_non_exclude and (r.get("decision") or "").strip() == "Exclude":
            screened[i] = dict(r)
        else:
            to_screen.append((i, r))

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        fut_to_idx = {
            ex.submit(screen_one, r, args.year_from, args.year_to, args.criteria, base_url, api_key, model): i
            for i, r in to_screen
        }
        done = 0
        total_task = len(to_screen)
        for fut in concurrent.futures.as_completed(fut_to_idx):
            idx = fut_to_idx[fut]
            screened[idx] = fut.result()
            done += 1
            if done % 20 == 0 or done == total_task:
                print(f"Progress: {done}/{total_task}")

    # Sort: Include first, then Maybe, then Exclude
    order = {"Include": 0, "Maybe": 1, "Exclude": 2}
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
    exc = [r for r in screened if r["decision"] == "Exclude"]
    inc_oa = sum(1 for r in inc if r.get("oa_pdf_url"))

    prisma_md = f"""# PRISMA 篩選統計摘要（階段 1-C）

- **使用模型**：`{model}`（NKUST IAI 系統）
- **篩選年份限定**：{args.year_from}–{args.year_to}（僅限正式期刊，已排除研討會）
- **進入標題與摘要篩選總篇數（Screened）**：**{len(screened)} 篇**
  - ✅ **Include（明確納入）**：**{len(inc)} 篇**（其中 **{inc_oa} 篇**直接附帶 PDF 連結）
  - 🟡 **Maybe（邊界案例／缺摘要待人工確認）**：**{len(may)} 篇**
  - ❌ **Exclude（明確排除，每篇皆附理由）**：**{len(exc)} 篇**

## 明確納入（Include）前 20 篇高引用論文預覽
| # | 年份 | 期刊 | 標題 | 引用數 | PDF |
|---:|:---:|---|---|---:|:---:|
"""
    for i, r in enumerate(inc[:20], 1):
        has_pdf = "有" if r.get("oa_pdf_url") else "需手動"
        t = (r.get("title") or "").replace("|", " ")
        j = (r.get("journal") or "").replace("|", " ")
        prisma_md += f"| {i} | {r.get('year')} | {j} | {t} | {r.get('cited_by_count')} | {has_pdf} |\n"

    with open(args.prisma, "w", encoding="utf-8") as f:
        f.write(prisma_md)

    print(f"DONE | Include: {len(inc)} (with PDF: {inc_oa}) | Maybe: {len(may)} | Exclude: {len(exc)}")
    print(f"Screened CSV: {args.output}")
    print(f"PRISMA summary: {args.prisma}")


if __name__ == "__main__":
    main()
