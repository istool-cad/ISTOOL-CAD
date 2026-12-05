"""One integrated CAD01 top closure trial, based on a verified continuous rail."""
import argparse
import json
from pathlib import Path
import sys

import cadquery as cq
from matplotlib import rcParams
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_dfm import (leaf_shapes,limits,solid_bounds,valid,roundtrip,rebuild_assembly,
                       analyze_collisions,cylinder_signature)
from draw_dfm import plot_section
from export_dae import export,validate
from audit_tops import section

NAMES=["A/T021","A/T016","A/T033","A/T024"]


def same_limits(a,b):
    return all(abs(x-y)<1e-5 for x,y in zip(limits(a),limits(b)))


def run(source,out):
    original=cq.Assembly.importStep(str(source))
    parts=leaf_shapes(original)
    revised=parts.copy()
    post,passthrough,other,cross=(parts[k] for k in NAMES)
    p=limits(post)
    r=limits(passthrough)
    assert r[3]==p[0] and r[5]==p[5]==2030 and r[2]==2000
    assert p[3]-p[0]==p[4]-p[1]==30
    assert limits(other)[0]==p[3] and limits(cross)[1]==p[4]
    closure=solid_bounds((p[0],p[1],r[2],p[3],p[4],r[5])).cut(
        solid_bounds((p[0]-1,p[1]+2,r[2]+2,p[3]+1,p[4]-2,r[5]-2))
    )
    post_new=post.intersect(solid_bounds((p[0]-1,p[1]-1,-1,p[3]+1,p[4]+1,r[2])))
    rail_new=passthrough.fuse(closure).clean()
    assert all(valid(s) for s in (post_new,rail_new))
    assert cylinder_signature(post)==cylinder_signature(post_new)
    assert cylinder_signature(passthrough)==cylinder_signature(rail_new)
    revised[NAMES[0]],revised[NAMES[1]]=post_new,rail_new
    assert same_limits(cq.Compound.makeCompound(list(parts.values())),
                       cq.Compound.makeCompound(list(revised.values())))
    for group in ("A","B","C"):
        assert same_limits(cq.Compound.makeCompound([s for k,s in revised.items() if k.startswith(group+"/")]),
                           cq.Compound.makeCompound([s for k,s in parts.items() if k.startswith(group+"/")]))
    opening=solid_bounds((p[0]+2,p[1]+2,r[2]-1,p[3]-2,p[4]-2,r[2]+1))
    cover_face=section(opening,r[2])
    assert abs(cover_face.intersect(section(rail_new,r[2])).Area()-26**2)<1e-5
    assert not analyze_collisions(revised,parts)
    for offset in (0,0.5,2,5,30):
        incoming=rail_new.translate((0,0,offset))
        assert all(incoming.intersect(s).Volume()<1e-3 for s in (post_new,other,cross))
    # At the bottom of the upright the bore is still open to atmosphere.
    base_faces=section(post_new,0).Faces()
    assert any(any(abs(cq.Face.makeFromWires(w).Area()-676)<1e-5
                      for w in face.innerWires()) for face in base_faces)
    assembly=rebuild_assembly(original,revised)
    assembly.name="CAD01_G11_EAR_STOP_AND_TOP_PILOT_REVIEW"
    step=out/"CAD01_G11_COMBINED_REVIEW.step"
    roundtrip(step,assembly,revised)
    restored=leaf_shapes(cq.Assembly.importStep(str(step)))
    dae=out/"CAD01_G11_COMBINED_REVIEW.dae"
    export(dae,restored,assembly_name=assembly.name)
    report={"status":"REVIEW pilot, prior R02 unavailable",
            "top_pilot_changed_parts":NAMES[:2],"other_top_interfaces":NAMES[2:],
            "bore_covered_mm2":676,"post_bottom_open_area_mm2":676,
            "roundtrip":"PASS","bodies":len(restored),"new_collisions":0,
            "dae":validate(dae,restored)}
    (out/"top-pilot-checks.json").write_text(json.dumps(report,indent=2)+"\n")
    rcParams["pdf.fonttype"]=42
    with PdfPages(out/"CAD01_G11_top_pilot.pdf",metadata={"Title":"CAD01 top joint REVIEW pilot"}) as pdf:
        fig=Figure(figsize=(11.69,8.27),layout="constrained")
        fig.suptitle("CAD01 · T021 / T016 / T033 / T024 · ПИЛОТ БЕЗ ЗАГЛУШКИ · REVIEW",fontsize=13)
        ax,tx=fig.subplots(1,2)
        for idx,axis in enumerate((ax,tx)):
            shifted=rail_new.translate((0,0,14)) if idx else rail_new
            plot_section(axis,[post_new,shifted,other],["#284b72","#b64a1a","#54723e"],1,15,0,2)
            axis.set_xlim(-42,72); axis.set_ylim(1958,2050)
            axis.set_title("Разнесено" if idx else "Собрано, Т024 за плоскостью разреза")
        pdf.savefig(fig)
    print(report,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    run(args.source,args.output)
