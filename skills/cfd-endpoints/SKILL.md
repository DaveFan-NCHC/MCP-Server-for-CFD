---
name: cfd-endpoints
description: Use the current `cfd-server` HTTP endpoints and artifact preview/download flow correctly. Trigger this skill when an agent needs to run CFD analysis.
---

# CFD HTTP Endpoints

Use the exact ids returned by earlier API responses. Do not invent filenames or server paths. The server keeps intermediate files internally and expects later calls to reuse returned ids exactly.

Prefer `POST /api/workflow/airfoil` (`run_airfoil_workflow`) for end-to-end runs. Use the step-by-step endpoints only when the user explicitly wants control over geometry, mesh, or solver settings.

Agent API base URL: `http://cfd-server:8765`
If failing, ask the user to check real URL in your environment.

Browser artifact base URL:
- OpenClaw/default: use the artifact preview/download flow available in the environment.
- OpenWebUI: use a browser-reachable HTTP URL, usually `http://localhost:8765` when OpenWebUI and the user browser are on the same machine. If OpenWebUI is remote or containerized, replace `localhost` with the host name that the user's browser can reach.

## Endpoint Order

Use one of these flows:

1. Atomic workflow:
   - `POST /api/workflow/airfoil`
   - if `status` is `submitted` or `running`, poll `GET /api/solver/results/{job_id}` until `status` is `converged` or `failed`; stop and report the error if it fails
   - `POST /api/visualizations`
   - HTTP `GET /artifacts/{artifact_id}` to preview the image inline
   - HTTP `GET /artifacts/{artifact_id}/download` when the user needs a downloaded file

2. Manual workflow:
   - `POST /api/geometry/airfoil`
   - `POST /api/meshes/2d`
   - `POST /api/solver/run`
   - if `status` is `submitted` or `running`, poll `GET /api/solver/results/{job_id}` until `status` is `converged` or `failed`; stop and report the error if it fails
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
- `geometry_id`
- `naca_code`

Pass `geometry_id` directly into `/api/meshes/2d.geometry_id`.

### `POST /api/meshes/2d`

Inputs:
- required `geometry_id`
- mesh controls such as `mesh_density`, `mesh_format`, `domain_size`

Important behavior:
- `mesh_format="placeholder"` is for NeuralFoil workflows
- `mesh_format="su2"` uses Gmsh and is required for real SU2 runs

Success output includes:
- `mesh_id`
- `has_mesh_preview`
- `mesh_format`

Pass `mesh_id` directly into `POST /api/solver/run`.

### `POST /api/solver/run`

Inputs:
- required `mesh_id`
- required `velocity`
- required `angle_of_attack`
- optional `solver_backend`

Important behavior:
- `solver_backend="neuralfoil"` works with placeholder meshes and returns coefficients synchronously
- `solver_backend="su2"` expects a real `.su2` mesh and submits a background job asynchronously

Success output includes:
- `job_id`
- `status`
- NeuralFoil: `status: "converged"` plus solver result fields such as `cl`, `cd`, `cm`
- SU2: `status: "submitted"` and no final coefficients yet

For SU2, pass `job_id` into `GET /api/solver/results/{job_id}` and poll until the job is complete. Only pass a `job_id` into `POST /api/visualizations` after `status` is `converged`.

### `GET /api/solver/results/{job_id}`

Input:
- required `job_id`

Use it to re-read coefficients and solver status. Do not call it without an exact `job_id`.

Status behavior:
- `submitted`: SU2 job was accepted but the worker may not have started yet
- `running`: SU2 job is currently executing
- `converged`: coefficients are available and visualization is allowed
- `failed`: the solver did not complete successfully; report the failure instead of calling visualization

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
- `POST /api/visualizations` only works after the solver job has `status: "converged"`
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
- `status`
- `job_id`
- `geometry_id`
- `mesh_id`
- nested `geometry`, `mesh`, and `solver` payloads

Status behavior:
- NeuralFoil usually returns `status: "converged"` with coefficients in the nested `solver` payload
- SU2 returns `status: "submitted"` after generating geometry/mesh and submitting the background solver job

After `status: "converged"`, call `POST /api/visualizations` with the returned `job_id`. If the response is `submitted` or `running`, poll `GET /api/solver/results/{job_id}` first.

## HTTP Artifact Endpoints

Use the exact `artifact_id` returned by `POST /api/visualizations`; do not construct file names or guess paths.

Preview:

```text
GET /artifacts/{artifact_id}
```

Behavior:
- returns the binary image file with `Content-Disposition: inline`
- use `/artifacts/{artifact_id}` when the user wants to open or view the image in a browser

Download:

```text
GET /artifacts/{artifact_id}/download
```

Behavior:
- returns the binary image file with `Content-Disposition: attachment`
- use `/artifacts/{artifact_id}/download` when the user asks for a downloadable image file
- When the user asks for a visualization image file and cannot access the CFD server directly, download `/artifacts/{artifact_id}/download` first, then send the downloaded image file through an available file-transfer method in the environment.

## Platform Display Rules

Choose the display format based on the client platform. Keep API calls pointed at the agent API base URL, but make image links point at a URL the user's browser can reach.

### OpenWebUI/default

After `POST /api/visualizations`, render the image to the user as Markdown:

```md
![image](http://localhost:8765/artifacts/{artifact_id})
```

Important behavior:
- Use the exact returned `artifact_id`; do not use `filename`.
- Use `/artifacts/{artifact_id}` for inline display, not `/download`.
- Replace `localhost` when the user's browser cannot reach the CFD server on localhost.
- Keep the Markdown image URL absolute. Relative URLs such as `/artifacts/{artifact_id}` may resolve against the OpenWebUI origin instead of the CFD server.

### OpenClaw

After `POST /api/visualizations`, if the user needs a file, download:
```text
GET /artifacts/{artifact_id}/download
```
Then send the downloaded image file through an available file-transfer method in the environment (using absolute file paths, do not use relative paths or URLs).
```md
MEDIA: /path/to/downloaded/image.jpg
```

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

2. Read `status` and `job_id` from the response. If status is `submitted` or `running`, poll `GET /api/solver/results/{job_id}` until status is `converged` or `failed`.

3. After status is `converged`, call `POST /api/visualizations`:

```json
{
  "job_id": "<returned job_id>",
  "plot_kind": "dashboard",
  "image_format": "jpeg"
}
```

4. Display the visualization using the platform rule:
   - OpenClaw/default: provide or preview `/artifacts/{artifact_id}`; if the user needs a file, download `/artifacts/{artifact_id}/download` and send the downloaded image through an available file-transfer method.
   - OpenWebUI: return `![image](http://localhost:8765/artifacts/{artifact_id})`, replacing `localhost` when needed with a browser-reachable host.

## Pitfalls

- Do not guess `geometry_id`, `mesh_id`, `artifact_id`, or `job_id`.
- Do not call visualization for a job whose status is `submitted`, `running`, or `failed`.
- Do not treat an SU2 `submitted` response as final CFD results; poll `GET /api/solver/results/{job_id}`.
- Do not ask `visualize_cfd_results` for SU2 polar plots.
- Do not ask NeuralFoil jobs for `field`, `mach`, or `pressure`.
- Do not expect inline image data from `POST /api/visualizations`.
- Do not use `/artifacts/{artifact_id}` for forced downloads; use `/artifacts/{artifact_id}/download`.
- Do not use the internal Docker host `cfd-server` in OpenWebUI Markdown unless the user's browser can resolve it.
