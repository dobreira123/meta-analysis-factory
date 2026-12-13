"""Post-extraction verification for ma-extract-code coding sheets (v2).

Checks every extracted row back against the original PDF:
1. Value verification: raw_value (or r) must literally appear in the PDF.
   - Found on cited page -> value_check = 'verified'
   - Found on another page -> value_check = 'page_corrected' (lists actual pages)
   - Found nowhere in PDF -> value_check = 'NOT_FOUND', status = 'FABRICATED_OR_NOT_FOUND'
2. Sample size N verification: N must literally appear in the PDF; else N_check = 'N_NOT_FOUND', status = 'NEEDS_REVIEW'.
3. Table-source verification: inspects nearest preceding Table caption / header.
   - If source_type is a correlation (correlation_r / fornell_larcker_r / correlation_matrix / fornell_larcker)
     and ALL occurrences lie strictly inside HTMT tables -> status = 'HTMT_NOT_R'.
4. Sign verification: detects minus sign in PDF when coded value is positive -> sign_check = 'SIGN_LOST', status = 'NEEDS_REVIEW'.
5. Duplicate pairs: when a study reports both r and beta for the same unordered construct pair,
   keeps r and marks the beta row 'superseded_by_r'.
6. Metadata join: normalizes filename index as integer (fixes zero-padding mismatch e.g. '02_' == 2).

Usage:
  python verify_coding.py --coding outputs/03_coding_sheet.csv --pdf-dir pdfs \
      --screened outputs/02_screened_papers.csv --out outputs/03_coding_sheet_verified.csv
"""
import argparse
import os
import re
import warnings

warnings.filterwarnings("ignore")
import fitz  # PyMuPDF
import pandas as pd


CORR_SOURCE_TYPES = {"correlation_r", "fornell_larcker_r", "correlation_matrix", "fornell_larcker"}
CAPTION_RE = re.compile(r"(?i)\btable\s*\d+[.:]?[^\n]{0,160}")


