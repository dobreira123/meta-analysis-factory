---
name: ma-extract-code
description: >-
  Use this skill when the user has collected PDF papers for a meta-analysis and wants to read them, standardize construct names, extract sample sizes (N), correlation coefficients (r or beta-to-r conversion), moderator variables, and page citations into a structured coding sheet (CSV/Excel), and automatically verify every extracted value back against original PDFs.
---

# 統合分析階段二：PDF 抽取、回原文自動驗證與構念審查（ma-extract-code v2）

本 Skill 嚴格執行「零猜測、全溯源、強制回原文驗證」原則，防範 LLM 擷取階段常見的數值捏造、頁碼偏移、HTMT 誤當相關係數及構念對應過寬等錯誤。

## 階段 2-A：確認編碼規格（先問再做）
開始前須向使用者確認：
1. **PDF 資料夾路徑**（預設 `pdfs/`）與**目標構念清單**（`--constructs`）。
2. **效果量優先順序**：優先擷取相關矩陣（`correlation_r`）與 Fornell–Larcker 區別效度表非對角線值（`fornell_larcker_r`）；**嚴禁將對角線 $\sqrt{\text{AVE}}$ 或 HTMT 表數值誤當作相關係數**。
3. **僅報告路徑係數 $\beta$ 時的處理**：依 Peterson & Brown (2005) 換算並標記 `beta_converted`（主分析以純 `r` 為主，`beta_converted` 留作敏感度分析）。
4. **需額外編碼之調節變項**（國家／區域、樣本類型、意圖類型 BI vs. CI、科技類型等）。

---

## 階段 2-B：逐篇擷取與【強制】回原文 PDF 自動驗證
1. 執行抽取產出初版編碼表 `outputs/03_coding_sheet.csv` 與構念映射表 `outputs/03_construct_mapping.csv`（每筆必附 `page_table`）。
2. **【強制步驟】立即執行 `verify_coding.py` 逐筆回原始 PDF 核對**：
   ```powershell
   python .claude/skills/ma-extract-code/scripts/verify_coding.py \
     --coding outputs/03_coding_sheet.csv \
     --pdf-dir pdfs \
     --screened outputs/02_screened_papers.csv \
     --out outputs/03_coding_sheet_verified.csv
   ```
   本腳本會自動執行六項硬性檢查：
   - **數值存在性**：原文 PDF 完全找不到該數字 → 標記 `FABRICATED_OR_NOT_FOUND`（攔截模型捏造）。
   - **頁碼自動校正**：數字存在於其他頁 → 標記 `page_corrected` 並記錄實際頁碼。
   - **樣本數驗證**：原文找不到樣本數 `N` → 標記 `NEEDS_REVIEW`。
   - **HTMT 誤判攔截**：數值僅出現於 HTMT 表格 → 標記 `HTMT_NOT_R`。
   - **正負號檢查**：原文帶負號卻被抄成正值 → 標記 `SIGN_LOST` 並轉 `NEEDS_REVIEW`。
   - **重複路徑去重**：同研究同構念對同時有 `r` 與 `beta` 時，保留 `r`，將 `beta` 標記為 `superseded_by_r`。

---

## 階段 2-C：構念白名單審查與人工抽查
1. 檢查 `outputs/03_construct_mapping.csv`，以白名單／排除名單剔除定義不符之構念對應（例如「態度」不可算滿意度、「AI 焦慮」不可算認知風險、「購買意圖」不可算 AI 使用意圖）。
2. **暫停並回報使用者**：回報 `OK`、`page_corrected`、`FABRICATED_OR_NOT_FOUND`、`HTMT_NOT_R`、`NEEDS_REVIEW` 筆數，請使用者隨機抽查 20–30 筆核對原文後，交接給 `ma-analyze-write`。
