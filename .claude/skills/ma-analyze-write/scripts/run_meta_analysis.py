"""Random-effects meta-analysis runner for ma-analyze-write (v2.1).

Safeguards & statistical fixes verified against Paper 1 (176 studies, N=56,761):
1. Strict status gate: ONLY status == 'OK' rows enter analysis; logs blocked counts.
2. Unordered construct-pair normalization: 'PU <-> PEOU' and 'PEOU -> PU' map to 'PEOU|PU'.
3. Optional outcome merging (--merge-outcomes CI,BI=INT): pools specified outcomes and drops
   within-study self-pairs (e.g., CI <-> BI).
4. External construct-validity whitelist/denylist (--construct-mapping + --construct-rules JSON):
   filters out mismatched/ambiguous original construct mappings and writes 04_construct_exclusions.csv.
5. Study-level Fisher's z aggregation: aggregates multiple rows per (study_id, pair) by averaging
   Fisher's z and taking max(N), guaranteeing 1 independent effect size per study x pair.
6. Main (r-only) vs. Sensitivity (r + beta_converted) split + 95% PI + Fail-Safe N + Egger's test.
"""
import argparse
import json
import math
import os
import re
import numpy as np
import pandas as pd
from scipy import stats

CORR_SOURCE_TYPES = {"correlation_r", "fornell_larcker_r", "correlation_matrix", "fornell_larcker"}


def split_pair(text: str):
    s = str(text or "").strip()
    if not s:
        return []
    if re.search(r"<->|->|<-|\|", s):
        parts = re.split(r"\s*(?:<->|->|<-|\|)\s*", s)
    else:
        parts = re.split(r"\s*_\s*", s)
    return [p.strip() for p in parts if p.strip()]


def parse_merge_outcomes(spec: str):
    """Parse e.g. 'CI,BI=INT' or 'CI,BI=INT;PU,PE=PU' into dict {'CI': 'INT', 'BI': 'INT'}."""
    mapping = {}
    if not spec:
        return mapping
    for clause in spec.split(";"):
        clause = clause.strip()
        if "=" not in clause:
            continue
        lhs, rhs = clause.split("=", 1)
        target = rhs.strip()
        for src in lhs.split(","):
            src = src.strip()
            if src:
                mapping[src] = target
    return mapping


def apply_construct_rules(mapping_csv: str, rules_json: str, out_dir: str):
    """Evaluate 03_construct_mapping.csv against ALLOW/DENY regex rules.
    Returns (keep_set, valid_codes_set). A (study_id, code) is kept iff >=1 original name
    matches allow[code] and NONE matches deny[code].
    """
    with open(rules_json, "r", encoding="utf-8") as f:
        rules = json.load(f)
    allow = rules.get("allow") or rules.get("ALLOW") or {}
    deny = rules.get("deny") or rules.get("DENY") or {}

    m = pd.read_csv(mapping_csv, dtype=str).fillna("")
    if "study_id" not in m.columns or "standard_name" not in m.columns or "original_name" not in m.columns:
        raise ValueError("construct_mapping CSV must contain columns: study_id, standard_name, original_name")
    m["name"] = m["original_name"].str.lower().str.strip()

    keep, log = set(), []
    for (sid, code), g in m.groupby(["study_id", "standard_name"]):
        if code not in allow:
            continue
        names = list(g["name"])
        a_pat = allow[code]
        d_pat = deny.get(code, r"$^")
        ok = [n for n in names if re.search(a_pat, n) and not re.search(d_pat, n)]
        bad = [n for n in names if n not in ok]
        if ok and not bad:
            keep.add((sid, code))
        elif ok and bad:
            log.append({"study_id": sid, "code": code, "decision": "EXCLUDED_AMBIGUOUS", "names": " ; ".join(names)})
        else:
            log.append({"study_id": sid, "code": code, "decision": "EXCLUDED_MISMATCH", "names": " ; ".join(names)})

    excl_path = os.path.join(out_dir, "04_construct_exclusions.csv")
    pd.DataFrame(log).to_csv(excl_path, index=False, encoding="utf-8-sig")
    print(f"Construct whitelist applied: kept {len(keep)} (study, construct) pairs; excluded {len(log)} -> {excl_path}")
    return keep, set(allow.keys())


