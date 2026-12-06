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
