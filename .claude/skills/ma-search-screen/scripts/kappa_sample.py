#!/usr/bin/env python3
"""
Draw a stratified blind sample of screened records for a human rater and build an
Excel answer sheet, so that LLM-vs-human screening agreement (Cohen's kappa) can be computed
with kappa_score.py.

- Proportional stratified sampling by LLM decision (Include / Maybe / Exclude), largest remainder.
- Records already used in earlier rounds (--exclude-key) are never drawn again, so a calibration
  round and a formal round never overlap.
- The blind sheet contains NO model decision. The model's answers go to a separate answer-key CSV
  that the rater must not open.
- Optional: --translate adds a faithful machine translation (title + abstract) for raters who read
  another language more easily (uses the same OpenAI-compatible API settings in .env as screening).
  The translator is instructed never to judge eligibility.
- Optional: --criteria-file is copied into a "判定標準" sheet; --hints-json adds a keyword-hint column
  (plain regex matching on the original text; a reading aid, not a decision).

Example:
  python <SKILL_DIR>/scripts/kappa_sample.py --screened outputs/02_screened_papers.csv \
      --out-dir outputs/kappa --prefix R --n 100 --criteria-file outputs/screening_criteria.txt --translate
"""
import argparse
import concurrent.futures as cf
import json
import os
import re
import time
import urllib.request

import pandas as pd

DECISIONS = ["Include", "Maybe", "Exclude"]

TRANSLATE_SYS = (
    "你是學術翻譯。把使用者給的論文標題與摘要，忠實翻譯成繁體中文（台灣用語）。"
    "規則：逐句完整翻譯，不可增加、刪減、摘要或評論；不可判斷這篇論文是否符合任何標準；省略摘要中的文獻引註。"
    "研究方法與構念名詞第一次出現時，在中文後以括號保留原文，例如：問卷調查（survey）、結構方程模型（SEM）、"
    "質性研究（qualitative）、實驗（experiment）、系統性文獻回顧（systematic review）。"
    '只輸出 JSON：{"title_zh": "...", "abstract_zh": "..."}'
)


def load_env(path):
    cfg = {}
    for p in [path, os.path.expanduser("~/.env")]:
        if p and os.path.exists(p):
            for line in open(p, encoding="utf-8-sig"):
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.strip().split("=", 1)
                    cfg.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    for k in ("NKUST_API_KEY", "NKUST_BASE_URL", "NKUST_MODEL_STRONG", "NKUST_MODEL_FAST"):
        if os.environ.get(k):
            cfg[k] = os.environ[k]
    return cfg


def make_translator(cfg, model):
    base = (cfg.get("NKUST_BASE_URL") or "https://www.iai.nkust.edu.tw/aihub/v1").rstrip("/")
    key = cfg.get("NKUST_API_KEY")
    if not key:
        raise SystemExit("--translate needs NKUST_API_KEY in .env")
    model = model or cfg.get("NKUST_MODEL_STRONG") or cfg.get("NKUST_MODEL_FAST")

    def translate(title, abstract):
        body = {"model": model, "temperature": 0, "max_tokens": 8000,
                "messages": [{"role": "system", "content": TRANSLATE_SYS},
                             {"role": "user", "content": f"標題：{title}\n\n摘要：{abstract or '（無摘要）'}"}]}
        err = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                             headers={"Content-Type": "application/json",
                                                      "Authorization": f"Bearer {key}"})
                txt = json.load(urllib.request.urlopen(req, timeout=240))["choices"][0]["message"]["content"] or ""
                o = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
                if o.get("title_zh"):
                    return o.get("title_zh", ""), o.get("abstract_zh", "")
                err = ValueError("empty translation")
            except Exception as e:  # noqa: BLE001
                err = e
            time.sleep(3 * (attempt + 1))
        return "【翻譯失敗】", f"【翻譯失敗：{type(err).__name__}】請看原文"
    return translate


def record_key(df):
    doi = df.get("doi", pd.Series([""] * len(df), index=df.index)).fillna("").astype(str).str.lower().str.strip()
    title = df["title"].fillna("").astype(str).str.lower().str.replace(r"\W+", "", regex=True)
    return doi.where(doi != "", "t:" + title)