def prepare_study_level(df: pd.DataFrame, outcome_map: dict, keep_set=None, valid_codes=None, moderators=()):
    """Normalize unordered pairs, apply optional construct whitelist & outcome merging,
    and aggregate to 1 independent effect size per (study_id, pair) via mean Fisher's z and max(N).
    """
    pair_col = "pair" if "pair" in df.columns else "path"
    rows = []
    for _, x in df.iterrows():
        raw_parts = split_pair(x[pair_col])
        if len(raw_parts) != 2:
            continue
        if valid_codes is not None and not all(p in valid_codes for p in raw_parts):
            continue
        if keep_set is not None and not all((x["study_id"], p) in keep_set for p in raw_parts):
            continue

        orig_outcomes = [p for p in raw_parts if p in outcome_map]
        outcome_tag = orig_outcomes[0] if len(orig_outcomes) == 1 else ""
        mapped = sorted({outcome_map.get(p, p) for p in raw_parts})
        if len(mapped) != 2:
            # Drop within-study self-pair (e.g., CI <-> BI when both map to INT)
            continue
        rows.append({
            "study_id": x["study_id"],
            "author_year": x.get("author_year", ""),
            "pair": f"{mapped[0]}|{mapped[1]}",
            "r": float(x["r"]),
            "N": float(x["N"]),
            "source_type": x.get("source_type", ""),
            "outcome": outcome_tag,
            **{f"mod_{m}": str(x.get(m, "") or "").strip() for m in moderators},
        })

    if not rows:
        return pd.DataFrame(columns=["study_id", "pair", "z", "r", "N", "n_rows", "source_type", "outcome"]
                            + [f"mod_{m}" for m in moderators])

    e = pd.DataFrame(rows)
    e["z"] = np.arctanh(np.clip(e["r"].values, -0.999, 0.999))
    agg = e.groupby(["study_id", "pair"], as_index=False).agg(
        author_year=("author_year", "first"),
        z=("z", "mean"),
        N=("N", "max"),
        n_rows=("z", "size"),
        source_type=("source_type", lambda s: ";".join(sorted(set(s)))),
        outcome=("outcome", lambda s: "+".join(sorted(set(v for v in s if v)))),
        **{f"mod_{m}": (f"mod_{m}", lambda s: "+".join(sorted(set(v for v in s if v)))) for m in moderators},
    )
    agg["r"] = np.tanh(agg["z"])
    return agg


def dl_meta_from_z(z_vals, n_vals):
    z = np.asarray(z_vals, float)
    n_vals = np.asarray(n_vals, float)
    v = 1.0 / (n_vals - 3.0)
    k = len(z)
    w = 1.0 / v
    z_fe = float(np.sum(w * z) / np.sum(w))
    Q = float(np.sum(w * (z - z_fe) ** 2))
    df = max(k - 1, 1)
    p_Q = float(1.0 - stats.chi2.cdf(Q, df)) if k > 1 else np.nan
    C = float(np.sum(w) - np.sum(w ** 2) / np.sum(w))
    tau2 = max(0.0, (Q - (k - 1)) / C) if k > 1 and C > 0 else 0.0
    I2 = max(0.0, (Q - (k - 1)) / Q * 100.0) if k > 1 and Q > 0 else 0.0

    w_re = 1.0 / (v + tau2)
    z_re = float(np.sum(w_re * z) / np.sum(w_re))
    se_re = math.sqrt(1.0 / float(np.sum(w_re)))
    z_stat = z_re / se_re
    p_val = float(2.0 * stats.norm.sf(abs(z_stat)))

    r_re = math.tanh(z_re)
    ci_l = math.tanh(z_re - 1.96 * se_re)
    ci_u = math.tanh(z_re + 1.96 * se_re)

    # 95% Prediction Interval (Higgins et al., 2009)
    if k >= 3:
        t_crit = stats.t.ppf(0.975, k - 2)
        pi_l = math.tanh(z_re - t_crit * math.sqrt(tau2 + se_re ** 2))
        pi_u = math.tanh(z_re + t_crit * math.sqrt(tau2 + se_re ** 2))
    else:
        pi_l, pi_u = np.nan, np.nan

    # Rosenthal Fail-Safe N (one-tailed alpha = .05)
    zi = z / np.sqrt(v)
    fsn = max(0, int(math.floor((zi.sum() / 1.645) ** 2 - k)))

    # Egger's regression test (k >= 10)
    egger_p = np.nan
    if k >= 10:
        prec = 1.0 / np.sqrt(v)
        reg = stats.linregress(prec, zi)
        X = np.column_stack([np.ones(k), prec])
        resid = zi - (reg.intercept + reg.slope * prec)
        s2 = float(np.sum(resid ** 2)) / (k - 2)
        cov = s2 * np.linalg.inv(X.T @ X)
        se_int = math.sqrt(cov[0, 0])
        t_int = reg.intercept / se_int if se_int > 0 else 0.0
        egger_p = float(2.0 * stats.t.sf(abs(t_int), k - 2))

    mag = "High" if abs(r_re) >= 0.50 else ("Medium" if abs(r_re) >= 0.30 else "Low")
    return {
        "k": k, "N": int(np.sum(n_vals)),
        "r": round(r_re, 4), "LL": round(ci_l, 4), "UL": round(ci_u, 4),
        "z": round(z_stat, 4), "p": round(p_val, 6),
        "Q": round(Q, 4), "p_Q": round(p_Q, 6) if not np.isnan(p_Q) else "",
        "I2": round(I2, 4), "Tau2": round(tau2, 4),
        "PI_LL": round(pi_l, 4) if not np.isnan(pi_l) else "",
        "PI_UL": round(pi_u, 4) if not np.isnan(pi_u) else "",
        "FailSafeN": fsn, "Pass_5k10": "Yes" if fsn > (5 * k + 10) else "No",
        "Egger_p": round(egger_p, 4) if not np.isnan(egger_p) else "",
        "Magnitude": mag,
    }


