# 統合分析「論文工廠」專案範本（Meta-Analysis Factory Template）

一套開箱即用、**問答式（「做一段、問一次」）**的統合分析自動化研究範本，**同時原生支援 Antigravity（`.agents/skills/`）與 Claude Code（`.claude/skills/` + `CLAUDE.md`）**！

## 包含內容
```text
.
├── .agents/skills/         # Antigravity 自動偵測路徑（內容同 .claude/skills/）
├── .claude/skills/         # Claude Code 自動偵測路徑
│   ├── ma-search-screen/   # 階段一：問答檢索、550B 雙輪精篩、OA PDF 下載
│   ├── ma-extract-code/    # 階段二：PDF 全文讀取、頁碼溯源、β→r 換算與編碼
│   └── ma-analyze-write/   # 階段三：隨機效果統合分析統計與零幻覺論文寫作
├── CLAUDE.md               # Claude Code 專案自動載入指南（含三層文獻驗證規範）
├── pdfs/                   # 放置下載之論文 PDF
├── outputs/                # 自動存放檢索清單、PRISMA、編碼表、統計報表與草稿
├── .env.example            # 空白 API 金鑰範本（不含原開發者金鑰）
├── requirements.txt        # 階段二 PDF 解析相依套件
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
3. 安裝階段二 PDF 解析套件（僅需安裝一次）：
   ```powershell
   pip install -r requirements.txt
   ```

### 3. 開始執行「論文工廠」
在 AI 對話框直接輸入：
- 階段一：「啟動統合分析第一步 `ma-search-screen`」
- 階段二：「啟動統合分析第二步 `ma-extract-code`」
- 階段三：「啟動統合分析第三步 `ma-analyze-write`」

> **建議加裝官方插件**：在 Antigravity Marketplace 搜尋安裝 **Scientific Literature**（Google 官方），可額外強化文獻檢索與完稿後的 `citation-checker` 引用真偽稽核。
