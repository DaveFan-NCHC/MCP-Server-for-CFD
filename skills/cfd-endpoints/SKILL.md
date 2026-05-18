---
name: cfd-endpoints
description: use the cfd-server HTTP API correctly when running CFD airfoil analysis. Trigger this skill when an agent needs to run an airfoil CFD workflow, submit or poll solver jobs, create CFD visualizations, or preview/download CFD artifacts. Prefer the atomic airfoil workflow unless the user explicitly asks for manual geometry, mesh, or solver control.
---

# CFD Server

API base URL:

```text
http://cfd-server:8765
````

If unreachable, ask the user to verify the CFD server URL.

## Hard Rules

* Reuse exact IDs returned by API responses.
* Do not invent `geometry_id`, `mesh_id`, `job_id`, `artifact_id`, filenames, or server paths.
* Only create visualizations after solver status is `converged`.
* If solver status is `failed`, stop and report the failure.
* If status is `submitted` or `running`, poll results until `converged` or `failed`.

## Preferred Workflow

Use the atomic endpoint for normal airfoil CFD runs:

```text
POST /api/workflow/airfoil
```

Example:

```json
{
  "naca_code": "0012",
  "velocity": 30.0,
  "angle_of_attack": 5.0,
  "solver_backend": "neuralfoil"
}
```

Read the returned `status` and `job_id`.

If needed, poll:

```text
GET /api/solver/results/{job_id}
```

After convergence, create a visualization:

```text
POST /api/visualizations
```

with the returned `job_id`.

## Manual Workflow

Use only when the user asks for direct control over geometry, mesh, or solver settings.

Call in order:

```text
POST /api/geometry/airfoil
POST /api/meshes/2d
POST /api/solver/run
```

Pass each returned ID into the next step:

```text
geometry_id → mesh_id → job_id
```

Then poll and visualize using the same rules as the preferred workflow.

## Solver Notes

* `solver_backend="neuralfoil"` usually converges synchronously and works with `mesh_format="placeholder"`.
* `solver_backend="su2"` requires `mesh_format="su2"`, runs asynchronously, and must be polled.
* SU2 does not support `polar` or `drag_polar`.
* NeuralFoil does not support `field`, `mach`, or `pressure`.

## Visualization

Endpoint:

```text
POST /api/visualizations
```

Required:

```json
{
  "job_id": "<returned job_id>"
}
```

Allowed `plot_kind` values:

```text
summary, cp, polar, drag_polar, mesh, dashboard, field, mach, pressure
```

The endpoint returns metadata only. Use `artifact.artifact_id` for display or download.

## Artifacts

Preview:

```text
/artifacts/{artifact_id}
```

Download:

```text
/artifacts/{artifact_id}/download
```

For OpenWebUI/default, display inline as:

```md
![image](http://localhost:8765/artifacts/{artifact_id})
```

Replace `localhost` if the user's browser needs a different reachable host.

Use `/download` only when the user asks for a downloadable file or direct browser preview is unavailable.
