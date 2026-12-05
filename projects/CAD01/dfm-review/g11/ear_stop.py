"""Isolated EAR-STOP REVIEW candidate over byte-verified G08, pending R02 integration."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

import cadquery as cq
from matplotlib import rcParams
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_dfm import (leaf_shapes,limits,solid_bounds,valid,roundtrip,rebuild_assembly,
                       analyze_collisions,cylinder_signature,VOLUME_EPS)
from draw_dfm import plot_section
from export_dae import export,validate

INPUTS=("754f27f871668614de578936440a307b49fbfd762c107e96fdaee84a930a261b",
        "05fbb4b02bd07e466f1f211dae0e6cbc26f0dc57f5e39cd1c5507e54dbb54a8a")
SIDE_CLEARANCE=0.2
WALL=2
ANALOG_WIDTH_FRACTION=34/40


def interval_clip(shape,x0,x1,y0,y1,z0,z1):
    return shape.intersect(solid_bounds((x0,y0,z0,x1,y1,z1)))


def run(dfm,pre_dfm,output):
    for path,expected in zip((dfm,pre_dfm),INPUTS):
        with path.open("rb") as stream:
            assert hashlib.file_digest(stream,"sha256").hexdigest()==expected
    original=cq.Assembly.importStep(str(dfm))
    baseline=leaf_shapes(original)
    untouched=leaf_shapes(cq.Assembly.importStep(str(pre_dfm)))
    revised=baseline.copy()
    with (dfm.parent/"slot_map.csv").open() as stream:
        slots=list(csv.DictReader(stream))
    checks=[]
    for slot in slots:
        ear,host=slot["keyed_part"],slot["receiver"]
        if "/SupportShelf" not in ear:
            continue
        oldear=revised[ear]
        x0,y0,z0,x1,y1,z1=limits(oldear)
        near_sign=1 if "front" in ear else -1
        far=y0 if near_sign>0 else y1
        if abs(far-float(slot["plane_mm"]))>1e-5:
            continue
        y_stop=far+near_sign*WALL
        left,right=sorted((far,y_stop))
        center=(x0+x1)/2
        tongue_width=(x1-x0)*ANALOG_WIDTH_FRACTION
        t0,t1=center-tongue_width/2,center+tongue_width/2
        shaving_left=solid_bounds((x0-1,left,z0-1,t0,right,z1+1))
        shaving_right=solid_bounds((t1,left,z0-1,x1+1,right,z1+1))
        newear=oldear.cut(shaving_left,shaving_right).clean()
        oldwidth=float(slot["width_mm"])
        oldheight=float(slot["height_mm"])
        restore=interval_clip(untouched[host],center-oldwidth/2,center+oldwidth/2,
                              left,right,z0,z0+oldheight)
        window=solid_bounds((t0-SIDE_CLEARANCE,left-0.001,z0,
                             t1+SIDE_CLEARANCE,right+0.001,z1+SIDE_CLEARANCE))
        newhost=revised[host].fuse(restore.cut(window)).clean()
        assert valid(newear) and valid(newhost),(ear,host)
        assert cylinder_signature(oldear)==cylinder_signature(newear)
        # The context beyond the entry face is exactly copied from the input.
        near_face=far+near_sign*30
        e0,e1=(near_face,y1) if near_sign>0 else (y0,near_face)
        visible=interval_clip(oldear,x0-1,x1+1,e0,e1,z0-1,z1+1)
        assert abs(visible.Volume()-visible.intersect(newear).Volume())<VOLUME_EPS
        assert newhost.intersect(newear).Volume()<VOLUME_EPS
        overdrive=0.10
        blocked=newhost.intersect(newear.translate((0,-near_sign*overdrive,0))).Volume()
        expected_stop_area=(x1-x0-(tongue_width+2*SIDE_CLEARANCE))*(z1-z0)
        assert abs(blocked-overdrive*expected_stop_area)<1e-5,(ear,blocked,expected_stop_area)
        revised[host],revised[ear]=newhost,newear
        checks.append({"ear":ear,"host":host,"shoulder_plane_y_mm":y_stop,"far_face_y_mm":far,
                       "tongue_width_mm":tongue_width,"shoulder_width_each_mm":(x1-x0-tongue_width)/2,
                       "effective_nominal_stop_area_mm2":round(expected_stop_area,5),
                       "far_window_mm":[round(tongue_width+2*SIDE_CLEARANCE,5),round(z1-z0+SIDE_CLEARANCE,5)],
                       "overtravel_0_1_mm_interference_mm3":round(blocked,6)})
    assert len(checks)==140
    overlaps=analyze_collisions(revised,baseline)
    assert not overlaps,overlaps
    changed=[k for k in baseline if baseline[k] is not revised[k]]
    assert len(revised)==420 and all(valid(revised[k]) for k in changed)
    for k in revised:
        if k not in changed:
            assert revised[k] is baseline[k]
        assert all(abs(a-b)<1e-5 for a,b in zip(limits(revised[k]),limits(baseline[k]))),k
    for row in checks:
        ear,host=row["ear"],row["host"]
        b=limits(revised[ear])
        sign=1 if "front" in ear else -1
        for distance in (0.5,2,10,20,30,50):
            assert revised[host].intersect(revised[ear].translate((0,distance*sign,0))).Volume()<VOLUME_EPS,(ear,distance)
    assembly=rebuild_assembly(original,revised)
    assembly.name="CAD01_G11_EAR_STOP_REVIEW_PENDING_R02"
    step=output/"CAD01_G11_EAR_STOP_REVIEW.step"
    roundtrip(step,assembly,revised)
    dae=output/"CAD01_G11_EAR_STOP_REVIEW.dae"
    from_step=leaf_shapes(cq.Assembly.importStep(str(step)))
    export(dae,from_step,assembly_name=assembly.name)
    dae_result=validate(dae,from_step)
    rcParams["pdf.fonttype"]=42
    exemplar=checks[0]
    host,ear=from_step[exemplar["host"]],from_step[exemplar["ear"]]
    b=limits(ear)
    z=(b[2]+b[5])/2
    x=(b[0]+b[3])/2-limits(host)[0]
    with PdfPages(output/"CAD01_G11_ear_detail.pdf",metadata={"Title":"CAD01 G11 Ear Stop REVIEW"}) as pdf:
        fig=Figure(figsize=(11.69,8.27),layout="constrained")
        fig.suptitle("CAD01 G11 · УШКО С УПОРОМ · REVIEW-КАНДИДАТ НА БАЗЕ G08",fontsize=14)
        for idx,ax in enumerate(fig.subplots(1,2)):
            plotted=ear.translate((0,17,0)) if idx else ear
            plot_section(ax,[host,plotted],["#284b72","#b64a1a"],2,z,0,1)
            ax.set_xlim(x-14,x+14)
            ax.set_ylim(-4,74)
            ax.set_title("Разнесено вдоль оси ввода" if idx else "Собрано — плечики упёрлись в стенку")
        pdf.savefig(fig)
    (output/"checks.json").write_text(json.dumps({"status":"REVIEW candidate, R02 baseline absent",
        "step_roundtrip":"PASS","bodies":len(revised),"modified_bodies":len(changed),
        "modified_holes":0,"new_collisions":len(overlaps),"dae":dae_result,"ears":checks},indent=2)+"\n")
    print("validated",len(checks),len(changed),len(revised),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dfm",type=Path)
    parser.add_argument("pre_dfm",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    run(args.dfm,args.pre_dfm,args.output)
