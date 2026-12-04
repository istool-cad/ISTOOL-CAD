"""Measure planar closed rectangular openings in the four verified example STEP files."""
import argparse
import hashlib
import json
from pathlib import Path

import cadquery as cq


def inspect(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    bodies = cq.importers.importStep(str(path)).solids().vals()
    examples = {}
    for number, body in enumerate(bodies, 1):
        bbox = body.BoundingBox()
        dims = [bbox.xlen, bbox.ylen, bbox.zlen]
        profile = sorted(round(d, 3) for d in dims)[:2]
        if max(dims) < 3*max(profile) or max(profile)>80:
            continue
        for face in body.Faces():
            if face.geomType() != "PLANE":
                continue
            normal = face.normalAt().toTuple()
            axis = max(range(3),key=lambda i: abs(normal[i]))
            if abs(normal[axis])<0.999:
                continue
            for wire in face.innerWires():
                if len(wire.Edges()) != 4 or any(e.geomType() != "LINE" for e in wire.Edges()):
                    continue
                b = wire.BoundingBox()
                opening = sorted(round(d,3) for d in (b.xlen,b.ylen,b.zlen))[1:]
                key = (*profile,*opening)
                if key not in examples:
                    examples[key] = {"solid_ordinal":number, "profile_bbox_mm":profile,
                                     "opening_bbox_mm":opening, "axis":"XYZ"[axis],
                                     "opening_xyz_mm":[round(v,3) for v in b.center.toTuple()],
                                     "occurrences":0}
                examples[key]["occurrences"] += 1
    return {"sha256":digest, "solid_count":len(bodies), "rectangular_openings":list(examples.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference_directory",type=Path)
    parser.add_argument("output_file",type=Path)
    args = parser.parse_args()
    files = sorted(args.reference_directory.glob("*.step"))
    assert len(files)==4
    args.output_file.write_text(json.dumps([inspect(path) for path in files],indent=2)+"\n")