def allocate(counts, n):
    share = counts / counts.sum() * n
    alloc = share.astype(int)
    for k in (share - alloc).sort_values(ascending=False).index[: n - int(alloc.sum())]:
        alloc[k] += 1
    return alloc


def hints_for(text, hint_rules):
    text = text.lower()
    out = []
    for label, pat in hint_rules.items():
        found = []
        for m in re.finditer(pat, text, flags=re.I):
            w = m.group(0).strip()
            if w not in found:
                found.append(w)
        if found:
            out.append(f"{label}：{'、'.join(found[:6])}")
    return "\n".join(out) if out else "（沒有偵測到關鍵字）"


def build_xlsx(path, sheet_df, criteria_text, answer_col):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws0 = wb.active
    ws0.title = "判定標準"
    guide = [
        "作答說明",
        "1. 切到「盲判」分頁，依「判定標準」對每一筆選 Include / Maybe / Exclude（黃色欄）。",
        "2. 只看標題與摘要判斷；不要查模型答案（answer_key 檔），否則 κ 無效。",
        "3. 摘要資訊不足、無法確定時選 Maybe。",
        "",
        "判定標準",
    ] + (criteria_text.splitlines() if criteria_text else ["（未提供 --criteria-file，請由研究者補上納入／排除標準）"])
    for i, line in enumerate(guide, 1):
        c = ws0.cell(row=i, column=1, value=line)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        if line in ("作答說明", "判定標準"):
            c.font = Font(bold=True, size=13)
    ws0.column_dimensions["A"].width = 120

    ws = wb.create_sheet("盲判")
    cols = list(sheet_df.columns)
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for row in sheet_df.itertuples(index=False):
        ws.append(["" if (isinstance(v, float) and pd.isna(v)) else v for v in row])
    widths = {"編號": 8, answer_col: 14, "備註": 24, "關鍵字提示": 30}
    for j, name in enumerate(cols, 1):
        letter = ws.cell(row=1, column=j).column_letter
        ws.column_dimensions[letter].width = widths.get(name, 60 if "摘要" in name else 40)
        for i in range(2, len(sheet_df) + 2):
            ws.cell(row=i, column=j).alignment = Alignment(wrap_text=True, vertical="top")
    j_ans = cols.index(answer_col) + 1
    letter = ws.cell(row=1, column=j_ans).column_letter
    dv = DataValidation(type="list", formula1='"Include,Maybe,Exclude"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"{letter}2:{letter}{len(sheet_df) + 1}")
    fill = PatternFill("solid", fgColor="FFF2CC")
    for i in range(2, len(sheet_df) + 2):
        ws.cell(row=i, column=j_ans).fill = fill
    ws.freeze_panes = "B2"
    wb.active = 1
    wb.save(path)


def main():
    ap = argparse.ArgumentParser(description="Draw a stratified blind sample for LLM-vs-human screening kappa.")
    ap.add_argument("--screened", required=True, help="Screened CSV with title, abstract, decision, reason")
    ap.add_argument("--out-dir", default="outputs/kappa")
    ap.add_argument("--prefix", default="K", help="ID prefix and file tag for this round, e.g. C (calibration), R (formal)")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=20261211)
    ap.add_argument("--exclude-key", action="append", default=[], help="Answer-key CSV(s) of earlier rounds; those records are not redrawn")
    ap.add_argument("--criteria-file", default="", help="Screening criteria text copied into the sheet")
    ap.add_argument("--hints-json", default="", help='Optional JSON {"label": "regex", ...} for a keyword-hint column')
    ap.add_argument("--translate", action="store_true", help="Add machine-translated Chinese title/abstract")
    ap.add_argument("--env", default=".env")
    ap.add_argument("--model", default="")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    s = pd.read_csv(args.screened, dtype=str).fillna("")
    for col in ("title", "abstract", "decision"):
        if col not in s.columns:
            raise SystemExit(f"--screened must contain column '{col}'")
    s["_key"] = record_key(s)
    other = s[~s["decision"].isin(DECISIONS)]
    if len(other):
        print(f"NOTE: {len(other)} records with non-standard decision {other['decision'].value_counts().to_dict()} "
              "are not sampled (re-screen PARSE_ERROR rows first).")
    pool = s[s["decision"].isin(DECISIONS)].drop_duplicates("_key")
    # exclude earlier rounds by DOI AND by normalised title, so a record keyed differently in an old file still matches
    def doi_of(df):
        return df.get("doi", pd.Series([""] * len(df), index=df.index)).fillna("").astype(str).str.lower().str.strip()

    def title_of(df):
        return df["title"].fillna("").astype(str).str.lower().str.replace(r"\W+", "", regex=True)

    used_doi, used_title = set(), set()
    for kf in args.exclude_key:
        k = pd.read_csv(kf, dtype=str).fillna("")
        used_doi |= set(doi_of(k)) - {""}
        used_title |= set(title_of(k)) - {""}
    before = len(pool)
    pool = pool[~(doi_of(pool).isin(used_doi) | title_of(pool).isin(used_title))]
    if args.exclude_key:
        print(f"Excluded {before - len(pool)} records already used in earlier rounds.")
    if len(pool) < args.n:
        raise SystemExit(f"Only {len(pool)} unused records left; lower --n.")

    alloc = allocate(s[s["decision"].isin(DECISIONS)]["decision"].value_counts(), args.n)
    parts = []
    for d, k in alloc.items():
        g = pool[pool["decision"] == d]
        if len(g) < k:
            raise SystemExit(f"Not enough unused '{d}' records ({len(g)} < {k}).")
        parts.append(g.sample(n=int(k), random_state=args.seed))
    smp = pd.concat(parts).sample(frac=1, random_state=args.seed).reset_index(drop=True)
    width = max(3, len(str(args.n)))
    smp.insert(0, "編號", [f"{args.prefix}{i:0{width}d}" for i in range(1, len(smp) + 1)])

    key_cols = ["編號"] + [c for c in ("doi", "title", "decision", "reason") if c in smp.columns]
    key_path = os.path.join(args.out_dir, f"kappa_{args.prefix}_answer_key.csv")
    smp[key_cols].to_csv(key_path, index=False, encoding="utf-8-sig")

    sheet = pd.DataFrame({"編號": smp["編號"]})
    if args.translate:
        tr = make_translator(load_env(args.env), args.model)
        with cf.ThreadPoolExecutor(args.workers) as ex:
            res = list(ex.map(lambda r: tr(r.title, r.abstract), smp.itertuples()))
        sheet["中文標題"] = [x[0] for x in res]
        sheet["中文摘要（機器翻譯）"] = [x[1] for x in res]
        fails = sum(x[0] == "【翻譯失敗】" for x in res)
        if fails:
            print(f"WARNING: {fails} translations failed; those rows show the original text only.")
    if args.hints_json:
        rules = json.load(open(args.hints_json, encoding="utf-8"))
        sheet["關鍵字提示"] = [hints_for(f"{t} {a}", rules) for t, a in zip(smp["title"], smp["abstract"])]
    sheet["你的判定"] = ""
    sheet["備註"] = ""
    sheet["原文標題"] = smp["title"]
    sheet["原文摘要"] = smp["abstract"]
    for c in ("journal", "year"):
        if c in smp.columns:
            sheet[c] = smp[c]

    criteria = open(args.criteria_file, encoding="utf-8").read() if args.criteria_file else ""
    xlsx_path = os.path.join(args.out_dir, f"kappa_{args.prefix}_blind.xlsx")
    build_xlsx(xlsx_path, sheet, criteria, "你的判定")
    print(f"Allocation by LLM decision: {alloc.to_dict()} | overlap with earlier rounds: 0")
    print(f"Blind sheet : {xlsx_path}  (give this to the rater)")
    print(f"Answer key  : {key_path}  (do NOT give to the rater)")


if __name__ == "__main__":
    main()
