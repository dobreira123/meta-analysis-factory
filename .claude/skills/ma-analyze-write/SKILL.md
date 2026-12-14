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

腳本會自動執行四道防線：(1) 印出並擋下所有非 `OK` 紀錄（`FABRICATED_OR_NOT_FOUND`、`HTMT_NOT_R`、`NEEDS_REVIEW`、`superseded_by_r`）；(2) 依外部 `construct_rules.json` 過濾不符白名單／黑名單之構念對應並輸出 `04_construct_exclusions.csv`；(3) 將正反箭頭正規化為無方向配對（如 `PEOU|PU`），並依 `study_id × pair` 在 Fisher's $z$ 空間取平均、$N$ 取最大值，保證每篇研究於每配對只算 1 筆（輸出 `04_analysis_input.csv`）；(4) 預設主分析採純 `r`、另存 `meta_results_sensitivity.csv` 納入 `beta_converted`。另外會印出因數值無效而被排除的筆數（r 非數值、N 缺漏、|r| ≥ 1、N ≤ 3），請寫進方法章或 PRISMA 說明；若主分析沒有任何配對達到 k ≥ 3，會印出警告。暫停向使用者報告結果並確認無誤後才進入下一步。

若需要調節分析，執行 `run_meta_analysis.py` 時加上 `--moderators <編碼表欄位,...>`（例如 `country,sample_type`），這些欄位會以 `mod_<欄位>` 帶進 `04_analysis_input.csv`。

---

## 階段 3-C：調節分析（層次 2）
```powershell
python <SKILL_DIR>/scripts/run_moderator_analysis.py --input outputs/stats/04_analysis_input.csv \
  --moderator outcome --levels CI,BI --pair-filter INT --output outputs/stats/subgroup_outcome.csv
python <SKILL_DIR>/scripts/run_moderator_analysis.py --input outputs/stats/04_analysis_input.csv \
  --moderator source_type --levels correlation_r,fornell_larcker_r --complete-only \
  --output outputs/stats/subgroup_source.csv
```
- 可比較的欄位：`outcome`（合併前的結果變項）、`source_type`（相關矩陣 vs. Fornell–Larcker 表）、`mod_<欄位>`。
- 每個層級各自估計隨機效果模型，再以 $Q_{\text{between}}$ 檢定差異；同時屬於多個層級（如 `BI+CI`）或空白的效果量不參與比較，筆數記在 `excluded_mixed_or_blank`。
- 檢定的配對很多時，個別顯著結果要保守解讀（多重比較）。
- 任一層級 k ≤ 5 時，該層級的 τ² 估計不精確、檢定力低，要保守解讀並寫進研究限制（程式會提示筆數）。
- **暫停**：把調節分析結果表交給使用者確認，再進入 3-D。

---

## 階段 3-D：MASEM（層次 3，需本機 R 與 `metaSEM`）
1. 先與使用者確認模型：納入哪些構念、哪些路徑、要估計哪些間接效果。
2. 依範例寫模型檔與間接效果檔（範例：`<SKILL_DIR>/scripts/examples/masem_model.example.lavaan`、`masem_indirect.example.txt`；範例是第一篇論文的模型 A，新題目要重寫）。
3. 執行（輸入檔 `masem_input_long.csv` 由 `run_meta_analysis.py` 自動產生，只含純 r 主分析資料）：
   ```powershell
   Rscript <SKILL_DIR>/scripts/run_masem.R --input outputs/stats/masem_input_long.csv \
     --vars "IQ,PEOU,PU,TRUST,SAT,INT" --model outputs/masem/model_A.lavaan \
     --indirect outputs/masem/indirect_A.txt --name A --out-dir outputs/stats
   ```
   - 間接效果檔每行只能寫「名稱 = 路徑標籤的四則運算」（例如 `ind_A_B_C = b_A_B * b_B_C`），出現其他函式或未定義的名稱時程式會拒絕執行。
   - Windows 上若 `Rscript` 找不到 metaSEM（例如套件是在其他程式的虛擬化環境中安裝的），請在系統終端機開 R 安裝套件，或設定 `R_LIBS_USER` 指向套件所在資料夾。
4. 先看 `masem_<name>_stage1_k.csv`：有任何一格 k = 0 時程式會停止，須刪減構念或拆成子模型；k 很小的格子要寫進研究限制。回報配適度（χ²、RMSEA、SRMR、CFI、TLI）與路徑係數，SRMR > .08 須照實說明。**暫停**回報使用者確認後，再進入 3-E。

---

## 階段 3-E：自動產生表格、數字與 PRISMA 圖
```powershell
python <SKILL_DIR>/scripts/make_tables.py --stats-dir outputs/stats --labels outputs/labels.json \
  --lang zh --out-md outputs/tables.md --out-docx outputs/tables.docx --out-numbers outputs/numbers.txt
python <SKILL_DIR>/scripts/make_prisma.py --spec outputs/prisma.json --out outputs/figures/prisma
```
- `make_tables.py` 讀取 `outputs/stats/` 現有的所有結果，產生雙變數、發表偏誤、敏感度、各調節分析、MASEM（相關矩陣、路徑、間接效果、配適度）表格；`--out-numbers` 產生方法與結果章要用的描述統計（研究數、效果量數、總 N、顯著配對數、I² 與 Egger 範圍等）。
- `labels.json` 把構念代碼換成論文用的名稱（範例：`<SKILL_DIR>/scripts/examples/labels.example.json`）。
- `prisma.json` 的每個數字都必須來自輸出檔（篩選 PRISMA 統計、下載報告、`numbers.txt`），不可手打（範例：`examples/prisma.example.json`）。
- 每次補進新研究重跑統計後，重新執行這兩支程式，再更新論文。
- **暫停**：把產生的表格（Markdown 或 Word）與 PRISMA 圖交給使用者檢查，確認無誤後才進入 3-F 撰稿。

---

## 階段 3-F：程式化撰稿與零手抄原則
1. **所有表格、描述統計與圖表數字一律由 3-E 的程式直接讀取 `outputs/stats/*.csv` 產生**，嚴禁人工手抄；每次補進新研究重跑後，須掃描全文確認無殘留舊數字。
2. **圖表依實際列印尺寸繪製**（直式 400 DPI 森林圖／漏斗圖），避免縮放模糊；表格星號 `***` 須避免被 Markdown 語法吃掉。
3. **三層文獻驗證與完稿稽核**：所有參考文獻須經 Crossref 核對正式卷期年份、作者縮寫與 `Article` 編號（APA 7 統合分析納入文獻須於作者前加 `*`），並照實揭露篩選失敗補跑、反向發現與研究限制。
