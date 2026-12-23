"""Neighbourhood graph of the DARC Ortsverbände (DOKs): two DOKs are neighbours when their
Voronoi cells (codeplug._dok_group_data(), clipped to Germany) share a border.

Owner: precomputed and kept ready in the program. `data/dok-neighbors.json` holds the
graph together with a digest of the DOK sites it was computed from; it is used while the
digest matches the bundled DARC-DOK.yaml, otherwise the graph is computed once per process
from the cells. Regenerate the file after editing DARC-DOK.yaml:

    python python/dok_neighbors.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import deque
from pathlib import Path
from typing import Any, Iterable

# Bundled at the bundle root like DARC-DOK.yaml (build_portable.py, ov_frequenzen.DEFAULT_PATH).
DEFAULT_PATH = Path(getattr(sys, "_MEIPASS", None) or (Path(__file__).resolve().parent.parent / "data")) / "dok-neighbors.json"

# Two cells must share at least this much border (degrees, ~10 m) - touching in one corner
# point is not a neighbourhood.
_MIN_SHARED_BORDER_DEG = 1e-4
# Tolerance for border segments the two cells computed independently (clipping).
_BORDER_TOLERANCE_DEG = 1e-5

_cache: dict[str, dict[str, tuple[str, ...]]] = {}


def sites_digest(ov_sites: Iterable[Any]) -> str:
    """What the graph depends on: every geocoded DOK site and whether it has an area of its
    own (codeplug.dok_cell_hosts()). OVs sharing a cell border on everything their host
    borders, and on each other."""
    sites = sorted(
        (site.dok, round(site.latitude, 6), round(site.longitude, 6), getattr(site, "territorial", True))
        for site in ov_sites if site.latitude is not None and site.longitude is not None
    )
    return hashlib.sha256(json.dumps(sites).encode("utf-8")).hexdigest()


def compute_graph(cell_by_dok: dict[str, list[tuple[float, float]] | None]) -> dict[str, tuple[str, ...]]:
    """DOK -> sorted neighbour DOKs. Empty without shapely (no neighbourhood then, the
    feature degrades to the DOK alone)."""
    try:
        from shapely.geometry import Polygon
        from shapely.strtree import STRtree
    except ImportError:
        return {}
    doks = [dok for dok, cell in cell_by_dok.items() if cell and len(cell) >= 3]
    polygons = [Polygon(cell_by_dok[dok] or []).buffer(0) for dok in doks]
    tree = STRtree(polygons)
    neighbours: dict[str, set[str]] = {dok: set() for dok in doks}
    for index, polygon in enumerate(polygons):
        for other in tree.query(polygon.buffer(_BORDER_TOLERANCE_DEG)):
            other = int(other)
            if other <= index:
                continue
            shared = polygon.boundary.intersection(polygons[other].buffer(_BORDER_TOLERANCE_DEG)).length
            if shared >= _MIN_SHARED_BORDER_DEG:
                neighbours[doks[index]].add(doks[other])
                neighbours[doks[other]].add(doks[index])
    # An island cell (clipped to Germany, so separated by water) borders nothing - its
    # nearest cell across the water is its neighbour.
    for index, dok in enumerate(doks):
        if not neighbours[dok] and len(doks) > 1:
            nearest = min((other for other in range(len(doks)) if other != index),
                          key=lambda other: polygons[index].distance(polygons[other]))
            neighbours[dok].add(doks[nearest])
            neighbours[doks[nearest]].add(dok)
    return {dok: tuple(sorted(found)) for dok, found in neighbours.items()}


def _load_file(digest: str, path: Path) -> dict[str, tuple[str, ...]] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("sites_digest") != digest:
        return None
    return {str(dok): tuple(str(n) for n in found) for dok, found in (data.get("neighbors") or {}).items()}


def graph(ov_sites: list[Any], cell_by_dok: dict[str, list[tuple[float, float]] | None] | None = None,
          path: Path = DEFAULT_PATH) -> dict[str, tuple[str, ...]]:
    """The neighbourhood graph for `ov_sites`: from the precomputed file when it matches,
    else computed (from `cell_by_dok` if the caller already has the cells) and kept for the
    rest of the process."""
    digest = sites_digest(ov_sites)
    if digest in _cache:
        return _cache[digest]
    result = _load_file(digest, path)
    if result is None:
        if cell_by_dok is None:
            import codeplug

            cell_by_dok = codeplug._dok_group_data([], list(ov_sites), [])[1]
        result = compute_graph(cell_by_dok)
    _cache[digest] = result
    return result


def neighbourhood(graph_: dict[str, tuple[str, ...]], dok: str, degree: int) -> dict[str, int]:
    """`dok` and every DOK at most `degree` steps away -> its distance (0 for `dok`)."""
    distances = {dok: 0}
    queue = deque([dok])
    while queue:
        current = queue.popleft()
        if distances[current] >= degree:
            continue
        for neighbour in graph_.get(current, ()):
            if neighbour not in distances:
                distances[neighbour] = distances[current] + 1
                queue.append(neighbour)
    return distances


def write_file(path: Path = DEFAULT_PATH) -> int:
    """Recomputes the graph from the bundled DARC-DOK.yaml and writes it; returns the DOK count."""
    import codeplug
    import ov_frequenzen

    ov_sites, _channels = ov_frequenzen.load()
    cell_by_dok = codeplug._dok_group_data([], ov_sites, [])[1]
    neighbours = compute_graph(cell_by_dok)
    path.write_text(json.dumps(
        {"sites_digest": sites_digest(ov_sites), "neighbors": {dok: list(found) for dok, found in sorted(neighbours.items())}},
        indent=0, sort_keys=True,
    ) + "\n", encoding="utf-8")
    return len(neighbours)


if __name__ == "__main__":
    print(f"{write_file()} DOKs written to {DEFAULT_PATH}")
