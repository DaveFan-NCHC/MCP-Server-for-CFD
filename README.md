# MCP Server for CFD

MCP server for airfoil CFD workflows. The default backend is a fast NeuralFoil
surrogate. A SU2 runtime image is also provided for Gmsh-generated real-mesh CFD
runs.

## Python Environment

Python 3.11+ is supported.

```bash
uv sync
uv run python test_client.py
```

## Docker Images

### Lightweight NeuralFoil Image

This image contains the MCP server and Python dependencies only.

```bash
docker build -t mcp-server-for-cfd:local .
docker run --rm -p 8765:8765 -v "$PWD/jobs:/app/jobs" mcp-server-for-cfd:local
```

### SU2 Image

This image uses conda-forge to install:

- `SU2_CFD`
- `gmsh`
- Python 3.11
- `uv`

```bash
docker build -f Dockerfile.su2 -t mcp-server-for-cfd:su2-local .
docker run --rm -p 8765:8765 -v "$PWD/jobs:/app/jobs" mcp-server-for-cfd:su2-local
```

Quick checks:

```bash
docker run --rm mcp-server-for-cfd:su2-local SU2_CFD --help
docker run --rm mcp-server-for-cfd:su2-local gmsh --version
```

## Docker Compose

Default lightweight server:

```bash
docker compose up --build cfd-mcp
```

Standalone SU2/Gmsh server on host port `8766`:

```bash
docker compose -f docker-compose.su2.yaml up --build
```

The standalone SU2 compose file does not require the OpenWebUI external network.
It builds from `Dockerfile.su2`, installs `SU2_CFD` and `gmsh`, and mounts
`./jobs` to `/app/jobs`.

The main compose file also includes an optional SU2 profile:

```bash
docker compose --profile su2 up --build cfd-mcp-su2
```

The main `docker-compose.yaml` joins the external `open-webui_default` network.
Create or start OpenWebUI first if that network does not exist.

## Backend Notes

`generate_airfoil_geometry` supports NACA 4-digit and AeroSandbox-supported
5-digit codes, for example `0012`, `2412`, and `23012`. NACA 6-series codes
such as `63-215` are rejected for now rather than approximated with unverified
geometry.

`solver_backend="neuralfoil"` is the default and does not consume mesh files.
Use `generate_2d_mesh(mesh_format="placeholder")` for this fast workflow.

For autonomous agents such as OpenWebUI agents, prefer the one-shot workflow tool
when possible. It runs geometry, mesh generation, and solver execution in one
server-side call, avoiding missing or stale intermediate file paths:

```python
run_airfoil_workflow(
    naca_code="0012",
    solver_backend="neuralfoil",
    velocity=30.0,
    angle_of_attack=5.0,
)
```

`solver_backend="su2"` requires:

- an environment with `SU2_CFD` on `PATH`;
- a real SU2 mesh file (`.su2`).

Use `generate_2d_mesh(mesh_format="su2")` in the SU2 Docker image to generate
an airfoil mesh with Gmsh. The generated mesh includes `airfoil` and `farfield`
markers and can be passed to `run_cfd_solver(..., solver_backend="su2")`.

Example tool parameters:

```python
run_airfoil_workflow(
    naca_code="0012",
    solver_backend="su2",
    mesh_format="su2",
    mesh_density="coarse",
    boundary_layer_layers=0,
    turbulence_model="EULER",
    velocity=30.0,
    angle_of_attack=5.0,
)

generate_2d_mesh(
    geometry_file="jobs/naca0012/geometry.dat",
    mesh_format="su2",
    mesh_density="coarse",
    domain_size=8.0,
    wake_length=10.0,
    surface_points=80,
    boundary_layer_layers=5,
    target_y_plus=1.0,
    reference_reynolds_number=2_000_000,
)

run_cfd_solver(
    mesh_file="jobs/naca0012/mesh_coarse.su2",
    solver_backend="su2",
    turbulence_model="EULER",
    velocity=30.0,
    angle_of_attack=5.0,
)

visualize_cfd_results(job_id="...", plot_kind="dashboard")
visualize_cfd_results(job_id="...", plot_kind="cp")
visualize_cfd_results(job_id="...", plot_kind="mach")
visualize_cfd_results(job_id="...", plot_kind="pressure")
```

SU2 visualizations read the solver's `surface_flow*.vtu` and `flow*.vtu`
outputs. Supported SU2 plot kinds are `summary`, `cp`, `mach`, `field`,
`pressure`, and `dashboard`. SU2 polar sweeps are not implemented yet.

The current Gmsh mesh generator creates a basic 2D unstructured external-flow
mesh. Boundary-layer controls are wired into the `.geo` generator, but RANS mesh
quality should still be reviewed before trusting production results.
