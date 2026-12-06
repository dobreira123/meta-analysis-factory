import argparse
import csv
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request


HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/pdf,application/octet-stream,*/*",
}


def safe_filename(idx: int, year: str, authors: str, title: str) -> str:
    first_author = (authors.split(";")[0].strip().split()[-1] if authors.strip() else "Unknown")
    first_author = re.sub(r"[^A-Za-z0-9]", "", first_author)[:18] or "Author"
    short_title = re.sub(r"[^A-Za-z0-9\s]", "", title)
    words = short_title.split()[:6]
    slug = "_".join(words)[:45] or "Paper"
    return f"{idx:02d}_{year}_{first_author}_{slug}.pdf"


def query_unpaywall(doi: str) -> list:
    urls = []
    if not doi:
        return urls
    api_url = f"https://api.unpaywall.org/v2/{urllib.parse.quote(doi)}?email=researcher@university.edu"
    try:
        req = urllib.request.Request(api_url, headers={"User-Agent": "MetaAnalysisFactory/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        best = data.get("best_oa_location") or {}
        if best.get("url_for_pdf"):
            urls.append(best["url_for_pdf"])
        for loc in data.get("oa_locations") or []:
            u = loc.get("url_for_pdf")
            if u and u not in urls:
                urls.append(u)
    except Exception:
        pass
    return urls


def query_europepmc_pdf(doi: str) -> list:
    urls = []
    if not doi:
        return urls
    api_url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI:%22{urllib.parse.quote(doi)}%22&format=json&resultType=core"
    try:
        req = urllib.request.Request(api_url, headers={"User-Agent": "MetaAnalysisFactory/1.0"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for res in (data.get("resultList") or {}).get("result") or []:
            pmcid = res.get("pmcid")
            if pmcid:
                urls.append(f"https://europepmc.org/backend/ptpmcrender.fcgi?accid={pmcid}&blobtype=pdf")
            for ft in (res.get("fullTextUrlList") or {}).get("fullTextUrl") or []:
                if (ft.get("documentStyle") or "").lower() == "pdf" and ft.get("url"):
                    urls.append(ft["url"])
    except Exception:
        pass
    return urls


def try_download_pdf(url: str, dest_path: str) -> tuple[bool, str]:
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = resp.read()
        if len(data) > 20_000 and data[:5] == b"%PDF-":
            with open(dest_path, "wb") as f:
                f.write(data)
            return True, f"{len(data) / 1024:.1f} KB"
        return False, "Not a valid PDF (likely HTML/paywall/challenge)"
    except Exception as e:
        return False, str(e)[:80]


def main():
    parser = argparse.ArgumentParser(description="Download Open Access PDFs for included papers.")
    parser.add_argument("--input", required=True, help="Screened CSV path")
    parser.add_argument("--pdf-dir", required=True, help="Directory to save PDFs")
    parser.add_argument("--report", required=True, help="Markdown report path")
    args = parser.parse_args()

    os.makedirs(args.pdf_dir, exist_ok=True)
    os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)

    with open(args.input, "r", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if (r.get("decision") or "").strip() == "Include"]

    downloaded = []
    manual = []

    for idx, r in enumerate(rows, 1):
        doi = (r.get("doi") or "").strip()
        title = (r.get("title") or "").strip()
        year = str(r.get("year") or "").strip()
        authors = (r.get("authors") or "").strip()
        journal = (r.get("journal") or "").strip()
        fname = safe_filename(idx, year, authors, title)
        dest = os.path.join(args.pdf_dir, fname)

        # Already exists and valid?
        if os.path.exists(dest) and os.path.getsize(dest) > 20_000:
            downloaded.append((idx, year, journal, title, fname, f"{os.path.getsize(dest)/1024:.1f} KB (existing)", doi))
            print(f"[{idx:02d}/{len(rows)}] EXISTS: {fname}")
            continue

        candidate_urls = []
        if r.get("oa_pdf_url"):
            candidate_urls.append(r["oa_pdf_url"].strip())
        candidate_urls.extend(query_unpaywall(doi))
        if not candidate_urls:
            candidate_urls.extend(query_europepmc_pdf(doi))

        # Frontiers direct PDF pattern if applicable
        if doi.startswith("10.3389/"):
            candidate_urls.append(f"https://www.frontiersin.org/articles/{doi}/pdf")

        # Deduplicate URLs preserving order
        seen = set()
        uniq_urls = []
        for u in candidate_urls:
            if u and u not in seen:
                seen.add(u)
                uniq_urls.append(u)

        ok = False
        last_err = "No open-access PDF URL found"
        for u in uniq_urls:
            ok, info = try_download_pdf(u, dest)
            if ok:
                downloaded.append((idx, year, journal, title, fname, info, doi))
                print(f"[{idx:02d}/{len(rows)}] OK ({info}): {fname}")
                break
            last_err = info

        if not ok:
            manual.append((idx, year, journal, title, doi, last_err))
            print(f"[{idx:02d}/{len(rows)}] MANUAL: {doi} ({last_err})")

        time.sleep(0.4)

    md = f"""# 階段 1-D：PDF 自動下載結果與待手動補齊清單

- **目標納入篇數（Include）**：**{len(rows)} 篇**
- ✅ **已自動下載成功（已驗證為有效 PDF）**：**{len(downloaded)} 篇**（存放於 `pdfs/` 資料夾）
- ⚠️ **需人工手動下載（付費牆或出版商防爬阻擋）**：**{len(manual)} 篇**

---

## ✅ 已自動下載成功清單（{len(downloaded)} 篇）
| # | 年份 | 期刊 | 檔名 | 大小 | DOI |
|---:|:---:|---|---|---:|---|
"""
    for idx, year, journal, title, fname, info, doi in downloaded:
        md += f"| {idx} | {year} | {journal} | `{fname}` | {info} | https://doi.org/{doi} |\n"

    md += f"""
---

## ⚠️ 需人工手動下載清單（{len(manual)} 篇）
請在校園網路點開下方 DOI 連結下載 PDF，放入桌面 `論文研究方法\\pdfs\\` 資料夾即可：

| # | 年份 | 期刊 | 論文標題 | DOI 連結 | 未自動下載原因 |
|---:|:---:|---|---|---|---|
"""
    for idx, year, journal, title, doi, err in manual:
        t = title.replace("|", " ")
        j = journal.replace("|", " ")
        md += f"| {idx} | {year} | {j} | {t} | https://doi.org/{doi} | {err} |\n"

    with open(args.report, "w", encoding="utf-8") as f:
        f.write(md)

    print(f"\nSUMMARY | Downloaded: {len(downloaded)}/{len(rows)} | Manual needed: {len(manual)}")
    print(f"Report saved to: {args.report}")


if __name__ == "__main__":
    main()
