# 統合分析「論文工廠」專案範本（Meta-Analysis Factory Template）

一套開箱即用、**問答式（「做一段、問一次」）**的統合分析自動化研究範本，**同時原生支援 Antigravity（`.agents/skills/`）與 Claude Code（`.claude/skills/` + `CLAUDE.md`）**！

## 包含內容
```text
.
├── .agents/skills/         # Antigravity 自動偵測路徑（內容同 .claude/skills/）
├── .claude/skills/         # Claude Code 自動偵測路徑
│   ├── ma-search-screen/   # 階段一：布林檢索、LLM 篩選（失敗明確標記 PARSE_ERROR）、κ 一致性檢驗、OA PDF 下載
│   ├── ma-extract-code/    # 階段二：PDF 全文擷取 + verify_coding.py 逐筆回原文核對
│   └── ma-analyze-write/   # 階段三：統合分析、調節分析、MASEM（R）、自動產表與 PRISMA 圖
├── CLAUDE.md               # Claude Code 專案自動載入指南（含三層文獻驗證規範）
├── pdfs/                   # 放置下載之論文 PDF
├── outputs/                # 自動存放檢索清單、PRISMA、編碼表、統計報表與草稿
├── .env.example            # 空白 API 金鑰範本（不含原開發者金鑰）
├── requirements.txt        # Python 相依套件；MASEM 另需 R 與 metaSEM
└── README.md
```

## 三步驟快速上手

### 1. 取得範本並開啟資料夾
解壓縮本範本（或 `git clone` 本儲存庫），再依你使用的工具開啟此資料夾：

- **Antigravity**：開啟資料夾後，系統會自動偵測 `.agents/skills/` 中的三個 Skills。
- **Claude Code**：在此資料夾中啟動 Claude Code（終端機執行 `claude`，或在桌面版 Code 分頁選擇此資料夾），會自動載入 `CLAUDE.md` 與 `.claude/skills/` 中的三個 Skills。

### 2. 設定你自己的高科大 IAI API Key
1. 將 `.env.example` 複製並改名為 **`.env`**。
2. 登入高科大 IAI 系統（`https://www.iai.nkust.edu.tw/portal/app/apikey`）申請你自己的 `sk-...` 金鑰並填入 `.env` 中的 `NKUST_API_KEY=`（每位同學各自享有每月 $400 USD 免費額度，互不影響）。
3. 安裝相依套件（僅需安裝一次）：
   ```powershell
   pip install -r requirements.txt
   ```
   若要做 MASEM，另需安裝 R（4.2 以上），並在 R 中執行 `install.packages(c("metaSEM", "readr", "MASS"))`。

### 3. 開始執行「論文工廠」
在 AI 對話框直接輸入：
- 階段一：「啟動統合分析第一步 `ma-search-screen`」
- 階段二：「啟動統合分析第二步 `ma-extract-code`」
- 階段三：「啟動統合分析第三步 `ma-analyze-write`」

> **建議加裝官方插件**：在 Antigravity Marketplace 搜尋安裝 **Scientific Literature**（Google 官方），可額外強化文獻檢索與完稿後的 `citation-checker` 引用真偽稽核。

## v2.1 更新重點（2026-12）

這一版的改進來自第一篇論文的實際使用經驗（176 篇研究），每一項都對應一個實際踩過的問題。

