"""Reproduce the geometry behind the G10 retain decisions."""
import argparse
import csv
import json
from pathlib import Path
import sys

import cadquery as cq

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_dfm import leaf_shapes, limits, cylinders, solid_bounds, intersects_box, VOLUME_EPS


def read(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def critical(evidence, output):
    parts=leaf_shapes(cq.Assembly.importStep(str(evidence/"CAD01_FULL_DFM_REVIEW.step")))
    b={k:limits(s) for k,s in parts.items()}
    mapping=read(evidence/"joint_map.csv")
    screened=[]
    for row in mapping:
        ids=row["parts"].split(" | ")
        if row["type"]=="shelf tab" and row["after"]=="retain":
            tab,host=ids
            x0,y0,z0,x1,y1,z1=b[tab]
            far=b[host][1 if "front" in tab else 4]
            shape=solid_bounds((x0,min(y0,far),z0,x1,max(y1,far),z1))
            collisions=[
                [key,round(shape.intersect(parts[key]).Volume(),6)]
                for key in row["check"].removeprefix("blocked: ").split("; ")
            ]
            assert all(v>VOLUME_EPS for _,v in collisions)
            screened.append({"family":"shelf tab exception","ids":ids,"pierce_conflicts_mm3":collisions})
        elif row["type"]=="T joint end tier":
            insert,stand,*_=ids
            minimum=min(b[insert][2]-b[stand][2],b[stand][5]-b[insert][5])
            screened.append({"family":"short T joint","ids":ids,"uncut_terminal_ligament_if_same_slot_mm":minimum-0.4,
                             "projection_into_receiver_mm":round(b[insert][3]-b[stand][3],5)})
        elif row["type"]=="transverse tube" and row["after"].startswith("retain"):
            r=b[ids[0]]
            assert r[2]==0 or r[5]==2030
            screened.append({"family":"terminal transverse tube","ids":ids,"z_limits_mm":[r[2],r[5]],
                             "material_to_end_for_ported_slot_mm":-0.3})
    slots=read(evidence/"slot_map.csv")
    for row in read(evidence/"weld_access_screen.csv"):
        key=row["keyed_part"]
        if not row["obstructing_assembled_parts"]:
            continue
        post=row["receiver"]
        excluded=row["obstructing_assembled_parts"].split(" | ")
        assert all(k.split("/")[0]==post.split("/")[0] and b[k][3]<=b[post][0]+1e-5 for k in excluded)
        slot=next(s for s in slots if s["keyed_part"]==key
                  and s["receiver"]==post and s["plane_mm"]==row["plane_mm"])
        xy=float(row["plane_mm"]); y=float(slot["other_axis_center_mm"]); z=float(slot["z0_mm"])
        half=float(slot["width_mm"])/2+4
        screen=(xy-20,y-half,z-4,xy,y+half,z+float(slot["height_mm"])+4)
        envelope=solid_bounds(screen)
        hits=[k for k,bb in b.items() if k not in [key,post,*excluded] and not k.startswith("Panels/")
              and intersects_box(bb,screen) and parts[k].intersect(envelope).Volume()>VOLUME_EPS]
        assert not hits,hits
        screened.append({"family":"weld staged approach","ids":[post,key],
                         "obstruction_removed_by_order":excluded,"remaining_screen_hits":hits})
    fixing=read(evidence/"vertical_fixings.csv")
    assert len(fixing)==64 and all(r["panel_candidates"] and abs(float(r["signed_panel_edge_offset_mm"]))==3 for r in fixing)
    for row in fixing:
        target=tuple(float(row[f"{a}_mm"]) for a in "xyz")
        diameter=float(row["diameter_mm"])
        assert any(abs(d-diameter)<1e-5 and abs(abs(axis[2])-1)<1e-5
                   and all(abs(a-c)<1e-5 for a,c in zip(center,target))
                   for d,axis,center in cylinders(parts[row["tube"]]))
        (panel,)=row["panel_candidates"].split("; ")
        edge=b[panel]
        offset=float(row["signed_panel_edge_offset_mm"])
        assert edge[0]<=target[0]<=edge[3] and edge[1]<=target[1]<=edge[4]
        assert any(abs(z-target[2]-offset)<1e-5 for z in (edge[2],edge[5]))
    ceiling=[]
    for n in range(137,143):
        ext=b[f"Ceiling_extensions/T{n}"]
        guide=b[f"Ceiling_REVIEW/CGD_T{n}"]
        cap=b[f"Ceiling_REVIEW/CPL_T{n}"]
        assert ext[5]-ext[2]==1110 and ext[5]-guide[2]==148 and cap[2]==guide[5]
        for h in (3417,3406,3397):
            assert h-10-ext[5]-200>=47
        ceiling.append({"id":f"T{n}","length_mm":1110,"guide_engagement_at_3406_mm":148,
                        "bare_installation_overhead_at_minimum_reported_height_mm":47})
    counts={family:sum(r["family"]==family for r in screened) for family in set(r["family"] for r in screened)}
    assert sorted(counts.values())==[8,12,18,22],counts
    result={"counts":counts,"exceptions":screened,"vertical_panel_fixing_axes":len(fixing),"ceiling":ceiling}
    output.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n")
    print(counts)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    critical(args.evidence,args.output)
