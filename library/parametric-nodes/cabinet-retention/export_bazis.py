"""Export a vendor-neutral BAZIS review fixture; DXF coordinates are millimeters."""
import argparse
import hashlib
import json
from pathlib import Path
import math

import cadquery as cq
import ezdxf
from ezdxf import units


def run(step, report, out):
    with step.open("rb") as stream:
        sha=hashlib.file_digest(stream,"sha256").hexdigest()
    data=json.loads(report.read_text())
    assembly=cq.Assembly.importStep(str(step))
    group=next(g for g in assembly.children if g.name=="Panels")
    panel=next(p for p in group.children if p.name=="CAB_FLOOR")
    floor=panel.obj.moved(group.loc*panel.loc)
    b=floor.BoundingBox()
    assert abs(b.zlen-18)<1e-5
    drills=[]
    for face in floor.Faces():
        if face.geomType()!="CYLINDER":
            continue
        cylinder=face._geomAdaptor().Cylinder()
        axis=cylinder.Axis().Direction()
        assert abs(abs(axis.Z())-1)<1e-6
        center=face.Center()
        diameter=2*cylinder.Radius()
        drills.append([center.x-b.xmin,center.y-b.ymin,diameter])
    expected=sorted([x["axis_mm"][0]-b.xmin,x["axis_mm"][1]-b.ymin,
                     data["parameters"]["clearance_diameter"]] for x in data["nodes"])
    assert len(drills)==len(expected)==2
    assert all(math.isclose(a,b,abs_tol=1e-5) for ra,rb in zip(sorted(drills),expected) for a,b in zip(ra,rb))
    dxf=ezdxf.new("R2010",units=units.MM)
    dxf.layers.new("BOARD_OUTLINE")
    dxf.layers.new("REVIEW_DRILL_AXES")
    msp=dxf.modelspace()
    corners=[(0,0),(b.xlen,0),(b.xlen,b.ylen),(0,b.ylen)]
    msp.add_lwpolyline(corners,close=True,dxfattribs={"layer":"BOARD_OUTLINE"})
    for x,y,d in expected:
        msp.add_circle((x,y),d/2,dxfattribs={"layer":"REVIEW_DRILL_AXES"})
    out.mkdir(parents=True,exist_ok=True)
    path=out/"cabinet_floor_BAZIS_REVIEW.dxf"
    dxf.saveas(path)
    restored=ezdxf.readfile(path)
    (profile,)=restored.modelspace().query("LWPOLYLINE")
    assert restored.units==units.MM and profile.closed and not restored.audit().has_errors
    assert set(profile.get_points("xy"))==set(corners)
    assert sorted([c.dxf.center.x,c.dxf.center.y,2*c.dxf.radius] for c in restored.modelspace().query("CIRCLE"))==expected
    (out/"cabinet_retention_node.json").write_text(json.dumps({
        "schema_version":1,"node":"cabinet_retention","project":data["project"],"status":"REVIEW",
        "source_step_sha256":sha,"units":"mm","coordinate_system":"XY from front-left of cabinet floor, +Z up",
        "board":{"source_id":"Panels/CAB_FLOOR","size_mm":[b.xlen,b.ylen,b.zlen],
                 "through_holes_xy_diameter_mm":expected},
        "assembly_axes_xy_mm":[n["axis_mm"] for n in data["nodes"]],
        "parameters":data["parameters"],"checked":"two actual STEP bores, DXF units, contour and circles",
        "native_bazis_import":"not tested",
        "manufacturing":"requires native import acceptance, fixing and load qualification"
    },indent=2)+"\n")
    print(data["project"],b.xlen,b.ylen,expected)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step",type=Path)
    parser.add_argument("report",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    run(args.step,args.report,args.output)