| 階段 | 改進 | 解決的問題 |
|---|---|---|
| 階段一 | LLM 回應空白或無法解析時自動重試，仍失敗就標記 `PARSE_ERROR`，並可用 `--rescreen-errors` 補跑 | 舊版會默默填成 Maybe，導致符合條件的研究被漏掉 |
| 階段二 | 新增 `verify_coding.py`：每個數值回 PDF 原文核對頁碼、正負號與樣本數，並辨識 HTMT 比值與 √AVE | 模型可能捏造數值、標錯頁碼，或把 HTMT 誤當相關係數 |
| 階段二 | 同一路徑同時有 r 與 β 時，β 標為 `superseded_by_r` | 同一效果被重複計算 |
| 階段三 | 不分方向的配對合併（`A -> B` 與 `B -> A` 視為同一組） | 同一配對被拆成兩組 |
| 階段三 | 同一研究在同一配對有多筆效果量時，以 Fisher z 平均、N 取最大值，只算一次 | 研究被重複計算，信賴區間過窄 |
| 階段三 | `--construct-mapping` 搭配 `--construct-rules`：以白名單／黑名單審查構念對應，並輸出排除清單 | 「態度」被當成滿意度、「焦慮」被當成風險等過寬對應 |
| 階段三 | `--merge-outcomes "CI,BI=INT"`：合併結果變項 | 持續使用意圖與行為意圖分開計算 |
| 階段三 | 主分析只用原始 r，含 β 換算的結果另存為敏感度分析 | β 換算值混入主分析 |

> **注意**：`ma-analyze-write/scripts/construct_rules.example.json` 是第一篇論文（生成式 AI 使用意圖）用的規則，只供參考。換新題目時，請依自己的構念定義重寫 `allow`／`deny` 規則。

各階段的完整指令與參數寫在各 Skill 的 `SKILL.md` 中，AI 會在對應階段自動依照執行。

## v2.2 更新重點（2026-12）

把第一篇論文中另外寫的四項工具也放進 Skill，並用第一篇論文的資料驗證結果一致：

| 階段 | 新工具 | 用途 | 驗證 |
|---|---|---|---|
| 階段一 | `kappa_sample.py`、`kappa_score.py` | 分層抽樣產生盲判作答表（可附中文翻譯與關鍵字提示）、計算人工與模型的 Cohen's κ | 重現第一篇論文 κ = .983，95% CI [.949, 1.000] |
| 階段三 | `run_moderator_analysis.py` | 依結果變項、效果量來源或任一編碼欄位做子群組比較（Q_between） | 兩張調節分析表與論文完全一致 |
| 階段三 | `run_masem.R` | TSSEM 兩階段 MASEM，模型與間接效果用文字檔指定 | 模型 A、B 的配適度、路徑、間接效果與論文完全一致 |
| 階段三 | `make_tables.py`、`make_prisma.py` | 從統計輸出直接產生 APA 表格（Markdown／Word）、描述統計與 PRISMA 流程圖 | 主分析 28 列、發表偏誤、敏感度、MASEM 表格與論文一致 |

各工具的範例設定檔放在各 Skill 的 `scripts/examples/`，都是第一篇論文用的，換題目要依新研究改寫。

## v2.2.1 修正（2026-12）

依 Antigravity 對 v2.2 的交叉驗證結果修正，全部用第一篇論文的資料重驗：

- `make_tables.py`：構念代碼含底線時（如 `AI_LIT`）路徑名稱可正確拆解；Q_between 保留前導 0（如 `0.012`）；樣本數中位數保留小數（如 `300.5`）。
- `kappa_score.py`：κ 的信賴區間改用 Fleiss、Cohen 與 Everitt（1969）的漸近標準誤（與 SPSS 等軟體相同；以 bootstrap 驗證較接近）；作答表編號被改動或重複時會停止並列出編號。
- `kappa_sample.py`：排除舊輪次時同時比對 DOI 與標題。
- `run_masem.R`：間接效果檔只接受「名稱 = 路徑標籤的四則運算」，其他函式或未定義的名稱一律拒絕執行。
- `run_moderator_analysis.py`：子群組 k ≤ 5 時提醒保守解讀。
- `make_prisma.py`：階段標籤不再超出底色；找不到預設中文字型時，自動尋找系統已安裝的中文字型。
- `SKILL.md`：調節分析、MASEM、自動產表三段完成後都要先暫停給使用者確認。
- Windows 若 `Rscript` 找不到 metaSEM，請在系統終端機開 R 安裝套件，或設定 `R_LIBS_USER`。
