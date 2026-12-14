#!/usr/bin/env python3
"""
Generate APA-style result tables (Markdown, optionally Word) and a descriptive-numbers file directly from
the statistics outputs, so no number in the manuscript is ever copied by hand.

Reads from --stats-dir (whatever exists is used; missing files are skipped):
  meta_results.csv, meta_results_sensitivity.csv      (run_meta_analysis.py)
  04_analysis_input.csv                                (run_meta_analysis.py)
  subgroup_*.csv                                       (run_moderator_analysis.py)
  masem_<name>_fit.csv / _stage1_R.csv / _stage1_k.csv / _stage2_paths.csv / _indirect.csv   (run_masem.R)

Writes:
  --out-md     all tables in Markdown (one block per table, title above, note below)
  --out-docx   optional Word file with three-line APA tables (needs python-docx)
  --out-numbers  descriptive numbers for the Method/Results text (studies, effects, N, ranges, counts)

Labels: --labels JSON maps construct codes to display names, e.g. {"PU": "Perceived usefulness", "INT": "Intention"}.
Optional keys: "_last": code always shown last in a pair (e.g. the outcome "INT"); "_effects": names for MASEM
indirect-effect rows, e.g. {"ind_PU_SAT_INT": "PU -> SAT -> INT"}; "_levels": names for moderator levels,
e.g. {"correlation_r": "Correlation matrix"}; "_moderators": names for subgroup files, e.g. {"source": "Effect-size source"}.

Example:
  python <SKILL_DIR>/scripts/make_tables.py --stats-dir outputs/stats --labels outputs/labels_zh.json \
      --lang zh --out-md outputs/tables.md --out-docx outputs/tables.docx --out-numbers outputs/numbers.txt
"""
import argparse
import glob
import json
import os
import re

import pandas as pd

TXT = {
    "zh": {"pair": "構念配對", "k": "k", "N": "N", "r": "r", "ci": "95% CI", "Q": "Q", "I2": "I² (%)", "tau2": "τ²",
           "pi": "95% PI", "mag": "效果量", "egger": "Egger p", "fsn": "Fail-safe N", "thr": "門檻 5k+10",
           "main": "主分析", "withb": "含 β", "path": "路徑", "est": "估計值", "effect": "效果", "var": "變數",
           "t_main": "雙變數隨機效果統合分析結果", "t_bias": "發表偏誤檢驗（k ≥ 10）",
           "t_sens": "敏感度分析：主分析（僅 r）與納入 β 換算值之比較", "t_sub": "調節分析",
           "t_R": "MASEM 第一階段合併相關矩陣", "t_paths": "MASEM 第二階段路徑係數", "t_ind": "MASEM 間接效果與總效果",
           "t_fit": "MASEM 模型配適度", "model": "模型",
           "n_main": "註：隨機效果模型（DerSimonian–Laird）；r 由 Fisher z 轉回；PI 為預測區間。",
           "n_R": "註：下三角為合併相關係數，上三角為提供該格的研究數 k。",
           "n_paths": "註：* p < .05，** p < .01，*** p < .001；中括號為 95% 信賴區間。",
           "n_ind": "註：95% 蒙地卡羅信賴區間（20,000 次抽樣）。",
           "n_sub": "註：各層級分別估計隨機效果模型；Q_between 為組間異質性檢定。任一層級 k ≤ 5 時，τ² 估計不精確、檢定力低，宜保守解讀。",
           "High": "大", "Medium": "中", "Low": "小"},
    "en": {"pair": "Construct pair", "k": "k", "N": "N", "r": "r", "ci": "95% CI", "Q": "Q", "I2": "I² (%)", "tau2": "τ²",
           "pi": "95% PI", "mag": "Magnitude", "egger": "Egger p", "fsn": "Fail-safe N", "thr": "Threshold 5k+10",
           "main": "Main", "withb": "With β", "path": "Path", "est": "Estimate", "effect": "Effect", "var": "Variable",
           "t_main": "Bivariate random-effects meta-analysis", "t_bias": "Publication bias (k ≥ 10)",
           "t_sens": "Sensitivity analysis: main (r only) vs. including β-converted values", "t_sub": "Moderator analysis",
           "t_R": "MASEM stage 1 pooled correlation matrix", "t_paths": "MASEM stage 2 path coefficients",
           "t_ind": "MASEM indirect and total effects", "t_fit": "MASEM model fit", "model": "Model",
           "n_main": "Note. Random-effects model (DerSimonian–Laird); r back-transformed from Fisher's z; PI = prediction interval.",
           "n_R": "Note. Lower triangle: pooled correlations; upper triangle: number of studies (k) per cell.",
           "n_paths": "Note. * p < .05, ** p < .01, *** p < .001; 95% CIs in brackets.",
           "n_ind": "Note. 95% Monte Carlo confidence intervals (20,000 draws).",
           "n_sub": "Note. Separate random-effects model within each level; Q_between tests between-level heterogeneity. When any level has k ≤ 5, τ² is imprecise and power is low; interpret with caution.",
           "High": "Large", "Medium": "Medium", "Low": "Small"},
}


