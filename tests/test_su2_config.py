from __future__ import annotations

from cfd_server.solvers.su2 import SU2Settings, build_su2_config


def test_low_mach_preconditioning_can_be_enabled() -> None:
    cfg = build_su2_config(
        mesh_filename="mesh.su2",
        mach=0.05,
        angle_of_attack=2.0,
        reynolds=1_000_000.0,
        chord_length=1.0,
        max_iterations=50,
        settings=SU2Settings(low_mach_prec=True),
    )

    assert "LOW_MACH_PREC= YES\n" in cfg


def test_low_mach_preconditioning_defaults_to_disabled() -> None:
    cfg = build_su2_config(
        mesh_filename="mesh.su2",
        mach=0.2,
        angle_of_attack=0.0,
        reynolds=1_000_000.0,
        chord_length=1.0,
        max_iterations=50,
        settings=SU2Settings(),
    )

    assert "LOW_MACH_PREC= NO\n" in cfg
