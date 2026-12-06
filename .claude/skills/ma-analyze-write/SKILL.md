---
name: ma-analyze-write
description: >-
  Use this skill when the user has a verified meta-analysis coding sheet (CSV/Excel) and wants to run statistical meta-analysis (Fisher z, random-effects model, heterogeneity Q/I2/Tau2, Egger's test, Fail-Safe N, funnel plots, optional moderator analysis or R metaSEM script) and draft the manuscript strictly following a user-provided specification.
---

# 統合分析階段三：統計整合分析與規格書撰寫（ma-analyze-write）

本 Skill 負責執行嚴謹的統合分析統計運算，並依據使用者的「文章規格書」逐章撰寫論文草稿。

## 階段 3-A：確認分析層次與文章規格書（先問再做）
開始前，必須先向使用者確認：
1. **編碼表路徑**（預設 `outputs/03_coding_sheet.csv`）。
2. **統計分析層次**：
   - 層次 1（基礎路徑合併，如 Ali et al., 2025）：Fisher's Z 轉換、隨機效果模型（DerSimonian-Laird）、95% 信賴區間、`Q` / `I²` / `Tau²` 異質性檢定、漏斗圖、Egger's 迴歸檢定、Rosenthal Fail-Safe N。
   - 層次 2（進階調節分析）：針對高度異質性路徑（`I² > 75%`）進行次群組分析（Subgroup Analysis）或後設迴歸。
   - 層次 3（MASEM，如 Santini et al., 2025）：自動產出可於本機 R 執行的 `metaSEM`（TSSEM 兩階段結構方程模型）腳本。
3. **文章規格書（Manuscript Specification）**：
   - 目標期刊與語言（英文／繁體中文）
   - 章節架構（Abstract, Introduction, Literature Review, Methodology, Results, Discussion, Limitations）
   - 各章節字數上限／下限
   - 引用格式（APA 7th、SAGE Harvard 等）

---

## 階段 3-B：執行統計運算與驗證
1. 執行本 Skill 附帶的統計腳本 [run_meta_analysis.py](./scripts/run_meta_analysis.py)：
   ```powershell
   python .claude/skills/ma-analyze-write/scripts/run_meta_analysis.py --input outputs/03_coding_sheet.csv --output-dir outputs/stats
   ```
2. 產出檔案：
   - `outputs/stats/meta_results.csv`（所有路徑之 `k, N, r, LL, UL, z, p, Q, p_Q, I2, Tau2, FailSafeN, Egger_p`）
   - `outputs/stats/summary_table.md`（可直接貼入論文的 Markdown 表格）
3. **暫停並向使用者報告統計結果**：
   - 解讀各路徑效果量強度（依 Cohen, 1988 標準）、異質性與出版偏誤風險。
   - 確認無誤後才進入論文撰寫。

---

## 階段 3-C：依規格書逐章撰寫（每寫一章問一次）
- **零幻覺數字原則**：內文與表格中的所有統計數值、樣本數、研究篇數，**必須直接取自 `outputs/stats/meta_results.csv` 與 `outputs/02_prisma_counts.md`**，嚴禁手打臆測。
- **逐章確認**：依序撰寫 Methodology → Results → Discussion & Limitations → Introduction → Abstract；**每完成一章就暫停給使用者審閱與修改**，確認後再撰寫下一章。
- **完稿引用稽核**：全文定稿後，呼叫 Scientific Literature 插件的 `citation-checker` 與 `citation-check-viewer`，自動驗證所有參考文獻書目與內文主張，避免任何錯誤引用。
