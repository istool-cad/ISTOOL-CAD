"""Validate the RD01 offline REVIEW envelope for rectangular panels."""
import argparse
import json
import math
from pathlib import Path
import sys
from itertools import combinations

EPS = 1e-8
EDGES = {"X_MIN", "X_MAX", "Y_MIN", "Y_MAX"}


def require(condition, where, reason):
    if not condition:
        raise ValueError(f"{where}: {reason}")


def keys(value, fields, where):
    require(isinstance(value, dict) and value.keys() == set(fields), where,
            "expected exactly " + ", ".join(sorted(fields)))


def number(value, where):
    require(type(value) in (int, float) and math.isfinite(value), where, "finite number required")
    return value


def positive(value, where):
    require(number(value, where) > 0, where, "positive dimension required")
    return value


def nonempty(value, where):
    require(isinstance(value, str) and value.strip(), where, "non-empty string required")
    return value


def rows(value, where):
    require(isinstance(value, list), where, "array required")
    return value


def validate(payload):
    keys(payload, ("version", "units", "coordinate_system", "parts"), "$")
    require(type(payload["version"]) is int and payload["version"] == 1, "$.version", "expected 1")
    require(payload["units"] == "mm", "$.units", "expected mm")
    require(payload["coordinate_system"] == "part_local_xy", "$.coordinate_system", "part-local XY required")
    parts = rows(payload["parts"], "$.parts")
    require(bool(parts), "$.parts", "at least one part required")
    ids = set()
    edges_total = holes_total = 0
    for i, part in enumerate(parts):
        at = f"parts[{i}]"
        keys(part, ("id", "size_mm", "edges", "holes"), at)
        ident = nonempty(part["id"], at + ".id")
        require(ident not in ids, at + ".id", "duplicate ID")
        ids.add(ident)
        size = rows(part["size_mm"], at + ".size_mm")
        require(len(size) == 3, at + ".size_mm", "expected [X,Y,thickness]")
        x_size, y_size, thickness = [positive(n, f"{at}.size_mm[{j}]") for j, n in enumerate(size)]
        seen_edges = set()
        for j, edge in enumerate(rows(part["edges"], at + ".edges")):
            place = f"{at}.edges[{j}]"
            keys(edge, ("side", "material", "thickness_mm", "length_mm"), place)
            side = nonempty(edge["side"], place + ".side")
            require(side in EDGES and side not in seen_edges, place + ".side", "unknown or duplicate side")
            seen_edges.add(side)
            nonempty(edge["material"], place + ".material")
            positive(edge["thickness_mm"], place + ".thickness_mm")
            length = positive(edge["length_mm"], place + ".length_mm")
            nominal = y_size if side.startswith("X") else x_size
            require(abs(length - nominal) <= EPS, place + ".length_mm", "length does not match local side")
        holes = []
        for j, hole in enumerate(rows(part["holes"], at + ".holes")):
            place = f"{at}.holes[{j}]"
            keys(hole, ("face", "kind", "x_mm", "y_mm", "diameter_mm", "depth_mm"), place)
            face, kind = hole["face"], hole["kind"]
            require(face in ("TOP", "BOTTOM"), place + ".face", "expected TOP or BOTTOM")
            require(kind in ("BLIND", "THROUGH"), place + ".kind", "expected BLIND or THROUGH")
            x, y = [number(hole[f"{a}_mm"], place + f".{a}_mm") for a in "xy"]
            r = positive(hole["diameter_mm"], place + ".diameter_mm") / 2
            depth = positive(hole["depth_mm"], place + ".depth_mm")
            require(x - r > EPS and y - r > EPS and x + r < x_size - EPS and y + r < y_size - EPS,
                    place, "hole perimeter touches or crosses a panel edge")
            if kind == "THROUGH":
                require(abs(depth - thickness) <= EPS, place + ".depth_mm", "through depth must equal thickness")
                span = (0, thickness)
            else:
                require(depth < thickness - EPS, place + ".depth_mm", "blind depth must be below thickness")
                span = (thickness - depth, thickness) if face == "TOP" else (0, depth)
            holes.append((j, x, y, r, span))
        for (i1, x1, y1, r1, s1), (i2, x2, y2, r2, s2) in combinations(holes, 2):
            overlap_depth = min(s1[1], s2[1]) - max(s1[0], s2[0])
            require(overlap_depth <= EPS or math.hypot(x1-x2, y1-y2) >= r1+r2-EPS,
                    at, f"holes {i1} and {i2} overlap in material")
        edges_total += len(seen_edges)
        holes_total += len(holes)
    return {"status": "PASS", "parts": len(parts), "edges": edges_total, "holes": holes_total}


def unique_json(fields):
    result = {}
    for key, value in fields:
        require(key not in result, "json", f"duplicate member {key}")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    try:
        payload = json.loads(parser.parse_args().export.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_json)
        print(json.dumps(validate(payload), ensure_ascii=False))
    except (OSError, ValueError, OverflowError) as err:
        print(f"INVALID {err}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