def value_variants(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return []
    out = set()
    for nd in (2, 3, 4):
        s = f"{f:.{nd}f}"
        out.add(s)
        if s.startswith("0."):
            out.add(s[1:])
        if s.startswith("-0."):
            out.add("-" + s[2:])
            out.add("−" + s[2:])  # unicode minus
    # Also include stripped trailing zeros (e.g., 0.70 -> 0.7 / .7)
    s_trim = f"{f:g}"
    out.add(s_trim)
    if s_trim.startswith("0."):
        out.add(s_trim[1:])
    return sorted(out, key=len, reverse=True)


def n_variants(n):
    try:
        i = int(float(n))
    except (TypeError, ValueError):
        return []
    return [str(i), f"{i:,}"]


def found_in(text, variants):
    for v in variants:
        if re.search(r"(?<![\d.])" + re.escape(v) + r"(?!\d)", text):
            return True
    return False


def locate(text, variants):
    """Return list of (start, sign) for every occurrence of abs(value); sign '-' if minus precedes it."""
    out = []
    seen = set()
    for v in variants:
        if v.startswith("-") or v.startswith("−"):
            continue
        for m in re.finditer(r"(?<![\d.])" + re.escape(v) + r"(?!\d)", text):
            if m.start() in seen:
                continue
            seen.add(m.start())
            pre = text[max(0, m.start() - 3):m.start()]
            out.append((m.start(), "-" if re.search(r"[-−–]\s*$", pre) else "+"))
    return out


def caption_class(text, pos):
    """Classify nearest preceding Table caption / header segment."""
    caps = [m for m in CAPTION_RE.finditer(text) if m.start() < pos]
    cap = caps[-1].group(0).lower() if caps else ""
    if "htmt" in cap or "heterotrait" in cap:
        return "HTMT"
    if "fornell" in cap or "larcker" in cap:
        return "FL"
    if "correlation" in cap:
        return "COR"
    seg = text[(caps[-1].start() if caps else max(0, pos - 1500)):pos].lower()
    if "htmt" in seg or "heterotrait" in seg:
        return "HTMT?"
    if "fornell" in seg or "larcker" in seg:
        return "FL?"
    return "unknown"


def cited_page(page_table):
    m = re.search(r"p\.?\s*(\d+)", str(page_table or ""))
    return int(m.group(1)) if m else None


def pair_key(path):
    s = str(path or "")
    if re.search(r"<->|->|<-|\|", s):
        parts = re.split(r"\s*(?:<->|->|<-|\|)\s*", s)
    else:
        parts = re.split(r"\s*_\s*", s)
    return "|".join(sorted(p.strip() for p in parts if p.strip()))


def norm_int_idx(s):
    m = re.match(r"^(\d+)_", str(s or ""))
    return str(int(m.group(1))) if m else ""


def main():
    ap = argparse.ArgumentParser(description="Verify extracted meta-analysis coding sheet against original PDFs.")
    ap.add_argument("--coding", required=True, help="Input coding sheet CSV")
    ap.add_argument("--pdf-dir", required=True, help="Directory containing PDF files")
    ap.add_argument("--screened", default="", help="Optional screened CSV to join year/journal/doi")
    ap.add_argument("--out", required=True, help="Output verified coding sheet CSV")
    a = ap.parse_args()

    d = pd.read_csv(a.coding, dtype=str).fillna("")
    val_col = "raw_value" if "raw_value" in d.columns else "r"
    fname_col = "filename" if "filename" in d.columns else ("pdf_file" if "pdf_file" in d.columns else "")
    if not fname_col:
        raise ValueError("Coding CSV must contain a 'filename' (or 'pdf_file') column pointing to the PDF in --pdf-dir.")

    cache = {}

    def pages(fname):
        if fname not in cache:
            fpath = os.path.join(a.pdf_dir, fname)
            try:
                doc = fitz.open(fpath)
                cache[fname] = [p.get_text() for p in doc]
                doc.close()
            except Exception:
                cache[fname] = []
        return cache[fname]

    checks, pages_found, n_checks = [], [], []
    for _, r in d.iterrows():
        pg = pages(r[fname_col])
        vv = value_variants(r[val_col])
        cp = cited_page(r.get("page_table", ""))
        if not vv or not pg:
            checks.append("no_value" if not vv else "pdf_unreadable")
            pages_found.append("")
        elif cp and 1 <= cp <= len(pg) and found_in(pg[cp - 1], vv):
            checks.append("verified")
            pages_found.append(str(cp))
        else:
            hits = [i + 1 for i, t in enumerate(pg) if found_in(t, vv)]
            if hits:
                checks.append("page_corrected")
                pages_found.append(",".join(map(str, hits[:5])))
            else:
                checks.append("NOT_FOUND")
                pages_found.append("")

        nv = n_variants(r.get("N", ""))
        n_checks.append(
            "verified" if nv and pg and any(found_in(t, nv) for t in pg) else ("no_N" if not nv else "N_NOT_FOUND")
        )

    d["value_check"] = checks
    d["value_pdf_pages"] = pages_found
    d["N_check"] = n_checks

    tsrc, sign = [], []
    for (_, r), pf in zip(d.iterrows(), pages_found):
        pg = pages(r[fname_col])
        vv = value_variants(r[val_col])
        classes, signs = set(), set()
        for p in [int(x) for x in str(pf).split(",") if x.isdigit()]:
            if p <= len(pg):
                for pos, sg in locate(pg[p - 1], vv):
                    classes.add(caption_class(pg[p - 1], pos))
                    signs.add(sg)
        tsrc.append("|".join(sorted(classes)))
        try:
            coded_neg = float(r[val_col]) < 0
        except ValueError:
            coded_neg = False
        if not signs:
            sign.append("")
        elif coded_neg or signs == {"+"}:
            sign.append("ok")
        elif signs == {"-"}:
            sign.append("SIGN_LOST")
        else:
            sign.append("ambiguous")

    d["table_source"] = tsrc
    d["sign_check"] = sign
    if "status" not in d.columns:
        d["status"] = "OK"

    is_corr = d["source_type"].isin(CORR_SOURCE_TYPES)
    only_htmt = d["table_source"].map(lambda s: bool(s) and all(c.startswith("HTMT") for c in s.split("|")))
    d.loc[is_corr & only_htmt, "status"] = "HTMT_NOT_R"
    d.loc[d["sign_check"] == "SIGN_LOST", "status"] = "NEEDS_REVIEW"
    d.loc[d["N_check"] == "N_NOT_FOUND", "status"] = "NEEDS_REVIEW"
    d.loc[d["value_check"] == "NOT_FOUND", "status"] = "FABRICATED_OR_NOT_FOUND"

    # Prefer r over beta for same study x unordered construct pair
    d["pair"] = d["path"].map(pair_key)
    is_r = is_corr & (d["status"] == "OK")
    r_pairs = set(zip(d.loc[is_r, "study_id"], d.loc[is_r, "pair"]))
    sup = (~is_r) & (d["status"] == "OK") & d.apply(lambda x: (x["study_id"], x["pair"]) in r_pairs, axis=1)
    d.loc[sup, "status"] = "superseded_by_r"

    # Optional metadata join with integer-normalized file_idx (fixes 02_ vs 2 mismatch)
    if a.screened and os.path.exists(a.screened):
        s = pd.read_csv(a.screened, dtype=str).fillna("")
        inc = s[s["decision"] == "Include"].reset_index(drop=True)
        inc["file_idx"] = (inc.index + 1).astype(str)
        d["file_idx"] = d[fname_col].map(norm_int_idx)
        for col in ("year", "journal", "doi"):
            if col in d.columns:
                d = d.drop(columns=[col])
        d = d.merge(inc[["file_idx", "year", "journal", "doi"]], on="file_idx", how="left")

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    d.to_csv(a.out, index=False, encoding="utf-8-sig")
    print("Total rows:", len(d))
    print("value_check:", d["value_check"].value_counts().to_dict())
    print("N_check:", d["N_check"].value_counts().to_dict())
    print("status:", d["status"].value_counts().to_dict())
    print("sign_check:", d["sign_check"].value_counts().to_dict())


if __name__ == "__main__":
    main()
