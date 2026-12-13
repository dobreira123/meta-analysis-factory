import argparse
import csv
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request


def load_env_key(key_name: str) -> str:
    val = os.environ.get(key_name, "").strip()
    if val:
        return val
    # Project .env (current working directory) first, then the user's home .env.
    candidates = [
        os.path.join(os.getcwd(), ".env"),
        os.path.join(os.path.expanduser("~"), ".env"),
    ]
    for env_path in candidates:
        if not os.path.exists(env_path):
            continue
        with open(env_path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line.startswith(f"{key_name}="):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if val:
                        return val
    return ""


def load_journal_whitelist(path: str):
    issns = set()
    names = set()
    if not path or not os.path.exists(path):
        return issns, names
    with open(path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            for key in ("issn", "ISSN", "eissn", "eISSN", "issn_l"):
                val = (row.get(key) or "").strip().upper()
                if val:
                    issns.add(val)
            for key in ("journal", "Journal", "journal_title", "Title"):
                val = (row.get(key) or "").strip().lower()
                if val:
                    names.add(val)
    return issns, names


def reconstruct_abstract(inverted_index):
    if not inverted_index:
        return ""
    pos_to_word = {}
    for word, positions in inverted_index.items():
        for pos in positions:
            pos_to_word[pos] = word
    return " ".join(pos_to_word[i] for i in sorted(pos_to_word.keys()))


def strip_jats(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()


def fetch_openalex(
    query: str,
    year_from: int,
    year_to: int,
    max_results: int,
    open_access_only: bool = False,
    include_conference: bool = False,
    api_key: str = "",
    title_abstract_only: bool = False,
    language: str = "",
):
    results = []
    per_page = 100
    cursor = "*"

    doc_type = "article|proceedings-article" if include_conference else "article"
    filters = [
        f"publication_year:{year_from}-{year_to}",
        f"type:{doc_type}",
    ]
    if not include_conference:
        filters.append("primary_location.source.type:journal")
    if open_access_only:
        filters.append("is_oa:true")
    if language:
        filters.append(f"language:{language}")
    if title_abstract_only:
        # Boolean query matched against titles and abstracts only (not full text).
        filters.append(f"title_and_abstract.search:{query}")

    filter_str = ",".join(filters)

    while len(results) < max_results:
        params = {
            "filter": filter_str,
            "per-page": min(per_page, max_results - len(results)),
            "cursor": cursor,
            "select": "id,doi,title,publication_year,primary_location,open_access,cited_by_count,abstract_inverted_index,authorships,type",
        }
        if not title_abstract_only:
            params["search"] = query
        if api_key:
            params["api_key"] = api_key
        url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "AntigravityMetaAnalysisSkill/1.0"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        works = data.get("results", [])
        if not works:
            break

        for w in works:
            abstract = reconstruct_abstract(w.get("abstract_inverted_index"))
            loc = w.get("primary_location") or {}
            source = loc.get("source") or {}
            oa = w.get("open_access") or {}
            authors = [
                a.get("author", {}).get("display_name", "")
                for a in (w.get("authorships") or [])[:5]
            ]
            issn_list = source.get("issn") or []
            if source.get("issn_l") and source.get("issn_l") not in issn_list:
                issn_list.append(source.get("issn_l"))
            results.append(
                {
                    "source_db": "OpenAlex",
                    "doi": (w.get("doi") or "").replace("https://doi.org/", ""),
                    "title": w.get("title") or "",
                    "authors": "; ".join([a for a in authors if a]),
                    "year": w.get("publication_year") or "",
                    "journal": source.get("display_name") or "",
                    "issn": "; ".join(issn_list),
                    "type": w.get("type") or "",
                    "cited_by_count": w.get("cited_by_count") or 0,
                    "is_oa": oa.get("is_oa", False),
                    "oa_pdf_url": loc.get("pdf_url") or oa.get("oa_url") or "",
                    "abstract": abstract,
                }
            )

        cursor = (data.get("meta") or {}).get("next_cursor")
        if not cursor:
            break

    return results[:max_results]


def fetch_crossref(
    query: str,
    year_from: int,
    year_to: int,
    max_results: int,
    include_conference: bool = False,
):
    results = []
    rows_per_page = 100
    offset = 0

    filters = [
        f"from-pub-date:{year_from}-01-01",
        f"until-pub-date:{year_to}-12-31",
    ]
    if not include_conference:
        filters.append("type:journal-article")

    filter_str = ",".join(filters)

    while len(results) < max_results:
        params = {
            "query": query,
            "filter": filter_str,
            "rows": min(rows_per_page, max_results - len(results)),
            "offset": offset,
            "select": "DOI,title,author,published-print,published-online,issued,container-title,ISSN,type,is-referenced-by-count,abstract,link",
        }
        url = "https://api.crossref.org/works?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "MetaAnalysisFactory/1.0 (mailto:researcher@university.edu)"},
        )
        data = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 2:
                    time.sleep(2.5 * (attempt + 1))
                    continue
                if results:
                    print(f"[Notice] Crossref rate-limited after {len(results)} records; keeping retrieved results.")
                    return results[:max_results]
                raise
        if data is None:
            break

        items = (data.get("message") or {}).get("items") or []
        if not items:
            break

        for it in items:
            titles = it.get("title") or []
            title = titles[0] if titles else ""
            journals = it.get("container-title") or []
            journal = journals[0] if journals else ""
            issns = it.get("ISSN") or []
            authors = []
            for a in (it.get("author") or [])[:5]:
                name = f"{a.get('given', '')} {a.get('family', '')}".strip()
                if name:
                    authors.append(name)

            year = ""
            for date_field in ("published-print", "published-online", "issued"):
                parts = ((it.get(date_field) or {}).get("date-parts") or [[]])[0]
                if parts:
                    year = parts[0]
                    break

            pdf_url = ""
            for lk in it.get("link") or []:
                if (lk.get("content-type") or "").lower() == "application/pdf":
                    pdf_url = lk.get("URL") or ""
                    break

            results.append(
                {
                    "source_db": "Crossref",
                    "doi": it.get("DOI") or "",
                    "title": title,
                    "authors": "; ".join(authors),
                    "year": year,
                    "journal": journal,
                    "issn": "; ".join(issns),
                    "type": it.get("type") or "",
                    "cited_by_count": it.get("is-referenced-by-count") or 0,
                    "is_oa": bool(pdf_url),
                    "oa_pdf_url": pdf_url,
                    "abstract": strip_jats(it.get("abstract") or ""),
                }
            )

        offset += len(items)
        if len(items) < rows_per_page:
            break
        time.sleep(1.5)

    return results[:max_results]


def deduplicate(rows):
    seen_doi = set()
    seen_title = set()
    unique = []
    for r in rows:
        doi = (r.get("doi") or "").strip().lower()
        title = "".join(ch for ch in (r.get("title") or "").lower() if ch.isalnum())
        if doi and doi in seen_doi:
            continue
        if title and title in seen_title:
            continue
        if doi:
            seen_doi.add(doi)
        if title:
            seen_title.add(title)
        unique.append(r)
    return unique


def main():
    parser = argparse.ArgumentParser(description="Search academic papers via OpenAlex (with Crossref fallback).")
    parser.add_argument("--query", required=True, help="Search keywords / topic query")
    parser.add_argument("--year-from", type=int, default=2020, help="Start publication year")
    parser.add_argument("--year-to", type=int, default=2026, help="End publication year")
    parser.add_argument("--max-results", type=int, default=200, help="Maximum papers to retrieve")
    parser.add_argument("--open-access-only", action="store_true", help="Only return Open Access papers (OpenAlex)")
    parser.add_argument("--include-conference", action="store_true", help="Include conference proceedings (excluded by default)")
    parser.add_argument("--journal-list", default="", help="Optional CSV whitelist of SSCI/SCI journals")
    parser.add_argument("--title-abstract-only", action="store_true", help="OpenAlex: match the Boolean query against titles and abstracts only (reproducible PRISMA search)")
    parser.add_argument("--language", default="", help="OpenAlex language filter, e.g. en")
    parser.add_argument("--source", choices=["auto", "openalex", "crossref"], default="auto", help="Database source")
    parser.add_argument("--output", default="outputs/01_raw_papers.csv", help="Output CSV path")
    args = parser.parse_args()

    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    api_key = load_env_key("OPENALEX_API_KEY")

    raw = []
    used_source = ""
    if args.source in ("auto", "openalex"):
        try:
            raw = fetch_openalex(
                args.query,
                args.year_from,
                args.year_to,
                args.max_results,
                args.open_access_only,
                args.include_conference,
                api_key=api_key,
                title_abstract_only=args.title_abstract_only,
                language=args.language,
            )
            used_source = "OpenAlex"
        except (urllib.error.HTTPError, urllib.error.URLError) as e:
            if args.source == "openalex":
                raise
            print(f"[Notice] OpenAlex unavailable ({e}); falling back to Crossref API...")

    if not raw and args.source in ("auto", "crossref"):
        raw = fetch_crossref(
            args.query,
            args.year_from,
            args.year_to,
            args.max_results,
            args.include_conference,
        )
        used_source = "Crossref"

    deduped = deduplicate(raw)

    if args.journal_list:
        wl_issns, wl_names = load_journal_whitelist(args.journal_list)
        filtered = []
        for r in deduped:
            row_issns = {x.strip().upper() for x in (r.get("issn") or "").split(";") if x.strip()}
            row_journal = (r.get("journal") or "").strip().lower()
            if (row_issns & wl_issns) or (row_journal in wl_names):
                filtered.append(r)
        deduped = filtered

    fieldnames = [
        "source_db", "doi", "title", "authors", "year", "journal", "issn",
        "type", "cited_by_count", "is_oa", "oa_pdf_url", "abstract",
    ]
    with open(args.output, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(deduped)

    oa_count = sum(1 for r in deduped if r["oa_pdf_url"])
    year_counts = {}
    journal_counts = {}
    for r in deduped:
        y = str(r["year"])
        year_counts[y] = year_counts.get(y, 0) + 1
        j = r["journal"] or "(Unknown)"
        journal_counts[j] = journal_counts.get(j, 0) + 1

    print(f"Source: {used_source}")
    print(f"Retrieved: {len(raw)} | After dedup & filter: {len(deduped)} | With PDF URL: {oa_count}")
    print("Year distribution:", dict(sorted(year_counts.items())))
    top_journals = sorted(journal_counts.items(), key=lambda x: -x[1])[:10]
    print("Top 10 journals:")
    for j, cnt in top_journals:
        print(f"  - {j}: {cnt}")
    print(f"Saved to: {args.output}")


if __name__ == "__main__":
    main()
