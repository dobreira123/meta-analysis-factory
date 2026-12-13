---
name: ma-search-screen
description: >-
  Use this skill when the user wants to start a meta-analysis or systematic review by defining research criteria, searching academic literature (via OpenAlex API, Scientific Literature plugin, or imported Scopus/WoS CSV/RIS files), deduplicating results, screening titles/abstracts, checking LLM-vs-human screening agreement (Cohen's kappa blind sample and scoring), and generating PRISMA counts. Always follow an interactive "ask before each stage" workflow.
---

# 統合分析階段一：問答式文獻檢索與篩選（ma-search-screen v2）

> **路徑說明**：以下指令中的 `<SKILL_DIR>` 指**本 SKILL.md 所在的資料夾**，會依安裝方式不同，例如：
> - 專案範本（Claude Code）：`.claude/skills/ma-search-screen`
> - 專案範本（Antigravity）：`.agents/skills/ma-search-screen`
> - Antigravity 全域插件：`~/.gemini/config/plugins/meta-analysis-factory/skills/ma-search-screen`
> - Claude 桌面版上傳的 Skill：載入時顯示的 Skill 基底目錄
>
> 執行前先確認本檔案的實際位置，再把 `<SKILL_DIR>` 換成該路徑；若路徑含空格，請加上引號。`outputs/`、`pdfs/`、`.env` 等**資料路徑則以使用者的研究專案資料夾（目前工作目錄）為準**，不在 Skill 資料夾內。

本 Skill 實作「做一段、問一次」的互動式統合分析檢索與篩選流程，並整合第一篇正式論文實戰驗證之防呆機制。

## 執行原則
- **嚴禁跳步**：每個階段完成後必須停下來回報結果（特別是篇數），取得使用者確認後才進入下一階段。
- **可追溯性**：所有篩選決策皆須留下納入／排除理由與 PRISMA 流程數字。
- **錯誤不偽裝**：API 逾時或 LLM 回應空白／格式錯誤一律標記 `PARSE_ERROR`，絕不預設填入 `Maybe`。
- **學術倫理與圖書館規範**：遇付費全文須產出含 DOI／圖書館連結之**人工下載清單**由研究者自行下載，嚴禁撰寫爬蟲大量抓取圖書館或繞過驗證碼。

---

## 階段 1-A：蒐集研究需求（先問再做）
開始檢索前必須先向使用者確認：
1. **研究主題與情境**與**理論架構／目標路徑**。
2. **發表年份範圍**與**語言限定**（建議 `--language en`）。
3. **文獻類型與期刊條件**：預設僅收錄正式期刊（排除研討會）；確認是否排除特定無法取得全文的區域期刊（如韓國期刊）。
4. **檢索範圍**：使用 OpenAlex 布林檢索時，**預設務必加上 `--title-abstract-only`**（只比對標題與摘要，避免全文檢索爆出數萬筆雜訊），並抓取全部符合結果以利 PRISMA 重現；若 OpenAlex 遇 429 限流，須先設定免費 `OPENALEX_API_KEY` 至 `~/.env`，不可靜默退回不支援布林邏輯的 Crossref 污染結果。

---

## 階段 1-B：執行檢索、去重與回報篇數
```powershell
python <SKILL_DIR>/scripts/search_papers.py \
  --query "<布林檢索式>" --year-from 2023 --year-to 2026 \
  --title-abstract-only --language en --max-results 0 \
  --output outputs/01_raw_papers.csv
```
去重並暫停回報原始篇數、年份與期刊分佈，確認後再進入篩選。

---

## 階段 1-C：標題與摘要篩選、PARSE_ERROR 補跑與 κ 一致性檢驗
1. 先抽 30 篇小樣本試跑調整判定標準（建議使用 `Furen-max`），確認無系統性誤判再跑全量：
   ```powershell
   python <SKILL_DIR>/scripts/screen_papers.py \
     --input outputs/01_raw_papers.csv --output outputs/02_screened_papers.csv \
     --prisma outputs/02_prisma_counts.md --model Furen-max --max-tokens 8192 --retries 3
   ```
2. **檢查 `PARSE_ERROR`**：若 `02_prisma_counts.md` 中仍有 `PARSE_ERROR > 0`，立即執行 `--rescreen-errors` 補跑，避免有效文獻被靜默遺漏。
3. **評分者間一致性（Cohen's κ）**：用內建工具做「人工盲判 vs. 模型判定」的一致性檢驗。
   - **抽樣並產生作答表**（依模型判定比例分層抽樣；作答表不含模型答案，答案另存為 answer key）：
     ```powershell
     python <SKILL_DIR>/scripts/kappa_sample.py --screened outputs/02_screened_papers.csv \
       --out-dir outputs/kappa --prefix R --n 100 --criteria-file <判定標準.txt> \
       [--translate] [--hints-json <SKILL_DIR>/scripts/examples/kappa_hints.example.json] \
       [--exclude-key outputs/kappa/kappa_C_answer_key.csv]
     ```
     - 評分者讀英文有困難時加 `--translate`（以 `.env` 的 API 忠實翻譯標題與摘要，翻譯時不做任何判斷），方法章須揭露。
     - `--hints-json` 加一欄關鍵字提示（只是比對字串的閱讀輔助）；範例檔的關鍵字是生成式 AI 題目用的，換題目要改寫。
     - 建議先做一輪校準（`--prefix C`，約 30–50 篇，可對答案討論），正式輪（`--prefix R`）再用 `--exclude-key` 排除校準輪抽過的紀錄。
   - **評分者作答**：把 `kappa_<prefix>_blind.xlsx` 交給評分者，在「盲判」分頁逐筆選 Include／Maybe／Exclude。**嚴禁讓評分者打開 `kappa_<prefix>_answer_key.csv`**。
   - **計算 κ**：
     ```powershell
     python <SKILL_DIR>/scripts/kappa_score.py --sheet outputs/kappa/kappa_R_blind.xlsx \
       --key outputs/kappa/kappa_R_answer_key.csv --out-dir outputs/kappa
     ```
     輸出三類與二類的 κ、95% CI、混淆矩陣與不一致清單。不一致清單只能用來裁定與改進判定標準，**不可據此修改原作答**。
   - **照實報告**：所有輪次（含校準輪與偏低的輪次）都寫進方法章，不可只挑最好的一輪；模型判定來自 PARSE_ERROR 預設值的筆數須另外揭露（`kappa_score.py` 會自動提示）。若一致性高得異常，先確認評分者是獨立作答。
4. **全文取得**：先以 `download_pdfs.py` 自動下載開放取用 PDF 至 `pdfs/`：
   ```powershell
   python <SKILL_DIR>/scripts/download_pdfs.py \
     --input outputs/02_screened_papers.csv --pdf-dir pdfs --report outputs/03_download_report.md
   ```
   未能自動下載者產出人工下載清單交由研究者自行補齊後，再交接給 `ma-extract-code`。
