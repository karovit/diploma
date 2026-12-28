"""Dimensionless shape tests and bounded smoothing for straight-sided triangles."""
from math import sqrt
from dataclasses import replace

import numpy as np

# Project targets for isotropic meshes. These thresholds say nothing about solution error.
TARGETS = dict(quality=.60, min_angle=25., max_angle=120., ratio=3.)
PASSES = 6


def _shape(p):
    """Coordinates (3 vertices, 2 axes, n cells), vertices in positive order."""
    a, b, c = p
    u, v = b-a, c-a
    twice = u[0]*v[1] - u[1]*v[0]
    squared = np.stack([(w*w).sum(axis=0) for w in (u, v, v-u)])
    total = squared.sum(axis=0)
    q = 2*sqrt(3)*twice/np.maximum(total, 1e-300)
    shortest, longest = squared.min(axis=0), squared.max(axis=0)
    ratio = np.sqrt(longest/np.maximum(shortest, 1e-300))
    low = np.degrees(np.arctan2(2*twice, total-2*shortest))
    high = np.degrees(np.arctan2(2*twice, total-2*longest))
    return twice, q, low, high, ratio


def _values(mesh):
    values = _shape(mesh.p[:, mesh.t].transpose(1, 0, 2))
    if not all(np.isfinite(v).all() for v in values) or not np.all(values[0] > 0):
        raise ValueError("Вырожденный или перевёрнутый треугольник")
    return values


def _bad(q, low, high, ratio):
    return ((q < TARGETS["quality"]) | (low < TARGETS["min_angle"])
            | (high > TARGETS["max_angle"]) | (ratio > TARGETS["ratio"]))


def mesh_metrics(mesh):
    twice, q, low, high, ratio = _values(mesh)
    bad = _bad(q, low, high, ratio)
    return dict(nodes=int(mesh.nvertices), triangles=int(mesh.nelements),
                area_mm2=float(twice.sum()/2), min_quality=float(q.min()), mean_quality=float(q.mean()),
                min_angle=float(low.min()), max_angle=float(high.max()), max_ratio=float(ratio.max()),
                failed=int(bad.sum()), passed=not bad.any(), targets=TARGETS.copy())


def quality_map(mesh):
    _, q, low, high, ratio = _values(mesh)
    return dict(quality=q.round(5).tolist(), bad=np.flatnonzero(_bad(q, low, high, ratio)).tolist())


def _score(p):
    twice, q, low, high, ratio = _shape(p)
    # Penalise violations before optimising the worst shape in a vertex patch.
    return np.where(twice > 0, q - _bad(q, low, high, ratio).astype(float), -10.)


def improve(mesh):
    """One mesh, at most six local passes. Freeze all contour nodes and topology."""
    _values(mesh)
    xy, cells = mesh.p.copy(), mesh.t
    free = np.ones(mesh.nvertices, dtype=bool)
    free[mesh.boundary_nodes()] = False
    if not free.any():
        return mesh
    adj = np.hstack((mesh.facets, mesh.facets[::-1]))
    degree = np.bincount(adj[0])
    for _ in range(PASSES):
        # Damped neighbour centroid, evaluated separately for each possible moving corner.
        mean = np.array([np.bincount(adj[0], axis[adj[1]])/degree for axis in xy])
        proposal = .15*xy + .85*mean
        p = xy[:, cells].transpose(1, 0, 2)
        current = _score(p)
        before, after = np.full(mesh.nvertices, np.inf), np.full(mesh.nvertices, np.inf)
        invalid = ~free
        for j, ids in enumerate(cells):
            candidate = p.copy()
            candidate[j] = proposal[:, ids]
            scores = _score(candidate)
            np.minimum.at(before, ids, current)
            np.minimum.at(after, ids, scores)
            # Never make a passing cell fail, even if its neighbour improves.
            invalid[ids[(scores < 0) & (current >= 0)]] = True
        gain = after-before
        allowed = ~invalid & (gain > 1e-7)
        if not allowed.any():
            break
        # No two accepted moves share a triangle, so the checked gains are simultaneous.
        priority = np.where(allowed, gain + np.arange(len(gain))*1e-16, 0.)
        move = allowed.copy()
        move[adj[0, priority[adj[0]] <= priority[adj[1]]]] = False
        xy[:, move] = proposal[:, move]
    result = replace(mesh, doflocs=xy, sort_t=False)
    original, updated = mesh_metrics(mesh), mesh_metrics(result)
    if (updated["failed"] > original["failed"] or
            (updated["failed"] == original["failed"] and updated["min_quality"] < original["min_quality"])):
        return mesh
    return result
