"""Inventory vertical top interfaces, measuring which solids cover the tube bore."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import cadquery as cq

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_dfm import limits


def section(shape,z):
    return shape.intersect(cq.Face.makePlane(basePnt=(0,0,z),dir=(0,0,1)))


def vertical(b):
    x,y,z=(b[i+3]-b[i] for i in range(3))
    return 8 <= min(x,y) <= max(x,y) <= 130 and z >= 2.5*max(x,y)


def inspect(path):
    with path.open("rb") as stream:
        digest=hashlib.file_digest(stream,"sha256").hexdigest()
    solids=cq.importers.importStep(str(path)).solids().vals()
    bounds=[limits(s) for s in solids]
    records=[]
    for i,(solid,b) in enumerate(zip(solids,bounds)):
        if not vertical(b):
            continue
        z=b[5]
        below=section(solid,z-0.25)
        holes=[cq.Face.makeFromWires(w) for f in below.Faces() for w in f.innerWires()]
        deeper=[]
        if not holes:
            deeper=[cq.Face.makeFromWires(w) for f in section(solid,z-4).Faces() for w in f.innerWires()]
        records.append({"upright":i+1,"top_xyz_bounds_mm":b,"interfaces":[]})
        row=records[-1]
        if not (holes or deeper):
            row["kind"]="no closed interior contour at surveyed heights; section unresolved"
            continue
        hole=max(holes or deeper,key=lambda s:s.Area())
        actual=hole.translate((0,0,0.25 if holes else 4))
        opening=actual.Area()
        if not holes:
            coverage=actual.intersect(section(solid,z)).Area()
            row["same_body_percent"]=round(100*coverage/opening,3)
        row["interior_mm2"]=round(opening,4)
        candidates=[]
        patches=[]
        for j,(mate,m) in enumerate(zip(solids,bounds)):
            if i==j or not m[2]-0.02 <= z <= m[5]+0.02:
                continue
            if any(min(b[i+3],m[i+3])-max(b[i],m[i]) < -0.02 for i in (0,1)):
                continue
            footprint=section(mate,z)
            coverage=actual.intersect(footprint)
            area=coverage.Area()
            if footprint.Edges():
                lx,ly,lz=(m[k+3]-m[k] for k in range(3))
                kind="horizontal member" if max(lx,ly)>2*max(min(lx,ly),lz) else "short body or upright"
                candidates.append({"mate":j+1,"kind":kind,"area":area,
                                   "contact_percent":round(100*area/opening,3),"bounds_mm":m})
                if area>0.001:
                    row["interfaces"].append(candidates[-1])
                    patches.append(coverage)
        row["lateral_candidates"]=[c for c in candidates if c["area"]<0.001]
        if patches:
            merged=patches[0].fuse(*patches[1:]) if len(patches)>1 else patches[0]
            row["combined_cover_percent"]=round(100*merged.Area()/opening,3)
        else:
            row["combined_cover_percent"]=0.0
        row["kind"]="upright top with measured bore"
    return {"sha256":digest,"solids":len(solids),"surveyed_vertical_bodies":len(records),"tops":records}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    data=[]
    for path in sorted(args.references.glob("*.step")):
        item=inspect(path)
        print(item["sha256"][:8],item["surveyed_vertical_bodies"],flush=True)
        data.append(item)
    assert len(data)==4
    args.output.write_text(json.dumps(data,indent=2)+"\n")
