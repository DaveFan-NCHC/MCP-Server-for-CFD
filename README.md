# CFD MCP Server

將 2D 翼型空氣動力分析包裝成 [Model Context Protocol](https://modelcontextprotocol.io/) tools，讓 LLM（透過 [Open WebUI](https://openwebui.com/) 等 client）能用自然語言驅動完整的「幾何 → 網格 → 求解 → 後處理 → 視覺化」流程。

```
使用者 ──「分析 NACA0012 攻角 5°、速度 30 m/s」──▶ LLM ──▶ MCP Server ──▶ aerosandbox / NeuralFoil / SU2
                                                                            │
                                                                            └─▶ Cp 分布 + 極曲線 + dashboard
```

---

## 功能

| # | Tool                          | 功能                                                   |
|---|-------------------------------|--------------------------------------------------------|
| 1 | `generate_airfoil_geometry`   | 從 NACA 4 位數代碼生成翼型座標 (`.dat`)                |
| 2 | `generate_2d_mesh`            | 生成 C-mesh（支援 SU2 格式，使用 Gmsh），並輸出網格預覽 PNG |
| 3 | `run_cfd_solver`              | 執行求解器（支援 NeuralFoil 或 SU2），回傳 job_id       |
| 4 | `check_solver_results`        | 查詢 CL / CD / CM / Cpmin / 轉捩點                     |
| 5 | `visualize_cfd_results`       | 回傳結構化 `summary` + `artifact` metadata，實際圖檔透過下載 endpoint 取得 |

### 視覺化模式

| `plot_kind`    | 內容                                              |
|----------------|---------------------------------------------------|
| `summary`      | 翼型形狀 + 結果數字（簡潔版）                      |
| `cp`           | 沿翼型表面真 Cp 分布                              |
| `polar`        | CL/CD vs α 雙軸極曲線（α∈[-10°, 20°]，31 點）     |
| `drag_polar`   | CL vs CD 拖力極曲線                               |
| `mesh`         | 網格預覽圖                                        |
| `dashboard`    | CFD 6 合 1 儀表板與網格預覽合成單張圖             |
| `mach`         | 馬赫數分佈圖 (SU2)                                |
| `pressure`     | 壓力分佈圖 (SU2)                                  |

`visualize_cfd_results` 回傳格式：

```json
{
  "status": "success",
  "summary": "...",
  "artifact": {
    "artifact_id": "vis_abc123",
    "filename": "dashboard_vis_abc123.jpg",
    "mimeType": "image/jpeg",
    "download_url": "/artifacts/vis_abc123",
    "file_path": "/abs/path/to/jobs/job_xxx/artifacts/dashboard_vis_abc123.jpg",
    "size_bytes": 170868
  }
}
```

常見呼叫範例：

```json
{
  "job_id": "06936164e5a7",
  "plot_kind": "dashboard",
  "image_format": "jpeg"
}
```

下載圖檔時直接請求：

```text
GET /artifacts/{artifact_id}
```

這樣前端可直接下載或轉傳圖檔，圖片 bytes 不會進到模型上下文。`/artifacts/{artifact_id}` 需要 server 以 `streamable-http` transport 啟動；`stdio` 模式下則只會取得 artifact metadata 與本機 `file_path`。

---

## 快速開始

### 環境需求
- Python 3.11+
- [`uv`](https://docs.astral.sh/uv/)

### 安裝與啟動 (Python 環境)

```bash
# 安裝依賴
uv sync

# 啟動 server (streamable-http，預設)
uv run python -m cfd_server

# 啟動 server (stdio 模式)
uv run python -m cfd_server stdio

# 執行 pytest
uv run --group dev pytest
```

### Docker 部署

預設 Docker 鏡像已包含 `SU2_CFD`、`gmsh`、Python 3.11 與 `uv`，支援 `solver_backend="neuralfoil"` 與 `solver_backend="su2"`。

**使用 Docker 構建與執行：**
```bash
# 構建鏡像
docker build -t mcp-server-for-cfd:su2-local .

# 執行容器 (對應主機 8765 端口，掛載 jobs 目錄)
docker run --rm -p 8765:8765 -v "$PWD/jobs:/app/jobs" mcp-server-for-cfd:su2-local
```

**快速檢查工具安裝狀態：**
```bash
docker run --rm mcp-server-for-cfd:su2-local SU2_CFD --help
docker run --rm mcp-server-for-cfd:su2-local gmsh --version
```

### Docker Compose 啟動
啟動單一 SU2 啟用之 MCP 服務：
```bash
docker compose up --build cfd-mcp
```
服務將監聽主機端口 `8765` 並加入外部 `open-webui_default` 網路。

---

## Open WebUI 整合

需要 Open WebUI **v0.6.31+**（原生支援 MCP，僅支援 streamable-http transport）。

### 設定步驟

1. 確認 server 已啟動（listening on `:8765`）
2. Open WebUI → **Admin Settings → External Tools → ＋ Add Server**
3. 填寫：
   | 欄位          | 值                                                                    |
   |---------------|-----------------------------------------------------------------------|
   | Type          | **MCP (Streamable HTTP)**                                              |
   | URL           | `http://localhost:8765/mcp`（Docker 部署則為 `http://host.docker.internal:8765/mcp`） |
   | Authentication| **None**                                                              |
   | Name          | `CFD Server`                                                          |
4. Save。回到聊天介面，工具選單會出現 CFD tool，啟用即可。

### Demo Prompt

```
請使用 CFD tools 分析 NACA0012 翼型，攻角 5 度、自由流速度 30 m/s，
並畫出 dashboard。
```

---

## 後端技術說明

### 求解器選擇
- **NeuralFoil (預設)**：基於神經網路的快速代理模型，計算時間 $\sim 50\text{ms}$，適用於快速迭代與 NACA 翼型。
- **SU2**：工業級 CFD 求解器，需配合真實網格文件 (`.su2`)，提供高精度流場分析。

### 網格生成
使用 Gmsh 生成 2D 非結構化外部流場網格。支援邊界層控制，生成的網格包含 `airfoil` 與 `farfield` 標記，可直接傳遞給 SU2 求解器。
`generate_2d_mesh` 成功時會額外回傳 `mesh_image_file`，指向同目錄下的網格預覽 PNG。

### 工作流建議
對於 OpenWebUI 等自動化代理，建議優先使用 `run_airfoil_workflow` 一鍵式工具，可避免中間文件路徑遺失或過時的問題。

```python
run_airfoil_workflow(
    naca_code="0012",
    solver_backend="su2",
    mesh_format="su2",
    velocity=30.0,
    angle_of_attack=5.0,
)
```

### 視覺化 artifact 流程

建議前端或 agent 採用這個順序：

1. 呼叫 `run_cfd_solver` 或 `run_airfoil_workflow` 取得 `job_id`
2. 呼叫 `visualize_cfd_results` 取得 `artifact_id`、`download_url`、`file_path`
3. 前端以 `GET /artifacts/{artifact_id}` 下載圖片，或直接使用 `file_path`

這個設計的目的，是讓大圖檔走 artifact side channel，而不是直接進 MCP tool response。

### 測試

目前測試已改成 `pytest` 結構：

- `tests/conftest.py`: 共用 stdio workflow fixture 與 artifact download client
- `tests/test_stdio_workflow.py`: 幾何、網格、求解、結果查詢
- `tests/test_visualization_artifacts.py`: 視覺化 artifact metadata 與落地檔案
- `tests/test_artifact_download.py`: artifact HTTP download endpoint
- `tests/test_su2_config.py`: SU2 config 單元測試

---

## 專案結構

```
mcp-server-for-cfd/
├── cfd_server/
│   ├── __main__.py          # 啟動入口
│   ├── app/
│   │   ├── interfaces/
│   │   │   ├── http/        # artifact download routes
│   │   │   └── mcp/         # MCP transport / tool registration
│   │   └── services/        # workflow / visualization service layer
│   ├── server.py            # 相容 wrapper
│   ├── core/                # 核心邏輯 (配置, 儲存, 驗證)
│   ├── mesh/                 # 網格生成 (Gmsh)
│   ├── solvers/              # 求解器介面 (NeuralFoil, SU2)
│   ├── visualization/        # 視覺化工具 (Plotting)
│   └── models/               # MCP/HTTP 共用 schema
├── tests/                   # 測試案例
├── pyproject.toml           # 依賴宣告
├── Dockerfile               # Docker 構建文件
└── README.md
```
