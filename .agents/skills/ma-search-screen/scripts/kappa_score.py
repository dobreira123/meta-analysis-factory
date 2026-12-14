#!/usr/bin/env python3
"""
Score a blind sheet produced by kappa_sample.py against its answer key.

Reports Cohen's (1960) kappa with a 95% CI (asymptotic SE of Fleiss, Cohen & Everitt, 1969) for:
  - three categories (Include / Maybe / Exclude),
  - Include vs. not Include,
  - Exclude vs. not Exclude,
plus the confusion matrix and a disagreement list (for adjudication, NOT for changing answers).

Example:
  python <SKILL_DIR>/scripts/kappa_score.py --sheet outputs/kappa/kappa_R_blind.xlsx \
      --key outputs/kappa/kappa_R_answer_key.csv --out-dir outputs/kappa
Add --partial to score only the rows answered so far (interim check; do not report it).
Note: model decisions that came from a technical failure (e.g. PARSE_ERROR defaulted to Maybe)
should be disclosed separately when reporting agreement.
"""
import argparse
import math
import os
import sys

import pandas as pd

CATS = ["Include", "Maybe", "Exclude"]


def kappa(a, b, cats):
    a = pd.Series(a).reset_index(drop=True)
    b = pd.Series(b).reset_index(drop=True)
    n = len(a)
    po = float((a == b).mean())
    pe = float(sum((a == c).mean() * (b == c).mean() for c in cats))
    if pe >= 1:
        return n, po, float("nan"), float("nan"), float("nan")
    kap = (po - pe) / (1 - pe)
    # asymptotic SE of Fleiss, Cohen & Everitt (1969), as in SPSS and R irr/psych
    pij = {(i, j): float(((a == i) & (b == j)).mean()) for i in cats for j in cats}
    pr = {i: float((a == i).mean()) for i in cats}
    pc = {j: float((b == j).mean()) for j in cats}
    v = sum(pij[i, i] * (1 - (pr[i] + pc[i]) * (1 - kap)) ** 2 for i in cats)
    v += (1 - kap) ** 2 * sum(pij[i, j] * (pc[i] + pr[j]) ** 2 for i in cats for j in cats if i != j)
    v -= (kap - pe * (1 - kap)) ** 2
    se = math.sqrt(max(v, 0.0) / (n * (1 - pe) ** 2))
    return n, po, kap, max(-1.0, kap - 1.96 * se), min(1.0, kap + 1.96 * se)


def main():
    ap = argparse.ArgumentParser(description="Cohen's kappa: human blind judgments vs LLM screening decisions.")
    ap.add_argument("--sheet", required=True, help="Blind xlsx filled by the rater")
    ap.add_argument("--key", required=True, help="Answer-key CSV from kappa_sample.py")
    ap.add_argument("--sheet-name", default="盲判")
    ap.add_argument("--answer-col", default="你的判定")
    ap.add_argument("--out-dir", default="outputs/kappa")
    ap.add_argument("--partial", action="store_true")
    args = ap.parse_args()

    h = pd.read_excel(args.sheet, sheet_name=args.sheet_name, dtype=str)
    k = pd.read_csv(args.key, dtype=str)
    note_col = "備註" if "備註" in h.columns else None
    h["編號"] = h["編號"].astype(str).str.strip()
    k["編號"] = k["編號"].astype(str).str.strip()
    d = h[["編號", args.answer_col] + ([note_col] if note_col else [])].merge(k, on="編號")
    if len(d) != len(k) or h["編號"].duplicated().any():
        miss = sorted(set(k["編號"]) - set(h["編號"]))
        sys.exit(f"作答表與答案檔對不上：答案檔 {len(k)} 筆，對上 {len(d)} 筆；"
                 f"作答表缺少或改壞的編號：{', '.join(miss[:30]) or '（無）'}；"
                 f"重複編號：{', '.join(h.loc[h['編號'].duplicated(), '編號'].head(30)) or '（無）'}。請勿修改編號欄。")
    d["human"] = d[args.answer_col].fillna("").astype(str).str.strip().str.capitalize()
    ok = d["human"].isin(CATS)
    if (~ok).any():
        print(f"尚未作答或格式不符 {(~ok).sum()} 筆：", ", ".join(d.loc[~ok, "編號"].head(30)))
        if not args.partial:
            sys.exit("請完成全部題目後再計算（或加 --partial 先算已作答部分，僅供檢查，不可寫進論文）。")
        d = d[ok].copy()
    if d.empty:
        sys.exit("沒有可計算的作答。")

    tag = os.path.splitext(os.path.basename(args.key))[0].replace("_answer_key", "")
    tag += "_partial" if args.partial else ""
    lines = [f"# 標題與摘要篩選一致性：人工盲判 vs. 大型語言模型（{tag}）", ""]
    lines += ["混淆矩陣（列＝人工，欄＝模型）：", "```",
              pd.crosstab(d["human"], d["decision"]).reindex(index=CATS, columns=CATS, fill_value=0).to_string(), "```"]
    for name, a, b, c in [
        ("三類（Include/Maybe/Exclude）", d["human"], d["decision"], CATS),
        ("二類（Include vs. 非 Include）", d["human"].eq("Include"), d["decision"].eq("Include"), [True, False]),
        ("二類（Exclude vs. 非 Exclude）", d["human"].eq("Exclude"), d["decision"].eq("Exclude"), [True, False]),
    ]:
        n, po, kap, lo, hi = kappa(a, b, c)
        lines.append(f"- {name}：n = {n}，一致率 = {po:.1%}，Cohen's κ = {kap:.3f}，95% CI [{lo:.3f}, {hi:.3f}]")
    tech = d["reason"].fillna("").str.contains("parse fallback|PARSE_ERROR", case=False) if "reason" in d.columns else pd.Series(False, index=d.index)
    if tech.any():
        lines.append(f"- 注意：其中 {int(tech.sum())} 筆的模型判定來自技術失敗的預設值（PARSE_ERROR／parse fallback），報告時須另行揭露。")
    lines += ["", "判讀（Landis & Koch, 1977）：< .20 微弱、.21–.40 尚可、.41–.60 中等、.61–.80 高度、.81–1.00 幾乎完全一致。",
              "", "## 不一致清單（供第三方裁定與改進判定標準；不可據此修改原作答）"]
    cols = ["編號"] + [c for c in ("title", "human", "decision", "reason") if c in d.columns] + ([note_col] if note_col else [])
    dis = d[d["human"] != d["decision"]][cols]
    lines.append(dis.to_markdown(index=False) if len(dis) else "（無）")

    os.makedirs(args.out_dir, exist_ok=True)
    md = os.path.join(args.out_dir, f"kappa_result_{tag}.md")
    open(md, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    dis.to_csv(os.path.join(args.out_dir, f"kappa_disagreements_{tag}.csv"), index=False, encoding="utf-8-sig")
    print("\n".join(lines[:13]))
    print(f"Saved: {md}")


if __name__ == "__main__":
    main()
