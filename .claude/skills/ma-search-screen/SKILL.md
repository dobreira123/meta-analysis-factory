---
name: ma-search-screen
description: >-
  Use this skill when the user wants to start a meta-analysis or systematic review by defining research criteria, searching academic literature (via OpenAlex API, Scientific Literature plugin, or imported Scopus/WoS CSV/RIS files), deduplicating results, screening titles/abstracts, and generating PRISMA counts. Always follow an interactive "ask before each stage" workflow.
---

# 統合分析階段一：問答式文獻檢索與篩選（ma-search-screen）

本 Skill 實作「做一段、問一次」的互動式統合分析檢索與篩選流程，確保每個關鍵決策都由研究者確認。

## 執行原則
- **嚴禁跳步**：每個階段完成後必須停下來回報結果（特別是篇數），取得使用者確認後才進入下一階段。
- **可追溯性**：所有篩選決策都必須留下納入／排除理由與 PRISMA 流程數字。

---

## 階段 1-A：蒐集研究需求（先問再做）
使用 `ask_question` 或條列式問答，向使用者確認以下參數（未填寫前不得開始檢索）：
1. **研究主題與情境**（例如：AI 應用於電子商務、教育領域 AI 接受度）
2. **理論架構與目標路徑**（例如：TAM 的 PU→BI、PEOU→BI，或 UTAUT）
3. **發表年份範圍**（例如：2020–2025）
4. **文獻類型與期刊等級（預設嚴格模式）**：
   - **預設僅收錄正式期刊論文（`journal article`），自動排除研討會論文（`conference proceedings`）**。
   - 詢問是否限定 **SSCI / SCI（SCIE）頂尖期刊**：
     - 方式 1（最精準）：由使用者於 Web of Science 勾選 `SSCI / SCIE` 匯出 CSV/RIS 交由本 Skill 接手。
     - 方式 2（全自動白名單）：搭配 Clarivate Master Journal List 下載之 SSCI/SCI 期刊 ISSN 清單（`--journal-list` 參數），自動過濾 OpenAlex 檢索結果。
5. **語言限定**（例如：僅限英文）
6. **檢索來源**：
   - 自動檢索（優先）：使用已安裝的 **Scientific Literature** 插件技能（特別是 `literature-search-openalex` 進行大規模檢索與去重，以及 `paper-finder` 批次下載開放取用 PDF），或使用本 Skill 附帶的 [search_papers.py](./scripts/search_papers.py)。
   - 手動匯入：使用者於校網匯出之 Scopus / Web of Science（CSV 或 RIS）檔案。

確認後，組出**布林檢索式（Boolean Search String）**給使用者確認。

---

## 階段 1-B：執行檢索、去重與回報篇數
1. 若使用 OpenAlex 自動檢索，執行：
   ```powershell
   python .claude/skills/ma-search-screen/scripts/search_papers.py --query "<檢索關鍵字>" --year-from <起始年> --year-to <結束年> --max-results <上限> --output outputs/01_raw_papers.csv
   ```
2. 若使用者同時提供 Scopus / WoS 匯出檔，將其欄位標準化並與自動檢索結果合併。
3. 依據 DOI 與標題相似度進行**去重（Deduplication）**，記錄：
   - 原始檢索總篇數（Identification）
   - 去重後篇數
4. **暫停並回報使用者**：回報找到幾篇、年份與期刊分佈概況，並詢問：
   - 篇數是否合適？需要放寬或收緊關鍵字／年份／條件嗎？
   - 是否進入標題與摘要篩選？

---

## 階段 1-C：標題與摘要篩選（Title & Abstract Screening）
1. 請使用者確認明確的**納入條件（Inclusion Criteria）**與**排除條件（Exclusion Criteria）**（例如：必須是量化實證、必須檢驗目標理論構念、排除回顧型文章）。
2. 逐篇檢視標題與摘要，標記三類結果：
   - `Include`（明確納入）
   - `Exclude`（明確排除，**必填排除理由**）
   - `Maybe`（邊界案例，交由人工複審）
3. 輸出檔案至工作區 `outputs/`：
   - `outputs/02_screened_papers.csv`（含每篇 DOI、標題、年份、期刊、開放取用 PDF 連結、判定結果與理由）
   - `outputs/02_prisma_counts.md`（PRISMA 各階段統計數字）
4. **暫停並交接**：
   - 請使用者複審 `Maybe` 清單，並確認最終納入篇數（例如 30、50 或 100 篇）。
   - 自動下載已有開放取用連結的 PDF 至 `pdfs/` 資料夾；**下載不到的付費論文則產出待下載清單（含 DOI 連結）**，請使用者手動下載放入 `pdfs/` 後，交接給下一個 Skill：`ma-extract-code`。
