from __future__ import annotations

from cfd_server.models.visualization import VisualizeCfdResultsPayload
from cfd_server.models.workflow import (
    AirfoilGeometryPayload,
    AirfoilWorkflowPayload,
    MeshGenerationPayload,
    SolverRunPayload,
)


class GenerateAirfoilGeometryRequest(AirfoilGeometryPayload):
    pass


class Generate2DMeshRequest(MeshGenerationPayload):
    pass


class RunCfdSolverRequest(SolverRunPayload):
    pass


class RunAirfoilWorkflowRequest(AirfoilWorkflowPayload):
    pass


class VisualizeCfdResultsRequest(VisualizeCfdResultsPayload):
    pass
