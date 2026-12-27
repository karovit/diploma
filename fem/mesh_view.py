"""Geometry-only preview. Run Gmsh on the main thread of its own process."""
import json
import sys

from .meshing import MeshSpec, generate_mesh, mesh_metrics


def preview(spec: MeshSpec):
    mesh = generate_mesh(spec)
    return dict(metrics=mesh_metrics(mesh), xy=mesh.p.T.ravel().tolist(),
                tri=mesh.t.T.ravel().tolist())


if __name__ == "__main__":
    spec = MeshSpec.model_validate_json(sys.stdin.buffer.read())
    print(json.dumps(preview(spec), allow_nan=False, separators=(",", ":")))
