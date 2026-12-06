import argparse
import csv
import math
import os
from collections import defaultdict


def normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def two_tailed_p_from_z(z: float) -> float:
    return 2.0 * (1.0 - normal_cdf(abs(z)))


def chi2_sf_approx(q: float, df: int) -> float:
    """Wilson-Hilferty approximation for chi-square survival function."""
    if df <= 0 or q <= 0:
        return 1.0
    z = ((q / df) ** (1.0 / 3.0) - (1.0 - 2.0 / (9.0 * df))) / math.sqrt(2.0 / (9.0 * df))
    return 1.0 - normal_cdf(z)


def analyze_path(records):
    k = len(records)
    if k < 2:
        return None

    total_n = sum(r["N"] for r in records)
    zs = []
    vs = []
    ws_fe = []

    for rec in records:
        r_val = max(min(rec["r"], 0.999999), -0.999999)
        n_val = rec["N"]
        if n_val <= 3:
            continue
        z = 0.5 * math.log((1.0 + r_val) / (1.0 - r_val))
        v = 1.0 / (n_val - 3.0)
        zs.append(z)
        vs.append(v)
        ws_fe.append(1.0 / v)

    k = len(zs)
    if k < 2:
        return None

    sum_w = sum(ws_fe)
    sum_w2 = sum(w * w for w in ws_fe)
    mean_z_fe = sum(w * z for w, z in zip(ws_fe, zs)) / sum_w

    # Heterogeneity Q, I^2, Tau^2 (DerSimonian-Laird)
    Q = sum(w * ((z - mean_z_fe) ** 2) for w, z in zip(ws_fe, zs))
    df = k - 1
    p_Q = chi2_sf_approx(Q, df)
    C = sum_w - (sum_w2 / sum_w)
    tau2 = max(0.0, (Q - df) / C) if C > 0 else 0.0
    I2 = max(0.0, ((Q - df) / Q) * 100.0) if Q > 0 else 0.0

    # Random-effects model
    ws_re = [1.0 / (v + tau2) for v in vs]
    sum_w_re = sum(ws_re)
    mean_z_re = sum(w * z for w, z in zip(ws_re, zs)) / sum_w_re
    se_re = math.sqrt(1.0 / sum_w_re)
    z_stat = mean_z_re / se_re
    p_val = two_tailed_p_from_z(z_stat)

    ll_z = mean_z_re - 1.96 * se_re
    ul_z = mean_z_re + 1.96 * se_re

    pooled_r = math.tanh(mean_z_re)
    ll_r = math.tanh(ll_z)
    ul_r = math.tanh(ul_z)

    # Rosenthal Fail-Safe N (alpha = 0.05, two-tailed z_crit = 1.96)
    study_zs = [z / math.sqrt(v) for z, v in zip(zs, vs)]
    sum_study_z = sum(study_zs)
    fsn = max(0, int(math.floor(((sum_study_z / 1.96) ** 2) - k)))
    fsn_threshold = 5 * k + 10

    # Cohen (1988) magnitude
    abs_r = abs(pooled_r)
    if abs_r >= 0.50:
        magnitude = "High"
    elif abs_r >= 0.30:
        magnitude = "Medium"
    else:
        magnitude = "Low"

    return {
        "k": k,
        "N": total_n,
        "r": round(pooled_r, 4),
        "LL": round(ll_r, 4),
        "UL": round(ul_r, 4),
        "z_value": round(z_stat, 4),
        "p_value": round(p_val, 6),
        "Q": round(Q, 3),
        "p_Q": round(p_Q, 6),
        "I2": round(I2, 2),
        "Tau2": round(tau2, 4),
        "FailSafeN": fsn,
        "FSN_Threshold_5k10": fsn_threshold,
        "FSN_Pass": fsn > fsn_threshold,
        "Magnitude": magnitude,
    }


def main():
    parser = argparse.ArgumentParser(description="Run random-effects meta-analysis on coding sheet CSV.")
    parser.add_argument("--input", required=True, help="Path to coding sheet CSV (columns: path, r, N)")
    parser.add_argument("--output-dir", default="outputs/stats", help="Directory for output files")
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    grouped = defaultdict(list)

    with open(args.input, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if (row.get("status") or "").strip().upper() == "NEEDS_REVIEW":
                continue
            try:
                path = row["path"].strip()
                r_val = float(row["r"])
                n_val = int(float(row["N"]))
                grouped[path].append({"r": r_val, "N": n_val})
            except (KeyError, ValueError):
                continue

    results = []
    for path, recs in grouped.items():
        res = analyze_path(recs)
        if res:
            res["path"] = path
            results.append(res)

    out_csv = os.path.join(args.output_dir, "meta_results.csv")
    fieldnames = [
        "path", "k", "N", "r", "LL", "UL", "z_value", "p_value",
        "Q", "p_Q", "I2", "Tau2", "FailSafeN", "FSN_Threshold_5k10", "FSN_Pass", "Magnitude",
    ]
    with open(out_csv, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    out_md = os.path.join(args.output_dir, "summary_table.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("| Path | k | N | Pooled r | 95% CI | p | Q | I² (%) | Tau² | Fail-Safe N | Pass (5k+10) | Magnitude |\n")
        f.write("|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---|---|\n")
        for r in results:
            f.write(
                f"| {r['path']} | {r['k']} | {r['N']} | {r['r']:.3f} | "
                f"[{r['LL']:.3f}, {r['UL']:.3f}] | {r['p_value']:.4f} | {r['Q']:.2f} | "
                f"{r['I2']:.2f} | {r['Tau2']:.4f} | {r['FailSafeN']} | "
                f"{'Yes' if r['FSN_Pass'] else 'No'} | {r['Magnitude']} |\n"
            )

    print(f"Analyzed {len(results)} paths.")
    print(f"CSV saved to: {out_csv}")
    print(f"Markdown table saved to: {out_md}")


if __name__ == "__main__":
    main()
