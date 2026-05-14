---
name: cfd-mcp-endpoints
description: Use the current `mcp-server-for-cfd` MCP tools and artifact download endpoint correctly. Trigger this skill when an agent needs to run CFD analysis in this repo, choose between the step-by-step tools and `run_airfoil_workflow`, call `visualize_cfd_results`, consume artifact metadata, or download visualization files without guessing `job_id`, `geometry_file`, `mesh_file`, or response shapes.
---

# CFD MCP Endpoints

Use the exact ids and file paths returned by earlier tools. Do not invent filenames. The server keeps intermediate files under `jobs/` and expects later calls to reuse returned values exactly.

Prefer `run_airfoil_workflow` for end-to-end runs. Use the step-by-step tools only when the user explicitly wants control over geometry, mesh, or solver settings.

## Startup

- `uv run python -m cfd_server` starts the server in `streamable-http` mode.
- `uv run python -m cfd_server stdio` starts the server in `stdio` mode.
- The artifact download endpoint `GET /artifacts/{artifact_id}` is only useful when the server is running over HTTP.

## Tool Order

Use one of these flows:

1. Atomic workflow:
   - `run_airfoil_workflow`
   - `visualize_cfd_results`
   - optional HTTP `GET /artifacts/{artifact_id}`

2. Manual workflow:
   - `generate_airfoil_geometry`
   - `generate_2d_mesh`
   - `run_cfd_solver`
   - `check_solver_results`
   - `visualize_cfd_results`
   - optional HTTP `GET /artifacts/{artifact_id}`

## Tool Contracts

### `generate_airfoil_geometry`

Inputs:
- `naca_code`
- optional `chord_length`
- optional `n_points_per_side`
- optional `normalize_geometry`

Success output includes:
- `status: "success"`
- `file_path`
- `naca_code`

Pass `file_path` directly into `generate_2d_mesh.geometry_file`.

### `generate_2d_mesh`

Inputs:
- required `geometry_file`
- mesh controls such as `mesh_density`, `mesh_format`, `domain_size`

Important behavior:
- `mesh_format="placeholder"` is for NeuralFoil workflows
- `mesh_format="su2"` uses Gmsh and is required for real SU2 runs

Success output includes:
- `mesh_file`
- `mesh_image_file`
- `mesh_format`

Pass `mesh_file` directly into `run_cfd_solver.mesh_file`.

### `run_cfd_solver`

Inputs:
- required `mesh_file`
- required `velocity`
- required `angle_of_attack`
- optional `solver_backend`

Important behavior:
- `solver_backend="neuralfoil"` works with placeholder meshes
- `solver_backend="su2"` expects a real `.su2` mesh

Success output includes:
- `status: "converged"`
- `job_id`
- solver result fields such as `cl`, `cd`, `cm`

Pass `job_id` directly into `check_solver_results` or `visualize_cfd_results`.

### `check_solver_results`

Input:
- required `job_id`

Use it to re-read coefficients and solver status. Do not call it without an exact `job_id`.

### `visualize_cfd_results`

Input:
- required `job_id`
- optional `plot_kind`
- optional `image_format` in `png|jpeg`
- optional polar sweep controls `alpha_min`, `alpha_max`, `alpha_points`

Allowed `plot_kind` values:
- `summary`
- `cp`
- `polar`
- `drag_polar`
- `mesh`
- `dashboard`
- `field`
- `mach`
- `pressure`

Backend restrictions:
- SU2 jobs do not support `polar` or `drag_polar`
- NeuralFoil jobs do not support `field`, `mach`, or `pressure`

Success output shape:

```json
{
  "status": "success",
  "summary": "...",
  "artifact": {
    "artifact_id": "vis_xxx",
    "filename": "dashboard_vis_xxx.jpg",
    "mimeType": "image/jpeg",
    "download_url": "/artifacts/vis_xxx",
    "file_path": "/abs/path/to/jobs/job_xxx/artifacts/dashboard_vis_xxx.jpg",
    "size_bytes": 170868
  }
}
```

Important behavior:
- This tool is metadata-only. It does not return inline image bytes.
- `dashboard` returns one stitched image that already includes the mesh preview.
- `mesh` returns a standalone mesh preview artifact.
- `image_format` defaults to `jpeg`.

### `run_airfoil_workflow`

Use this when the user wants the whole sequence in one tool call.

Success output includes:
- `job_id`
- `geometry_file`
- `mesh_file`
- nested `geometry`, `mesh`, and `solver` payloads

After success, call `visualize_cfd_results` with the returned `job_id`.

## HTTP Download Endpoint

Use:

```text
GET /artifacts/{artifact_id}
```

Behavior:
- returns the binary image file with `Content-Type` and `Content-Disposition`
- should be consumed by the frontend or another non-LLM file transfer path
- use `artifact.download_url` from `visualize_cfd_results`

If only `stdio` transport is available, use `artifact.file_path` locally instead of `download_url`.

## Minimal Example

1. Call `run_airfoil_workflow`:

```json
{
  "naca_code": "0012",
  "velocity": 30.0,
  "angle_of_attack": 5.0,
  "solver_backend": "neuralfoil"
}
```

2. Read `job_id` from the success response.

3. Call `visualize_cfd_results`:

```json
{
  "job_id": "<returned job_id>",
  "plot_kind": "dashboard",
  "image_format": "jpeg"
}
```

4. Read `artifact.download_url` or `artifact.file_path`.

## Pitfalls

- Do not guess `geometry_file`, `mesh_file`, or `job_id`.
- Do not ask `visualize_cfd_results` for SU2 polar plots.
- Do not ask NeuralFoil jobs for `field`, `mach`, or `pressure`.
- Do not expect inline image data from `visualize_cfd_results`.
- Do not assume `/artifacts/{artifact_id}` is available when the server only runs in `stdio`.

## Validation

When modifying endpoint behavior in this repo, run:

```bash
uv run python -m compileall cfd_server tests
uv run --group dev pytest
```
