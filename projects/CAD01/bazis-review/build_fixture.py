"""Extract a minimal, byte-identified CAD01 exchange fixture for a BAZIS import test."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

import cadquery as cq
import ezdxf
from ezdxf import units

SOURCE_SHA = "59c4c5af93d76fc166048016bf82844db2c98e6a8dedea121d772f0e1b8081bd"
REPRESENTATIVES = {"group_0": "Z", "group_38": "Y", "group_49": "X"}
EPS = 1e-5


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def xyz_bounds(shape):
    b = shape.BoundingBox()
    return (b.xmin,b.ymin,b.zmin,b.xmax,b.ymax,b.zmax)


def read_assembly(path):
    root = cq.Assembly.importStep(str(path))
    group = next(group for group in root.children if group.name == "Panels")
    return {node.name: node.obj.moved(group.loc * node.loc) for node in group.children}


def dimensions(shape):
    b = xyz_bounds(shape)
    return [round(b[i+3]-b[i], 6) for i in range(3)]


def write_dxf(path, width, height):
    doc = ezdxf.new("R2010", units=units.MM)
    points = [(0,0),(width,0),(width,height),(0,height)]
    doc.modelspace().add_lwpolyline(points, close=True)
    doc.saveas(path)
    restored = ezdxf.readfile(path)
    (polyline,) = restored.modelspace().query("LWPOLYLINE")
    assert restored.units == units.MM and not restored.audit().has_errors
    assert polyline.closed and set(polyline.get_points("xy")) == set(points)


def build(source, output):
    if digest(source) != SOURCE_SHA:
        raise ValueError(f"Unexpected CAD01 source SHA-256: {source}")
    output.mkdir(parents=True, exist_ok=True)
    panels = read_assembly(source)
    assert len(panels) == 54
    assembly = cq.Assembly(name="CAD01_BAZIS_REVIEW")
    group = cq.Assembly(name="Panels")
    expected = []
    with (output/"panel_inventory.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["source_id","x_mm","y_mm","z_mm","thickness_axis","thickness_mm","fixture"])
        for name,shape in sorted(panels.items(), key=lambda row: int(row[0].split("_")[1])):
            dims = dimensions(shape)
            normal = min(range(3), key=dims.__getitem__)
            writer.writerow([name,*dims,"XYZ"[normal],dims[normal],name in REPRESENTATIVES])
            if name not in REPRESENTATIVES:
                continue
            assert len(shape.Solids())==1 and shape.isValid()
            assert "XYZ"[normal] == REPRESENTATIVES[name] and dims[normal] == 16
            # A true rectangular block only; this deliberately excludes any panel with cuts.
            assert len(shape.Faces())==6 and all(f.geomType()=="PLANE" for f in shape.Faces())
            assert abs(shape.Volume()-math.prod(dims))<0.001
            uv=[i for i in range(3) if i!=normal]
            dxf=f"{name}_outline_mm.dxf"
            write_dxf(output/dxf, *(dims[i] for i in uv))
            group.add(shape, name=name)
            expected.append({"id":name,"world_bounds_mm":[round(v,5) for v in xyz_bounds(shape)],
                             "dimensions_xyz_mm":dims,"dxf":dxf,"dxf_axes":"".join("XYZ"[i] for i in uv),
                             "dxf_size_mm":[dims[i] for i in uv], "thickness_mm":16})
    assembly.add(group)
    step=output/"CAD01_panels_smoke_REVIEW.step"
    assembly.export(str(step), exportType="STEP")
    restored=read_assembly(step)
    assert restored.keys()==REPRESENTATIVES.keys()
    for name in restored:
        assert restored[name].isValid() and len(restored[name].Solids())==1
        assert dimensions(restored[name])==dimensions(panels[name])
        assert all(abs(a-b)<EPS for a,b in zip(xyz_bounds(restored[name]),xyz_bounds(panels[name])))
        assert abs(restored[name].Volume()-panels[name].Volume())<0.001
    (output/"expected.json").write_text(json.dumps({
        "source_sha256":SOURCE_SHA,"scope":"CAD01 REVIEW, import smoke test only","units":"mm",
        "source_panel_count":len(panels),"fixture_solid_count":len(restored),
        "cloud_checks":"STEP names and solids, positions, dimensions and volumes; DXF units and outlines",
        "bazis_import":"not tested","panels":expected},indent=2)+"\n")
    files=[step,output/"expected.json",output/"panel_inventory.csv",
           *(output/row["dxf"] for row in expected)]
    (output/"SHA256SUMS").write_text("".join(f"{digest(path)}  {path.name}\n" for path in files))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    build(args.source,args.output)