def run_on_agg(agg_df: pd.DataFrame, min_k: int = 3):
    out = []
    for pair, g in agg_df.groupby("pair"):
        if len(g) < min_k:
            continue
        res = dl_meta_from_z(g["z"].values, g["N"].values)
        out.append({"pair": pair, **res})
    if not out:
        return pd.DataFrame()
    return pd.DataFrame(out).sort_values(["k", "pair"], ascending=[False, True]).reset_index(drop=True)


def main():
    ap = argparse.ArgumentParser(description="Run random-effects meta-analysis on verified coding sheet CSV (v2.1).")
    ap.add_argument("--input", required=True, help="Verified coding sheet CSV")
    ap.add_argument("--output-dir", required=True, help="Output directory for CSV/MD results")
    ap.add_argument("--min-k", type=int, default=3, help="Minimum independent studies k per pair (default: 3)")
    ap.add_argument("--construct-mapping", default="", help="Optional 03_construct_mapping.csv for construct whitelist filtering")
    ap.add_argument("--construct-rules", default="", help="Optional JSON file with allow/deny regex rules per standard construct")
    ap.add_argument("--merge-outcomes", default="", help="Optional outcome merge spec, e.g. 'CI,BI=INT'")
    ap.add_argument("--moderators", default="", help="Comma-separated coding-sheet columns to carry into 04_analysis_input.csv as mod_<col> (for run_moderator_analysis.py), e.g. country,sample_type")
    ap.add_argument("--include-beta-in-main", action="store_true", help="Include beta_converted in main analysis (default: r-only main + separate sensitivity file)")
    args = ap.parse_args()
    if bool(args.construct_mapping) != bool(args.construct_rules):
        ap.error("--construct-mapping and --construct-rules must be given together (whitelist would otherwise be silently skipped)")

    os.makedirs(args.output_dir, exist_ok=True)
    raw = pd.read_csv(args.input, dtype=str).fillna("")

    if "status" in raw.columns:
        blocked = raw[raw["status"] != "OK"]
        if len(blocked) > 0:
            print("BLOCKED non-OK rows (excluded from stats):", blocked["status"].value_counts().to_dict())
        df = raw[raw["status"] == "OK"].copy()
    else:
        df = raw.copy()

    df["r"] = pd.to_numeric(df["r"], errors="coerce")
    df["N"] = pd.to_numeric(df["N"], errors="coerce")
    drop_reasons = {
        "r_not_numeric": df["r"].isna(),
        "N_missing": df["r"].notna() & df["N"].isna(),
        "abs_r_ge_1": df["r"].notna() & df["N"].notna() & (df["r"].abs() >= 1),
        "N_le_3": df["r"].notna() & df["N"].notna() & (df["r"].abs() < 1) & (df["N"] <= 3),
    }
    dropped = {k: int(v.sum()) for k, v in drop_reasons.items() if int(v.sum()) > 0}
    if dropped:
        print("DROPPED invalid OK rows (r/N unusable):", dropped)
    bad = pd.Series(False, index=df.index)
    for v in drop_reasons.values():
        bad |= v
    df = df[~bad].copy()

    keep_set, valid_codes = None, None
    if args.construct_mapping and args.construct_rules:
        keep_set, valid_codes = apply_construct_rules(args.construct_mapping, args.construct_rules, args.output_dir)

    outcome_map = parse_merge_outcomes(args.merge_outcomes)

    if not args.include_beta_in_main and "source_type" in df.columns:
        main_raw = df[df["source_type"].isin(CORR_SOURCE_TYPES)].copy()
        sens_raw = df.copy()
    else:
        main_raw = df.copy()
        sens_raw = None

    moderators = [m.strip() for m in args.moderators.split(",") if m.strip()]
    missing = [m for m in moderators if m not in df.columns]
    if missing:
        ap.error(f"--moderators column(s) not in coding sheet: {missing}")
    agg_main = prepare_study_level(main_raw, outcome_map, keep_set, valid_codes, moderators)
    agg_main.to_csv(os.path.join(args.output_dir, "04_analysis_input.csv"), index=False, encoding="utf-8-sig")
    if len(agg_main):
        ab = agg_main["pair"].str.split("|", expand=True)
        agg_main.assign(A=ab[0], B=ab[1])[["study_id", "A", "B", "r", "N", "outcome"]].to_csv(
            os.path.join(args.output_dir, "masem_input_long.csv"), index=False, encoding="utf-8-sig")
    multi_count = int((agg_main["n_rows"] > 1).sum())
    print(f"Study-level aggregation: {len(main_raw)} rows -> {len(agg_main)} unique (study x pair) effects (collapsed {multi_count} multi-row pairs via Fisher z mean).")

    res_main = run_on_agg(agg_main, min_k=args.min_k)
    if res_main.empty:
        print(f"WARNING: main analysis produced 0 pairs (no pair reached k >= {args.min_k} with r-only data). "
              "Check status/source_type filters; beta-only studies appear only in the sensitivity file.")
    main_csv = os.path.join(args.output_dir, "meta_results.csv")
    res_main.to_csv(main_csv, index=False, encoding="utf-8-sig")

    if sens_raw is not None and len(sens_raw) > len(main_raw):
        agg_sens = prepare_study_level(sens_raw, outcome_map, keep_set, valid_codes, moderators)
        res_sens = run_on_agg(agg_sens, min_k=args.min_k)
        sens_csv = os.path.join(args.output_dir, "meta_results_sensitivity.csv")
        res_sens.to_csv(sens_csv, index=False, encoding="utf-8-sig")
        print(f"Sensitivity (r + beta) saved to: {sens_csv} ({len(res_sens)} pairs)")

    md_lines = [
        "| Pair | k | N | Pooled r | 95% CI | p | Q | I² (%) | Tau² | 95% PI | Fail-Safe N | Egger p | Magnitude |",
        "|---|---:|---:|---:|---|---:|---:|---:|---:|---|---:|---:|---|",
    ]
    for _, r in res_main.iterrows():
        pi_str = f"[{r['PI_LL']}, {r['PI_UL']}]" if r["PI_LL"] != "" else "—"
        ep_str = f"{r['Egger_p']}" if r["Egger_p"] != "" else "—"
        md_lines.append(
            f"| {r['pair']} | {r['k']} | {r['N']} | {r['r']:.3f} | [{r['LL']:.3f}, {r['UL']:.3f}] | {r['p']:.4f} | {r['Q']:.2f} | {r['I2']:.2f} | {r['Tau2']:.4f} | {pi_str} | {r['FailSafeN']} ({r['Pass_5k10']}) | {ep_str} | {r['Magnitude']} |"
        )
    with open(os.path.join(args.output_dir, "summary_table.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")

    print(f"Analyzed {len(res_main)} pairs (main). Saved to: {main_csv}")


if __name__ == "__main__":
    main()
