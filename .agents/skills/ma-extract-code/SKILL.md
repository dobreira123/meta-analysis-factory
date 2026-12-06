---
name: ma-extract-code
description: >-
  Use this skill when the user has collected PDF papers for a meta-analysis and wants to read them, standardize construct names, extract sample sizes (N), correlation coefficients (r or beta-to-r conversion), moderator variables, and page citations into a structured coding sheet (CSV/Excel).
---

# 統合分析階段二：PDF 讀取、構念標準化與數據編碼（ma-extract-code）

本 Skill 負責從已下載的論文 PDF 中，嚴謹抽取統合分析所需的量化效果量與調節變項，並維持「零猜測、全溯源」原則。

## 階段 2-A：確認編碼規格（先問再做）
開始讀取 PDF 前，必須先向使用者確認：
1. **PDF 資料夾路徑**（預設為 `pdfs/`）。
2. **目標構念與路徑清單**（例如：PU→BI、PEOU→BI、PE→BI、SI→BI）。
3. **只有迴歸係數 `β`、沒有相關係數 `r` 時的處理規則**：
   - 選項 A（Ali et al., 2025 作法）：採用 Peterson & Brown (2005) 公式換算（當 `β ∈ [-0.5, 0.5]` 時，`r = β + 0.05λ`，其中 `β ≥ 0` 時 `λ = 1`，`β < 0` 時 `λ = 0`）。
   - 選項 B（de Oliveira Santini et al., 2025 作法）：嚴格排除未提供 `r` 者。
4. **需額外編碼的調節變項（Moderators）**（例如：國家／地區、樣本類型〔學生／教師／一般大眾〕、科技類型、發表年份、期刊等級）。

---

## 階段 2-B：逐篇讀取與編碼規則
對資料夾中的每篇 PDF（優先結合 Scientific Literature 插件的 `paper-processing` 進行版面與表格解析，以及 `dataset-curator` 進行大規模多篇論文結構化萃取，並於完成後以 `curated-dataset-viewer` 呈現互動表格供使用者檢核與匯出 `.xlsx`）：
1. **基本資訊**：`study_id`、作者與年份、國家、樣本類型、總樣本數 `N`、理論模型、目標科技。
2. **效果量來源優先順序**：
   - 第一優先：相關矩陣（Correlation Matrix）。
   - 第二優先：區別效度表（Fornell-Larcker Criterion Table，取對角線以外之構念相關）。
   - 第三優先（僅在階段 2-A 選擇選項 A 時）：標準化路徑係數 `β` 換算為 `r`（必須在 `source_type` 欄位標記 `beta_converted`）。
3. **構念標準化紀錄**：建立 `outputs/03_construct_mapping.csv`，記錄各篇原文構念名稱對應到標準構念的映射（注意：**不可未經同意就將「行為意圖 BI」與「實際使用行為 Use Behavior」直接混併**，若遇差異須標註請使用者裁決）。
4. **強制溯源與零捏造**：
   - 每一個抽取出的 `N` 與 `r` 都必須記錄**出處頁碼與表格編號**（例如 `p. 12, Table 4`）。
   - 若論文缺漏數值、圖片模糊或有疑義，**一律填入 `NEEDS_REVIEW`（待人工確認）**，絕不可自行推估或編造。

---

## 階段 2-C：產出編碼表與人工抽查
1. 輸出標準化長格式編碼表至 `outputs/03_coding_sheet.csv`（並視環境支援同步輸出 `.xlsx`），欄位包含：
   `study_id, author_year, path, r, N, source_type, page_table, country, sample_type, technology, year, status, notes`
2. **暫停並回報使用者**：
   - 回報成功編碼幾篇、各路徑分別有幾筆效果量、以及有幾筆標記為 `NEEDS_REVIEW`。
   - 請使用者抽查 3–5 篇核對出處頁碼，並補齊或排除 `NEEDS_REVIEW` 項目後，再交接給下一個 Skill：`ma-analyze-write`。
