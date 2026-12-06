"""Apply the retention node to a verified project and produce complete REVIEW evidence."""
import argparse
import csv
from dataclasses import asdict
import hashlib
import itertools
import json
from pathlib import Path
import sys
import subprocess
import cadquery as cq
from OCP.BRepCheck import BRepCheck_Analyzer
from matplotlib import rcParams
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from retention_node import Retention, mount


def hash_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def report(source,out):
    sys.path.insert(0,str(source))
    from build_review import bounds, overlap, step_file, COLORS, csv_file
    from matplotlib.colors import to_rgb
    p=json.loads((source/"parameters.json").read_text())
    project=p["id"]
    step=source/f"{project}_REVIEW.step"
    expected=dict((right,left) for left,right in (row.split() for row in (source/"SHA256SUMS").read_text().splitlines()))
    assert hash_file(step)==expected[step.name]
    src=cq.Assembly.importStep(str(step))
    parts={f"{g.name}/{child.name}":child.obj.moved(g.loc*child.loc) for g in src.children for child in g.children}
    initial=dict(parts)
    spec=Retention()
    floor_key="Panels/CAB_FLOOR"
    floor=parts[floor_key]
    b=bounds(floor)
    z,t=b[2],b[5]-b[2]
    nodes=[]
    y=(b[1]+b[4])/2
    for side,direction in (("L",1),("R",-1)):
        seat=parts[f"Ledges/SEAT0_{side}"]
        limits=bounds(seat)
        seam=limits[3] if direction==1 else limits[0]
        assert limits[1] <= y-spec.lug_length/2 < y+spec.lug_length/2 <= limits[4]
        assert abs(limits[5]-z)<1e-5 and abs(limits[2]-(z-spec.lug_thickness))<1e-5
        floor,lug,screw,driver,node=mount(floor,seam,y,z,t,direction,spec)
        assert not any(overlap(driver,part)>0.001 for part in initial.values())
        node.update({"side":side,"seam_length_mm":spec.lug_length,
                     "screw_projection_below_lug_mm":spec.screw_length-t-spec.lug_thickness,
                     "driver_clear":True})
        nodes.append(node)
        parts[f"Retention/LUG_{side}"]=lug
        parts[f"Retention/SCREW_{side}"]=screw
    parts[floor_key]=floor
    assert len(parts)==len(initial)+4
    assert all(len(s.Solids())==1 and BRepCheck_Analyzer(s.wrapped).IsValid() for s in parts.values())
    assert all(overlap(a,b)<0.001 for a,b in itertools.combinations(parts.values(),2))
    before=bounds(cq.Compound.makeCompound(list(initial.values())))
    after=bounds(cq.Compound.makeCompound(list(parts.values())))
    assert all(abs(a-b)<1e-5 for a,b in zip(before,after))
    issues=[]
    clearance=(spec.clearance_diameter-spec.screw_diameter)/2
    for sign in (-1,1):
        for distance in (clearance-.01,clearance+.05,1):
            moved=floor.translate((0,sign*distance,0))
            volumes=[overlap(moved,parts[f"Retention/SCREW_{side}"]) for side in ("L","R")]
            if distance<clearance:
                assert max(volumes)<0.001
            else:
                assert min(volumes)>0.001
            issues.append({"delta_y_mm":sign*distance,"interference_mm3":[round(v,5) for v in volumes]})
    for side in ("L","R"):
        assert not overlap(parts[f"Retention/LUG_{side}"],initial[f"Ledges/SEAT0_{side}"])
    COLORS["Retention"]="#547183"
    export_step=out/f"{project}_RETENTION_REVIEW.step"
    step_file(export_step,parts)
    dae=out/f"{project}_RETENTION_REVIEW.dae"
    palette={key:" ".join(f"{c:.5g}" for c in (*to_rgb(color),1)) for key,color in COLORS.items()}
    mesh_checks=json.loads(subprocess.check_output([sys.executable,"-c",
        "import sys,json,cadquery as cq,export_dae as m; "
        "m.COLORS=json.loads(sys.argv[3]); "
        "parts=m.leaf_shapes(cq.Assembly.importStep(sys.argv[1])); "
        "from pathlib import Path; out=Path(sys.argv[2]); "
        "m.export(out,parts,assembly_name=out.stem); print(json.dumps(m.validate(out,parts)))",
        str(export_step.resolve()),str(dae.resolve()),json.dumps(palette)],
        cwd="/workspace/ISTOOL-CAD/projects/CAD01/dfm-review",text=True))
    data={"project":project,"status":"REVIEW","source_step_sha256":hash_file(step),"step_roundtrip":"PASS",
          "dae_check":mesh_checks,"parts":len(parts),
          "changed_existing_parts":[floor_key],"added_parts":[key for key in parts if key not in initial],
          "collision_pairs":0,"outer_envelope_mm":list(after),"parameters":asdict(spec),
          "nodes":nodes,"axial_shift_screen":issues,
          "pending":["fastener and steel strength","weld procedure","board edge and bearing strength",
                     "hinges, allowable loads, stability, electrical and procurement checks"],
          "note":"Geometric interference screen is not a strength or serviceability rating."}
    (out/"retention_checks.json").write_text(json.dumps(data,indent=2)+"\n")
    with (source/"parts.csv").open(encoding="utf-8-sig") as src:
        stock={f"{r['group']}/{r['part']}":r for r in csv.DictReader(src)}
    csv_file(out/"specification_retention_REVIEW.csv",["id","qty","material_or_part","bounds_mm","volume_mm3"],
             [[k,1,stock[k]["stock"] if k in stock else
               ("steel lug 30×30×3" if "/LUG_" in k else "M4×25 candidate"),
               [round(v,5) for v in bounds(s)],round(s.Volume(),5)] for k,s in parts.items()])
    rcParams["pdf.fonttype"]=42
    with PdfPages(out/"retention_REVIEW.pdf",metadata={"Title":f"{project} retention REVIEW"}) as pdf:
        fig=Figure(figsize=(297/25.4,210/25.4),layout="constrained")
        fig.get_layout_engine().set(rect=(0.02,0.22,0.96,0.75))
        fig.suptitle(f"{project} · ФИКСАЦИЯ ТУМБЫ · REVIEW",fontsize=15)
        plan,detail=fig.subplots(1,2)
        for k in (floor_key,"Retention/LUG_L","Retention/LUG_R"):
            s=parts[k]
            from matplotlib.patches import Rectangle,Circle
            x0,y0,_,x1,y1,_=bounds(s)
            plan.add_patch(Rectangle((x0,y0),x1-x0,y1-y0,fill=False,
                                      edgecolor="#af6230" if k==floor_key else "#345978"))
        for n in nodes:
            x,y=n["axis_mm"]
            plan.add_patch(Circle((x,y),spec.clearance_diameter/2,fill=False))
            plan.annotate(f"({x:g}; {y:g})",(x,y),xytext=(x+(95 if n["side"]=="L" else -170),y+60),
                          arrowprops={"arrowstyle":"->"})
        plan.set(xlim=(0,1000),ylim=(0,440),aspect="equal",title="План дна, оси крепления",
                 xlabel="X, мм",ylabel="Y, мм")
        x,y=nodes[0]["axis_mm"]
        plane=cq.Face.makePlane(basePnt=(x,y,z),dir=(0,1,0))
        for k,color in ((floor_key,"#af6230"),("Ledges/SEAT0_L","#212933"),
                        ("Retention/LUG_L","#345978"),("Retention/SCREW_L","#527d44")):
            for edge in parts[k].intersect(plane).Edges():
                points,_=edge.sample(2 if edge.geomType()=="LINE" else 15)
                detail.plot([v.x for v in points],[v.z for v in points],color=color)
        detail.set(xlim=(15,90),ylim=(13,56),aspect="equal",title="Сечение по оси, доступ из тумбы",
                   xlabel="X, мм",ylabel="Z, мм")
        fig.text(.08,.15,"Пластины 30×30×3, две шт. Кандидат крепежа M4×25. Дно: отверстия Ø4,5 мм.",fontsize=10)
        fig.text(.08,.105,"Сначала сварить пластины с полосами. Завести тумбу спереди. Закрепить изнутри.",fontsize=9)
        fig.text(.08,.06,"Резьбовое отверстие показано огибающей. Сверление под резьбу, шов и прочность согласовать.",fontsize=9)
        pdf.savefig(fig)
    print(project,data["parts"],nodes,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    report(args.source,args.output)
