# CLAUDE.md — 統合分析「論文工廠」自動化專案說明

本專案內建三個問答式（「做一段、問一次」）統合分析（Meta-analysis）自動化 Skills，已放置於 `.claude/skills/`：

1. **`ma-search-screen`**（`.claude/skills/ma-search-screen/SKILL.md`）
   - 步驟 1–3：互動確認主題、理論架構（TAM / UTAUT）、年份與期刊條件（預設排除研討會論文），依序執行：
     - `python .claude/skills/ma-search-screen/scripts/search_papers.py`（自動搜正式期刊並去重）
     - `python .claude/skills/ma-search-screen/scripts/screen_papers.py`（呼叫 `.env` 中的 API 高速併發篩選並附理由）
     - `python .claude/skills/ma-search-screen/scripts/download_pdfs.py`（自動下載開放取用 PDF 並輸出待補 DOI 清單）
2. **`ma-extract-code`**（`.claude/skills/ma-extract-code/SKILL.md`）
   - 步驟 4：先確認 `β` 換算 `r` 規則與調節變項，再執行：
     - `python .claude/skills/ma-extract-code/scripts/extract_code.py`（逐頁標註頁碼防幻覺，缺值標記 `NEEDS_REVIEW`）
3. **`ma-analyze-write`**（`.claude/skills/ma-analyze-write/SKILL.md`）
   - 步驟 5–6：先確認分析層次與文章規格書，再執行：
     - `python .claude/skills/ma-analyze-write/scripts/run_meta_analysis.py`（Fisher's Z、隨機效果模型、`Q`/`I²`/`Tau²`、Fail-Safe N）
     - 撰寫論文草稿時所有統計數字必須直接取自 `outputs/stats/meta_results.csv`，每寫完一章暫停給使用者確認。

## 執行鐵則
- **做一段、問一次**：每個階段開始前必先詢問條件，結束後必先回報篇數或結果表，確認後再繼續。
- **零金鑰外洩**：API 金鑰僅存放於本機 `.env`（由 `.env.example` 複製改名），嚴禁印出或提交至 Git。

## 學術文獻三層驗證與假說引用規範（APA 第 7 版）
凡於本專案進行學術文獻搜尋、引用核對、假說推導或撰寫研究計畫／論文草稿時，一律遵守以下三層驗證規範：

### 第一層：文獻存在性與取得性
1. **零捏造**：所有引用文獻之 DOI、篇名、作者、期刊與卷期頁碼皆須經真實資料庫（OpenAlex / Crossref）查證。
2. **以正式卷期為準、線上刊出照實標註**：已有正式卷期者，一律以正式卷期年份、卷（期）與頁碼（或文章編號）為準；僅有線上搶先刊出（Advance online publication）者仍可引用，但須依 APA 第 7 版以線上刊出年份標註，並於參考文獻註明「Advance online publication」與 DOI，不得因此排除最新研究。
3. **經典文獻不以 Open Access 為限**：引用經典理論與原始量表來源不因付費牆而排除；批次下載實證全文時則優先取得 Open Access PDF。

### 第二層：書目正確性與文獻類型標註
1. **以 Crossref DOI 核對正式卷期年份**：不可直接沿用 OpenAlex 預設之線上搶先發表年份，須以 Crossref 正式印刷／卷期年份為準。
2. **作者姓名與縮寫人工覆核**：遇到非西方姓名（如越南、東南亞、複合姓氏等），須核對 Crossref 與期刊官網之 Recommended Citation 確認姓氏順序與縮寫，不可盲信自動化稽核工具之縮寫建議。
3. **精準分類不混算**：明確標註文獻類型（實證研究／量表發展／概念或觀點論文／文獻回顧／研究方法論），嚴禁將觀點論文、概念文章或一般量表文獻混算進特定主題的「實證研究」篇數。

### 第三層：內容支持度與假說推導證據
1. **摘要關鍵句核對**：納入文獻須閱讀摘要原文，確認「研究變數與主要發現」之原文證據句。
2. **假說配對嚴格證據原則**：
   - 僅可引用摘要或全文確實檢驗過該路徑（或兩變數皆明確出現）之文獻；僅屬現象背景者須標註為「背景論述」，不得充當因果或調節假說之直接實證依據。
   - 若某條假說屬理論邏輯延伸而缺乏直接實證支持，推導時須明確寫作「本研究基於……理論推論」，不得寫得像已有實證結果。
   - 找不到直接證據時標記「需補文獻」，禁止以題名相近的文獻硬套替代。
3. **理論方向、模型完整性與量表透明化**：
   - 檢核因果方向是否與經典文獻一致（若相反須說明理論依據），並確認沿用之經典模型無遺漏核心路徑。
   - 採用既有量表須追溯原始提出者；若有語意調適須誠實標註「改編」而非「完整沿用」，並保留原量表反向計分題（Reverse-scored items）說明。
