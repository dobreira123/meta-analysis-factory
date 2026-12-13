---
name: ma-analyze-write
description: >-
  Use this skill when the user has a verified meta-analysis coding sheet (03_coding_sheet_verified.csv) and wants to run statistical meta-analysis (Fisher z, random-effects model, Q/I2/Tau2, 95% PI, Egger's test, Fail-Safe N, subgroup moderation, sensitivity analysis, R metaSEM TSSEM) and draft manuscripts programmatically with zero manual number copying.
---

# 統合分析階段三：統計整合、MASEM 與程式化撰稿（ma-analyze-write v2）

> **路徑說明**：以下指令中的 `<SKILL_DIR>` 指**本 SKILL.md 所在的資料夾**，會依安裝方式不同，例如：
> - 專案範本（Claude Code）：`.claude/skills/ma-analyze-write`
> - 專案範本（Antigravity）：`.agents/skills/ma-analyze-write`
> - Antigravity 全域插件：`~/.gemini/config/plugins/meta-analysis-factory/skills/ma-analyze-write`
> - Claude 桌面版上傳的 Skill：載入時顯示的 Skill 基底目錄
>
> 執行前先確認本檔案的實際位置，再把 `<SKILL_DIR>` 換成該路徑；若路徑含空格，請加上引號。`outputs/`、`pdfs/`、`.env` 等**資料路徑則以使用者的研究專案資料夾（目前工作目錄）為準**，不在 Skill 資料夾內。

## 階段 3-A：確認分析層次與投稿規格（先問再做）
1. **驗證後編碼表路徑**：預設 `outputs/03_coding_sheet_verified.csv`（**嚴格僅採用 `status == OK` 之紀錄**）。
2. **統計分析層次**：
   - **層次 1（雙變數主分析 ＋ 敏感度分析）**：主分析預設採**純相關係數 `r`**（避免 $\beta$ 換算低估效果量），另獨立輸出納入 `beta_converted` 的敏感度分析結果表（`meta_results_sensitivity.csv`）。報告 $k, N, r$, 95% CI, $z, p, Q, p_Q, I^2, \tau^2$, 95% 預測區間（PI）, Rosenthal Fail-Safe N 與 Egger's test（$k \ge 10$）。
   - **層次 2（調節分析）**：依意圖類型（BI vs. CI）、地區文化、效果量來源等執行子群組組間異質性檢定（$Q_{\text{between}}$）。
   - **層次 3（MASEM）**：以本機 R 執行 `metaSEM`（TSSEM 兩階段結構方程模型）；若部分構念配對研究數不足（如 $k < 3$），須合理拆分子模型並於研究限制中透明說明。
3. **目標期刊與格式規格**：確認語言、目標期刊字數／頁數限制、匿名審查遮蔽需求、中文標楷體（包含標題字型，不可套用預設 MS Gothic）與 APA 第 7 版體例。

---

## 階段 3-B：執行統計運算並向使用者回報
```powershell
python <SKILL_DIR>/scripts/run_meta_analysis.py \
  --input outputs/03_coding_sheet_verified.csv \
  --construct-mapping outputs/03_construct_mapping.csv \
  --construct-rules outputs/construct_rules.json \
  --merge-outcomes CI,BI=INT \
  --output-dir outputs/stats
```
> **構念規則檔**：`construct_rules.example.json` 是第一篇論文（生成式 AI 使用意圖，構念代碼 PU、PEOU、SAT、TRUST、RISK、AIL、IQ、CONF、CI、BI）用的範例規則，**不可直接套用到新題目**。換題目時，先依新研究的構念定義複製一份（例如 `outputs/construct_rules.json`），重寫每個構念的 `allow`（可接受的原文名稱關鍵字）與 `deny`（要排除的名稱），並請使用者確認後再執行。`--construct-mapping` 與 `--construct-rules` 必須同時提供，只給其中一個時程式會直接報錯。

腳本會自動執行四道防線：(1) 印出並擋下所有非 `OK` 紀錄（`FABRICATED_OR_NOT_FOUND`、`HTMT_NOT_R`、`NEEDS_REVIEW`、`superseded_by_r`）；(2) 依外部 `construct_rules.json` 過濾不符白名單／黑名單之構念對應並輸出 `04_construct_exclusions.csv`；(3) 將正反箭頭正規化為無方向配對（如 `PEOU|PU`），並依 `study_id × pair` 在 Fisher's $z$ 空間取平均、$N$ 取最大值，保證每篇研究於每配對只算 1 筆（輸出 `04_analysis_input.csv`）；(4) 預設主分析採純 `r`、另存 `meta_results_sensitivity.csv` 納入 `beta_converted`。另外會印出因數值無效而被排除的筆數（r 非數值、N 缺漏、|r| ≥ 1、N ≤ 3），請寫進方法章或 PRISMA 說明；若主分析沒有任何配對達到 k ≥ 3，會印出警告。暫停向使用者報告結果並確認無誤後才進入撰稿。

---

## 階段 3-C：程式化撰稿與零手抄原則
1. **所有表格、描述統計與圖表數字一律由 Python 腳本直接讀取 `outputs/stats/*.csv` 產生**，嚴禁人工手抄；每次補進新研究重跑後，須掃描全文確認無殘留舊數字。
2. **圖表依實際列印尺寸繪製**（直式 400 DPI 森林圖／漏斗圖），避免縮放模糊；表格星號 `***` 須避免被 Markdown 語法吃掉。
3. **三層文獻驗證與完稿稽核**：所有參考文獻須經 Crossref 核對正式卷期年份、作者縮寫與 `Article` 編號（APA 7 統合分析納入文獻須於作者前加 `*`），並照實揭露篩選失敗補跑、反向發現與研究限制。
