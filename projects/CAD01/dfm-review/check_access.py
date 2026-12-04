"""Measure obvious obstructions in a nominal straight tool approach envelope."""
import argparse
import csv
import json
from pathlib import Path

import cadquery as cq
from build_dfm import leaf_shapes, limits, intersects_box, solid_bounds, VOLUME_EPS, write_csv


def check(output):
    parts = leaf_shapes(cq.Assembly.importStep(str(output/"CAD01_FULL_DFM_REVIEW.step")))
    bounds = {key:limits(shape) for key,shape in parts.items() if not key.startswith("Panels/")}
    with (output/"slot_map.csv").open() as stream:
        slots = list(csv.DictReader(stream))
    rows = []
    for row in slots:
        part, keyed = row["receiver"], row["keyed_part"]
        axis = "XY".index(row["normal_axis"])
        other = 1-axis
        plane = float(row["plane_mm"])
        b = bounds[part]
        # Include the exterior ends of through joints; inward faces of rung sockets
        # are intentionally evaluated as weld access with the fitted rung in place.
        if "/SupportShelf" in keyed and abs(plane-(b[1] if b[1]<275 else b[4]))>1e-5:
            continue
        if "/insert_" in keyed and abs(plane-b[0])>1e-5:
            continue
        sign = -1 if abs(plane-b[axis])<1e-5 else 1
        depth = 20
        margin = 4
        center = float(row["other_axis_center_mm"])
        z = float(row["z0_mm"])
        width = float(row["width_mm"])
        height = float(row["height_mm"])
        b0, b1 = [0,0,z-margin], [0,0,z+height+margin]
        b0[axis],b1[axis] = sorted((plane,plane+sign*depth))
        b0[other],b1[other] = center-width/2-margin,center+width/2+margin
        env = solid_bounds((*b0,*b1))
        hits = [key for key,bb in bounds.items() if key not in (part,keyed)
                and intersects_box((*b0,*b1),bb) and env.intersect(parts[key]).Volume()>VOLUME_EPS]
        rows.append([part,keyed,row["normal_axis"],plane,depth,margin," | ".join(hits)])
    write_csv(output/"weld_access_screen.csv",["receiver","keyed_part","normal_axis","plane_mm",
              "screen_depth_mm","perimeter_margin_mm","obstructing_assembled_parts"],rows)
    summary = {"approaches_screened":len(rows),"obstructed":sum(bool(r[-1]) for r in rows),
               "status":"nominal obstruction screen only; equipment envelope and work angles not qualified"}
    (output/"access_checks.json").write_text(json.dumps(summary,indent=2)+"\n")
    print(summary)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    check(parser.parse_args().output)