def apa(x, d=3):
    if pd.isna(x) or x == "":
        return "—"
    s = f"{float(x):.{d}f}"
    if abs(float(x)) < 1:
        s = s.replace("0.", ".", 1)
    return s.replace("-", "−")


def pval(x):
    if pd.isna(x) or x == "":
        return "—"
    return "< .001" if float(x) < .001 else apa(x, 3)


def stat(x, d=3):
    """Statistics that can exceed 1 (Q, chi-square) keep the leading zero (APA 7)."""
    return "—" if pd.isna(x) or x == "" else f"{float(x):.{d}f}".replace("-", "−")


def split_path(name, variables):
    """b_<FROM>_<TO> -> (FROM, TO), using the model's variable list so codes containing '_' split correctly."""
    body = name[2:] if name.startswith("b_") else None
    if body is None:
        return None
    for i, ch in enumerate(body):
        if ch == "_" and body[:i] in variables and body[i + 1:] in variables:
            return body[:i], body[i + 1:]
    return None


def ci(a, b, d=3):
    return "—" if pd.isna(a) or a == "" else f"[{apa(a, d)}, {apa(b, d)}]"


class Tables:
    def __init__(self, labels, lang):
        self.L = {k: v for k, v in labels.items() if not k.startswith("_")}
        self.last = labels.get("_last", "")
        self.eff = labels.get("_effects", {})
        self.lev = labels.get("_levels", {})
        self.mods = labels.get("_moderators", {})
        self.t = TXT[lang]
        self.items = []  # (title, header, rows, note)

    def name(self, code):
        return self.L.get(code, code)

    def pair(self, p):
        a = str(p).split("|")
        a = sorted(x for x in a if x != self.last) + [x for x in a if x == self.last]
        return "–".join(self.name(x) for x in a)

    def add(self, title, header, rows, note=""):
        if rows:
            self.items.append((title, header, rows, note))

    def markdown(self):
        out = []
        for i, (title, header, rows, note) in enumerate(self.items, 1):
            out += [f"**Table {i}.** {title}" if self.t is TXT["en"] else f"**表 {i}**　{title}", "",
                    "| " + " | ".join(header) + " |", "|" + "|".join("---" if j == 0 else "---:" for j in range(len(header))) + "|"]
            out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
            out += ([note] if note else []) + [""]
        return "\n".join(out)

    def docx(self, path, font_latin="Times New Roman", font_cjk="標楷體"):
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Cm, Pt

        def set_font(run, size=10, bold=False, italic=False):
            run.font.name = font_latin
            run.font.size = Pt(size)
            run.bold, run.italic = bold, italic
            run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), font_cjk)

        def border(cell, **edges):
            tcPr = cell._tc.get_or_add_tcPr()
            b = OxmlElement("w:tcBorders")
            for edge, val in edges.items():
                e = OxmlElement(f"w:{edge}")
                e.set(qn("w:val"), val)
                e.set(qn("w:sz"), "8")
                e.set(qn("w:color"), "000000")
                b.append(e)
            tcPr.append(b)

        doc = Document()
        for i, (title, header, rows, note) in enumerate(self.items, 1):
            p = doc.add_paragraph()
            set_font(p.add_run(f"Table {i}" if self.t is TXT["en"] else f"表 {i}"), 12, bold=True)
            p = doc.add_paragraph()
            set_font(p.add_run(title), 12, italic=self.t is TXT["en"])
            tb = doc.add_table(rows=len(rows) + 1, cols=len(header))
            tb.autofit = False
            # widths: every value column gets the width of its longest entry; the label column takes the rest
            # (labels may wrap, numbers never do). Fixed layout so Word keeps these widths.
            def wlen(s):
                return sum(2 if ord(ch) > 0x2E80 else 1 for ch in str(s))
            usable_cm = 15.9
            size = 10
            for size in (10, 9, 8):
                cw = 0.2 * size / 10
                vals = [max(max(wlen(r[j]) for r in rows), min(wlen(header[j]), 8)) * cw + 0.45 for j in range(1, len(header))]
                if sum(vals) + 2.5 <= usable_cm:
                    break
            label_need = max(wlen(x) for x in [header[0]] + [r[0] for r in rows]) * 0.2 * size / 10 + 0.45
            first = max(2.5, min(label_need, usable_cm - sum(vals)))
            widths = [first] + vals
            if sum(widths) < usable_cm and len(header) > 2:
                extra = (usable_cm - sum(widths)) / (len(header) - 1)
                widths = [first] + [v + extra for v in vals]
            tblPr = tb._tbl.tblPr
            lay = OxmlElement("w:tblLayout"); lay.set(qn("w:type"), "fixed"); tblPr.append(lay)
            for j, wcm in enumerate(widths):
                tb.columns[j].width = Cm(wcm)
                for cell in tb.columns[j].cells:
                    cell.width = Cm(wcm)
            for j, h in enumerate(header):
                c = tb.cell(0, j)
                set_font(c.paragraphs[0].add_run(str(h)), size)
                if j > 0:
                    c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
                border(c, top="single", bottom="single")
            for r_i, r in enumerate(rows, 1):
                for j, v in enumerate(r):
                    c = tb.cell(r_i, j)
                    set_font(c.paragraphs[0].add_run(str(v)), size)
                    if j > 0:
                        c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
                    if r_i == len(rows):
                        border(c, bottom="single")
            if note:
                p = doc.add_paragraph()
                set_font(p.add_run(note), 10)
            doc.add_paragraph()
        doc.save(path)


