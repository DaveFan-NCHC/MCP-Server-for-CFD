
### 整體架構圖
```mermaid
graph TD;
    %% 使用者與 UI 層
    user[User] <--> openwebui

    subgraph openwebui [Open WebUI]
        direction TB
        agent[Argus Agent] <--> tools[MCP Tools Connector]
    end

    %% MCP Server 邏輯層
    subgraph MCPServer [MCP Server: CFD Suite]
        direction TB
        
        %% Endpoints
        geom[1. generate_airfoil_geometry]
        mesh[2. generate_2d_mesh]
        solver[3. run_cfd_solver]
        monitor[4. check_solver_results]
        viz[5. visualize_cfd_results]

        %% 內部資料流 (狀態與憑證傳遞)
        geom -.->|".step"| mesh
        mesh -.->|".msh"| solver
        solver -.->|"Job ID"| monitor
        monitor -.->|"狀態: Converged"| viz
    end

    %% 遠端運算層
    subgraph RemoteCluster [HPC Cluster]
        mpi[Cluster Master Node]
        node1[Worker Node 1]
        node2[Worker Node 2]
        mpi --- node1
        mpi --- node2
    end

    %% 介面串接 (Agent 呼叫與 Endpoint 回傳資料)
    tools <--> |"回傳: geometry_path (.step), 成功狀態"| geom
    tools <--> |"回傳: mesh_path (.msh), 網格數量 (Metrics)"| mesh
    tools <--> |"回傳: Job ID, 提交狀態 (submitted)"| solver
    tools <--> |"回傳: 迭代進度, 收斂狀態, Log 尾部"| monitor
    tools <--> |"回傳: Base64 圖檔 (圖片), 升阻力數據"| viz

    %% 實體網路與資料傳輸 (SSH / SCP)
    solver -- "SSH + SCP (上傳 .msh, .su2 \n 並啟動 mpiexec)" --> mpi
    monitor -- "SSH (讀取 tail .log / history.csv)" --> mpi
    viz -- "SCP (下載 .vtu, .dat)" --> mpi
```

### 使用者循序圖
```mermaid
sequenceDiagram
    autonumber
    actor U as 👤 使用者 (User)
    participant A as 🤖 Argus Agent (WebUI)
    participant M as 🖥️ MCP Server (Python)
    participant H as 🚀 HPC Cluster

    %% 【對話回合 1：任務提交】
    Note right of U: 💬 對話 Session 1：提交任務
    U->>A: "幫我分析 NACA 0012，馬赫數 0.3..."
    
    A->>M: 1 & 2. 生成幾何與網格
    M-->>A: 回傳網格路徑
    
    A->>M: 3. run_cfd_solver()
    M->>H: 啟動 mpiexec
    M-->>A: 回傳 Job ID (job_001)
    
    A-->>U: "任務已啟動！Job ID: job_001。因為運算耗時，請稍後再問我進度喔！"

    Note over U, H: ⏳ 時間流逝 (使用者去做其他事，HPC 背景運算中)...

    %% 【對話回合 2：主動查詢 (尚未完成)】
    Note right of U: 💬 對話 Session 2：查詢進度
    U->>A: "幫我查一下 job_001 算得怎樣了？"
    A->>M: 4. check_solver_results("job_001")
    M->>H: 檢查 log
    H-->>M: 仍在執行中 (Running)
    M-->>A: 狀態: Running, 迭代: 450
    A-->>U: "目前還在算喔！跑到 450 步了，殘差下降中，晚點再來看吧！"

    Note over U, H: ⏳ 再次經過一段時間...

    %% 【對話回合 3：結果回收】
    Note right of U: 💬 對話 Session 3：收斂與視覺化
    U->>A: "再查一次 job_001"
    A->>M: 4. check_solver_results("job_001")
    M-->>A: 狀態: Converged (收斂完成)

    Note over A: Agent 發現狀態變為 Converged，自動觸發下一步
    A->>M: 5. visualize_cfd_results("job_001")
    M->>H: 下載結果檔 (.vtu)
    M-->>A: 回傳 壓力圖(Base64) 與 升阻力
    A-->>U: "算完了！為您繪製壓力分佈圖，升力係數為..."
```