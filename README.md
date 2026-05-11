# CFD MCP Server

把 2D 翼型空氣動力分析包裝成 [Model Context Protocol](https://modelcontextprotocol.io/) tools，讓 LLM（透過 [Open WebUI](https://openwebui.com/) 等 client）能用自然語言驅動完整的「幾何 → 網格 → 求解 → 後處理 → 視覺化」流程。

```
使用者 ──「分析 NACA0012 攻角 5°、速度 30 m/s」──▶ LLM ──▶ MCP Server ──▶ aerosandbox / NeuralFoil
                                                                           │
                                                                           └─▶ Cp 分布 + 極曲線 + dashboard
```

---

## 功能

| # | Tool                          | 功能                                                   |
|---|-------------------------------|--------------------------------------------------------|
| 1 | `generate_airfoil_geometry`   | 從 NACA 4 位數代碼生成翼型座標 (`.dat`)                |
| 2 | `generate_2d_mesh`            | C-mesh 生成（**PoC 為 mock**，見下方說明）             |
| 3 | `run_cfd_solver`              | 執行求解器，回傳 job_id                                |
| 4 | `check_solver_results`        | 查詢 CL / CD / CM / Cpmin / 轉捩點                     |
| 5 | `visualize_cfd_results`       | 5 種視覺化：summary / cp / polar / drag_polar / dashboard |

### 視覺化模式

| `plot_kind`    | 內容                                              |
|----------------|---------------------------------------------------|
| `summary`      | 翼型形狀 + 結果數字（簡潔版）                      |
| `cp`           | 沿翼型表面真 Cp 分布（從 NeuralFoil 邊界層速度算）|
| `polar`        | CL/CD vs α 雙軸極曲線（α∈[-10°, 20°]，31 點）     |
| `drag_polar`   | CL vs CD 拖力極曲線                               |
| `dashboard`    | 4 合 1 儀表板（airfoil + cp + polar + drag polar） |

---

## 快速開始

### 環境需求
- macOS / Linux（Windows 可用但未測）
- Python 3.11 / 3.12（**3.14 太新，部分套件無 wheel**）
- [`uv`](https://docs.astral.sh/uv/)

### 安裝

```bash
git clone <this-repo-url>
cd mcp-server-for-cfd
uv sync
```

`uv sync` 會根據 `pyproject.toml` 與 `uv.lock` 自動建立 `.venv` 並裝齊依賴。

### 啟動 server

兩種模式：

```bash
# HTTP（給 Open WebUI 等遠端 client 用）— 預設
uv run python server.py
# → http://0.0.0.0:8765/mcp

# stdio（給 MCP Inspector 或本機測試腳本用）
uv run python server.py stdio
```

### 自動化 end-to-end 測試

```bash
uv run python test_client.py
```

腳本會跑完 5 個 tool、生成 5 種視覺化圖檔（`test_output_*.png`）並回報。

---

## Open WebUI 整合

需要 Open WebUI **v0.6.31+**（原生支援 MCP，僅支援 streamable-http transport）。

### 設定步驟

1. 確認 server 已啟動（`uv run python server.py`，listening on `:8765`）
2. Open WebUI → **Admin Settings → External Tools → ＋ Add Server**
3. 填寫：
   | 欄位          | 值                                                                    |
   |---------------|-----------------------------------------------------------------------|
   | Type          | **MCP (Streamable HTTP)**                                              |
   | URL           | `http://localhost:8765/mcp`（Docker 部署則為 `http://host.docker.internal:8765/mcp`） |
   | Authentication| **None**                                                              |
   | Name          | `CFD Server`                                                          |
4. Save。回到聊天介面，工具選單會出現 5 個 CFD tool，啟用即可。

### Demo Prompt

```
請使用 CFD tools 分析 NACA0012 翼型，攻角 5 度、自由流速度 30 m/s，
並畫出 dashboard。
```

模型會自動串接 5 個 tool：geometry → mesh → solver → check → visualize。

模型應選用支援 function calling 的版本（GPT-4o / Claude / Llama 3.1 8B+ / Qwen 2.5 7B+）。

---

## 架構

```
Open WebUI ──HTTP/MCP──▶ server.py (port 8765) ──▶ aerosandbox / NeuralFoil
   ↑                          │
   user 對話                    ├─ jobs/<job_id>/   工作目錄
                               └─ JOBS{}            in-memory 狀態 + Cp 快取
```

### 設計亮點

- **路徑 / job_id 寬容**：模型若忘記精確路徑或 job_id，自動 fallback 到工作區內最新檔，降低 multi-step tool calling 失誤率。
- **回傳 text + image**：tool 同時返回文字摘要與 PNG，**非 vision 模型也能描述結果**，避免「沒收到資料」幻覺。
- **智慧警告**：失速點落在 sweep 邊界 / NeuralFoil 大攻角誤差時，自動提醒模型轉達使用者。
- **Cp 快取**：solver 跑時就把 64 個 Cp 取樣點存入 JOBS，後續視覺化即時、無需重算。

---

## 設計決策：為什麼用 NeuralFoil 而不是 OpenFOAM

PoC 階段選擇 [NeuralFoil](https://github.com/peterdsharpe/NeuralFoil)（透過 [aerosandbox](https://github.com/peterdsharpe/AeroSandbox) 呼叫）作為求解器，而非業界標準的 OpenFOAM。

| 項目              | NeuralFoil                       | OpenFOAM                      |
|-------------------|----------------------------------|-------------------------------|
| 本質              | 神經網路，學過 1000 萬筆 XFOIL    | 解 Navier-Stokes 偏微分方程式   |
| 適用幾何          | 2D 翼型                          | 任意 2D / 3D                  |
| 單次計算時間       | ~50 ms                           | 5-30 分鐘                     |
| 設定複雜度        | 1 行 Python                      | 7-15 個設定檔                 |
| 對 NACA 線性區精度 | ~5%（vs 實驗）                   | ~5%（vs 實驗）                |
| 失速以後          | 不可信                           | 仍可信                        |
| 流場資料          | ❌ 只有翼型表面 32 點             | ✅ 全流場每個 cell             |

**選 NeuralFoil 的理由**：
- 任務 spec 全部圍繞 NACA 翼型，正好是 NeuralFoil 的甜蜜點
- 設計區（α∈[0°, 10°]）跟 OpenFOAM 一樣準
- 互動式 demo 必須秒回，不能等 30 分鐘
- 不需要 Docker、不需要調 turbulence model

**代價**：
- 翼型「周圍」流場（contour / streamline）畫不出來
- 失速以後預測誤差 5-15%

詳細討論見下方「Future Work」。

---

## 真實度 / Mock 對照表

PoC 整體真實度 ~70%，按 tool 拆解：

| Tool         | 真實的部分                                              | Mock / 簡化                                            |
|--------------|---------------------------------------------------------|--------------------------------------------------------|
| 1. geometry  | 🟢 NACA 公式座標（399 點）                              | 🟡 輸出 `.dat` 而非 spec 寫的 STEP/IGES                |
| 2. mesh      | 🟡 路徑檢查、寬容解析                                   | 🔴 **整個假的**：空 `.msh`、cell count 寫死、skewness 捏的 |
| 3. solver    | 🟢 CL/CD/CM/Cpmin/轉捩點全部真算（NeuralFoil NN）       | 🟡 不是 N-S 解、`max_iterations` 未用、不是真非同步     |
| 4. check     | 🟢 數值真、自動 fallback                                | 🟡 永遠回 `converged`                                  |
| 5. visualize | 🟢 翼型、Cp 分布、極曲線、L/D、失速分析、文字摘要        | 🔴 沒有翼型「周圍」流場（contour/streamline）          |

---

## Future Work（v2 規劃）

按優先順序：

| 項目                              | 預估成本   | 解鎖什麼                                              |
|-----------------------------------|-----------|-------------------------------------------------------|
| **1. 真 OpenFOAM 整合**           | 5-10 天   | 翼型周圍真壓力/速度 contour、流線、可分析任意幾何      |
| **2. 真 gmsh 網格生成**           | 1-2 天    | mesh tool 不再 mock；接 OpenFOAM 的前置                |
| **3. 非同步 job 管理**            | 半天      | `run_cfd_solver` 真背景跑、`check_solver_results` 有 polling 中間態 |
| **4. STEP/IGES 幾何輸出**         | 半天      | 滿足 spec 字面要求                                    |
| **5. 多翼型比較工具**             | 1 天      | 一次比較 NACA0012 vs 2412 等                          |

---

## 專案結構

```
mcp-server-for-cfd/
├── server.py            # MCP server 主程式（5 個 tool）
├── test_client.py       # End-to-end 自動化測試（stdio）
├── pyproject.toml       # 依賴宣告
├── uv.lock              # 鎖版本（committed）
├── jobs/                # runtime 工作目錄（gitignored）
└── README.md
```

---

## 開發備忘

- **Server log 看哪？** 啟動時 stderr 會印出 uvicorn 的 access log；server 內部用 `logging`。
- **重啟 server 後 jobs 會消失？** 是的，PoC 把狀態放在記憶體 dict (`JOBS`)。生產級會改用 SQLite 或檔案系統。
- **OpenWebUI 看不到圖只看到 base64？** 確認用的是 v0.6.31+ 並且 Type 選 `MCP (Streamable HTTP)`。
- **模型呼叫 tool 後幻覺說「沒資料」？** 通常是 context 累積太多，開新對話即可。
