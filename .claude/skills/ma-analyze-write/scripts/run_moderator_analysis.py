#!/usr/bin/env python3
"""
Categorical moderator (subgroup) analysis for each construct pair.

Input is 04_analysis_input.csv from run_meta_analysis.py (one effect per study x pair, r-only main data).
For each pair, a random-effects model (DerSimonian-Laird, same estimator as the main analysis) is fitted
separately within each moderator level; the levels are compared with the between-groups test
Q_between = sum w_j (z_j - z_bar)^2, w_j = 1 / SE_j^2, df = (number of levels - 1)
(Borenstein et al., 2009, separate tau^2 per subgroup).

Moderator columns available in 04_analysis_input.csv:
  outcome      : the outcome code before merging (e.g. CI / BI) when --merge-outcomes was used
  source_type  : correlation_r / fornell_larcker_r (studies mixing sources appear as "a;b")
  mod_<col>    : any coding-sheet column passed to run_meta_analysis.py --moderators
Effects whose level is empty, or mixes several levels ("A+B", "a;b"), are left out of the comparison and
counted in the column "excluded_mixed_or_blank" so they can be reported.

Example:
  python <SKILL_DIR>/scripts/run_moderator_analysis.py --input outputs/stats/04_analysis_input.csv \
      --moderator outcome --levels CI,BI --pair-filter INT --output outputs/stats/subgroup_outcome.csv
"""
import argparse
import math
import os
import sys

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_meta_analysis import dl_meta_from_z  # noqa: E402


def re_center(z, n):
    """Random-effects mean (Fisher z) and its SE, DerSimonian-Laird."""
    z = np.asarray(z, float)
    v = 1.0 / (np.asarray(n, float) - 3.0)
    w = 1.0 / v
    k = len(z)
    zf = np.sum(w * z) / np.sum(w)
    Q = np.sum(w * (z - zf) ** 2)
    C = np.sum(w) - np.sum(w ** 2) / np.sum(w)
    tau2 = max(0.0, (Q - (k - 1)) / C) if k > 1 and C > 0 else 0.0
    wr = 1.0 / (v + tau2)
    return float(np.sum(wr * z) / np.sum(wr)), math.sqrt(1.0 / float(np.sum(wr)))


def main():
    ap = argparse.ArgumentParser(description="Subgroup (categorical moderator) analysis per construct pair.")
    ap.add_argument("--input", required=True, help="04_analysis_input.csv from run_meta_analysis.py")
    ap.add_argument("--moderator", required=True, help="Column to compare, e.g. outcome, source_type, mod_country")
    ap.add_argument("--levels", default="", help="Comma-separated levels to compare (default: every single, non-mixed level)")
    ap.add_argument("--min-k-group", type=int, default=2, help="Minimum studies within a level (default 2)")
    ap.add_argument("--pair-filter", default="", help="Only pairs containing this construct code, e.g. INT")
    ap.add_argument("--complete-only", action="store_true", help="Keep only pairs where every level reaches --min-k-group")
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    d = pd.read_csv(args.input, dtype={"study_id": str})
    if args.moderator not in d.columns:
        sys.exit(f"Column '{args.moderator}' not in {args.input}. Available: {list(d.columns)}")
    d[args.moderator] = d[args.moderator].fillna("").astype(str).str.strip()
    if args.pair_filter:
        d = d[d["pair"].str.split("|").apply(lambda p: args.pair_filter in p)]
    if args.levels:
        levels = [x.strip() for x in args.levels.split(",") if x.strip()]
    else:
        levels = sorted(v for v in d[args.moderator].unique() if v and "+" not in v and ";" not in v)
    if len(levels) < 2:
        sys.exit(f"Need at least two levels to compare; found {levels}.")

    rows = []
    for pair, g in d.groupby("pair"):
        row = {"pair": pair}
        parts = {}
        for lab in levels:
            gg = g[g[args.moderator] == lab]
            row[f"{lab}_k"] = len(gg)
            if len(gg) >= args.min_k_group:
                res = dl_meta_from_z(gg["z"].values, gg["N"].values)
                parts[lab] = re_center(gg["z"].values, gg["N"].values)
                row.update({f"{lab}_N": res["N"], f"{lab}_r": res["r"], f"{lab}_LL": res["LL"],
                            f"{lab}_UL": res["UL"], f"{lab}_I2": res["I2"]})
            else:
                row.update({f"{lab}_N": np.nan, f"{lab}_r": np.nan, f"{lab}_LL": np.nan,
                            f"{lab}_UL": np.nan, f"{lab}_I2": np.nan})
        if args.complete_only and len(parts) < len(levels):
            continue
        if not parts:
            continue
        if len(parts) >= 2:
            ms = np.array([parts[l][0] for l in parts])
            w = 1.0 / np.array([parts[l][1] for l in parts]) ** 2
            mm = np.sum(w * ms) / np.sum(w)
            qb = float(np.sum(w * (ms - mm) ** 2))
            dfb = len(parts) - 1
            row.update({"Q_between": round(qb, 4), "df_between": dfb, "p_between": round(float(stats.chi2.sf(qb, dfb)), 4)})
        else:
            row.update({"Q_between": np.nan, "df_between": np.nan, "p_between": np.nan})
        row["levels_compared"] = "+".join(parts)
        row["excluded_mixed_or_blank"] = int((~g[args.moderator].isin(levels)).sum())
        rows.append(row)

    out = pd.DataFrame(rows)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    out.to_csv(args.output, index=False, encoding="utf-8-sig")
    n_test = int(out["Q_between"].notna().sum()) if len(out) else 0
    n_sig = int((out["p_between"] < .05).sum()) if len(out) else 0
    print(f"Moderator '{args.moderator}' levels {levels}: {len(out)} pairs listed, {n_test} tested, {n_sig} significant (p < .05).")
    if n_test >= 5:
        print("NOTE: several pairs were tested; interpret single significant results cautiously (multiple comparisons).")
    tested = out[out["Q_between"].notna()] if "Q_between" in out.columns else out.iloc[0:0]
    small = sum(any(r.get(f"{lv}_k", 99) <= 5 for lv in levels) for _, r in tested.iterrows())
    if small:
        print(f"NOTE: {small} tested pair(s) have a level with k <= 5; tau^2 per level is imprecise and power is low.")
    print(f"Saved: {args.output}")


if __name__ == "__main__":
    main()
