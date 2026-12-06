"""Refine CAD01 interfaces on the checked G11 assembly for the review of 07 December."""
import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path
import sys
import cadquery as cq
from matplotlib import rcParams
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from build_dfm import (leaf_shapes, limits, valid, solid_bounds, analyze_collisions, roundtrip,
                       rebuild_assembly, cylinder_signature, size, profile_for, write_csv, VOLUME_EPS)
from export_dae import export, validate
from draw_dfm import plot_section

M2={f"A/SupportShelf{tier}_{side}_center" for tier in ("00","14","19","29","37")
    for side in ("front","rear")}
EPS=1e-5


def read(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def load(path,digest):
    with path.open("rb") as stream:
        assert hashlib.file_digest(stream,"sha256").hexdigest()==digest
    return cq.Assembly.importStep(str(path))


def bore_signature(shape):
    return [entry for entry in cylinder_signature(shape)
            if entry[0] in (5.5, 6.5, 9.0, 9.3, 15.0)]


def check_edges(host, axis, plane, center, horizontal, vertical):
    local_axes=[i for i in range(3) if i!=axis]
    for i,edge_pair in zip(local_axes,(horizontal,vertical)):
        for edge,direction in zip(edge_pair,(-1,1)):
            for margin,expected_inside in ((-0.01,False),(0.01,True)):
                p=list(center)
                p[axis]=plane
                p[i]=edge+margin*direction
                assert host.isInside(cq.Vector(*p))==expected_inside,(center,p,expected_inside)


def restore_window(current,uncut,old_opening,new_opening):
    return current.fuse(uncut.intersect(old_opening).cut(new_opening)).clean()


def prism_xz(x0,x1,y0,y1,z0,z1):
    return solid_bounds((x0,y0,z0,x1,y1,z1))


def dogbone(x0,x1,y0,y1,z0,z1,radius):
    main=prism_xz(x0,x1,y0,y1,z0,z1)
    tools=[cq.Solid.makeCylinder(radius,y1-y0,cq.Vector(x,y0,z),cq.Vector(0,1,0))
           for x,z in itertools.product((x0,x1),(z0,z1))]
    return main.fuse(*tools).clean()


def xy_end_rounding(x0,x1,outer,sign,z0,z1,r):
    # Upper and lower plate faces are laser-cut sheet contours.
    start=outer-sign*r
    full=solid_bounds((x0,min(start,outer),z0,x1,max(start,outer),z1))
    blanks=[]
    clipped=[]
    for edge,d in ((x0,1),(x1,-1)):
        lo,hi=sorted((edge,edge+d*r))
        corner=solid_bounds((lo,min(start,outer),z0,hi,max(start,outer),z1))
        pin=cq.Solid.makeCylinder(r,z1-z0,cq.Vector(edge+d*r,start,z0))
        blanks.append(corner)
        clipped.append(corner.intersect(pin))
    corners=blanks[0].fuse(blanks[1])
    return full.cut(corners).fuse(*clipped).clean()


def ears(parts,uncut,slots,params,records,critical):
    gap=params["lateral_clearance_mm"]
    radius=params["ear_visible_corner_radius_mm_review"]
    for row in slots:
        ear,host=row["keyed_part"],row["receiver"]
        if "/SupportShelf" not in ear:
            continue
        x0,y0,z0,x1,y1,z1=limits(parts[ear])
        sign=1 if "front" in ear else -1
        outer=y1 if sign==1 else y0
        near=outer-sign*20
        if abs(near-float(row["plane_mm"]))>EPS:
            continue
        if ear in M2:
            critical.append(["M2",ear,host,"Preserved whole solid and own interface","confirmed"])
            continue
        before=parts[ear]
        rounded=xy_end_rounding(x0,x1,outer,sign,z0,z1,radius)
        lo,hi=sorted((outer,outer-sign*radius))
        trimmed=before.cut(prism_xz(x0-1,x1+1,lo,hi,z0-1,z1+1))
        candidate=trimmed.fuse(rounded).clean()
        assert valid(candidate) and bore_signature(candidate)==bore_signature(before),ear
        plane_lo,plane_hi=sorted((near+sign*0.001,near-sign*2))
        center=(x0+x1)/2
        old_width=float(row["width_mm"])
        old_height=float(row["height_mm"])
        old=prism_xz(center-old_width/2,center+old_width/2,plane_lo,plane_hi,z0,z0+old_height)
        new=prism_xz(x0-gap,x1+gap,plane_lo,plane_hi,z0,z1+gap)
        receiver=restore_window(parts[host],uncut[host],old,new)
        assert valid(receiver) and candidate.intersect(receiver).Volume()<VOLUME_EPS,ear
        check_edges(receiver,1,(plane_lo+plane_hi)/2,(center,near,(z0+z1)/2),
                    (x0-gap,x1+gap),(z0,z1+gap))
        for travel in (0.5,2,10,20,30,50):
            assert candidate.translate((0,sign*travel,0)).intersect(receiver).Volume()<VOLUME_EPS,ear
        assert receiver.intersect(candidate.translate((0,-sign*0.1,0))).Volume()>0.5,ear
        parts[ear],parts[host]=candidate,receiver
        records.append(["ear",ear,host,"near window; far stop as G11",20+2*gap,2+gap,0.2,0,
                        radius,"Ø and plate top preserved; overtravel blocked"])


def rungs(parts,uncut,slots,params,records):
    gap=params["lateral_clearance_mm"]
    radius=params["tenon_tip_radius_mm_review"]
    relief=params["socket_corner_relief_radius_mm_review"]
    locations={}
    for row in slots:
        if row["normal_axis"]=="Y" and "/SupportShelf" not in row["keyed_part"]:
            locations.setdefault(row["keyed_part"],[]).append(row)
    for rung,rows in locations.items():
        assert len(rows)==4
        original=parts[rung]
        replacement=original
        for row in rows:
            host=row["receiver"]
            near=float(row["plane_mm"])
            center=float(row["other_axis_center_mm"])
            zmid=float(row["z0_mm"])+float(row["height_mm"])/2
            y=limits(parts[host])
            sign=-1 if abs(near-y[4])<EPS else 1
            far=near+sign*2
            lo,hi=sorted((near,far))
            corner=prism_xz(center-5.01,center+5.01,lo,hi,zmid-1.01,zmid+1.01)
            extension=xy_end_rounding(center-5,center+5,far,sign,zmid-1,zmid+1,radius)
            straight=prism_xz(center-5,center+5,*sorted((near,far-sign*radius)),zmid-1,zmid+1)
            replacement=replacement.cut(corner).fuse(straight,extension).clean()
            old=prism_xz(center-5.3,center+5.3,lo,hi,zmid-1.3,zmid+1.3)
            new=dogbone(center-5-gap,center+5+gap,lo-0.01,hi+0.01,zmid-1-gap,zmid+1+gap,relief)
            receiver=restore_window(parts[host],uncut[host],old,new).cut(new).clean()
            assert valid(receiver),host
            check_edges(receiver,1,(lo+hi)/2,(center,near,zmid),
                        (center-5-gap,center+5+gap),(zmid-1-gap,zmid+1+gap))
            parts[host]=receiver
            records.append(["rung",rung,host,f"window Y={near:g} Zcenter={zmid:g}",10+2*gap,2+2*gap,
                            gap,gap,radius,f"corner relief radius {relief:g}; feed along Y"])
        assert valid(replacement) and bore_signature(replacement)==bore_signature(original)
        parts[rung]=replacement
        for host in {r["receiver"] for r in rows}:
            y=limits(parts[host])
            sign=-1 if y[1]<275 else 1
            for travel in (0,0.2,0.5,1,2,5):
                assert parts[host].translate((0,sign*travel,0)).intersect(replacement).Volume()<VOLUME_EPS,(host,rung)
            assert parts[host].translate((0,-sign*0.1,0)).intersect(replacement).Volume()>1,(host,rung)
    assert len(locations)==24


def middle_inserts(parts,slots,params,records):
    gap=params["lateral_clearance_mm"]
    joints=set()
    for row in slots:
        if row["normal_axis"]!="X":
            continue
        insert,host=row["keyed_part"],row["receiver"]
        plane=float(row["plane_mm"])
        _,y0,z0,_,y1,z1=limits(parts[insert])
        h=limits(parts[host])
        lo,hi=sorted((plane,plane+2 if abs(plane-h[0])<EPS else plane-2))
        center=float(row["other_axis_center_mm"])
        mid=(lo+hi)/2
        plane_shape=cq.Face.makePlane(basePnt=(mid,0,0),dir=(1,0,0))
        section=parts[host].intersect(plane_shape)
        (window,)=[limits(w) for face in section.Faces() for w in face.innerWires()
                   if limits(w)[1]<center<limits(w)[4] and limits(w)[2]<(z0+z1)/2<limits(w)[5]]
        old=solid_bounds((lo,window[1],window[2],hi,window[4],window[5]))
        new=solid_bounds((lo,y0-gap,z0,hi,y1+gap,z1+gap))
        # These post walls already have manufactured windows in V1.2.
        # Reconstruct only the superseded strips inside the measured 2 mm wall.
        current=parts[host].fuse(old.cut(new)).clean()
        assert valid(current) and parts[insert].intersect(current).Volume()<VOLUME_EPS,(host,insert)
        check_edges(current,0,mid,(mid,center,(z0+z1)/2),(y0-gap,y1+gap),(z0,z1+gap))
        parts[host]=current
        joints.add((insert,host))
        records.append(["T insert",insert,host,f"window X={plane:g}",20+2*gap,20+gap,gap,0,0,
                        "bottom stop, projection and bores preserved"])
    for insert,host in joints:
        for travel in (0,0.5,2,10,20,35):
            assert parts[insert].translate((travel,0,0)).intersect(parts[host]).Volume()<VOLUME_EPS,insert
    assert len(joints)==14


def draw(out,parts,records):
    r02="CAD01 INTERLOCK-R02 · 07.12.2026 · REVIEW"
    rcParams["pdf.fonttype"]=42
    with PdfPages(out/"CAD01_R02_drawings_REVIEW.pdf",metadata={"Title":r02}) as pdf:
        fig=Figure(figsize=(11.69,8.27),layout="constrained")
        fig.suptitle(r02+" · ГАБАРИТ И СЕКЦИИ")
        ax=fig.subplots()
        colors={"A":"#325785","B":"#3b7860","C":"#8a5b37","Ceiling_extensions":"#64748b"}
        for k,shape in parts.items():
            group,name=k.split("/")
            if group not in colors or not name.startswith("T"):
                continue
            x,_,z,xx,_,zz=limits(shape)
            ax.fill([x,xx,xx,x],[z,z,zz,zz],color=colors[group],alpha=0.6)
        for x in (1730,3005):
            ax.axvline(x,color="#444",linestyle="--",linewidth=1)
        ax.set(xlabel="X, мм",ylabel="Z, мм",aspect="equal",
               title="Каркас 4705 × 550 × 2030 · A/B/C · шесть L1110")
        pdf.savefig(fig)
        fig=Figure(figsize=(11.69,8.27),layout="constrained")
        fig.suptitle(r02+" · УЗЛЫ НА ФАКТИЧЕСКОЙ ГЕОМЕТРИИ")
        axes=fig.subplots(2,2)
        ear,host=records[0][1:3]
        z=limits(parts[ear])[2]+1
        ax=axes[0,0]
        plot_section(ax,[parts[host],parts[ear]],["#294f7d","#ae5424"],2,z,0,1)
        v=limits(parts[ear])[0]-limits(parts[host])[0]
        ax.set_xlim(v-5,v+25); ax.set_ylim(-3,54)
        ax.set_title("Ушко: R3 у видимого конца, дальний упор G11")
        ax=axes[0,1]
        plot_section(ax,[parts["A/T004"],parts["A/T002"]],["#294f7d","#ae5424"],0,15,1,2)
        ax.set_xlim(16,54); ax.set_ylim(394,436)
        ax.set_title("Поперечина и стойка: шипы и ответные окна")
        ax=axes[1,0]
        plot_section(ax,[parts["A/T038"],parts["A/insert_T038_T050"]],["#294f7d","#ae5424"],1,15,0,2)
        ax.set_xlim(-4,70); ax.set_ylim(1598,1632)
        ax.set_title("Средняя закладная: два окна, опора снизу")
        ax=axes[1,1]
        ax.axis("off")
        ax.text(0,0.95,"Номинал на сторону: 0,2 мм на показанных гранях.\n"
                "Нижняя грань ушка и закладной — база без щели.\n"
                "R3, R0,6 и разгрузка R0,35 — варианты для пробы.\n"
                "10 средних опор М2 и их посадки сохранены.\n"
                "Фактические вырезы, швы и нагрузку сверить с Иваном.\n"
                "Карта узлов и координаты входят в комплект.",va="top",linespacing=1.5)
        pdf.savefig(fig)


def run(out):
    params=json.loads(Path(__file__).with_name("parameters.json").read_text())
    base=load(ROOT/"g11/evidence/CAD01_G11_COMBINED_REVIEW.step",params["base_sha256"])
    uncut=leaf_shapes(load(ROOT.parent/"v1.3-review/evidence/CAD01_V13_REVIEW.step",params["uncut_receiver_sha256"]))
    before=leaf_shapes(base)
    parts=before.copy()
    slots=read(ROOT/"evidence/slot_map.csv")
    interfaces,unresolved=[],[]
    ears(parts,uncut,slots,params,interfaces,unresolved)
    print("ear interfaces checked",flush=True)
    rungs(parts,uncut,slots,params,interfaces)
    print("24 transverse joints checked",flush=True)
    middle_inserts(parts,slots,params,interfaces)
    print("14 middle insert joints checked",flush=True)
    assert M2=={k for k in parts if k.endswith("_center")}
    assert all(parts[k] is before[k] for k in M2)
    for key in M2:
        assert abs(parts[key].Volume()-before[key].Volume())<VOLUME_EPS
        assert cylinder_signature(parts[key])==cylinder_signature(before[key])
    for row in read(ROOT/"evidence/joint_map.csv"):
        family=row["type"]
        keep=(family=="shelf tab" and row["after"]=="retain") or family=="T joint end tier" or (
              family=="transverse tube" and row["after"].startswith("retain")) or family=="vertical panel fixing"
        if keep:
            unresolved.append([family,row["parts"],"",row["blocker"],"open"])
    for row in read(ROOT/"evidence/weld_access_screen.csv"):
        if row["obstructing_assembled_parts"]:
            unresolved.append(["weld access",row["keyed_part"],row["obstructing_assembled_parts"],
                              "weld and dress before obstructing rail; validate actual tooling","open"])
    unresolved.extend([["ceiling","T137–T142","","verify anchors, six heights, stop and overlap","open"],
                       ["logistics","A/B/C","","both doors, lift and paint hanging","open"],
                       ["top pilot","A/T021 | A/T016","","strength, weld and coating ventilation","open"],
                       ["R02 coupons","ears, transverse and middle inserts","",
                        "validate process, local radii, kerf, steel batch, coating and openings","open"]])
    assert len(parts)==420 and all(valid(s) for s in parts.values())
    assert all(bore_signature(before[k])==bore_signature(s) for k,s in parts.items())
    overlaps=analyze_collisions(parts,before)
    assert not overlaps,overlaps
    envelope={}
    for group in ("A","B","C"):
        keys=[key for key in parts if key.startswith(group+"/")]
        bb=limits(cq.Compound.makeCompound([before[k] for k in keys]))
        aa=limits(cq.Compound.makeCompound([parts[k] for k in keys]))
        assert all(abs(q-r)<EPS for q,r in zip(bb,aa)),group
        envelope[group]=size(aa)
    assembly=rebuild_assembly(base,parts)
    assembly.name="CAD01_INTERLOCK_R02_REVIEW"
    step=out/"CAD01_R02_REVIEW.step"
    roundtrip(step,assembly,parts)
    restored=leaf_shapes(cq.Assembly.importStep(str(step)))
    assert all(abs(restored[k].Volume()-before[k].Volume())<VOLUME_EPS for k in M2)
    for key in M2:
        assert all(abs(a-b)<EPS for a,b in zip(limits(restored[key]),limits(before[key])))
    dae=out/"CAD01_R02_REVIEW.dae"
    export(dae,restored,assembly_name=assembly.name)
    dae_checks=validate(dae,restored)
    write_csv(out/"interfaces.csv",["family","part","receiver","position","width_mm","height_mm",
              "lateral_clearance_mm","vertical_clearance_mm","visible_radius_mm","validation"],interfaces)
    write_csv(out/"open_nodes.csv",["family","part","affected_part","verification_required","status"],unresolved)
    write_csv(out/"specification.csv",["id","qty","profile_status","xmin","ymin","zmin","xmax","ymax","zmax","volume_mm3"],
              [[k,1,profile_for(k),*[round(v,5) for v in limits(s)],round(s.Volume(),5)] for k,s in parts.items()])
    write_csv(out/"M2_supports.csv",["id","status","center_xyz_mm","volume_mm3"],
              [[k,"solid unchanged",restored[k].Center().toTuple(),round(restored[k].Volume(),5)] for k in sorted(M2)])
    draw(out,restored,interfaces)
    results={"status":"REVIEW","source_sha256":params["base_sha256"],"step_roundtrip":"PASS","solids":len(parts),
             "modified_bodies":sum(s is not before[k] for k,s in parts.items()),"new_collisions":0,
             "protected_M2":sorted(M2),"section_dimensions_mm":envelope,"interfaces":len(interfaces),
             "ear_changes":sum(r[0]=="ear" for r in interfaces),
             "transverse_joints":len({r[1] for r in interfaces if r[0]=="rung"}),
             "middle_insert_joints":len({r[1] for r in interfaces if r[0]=="T insert"}),"dae":dae_checks}
    (out/"checks.json").write_text(json.dumps(results,indent=2)+"\n")
    print(results,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    folder=parser.parse_args().output
    folder.mkdir(parents=True,exist_ok=True)
    run(folder)
