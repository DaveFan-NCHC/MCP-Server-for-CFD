# CFD FastAPI Server

將 2D 翼型空氣動力分析包裝成一般 FastAPI HTTP API，讓前端、腳本或其他服務可以直接呼叫完整的「幾何 → 網格 → 求解 → 後處理 → 視覺化」流程。

```text
Client ──▶ FastAPI Server ──▶ aerosandbox / NeuralFoil / SU2
                              └─▶ Cp 分布 / 極曲線 / dashboard / artifact downloads
```

## 功能

| API | 功能 |
|---|---|
| `POST /api/geometry/airfoil` | 從 NACA 4/5 位數代碼生成翼型座標 (`.dat`) |
| `POST /api/meshes/2d` | 生成 2D 網格，支援 placeholder 與 SU2/Gmsh |
| `POST /api/solver/run` | 執行 NeuralFoil 或 SU2 求解 |
| `GET /api/solver/results/{job_id}` | 查詢 CL / CD / CM / Cpmin / 轉捩點 |
| `POST /api/workflow/airfoil` | 一次完成 geometry -> mesh -> solver |
| `POST /api/visualizations` | 生成視覺化 artifact metadata |
| `GET /artifacts/{artifact_id}` | 在瀏覽器 inline 預覽視覺化圖檔 |
| `GET /artifacts/{artifact_id}/download` | 下載視覺化圖檔 |

### 視覺化模式

| `plot_kind` | 內容 |
|---|---|
| `summary` | 翼型形狀 + 結果數字 |
| `cp` | 沿翼型表面真 Cp 分布 |
| `polar` | CL/CD vs alpha 雙軸極曲線 |
| `drag_polar` | CL vs CD 拖力極曲線 |
| `mesh` | 網格預覽圖 |
| `dashboard` | 綜合 dashboard 與網格預覽 |
| `mach` | 馬赫數分佈圖 (SU2) |
| `pressure` | 壓力分佈圖 (SU2) |

`POST /api/visualizations` 會回傳：

```json
{
  "status": "success",
  "summary": "...",
  "artifact": {
    "artifact_id": "vis_abc123",
    "filename": "dashboard_vis_abc123.jpg",
    "mimeType": "image/jpeg",
    "preview_url": "/artifacts/vis_abc123",
    "download_url": "/artifacts/vis_abc123/download",
    "file_path": "/abs/path/to/jobs/job_xxx/artifacts/dashboard_vis_abc123.jpg",
    "size_bytes": 170868
  }
}
```

圖檔不直接塞進 JSON body，而是落地成 artifact。用 `GET /artifacts/{artifact_id}` 在瀏覽器預覽，或用 `GET /artifacts/{artifact_id}/download` 下載。

## 快速開始

### 環境需求

- Python 3.11+
- `uv`

### 本機啟動

```bash
uv sync
uv run python -m cfd_server
```

啟動後可用：

- Swagger UI: `http://localhost:8765/docs`
- OpenAPI: `http://localhost:8765/openapi.json`
- Health check: `http://localhost:8765/healthz`

### 執行測試

```bash
uv run --group dev pytest
```

### Docker

```bash
docker build -t cfd-server:su2-local .
docker run --rm -p 8765:8765 -v "$PWD/jobs:/app/jobs" cfd-server:su2-local
```

檢查 SU2 與 Gmsh：

```bash
docker run --rm cfd-server:su2-local SU2_CFD --help
docker run --rm cfd-server:su2-local gmsh --version
```

### Docker Compose

```bash
docker compose up --build cfd-server
```

## API 範例

### 建立翼型

```bash
curl -X POST http://localhost:8765/api/geometry/airfoil \
  -H "content-type: application/json" \
  -d '{
    "naca_code": "0012",
    "chord_length": 1.0,
    "n_points_per_side": 180,
    "normalize_geometry": true
  }'
```

### 一鍵工作流

```bash
curl -X POST http://localhost:8765/api/workflow/airfoil \
  -H "content-type: application/json" \
  -d '{
    "naca_code": "0012",
    "velocity": 30.0,
    "angle_of_attack": 5.0,
    "solver_backend": "neuralfoil"
  }'
```

### 視覺化

```bash
curl -X POST http://localhost:8765/api/visualizations \
  -H "content-type: application/json" \
  -d '{
    "job_id": "06936164e5a7",
    "plot_kind": "dashboard",
    "image_format": "jpeg"
  }'
```

## 測試

- `tests/conftest.py`: 共用 FastAPI `TestClient` 與 workflow fixture
- `tests/test_http_workflow.py`: 幾何、網格、求解、結果查詢、路由註冊
- `tests/test_visualization_artifacts.py`: artifact metadata 與落地檔案
- `tests/test_artifact_download.py`: artifact HTTP download endpoint
- `tests/test_su2_config.py`: SU2 config 單元測試

## 專案結構

```text
cfd-server/
├── cfd_server/
│   ├── __main__.py
│   ├── app/
│   │   ├── interfaces/
│   │   │   └── http/        # FastAPI app, routers, request schemas
│   │   └── services/        # workflow / visualization service layer
│   ├── server.py            # 相容 wrapper
│   ├── core/
│   ├── mesh/
│   ├── solvers/
│   ├── visualization/
│   └── models/
├── tests/
├── pyproject.toml
├── Dockerfile
└── README.md
```