def main():
    ap = argparse.ArgumentParser(description="Build APA result tables and descriptive numbers from statistics outputs.")
    ap.add_argument("--stats-dir", required=True)
    ap.add_argument("--labels", default="", help="JSON {code: display name, '_last': 'INT', '_effects': {...}}")
    ap.add_argument("--lang", choices=["zh", "en"], default="zh")
    ap.add_argument("--out-md", required=True)
    ap.add_argument("--out-docx", default="")
    ap.add_argument("--out-numbers", default="")
    args = ap.parse_args()

    S = args.stats_dir
    f = lambda n: os.path.join(S, n)  # noqa: E731
    labels = json.load(open(args.labels, encoding="utf-8")) if args.labels else {}
    T = Tables(labels, args.lang)
    t = T.t

    def read(name):
        try:
            d = pd.read_csv(f(name))
            return d if len(d) else None
        except (FileNotFoundError, pd.errors.EmptyDataError):
            return None

    m = read("meta_results.csv")
    if m is None:
        print("NOTE: meta_results.csv is missing or empty; bivariate tables skipped.")
    else:
        m = m.sort_values("k", ascending=False, kind="stable")
        T.add(t["t_main"], [t["pair"], "k", "N", "r", t["ci"], "Q", t["I2"], t["tau2"], t["pi"], t["mag"]],
              [[T.pair(x.pair), int(x.k), f"{int(x.N):,}", apa(x.r), ci(x.LL, x.UL), f"{x.Q:,.2f}", f"{x.I2:.2f}",
                f"{x.Tau2:.3f}", ci(x.PI_LL, x.PI_UL, 2), t.get(x.Magnitude, x.Magnitude)] for x in m.itertuples()],
              t["n_main"])
        e = m[m.k >= 10]
        T.add(t["t_bias"], [t["pair"], "k", t["egger"], t["fsn"], t["thr"]],
              [[T.pair(x.pair), int(x.k), pval(x.Egger_p), f"{int(x.FailSafeN):,}", f"{5 * int(x.k) + 10:,}"] for x in e.itertuples()])
        b = read("meta_results_sensitivity.csv")
        if b is not None:
            b = b.set_index("pair")
            rows = []
            for x in m.itertuples():
                if x.pair in b.index:
                    y = b.loc[x.pair]
                    rows.append([T.pair(x.pair), int(x.k), f"{apa(x.r)} {ci(x.LL, x.UL)}", int(y.k), f"{apa(y.r)} {ci(y.LL, y.UL)}"])
            T.add(t["t_sens"], [t["pair"], f"{t['main']} k", f"{t['main']} r {t['ci']}", f"{t['withb']} k", f"{t['withb']} r {t['ci']}"], rows)

    for sf in sorted(glob.glob(f("subgroup_*.csv"))):
        g = read(os.path.basename(sf))
        if g is None:
            continue
        levels = [c[:-2] for c in g.columns if c.endswith("_k")]
        header = [t["pair"]] + sum([[f"{T.lev.get(lv, lv)} k", f"{T.lev.get(lv, lv)} r {t['ci']}"] for lv in levels], []) + ["Q_between", "p"]
        rows = []
        for x in g.to_dict("records"):
            row = [T.pair(x["pair"])]
            for lv in levels:
                row += [int(x[f"{lv}_k"]), "—" if pd.isna(x.get(f"{lv}_r")) else f"{apa(x[f'{lv}_r'])} {ci(x[f'{lv}_LL'], x[f'{lv}_UL'])}"]
            row += [stat(x["Q_between"]), pval(x["p_between"])]
            rows.append(row)
        mod = os.path.splitext(os.path.basename(sf))[0].replace("subgroup_", "")
        mod = T.mods.get(mod, mod)
        T.add(f"{t['t_sub']}：{mod}" if args.lang == "zh" else f"{t['t_sub']}: {mod}", header, rows, t["n_sub"])

    models = sorted(re.sub(r"^masem_|_fit\.csv$", "", os.path.basename(p)) for p in glob.glob(f("masem_*_fit.csv")))
    for mname in models:
        R = pd.read_csv(f(f"masem_{mname}_stage1_R.csv"), index_col=0)
        K = pd.read_csv(f(f"masem_{mname}_stage1_k.csv"), index_col=0)
        v = list(R.index)
        rows = [[f"{i + 1}. {T.name(a)}"] + ["—" if i == j else (apa(R.loc[a, c]) if j < i else str(int(K.loc[a, c])))
                                            for j, c in enumerate(v)] for i, a in enumerate(v)]
        T.add(f"{t['t_R']}（{t['model']} {mname}）" if args.lang == "zh" else f"{t['t_R']} (Model {mname})",
              [t["var"]] + [str(i + 1) for i in range(len(v))], rows, t["n_R"])
        p = pd.read_csv(f(f"masem_{mname}_stage2_paths.csv"), index_col=0)
        rows = []
        for n, x in p.iterrows():
            mm = split_path(n, v)
            if not mm:
                if n.startswith("b_"):
                    print(f"NOTE: path label {n!r} not of the form b_<FROM>_<TO> with FROM/TO in {v}; skipped in the table.")
                continue
            pv = x["Pr(>|z|)"]
            star = "***" if pv < .001 else "**" if pv < .01 else "*" if pv < .05 else ""
            rows.append([f"{T.name(mm[0])} → {T.name(mm[1])}", f"{apa(x.Estimate)}{star} {ci(x.lbound, x.ubound)}"])
        T.add(f"{t['t_paths']}（{t['model']} {mname}）" if args.lang == "zh" else f"{t['t_paths']} (Model {mname})",
              [t["path"], f"β {t['ci']}"], rows, t["n_paths"])
        if os.path.exists(f(f"masem_{mname}_indirect.csv")):
            ind = pd.read_csv(f(f"masem_{mname}_indirect.csv"), index_col=0)
            T.add(f"{t['t_ind']}（{t['model']} {mname}）" if args.lang == "zh" else f"{t['t_ind']} (Model {mname})",
                  [t["effect"], t["est"], t["ci"]],
                  [[T.eff.get(n, n), apa(x.Estimate), ci(x.LL, x.UL)] for n, x in ind.iterrows()], t["n_ind"])
    if models:
        rows = []
        for mname in models:
            x = pd.read_csv(f(f"masem_{mname}_fit.csv")).iloc[0]
            rows.append([mname, int(x.k), f"{int(x.N_total):,}", f"{x.chisq:.2f}", int(x.df), pval(x.p),
                         apa(x.RMSEA), apa(x.SRMR), apa(x.CFI), apa(x.TLI)])
        T.add(t["t_fit"], [t["model"], "k", "N", "χ²", "df", "p", "RMSEA", "SRMR", "CFI", "TLI"], rows)

    os.makedirs(os.path.dirname(os.path.abspath(args.out_md)), exist_ok=True)
    open(args.out_md, "w", encoding="utf-8").write(T.markdown())
    print(f"{len(T.items)} tables -> {args.out_md}")
    if args.out_docx:
        T.docx(args.out_docx)
        print(f"Word tables -> {args.out_docx}")

    if args.out_numbers:
        lines = []
        if os.path.exists(f("04_analysis_input.csv")):
            a = pd.read_csv(f("04_analysis_input.csv"), dtype={"study_id": str})
            per_study_n = a.groupby("study_id")["N"].max()
            lines += [f"studies_main = {a['study_id'].nunique()}", f"effects_main = {len(a)}",
                      f"N_total (sum of each study's largest N) = {int(per_study_n.sum()):,}",
                      f"N_per_study median = {f'{per_study_n.median():.1f}'.rstrip('0').rstrip('.')}, min = {int(per_study_n.min())}, max = {int(per_study_n.max())}",
                      f"multi_row_effects_collapsed = {int((a['n_rows'] > 1).sum())}"]
            if "source_type" in a.columns:
                lines.append(f"source_type = {a['source_type'].value_counts().to_dict()}")
        if m is not None:
            sig = m[m["p"] < .05] if "p" in m.columns else m
            lines += [f"pairs_analysed (k >= 3) = {len(m)}", f"pairs_significant (p < .05) = {len(sig)}",
                      f"magnitude = {m['Magnitude'].value_counts().to_dict()}",
                      f"r range = {m['r'].min():.3f} to {m['r'].max():.3f}",
                      f"I2 range = {m['I2'].min():.2f} to {m['I2'].max():.2f}"]
            eg = pd.to_numeric(m["Egger_p"], errors="coerce").dropna()
            if len(eg):
                lines.append(f"Egger p range (k >= 10, n = {len(eg)}) = {eg.min():.3f} to {eg.max():.3f}; significant = {int((eg < .05).sum())}")
            ns = m[m["p"] >= .05] if "p" in m.columns else m.iloc[0:0]
            if len(ns):
                lines.append("non-significant pairs = " + ", ".join(f"{x.pair} (k = {x.k}, r = {x.r:.3f})" for x in ns.itertuples()))
        open(args.out_numbers, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        print(f"Descriptive numbers -> {args.out_numbers}")


if __name__ == "__main__":
    main()
