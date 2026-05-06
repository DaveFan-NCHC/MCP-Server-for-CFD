---
name: cfd-mcp-endpoint
description: Operate this repository's CFD MCP server endpoints and tools. Use when an LLM or agent needs to connect to the MCP endpoint from OpenWebUI or another MCP client, choose between NeuralFoil and SU2/Gmsh services, run the airfoil CFD workflow, call the MCP tools in the correct order, or interpret tool results and visualization limitations.
---

# CFD MCP Endpoint

## Endpoint Selection

Use the MCP client tool interface, not ad hoc REST paths. The server exposes MCP tools over the default `streamable-http` transport when started with `python server.py`.

Choose one endpoint:

- **Fast NeuralFoil service**
  - Host URL: `http://localhost:8765`
  - Docker/OpenWebUI network URL: `http://cfd-mcp:8765`
  - Start with: `docker compose up --build cfd-mcp`

- **Real Gmsh + SU2 service**
  - Host URL: `http://localhost:8766`
  - Docker/OpenWebUI network URL: `http://cfd-mcp-su2:8765`
  - Start standalone with: `docker compose -f docker-compose.su2.yaml up --build`
  - Or start the profiled service with: `docker compose --profile su2 up --build cfd-mcp-su2`

In OpenWebUI, create two MCP connections if both services are available:

- `CFD NeuralFoil` -> `http://cfd-mcp:8765`
- `CFD SU2` -> `http://cfd-mcp-su2:8765`

## Tool Workflow

Always call tools in this order unless the user already provides an existing file or job id:

1. `generate_airfoil_geometry`
2. `generate_2d_mesh`
3. `run_cfd_solver`
4. `check_solver_results`
5. `visualize_cfd_results`

Use returned paths and ids verbatim. Do not invent paths. If a tool returns `status: "error"`, stop the workflow, report the message, and mention any returned log paths.

## Fast NeuralFoil Workflow

Use this for quick aerodynamic estimates and polar sweeps.

```python
generate_airfoil_geometry(
    naca_code="0012",
    chord_length=1.0,
    n_points_per_side=180,
    normalize_geometry=True,
)

generate_2d_mesh(
    geometry_file="<file_path from generate_airfoil_geometry>",
    mesh_format="placeholder",
    mesh_density="medium",
)

run_cfd_solver(
    mesh_file="<mesh_file from generate_2d_mesh>",
    solver_backend="neuralfoil",
    velocity=30.0,
    angle_of_attack=5.0,
)
```

NeuralFoil visualizations support:

- `summary`
- `cp`
- `polar`
- `drag_polar`
- `dashboard`

For NeuralFoil `polar`, `drag_polar`, and `dashboard`, set `alpha_min`, `alpha_max`, and `alpha_points` if the user asks for a sweep range.

## Gmsh + SU2 Workflow

Use this for real mesh generation, `SU2_CFD` solving, and SU2 contour plots. This requires the SU2/Gmsh endpoint, not the lightweight NeuralFoil endpoint.

```python
generate_airfoil_geometry(
    naca_code="0012",
    chord_length=1.0,
    n_points_per_side=180,
    normalize_geometry=True,
)

generate_2d_mesh(
    geometry_file="<file_path from generate_airfoil_geometry>",
    mesh_format="su2",
    mesh_density="coarse",
    domain_size=8.0,
    wake_length=10.0,
    surface_points=80,
    boundary_layer_layers=0,
    gmsh_timeout_seconds=120,
)

run_cfd_solver(
    mesh_file="<mesh_file from generate_2d_mesh>",
    solver_backend="su2",
    turbulence_model="EULER",
    velocity=30.0,
    angle_of_attack=5.0,
    max_iterations=100,
    su2_timeout_seconds=900,
)
```

For boundary-layer meshes, either pass `first_cell_height` directly or pass both `target_y_plus` and `reference_reynolds_number`.

```python
generate_2d_mesh(
    geometry_file="<file_path>",
    mesh_format="su2",
    boundary_layer_layers=5,
    target_y_plus=1.0,
    reference_reynolds_number=2_000_000,
)
```

SU2 visualizations support:

- `summary`
- `cp`
- `mach`
- `field` (Mach contour alias)
- `pressure`
- `dashboard`

SU2 does not support `polar` or `drag_polar` yet because those require running multiple SU2 cases.

## Result Handling

After `run_cfd_solver`, preserve:

- `job_id`
- `working_dir`
- `su2_config_file`, `su2_volume_file`, and `su2_surface_file` for SU2 jobs
- `cl`, `cd`, `cm`, `reynolds`, and `mach`

Call:

```python
check_solver_results(job_id="<job_id>")
visualize_cfd_results(job_id="<job_id>", plot_kind="dashboard")
```

For SU2 final figures, prefer `dashboard` first, then offer `cp`, `mach`, and `pressure` as separate plots.

## Guardrails

- Do not pass a placeholder `.msh` mesh to `solver_backend="su2"`.
- Do not request `mesh_format="su2"` from the lightweight NeuralFoil container unless Gmsh is installed there.
- Treat low-iteration SU2 smoke-test results as integration checks, not trustworthy CFD.
- For credible SU2 results, increase `max_iterations`, review convergence, and use mesh-quality judgment before presenting values as final engineering data.
- If OpenWebUI is in Docker, use service DNS names (`cfd-mcp` or `cfd-mcp-su2`), not `localhost`.
