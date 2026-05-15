---
name: cfd-endpoints
description: Use the current `cfd-server` HTTP endpoints and artifact preview/download flow correctly. Trigger this skill when an agent needs to run CFD analysis.
---

# CFD HTTP Endpoints

Use the exact ids and file paths returned by earlier API responses. Do not invent filenames. The server keeps intermediate files under `jobs/` and expects later calls to reuse returned values exactly.

Prefer `POST /api/workflow/airfoil` (`run_airfoil_workflow`) for end-to-end runs. Use the step-by-step endpoints only when the user explicitly wants control over geometry, mesh, or solver settings.

Base URL: `http://cfd-server:8765`
If failing, ask the user to check real url in your environment.

## Endpoint Order

Use one of these flows:

1. Atomic workflow:
   - `POST /api/workflow/airfoil`
   - `POST /api/visualizations`
   - HTTP `GET /artifacts/{artifact_id}` to preview the image inline
   - HTTP `GET /artifacts/{artifact_id}/download` when the user needs a downloaded file

2. Manual workflow:
   - `POST /api/geometry/airfoil`
   - `POST /api/meshes/2d`
   - `POST /api/solver/run`
   - optional `GET /api/solver/results/{job_id}` to re-read coefficients or verify solver status
   - `POST /api/visualizations`
   - HTTP `GET /artifacts/{artifact_id}` to preview the image inline
   - HTTP `GET /artifacts/{artifact_id}/download` when the user needs a downloaded file

## Endpoint Contracts

### `POST /api/geometry/airfoil`

Inputs:
- `naca_code`
- optional `chord_length`
- optional `n_points_per_side`
- optional `normalize_geometry`

Success output includes:
- `status: "success"`
- `file_path`
- `naca_code`

Pass `file_path` directly into `/api/meshes/2d.geometry_file`.

### `POST /api/meshes/2d`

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

Pass `mesh_file` directly into `POST /api/solver/run`.

### `POST /api/solver/run`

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

Pass `job_id` directly into `GET /api/solver/results/{job_id}` or `POST /api/visualizations`.

### `GET /api/solver/results/{job_id}`

Input:
- required `job_id`

Use it to re-read coefficients and solver status. Do not call it without an exact `job_id`.

### `POST /api/visualizations`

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
    "preview_url": "/artifacts/vis_xxx",
    "download_url": "/artifacts/vis_xxx/download",
    "file_path": "/abs/path/to/jobs/job_xxx/artifacts/dashboard_vis_xxx.jpg",
    "size_bytes": 170868
  }
}
```

Important behavior:
- This endpoint is metadata-only. It does not return inline image bytes.
- `dashboard` returns one stitched image that already includes the mesh preview.
- `mesh` returns a standalone mesh preview artifact.
- `image_format` defaults to `jpeg`.

### `POST /api/workflow/airfoil`

Use this when the user wants the whole sequence in one API call.

Success output includes:
- `job_id`
- `geometry_file`
- `mesh_file`
- nested `geometry`, `mesh`, and `solver` payloads

After success, call `POST /api/visualizations` with the returned `job_id`.

## HTTP Artifact Endpoints

Use the artifact URLs returned by `POST /api/visualizations`; do not construct file names or guess paths.

Preview:

```text
GET /artifacts/{artifact_id}
```

Behavior:
- returns the binary image file with `Content-Disposition: inline`
- use `artifact.preview_url` when the user wants to open or view the image in a browser

Download:

```text
GET /artifacts/{artifact_id}/download
```

Behavior:
- returns the binary image file with `Content-Disposition: attachment`
- use `artifact.download_url` when the user asks for a downloadable image file
- When the user asks for a visualization image file and cannot access the CFD server directly, download `artifact.download_url` first, then send the downloaded image file through an available file-transfer method in the environment. Treat `artifact.file_path` as a server-side path, not a user-visible link.

## Minimal Example

1. Call `POST /api/workflow/airfoil`:

```json
{
  "naca_code": "0012",
  "velocity": 30.0,
  "angle_of_attack": 5.0,
  "solver_backend": "neuralfoil"
}
```

2. Read `job_id` from the success response.

3. Call `POST /api/visualizations`:

```json
{
  "job_id": "<returned job_id>",
  "plot_kind": "dashboard",
  "image_format": "jpeg"
}
```

4. If the user can access the CFD server and wants browser viewing, provide `artifact.preview_url`. If the user needs a file, download `artifact.download_url` and send the downloaded image through an available file-transfer method (Using absolute paths first). Treat `artifact.file_path` as a server-side path, not a user-visible link.

## Pitfalls

- Do not guess `geometry_file`, `mesh_file`, or `job_id`.
- Do not ask `visualize_cfd_results` for SU2 polar plots.
- Do not ask NeuralFoil jobs for `field`, `mach`, or `pressure`.
- Do not expect inline image data from `POST /api/visualizations`.
- Do not use `artifact.preview_url` for forced downloads; use `artifact.download_url`.
- Do not give `artifact.file_path` or `artifact.download_url` directly to the user unless they are working on the same filesystem as the server.
