"""Measure four selected mating pairs in byte-identified original STEP assemblies."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import cadquery as cq
from matplotlib import rcParams
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_dfm import limits
from draw_dfm import plot_section

# Pair IDs are 1-based solid import ordinals for the exact hashes.
PAIRS={
    "9c158813": (1,13,0,590,2,2650),
    "475adcfb": (1,2,1,36,0,1145),
    "c7bd83ed": (88,67,1,185,0,2948),
    "07de1af9": (1,56,1,480,0,610),
}


def section(body,axis,at):
    center=[0,0,0]
    center[axis]=at
    normal=[0,0,0]
    normal[axis]=1
    return body.intersect(cq.Face.makePlane(basePnt=tuple(center),dir=tuple(normal)))


def wall_window(body, insert, at):
    cut=section(insert,1,at)
    mate=limits(cut)
    for face in section(body,1,at).Faces():
        for wire in face.innerWires():
            if len(wire.Edges())!=4 or any(e.geomType()!="LINE" for e in wire.Edges()):
                continue
            opening=limits(wire)
            margins=[mate[0]-opening[0],opening[3]-mate[3],
                     mate[2]-opening[2],opening[5]-mate[5]]
            if min(margins)>=-1e-5 and max(margins)<1:
                return {"Y_mm":at,"window_XZ_mm":[round(opening[3]-opening[0],5),round(opening[5]-opening[2],5)],
                        "mate_XZ_mm":[round(mate[3]-mate[0],5),round(mate[5]-mate[2],5)],
                        "edge_gaps_Xminus_Xplus_Zminus_Zplus_mm":[round(x,5)+0.0 for x in margins]}
    raise ValueError(f"No matching closed contour in section Y={at}")


def measure(directory,output):
    rcParams["pdf.fonttype"]=42
    measured=[]
    files=sorted(directory.glob("*.step"))
    assert len(files)==4
    with PdfPages(output/"CAD01_G10_reference_sections.pdf",metadata={"Title":"CAD01 G10 source pair sections"}) as pdf:
        for path in files:
            with path.open("rb") as stream:
                sha=hashlib.file_digest(stream,"sha256").hexdigest()
            i,j,axis,at,cut_axis,cut_at=PAIRS[sha[:8]]
            solids=cq.importers.importStep(str(path)).solids().vals()
            a,b=solids[i-1],solids[j-1]
            area=section(a,axis,at).intersect(section(b,axis,at)).Area()
            volume=a.intersect(b).Volume()
            gap=a.distance(b)
            assert volume<1e-3 and gap<1e-5,(sha,volume,gap)
            result={"sha256":sha,"ids":[i,j],"id_rule":"1-based import ordinals for exact source SHA-256",
                    "section_plane":"XYZ"[axis],"section_position_mm":at,
                    "coincident_material_area_mm2":round(area,6),"closest_distance_mm":round(gap,6),
                    "volume_overlap_mm3":round(volume,6),"weld_bead_or_process_verified":False}
            if i==88:
                assert area<1e-5
                result["kind"]="through plate in both tube walls"
                result["walls"]=[wall_window(a,b,y) for y in (185,225)]
                bounds=limits(b)
                result["mate_extent_through_Y_mm"]=round(bounds[4]-bounds[1],5)
                assert abs(bounds[4]-bounds[1]-40)<1e-5
                notes="Тело 67 проходит сквозь обе стенки тела 88 на 40 мм.\n"+ "\n".join(
                    f"Y={wall['Y_mm']} мм: окно {wall['window_XZ_mm']} мм, пластина {wall['mate_XZ_mm']} мм, "
                    f"зазоры X−/X+/Z−/Z+ {wall['edge_gaps_Xminus_Xplus_Zminus_Zplus_mm']} мм."
                    for wall in result["walls"])
            else:
                assert area>0
                result["kind"]="planar butt seat"
                result["nominal_normal_engagement_mm"]=0
                notes=(f"Плоский стык, площадь совпадения сечений {area:.3f} мм².\n"
                       "Номинальная щель 0 мм. Заход одного тела в другое 0 мм.")
            measured.append(result)
            fig=Figure(figsize=(11.69,8.27),layout="constrained")
            fig.suptitle(f"CAD01 · ИСХОДНЫЙ STEP {sha[:8]} · ПАРА {i} / {j}",fontsize=14)
            ax,caption=fig.subplots(2,1,height_ratios=[3,1])
            uv=[n for n in range(3) if n!=cut_axis]
            plot_section(ax,[a,b],["#294f7d","#ae5424"],cut_axis,cut_at,*uv)
            # Focus on the overlap of the two bounding envelopes in the displayed section.
            origin=limits(a)
            other=limits(b)
            for u, setter in zip(uv,(ax.set_xlim,ax.set_ylim)):
                lo=max(origin[u],other[u])-origin[u]
                hi=min(origin[u+3],other[u+3])-origin[u]
                if lo <= hi+1e-5:
                    setter(lo-18,hi+18)
            caption.axis("off")
            caption.text(0,0.95,notes+"\nФорма шва, режим сварки и физические допуски по STEP не установлены.",
                         fontsize=10,va="top",linespacing=1.5)
            pdf.savefig(fig)
            print(sha[:8],result["ids"],result["kind"],flush=True)
    (output/"reference-pairs.json").write_text(json.dumps(measured,indent=2)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    measure(args.references,args.output)
