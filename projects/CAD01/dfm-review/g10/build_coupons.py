"""Generate three extractive coupons, verify STEP and sample assembly motion."""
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
from build_dfm import leaf_shapes, limits, roundtrip, solid_bounds, valid
from draw_dfm import plot_section

SPECS=[
    ("P01", "Сквозное ушко", [
        ("A/T033", (467,-1,1999,567,31,2031)),
        ("A/SupportShelf00_front_left", None)
    ],[
        ("Ввод ушка с внутренней стороны",1,(0,51,0),(0,), 51)
    ], [
        "Труба 30 × 30 × 2, образец L100. Ушко 20 × 50 × 2, Ø5,5.",
        "Два окна 20,5 × 2,3. Проекция ушка от внутренней грани 20 мм.",
        "Окна от одной базы, скосы свободных углов по 3 мм.",
        "Щупами измерить зазоры слева/справа и сверху. Низ опирается на кромки окон.",
        "Снять размер выступа на дальней стороне до и после прихватки и зачистки.",
        "Проверить плоскостность и ось Ø5,5 до сварки и после остывания.",
        "Ивану: доступны ли две стенки станку и дальняя грань для шва и зачистки?"
    ]),
    ("P02", "Закладная с опорой на две стенки", [
        ("A/T038", (1699,-1,1565,1731,31,1665)),
        ("A/insert_T038_T050", None),
        ("A/spacer_T038_T050", None),
        ("B/T050", (1730,-1,1599,1855,31,1631))
    ],[
        ("Ввод закладной до установки продольной трубы",1,(35,0,0),(0,), 35),
        ("Подвод ответной трубы к закладной и проставке",3,(121,0,0),(0,1,2),121)
    ], [
        "Стойка 30 × 30 × 2, образец L100. Закладная 20 × 20 × 2, L150.",
        "Два окна 20,6 × 20,4. Вылет закладной 120 мм. Приёмная труба L125.",
        "Оси крепежа на 30 и 90 мм от стыка. Номиналы Ø6,5 / 9,3 / 15.",
        "Проверить опору на обе нижние кромки и отсутствие качания в кондукторе.",
        "Измерить вылет, отклонение оси, щель и усилие ввода до и после остывания.",
        "Дальний шов и зачистка до установки продольной трубы T031.",
        "Ивану: как прихватить без увода и квалифицировать прочность стойки с окнами?"
    ]),
    ("P03", "Поперечина с двумя шипами на торец", [
        ("A/T004",(-1,-1,365,31,31,465)),
        ("A/T002",None),
        ("A/T005",(-1,519,365,31,551,465))
    ],[
        ("Подвод первой стойки",0,(0,-5,0),(1,),5),
        ("Подвод второй стойки",2,(0,5,0),(0,1),5)
    ], [
        "Обе стойки 30 × 30 × 2, образцы L100. Между гранями стоек 490 мм.",
        "Шипы 10 × 2, вылет 2 мм с каждого конца. Габарит заготовки 494 мм.",
        "По два окна 10,6 × 2,6 на стойку, на верхнюю и нижнюю стенки поперечины.",
        "Замерить оба торцевых зазора, смещения шипов и усилие ввода каждой стойки.",
        "Проверить межосевое расстояние и диагонали до прихватки и после остывания.",
        "Ивану: какую последовательность прихваток и контроль диагоналей принять?"
    ])
]


def detail_page(pdf, tag, items, shapes, slot_rows):
    fig=Figure(figsize=(11.69,8.27),layout="constrained")
    fig.suptitle(f"{tag} · ДЕТАЛИ ОБРАЗЦА · НОМИНАЛЬНАЯ ГЕОМЕТРИЯ REVIEW",fontsize=14)
    grid=fig.add_gridspec(3,2,height_ratios=[2,2,1.3])
    detail=[]
    names={key for key,_ in items}
    for idx,((key,_),shape) in enumerate(zip(items,shapes)):
        ax=fig.add_subplot(grid[idx//2,idx%2])
        bounds=limits(shape)
        dims=[bounds[i+3]-bounds[i] for i in range(3)]
        preferred=(0,1) if key in ("A/SupportShelf00_front_left","A/T002") else (
            (1,2) if key=="A/T038" else (0,2)
        )
        if key in ("A/T004","A/T005"):
            preferred=(0,2)
        u,v=preferred
        for edge in shape.Edges():
            line=edge.geomType()=="LINE"
            vertices,_=edge.sample(2 if line else 24)
            points=[pt.toTuple() for pt in vertices]
            if edge.IsClosed():
                points.append(points[0])
            ax.plot([p[u]-bounds[u] for p in points],[p[v]-bounds[v] for p in points],
                    color="#294f7d",linewidth=0.7,alpha=0.8)
        ax.set_aspect("equal")
        ax.set(title=f"{key} · X/Y/Z {dims[0]:g}/{dims[1]:g}/{dims[2]:g} мм",
               xlabel=f"{'XYZ'[u]} от базовой грани, мм",ylabel=f"{'XYZ'[v]} от базовой грани, мм")
        ax.grid(alpha=0.16)
        for row in slot_rows:
            if row["receiver"]!=key or row["keyed_part"] not in names:
                continue
            axis="XY".index(row["normal_axis"])
            uv=1-axis
            plane=float(row["plane_mm"])-bounds[axis]
            center=float(row["other_axis_center_mm"])-bounds[uv]
            z0=float(row["z0_mm"])-bounds[2]
            detail.append(f"{key}: {'XY'[axis]}={plane:g}, ось {'XY'[uv]}={center:g}, низ Z={z0:g}, "
                          f"окно {row['width_mm']} × {row['height_mm']} мм")
    ax=fig.add_subplot(grid[2,:])
    ax.axis("off")
    ax.text(0,0.98,"Координаты от минимальных X/Y/Z каждой детали. Проекции без условных скрытых линий.\n"
            +"\n".join(detail),va="top",fontsize=8,linespacing=1.3)
    pdf.savefig(fig)


def checks_and_export(step, output):
    with step.open("rb") as stream:
        assert hashlib.file_digest(stream,"sha256").hexdigest()=="754f27f871668614de578936440a307b49fbfd762c107e96fdaee84a930a261b"
    project=leaf_shapes(cq.Assembly.importStep(str(step)))
    assert len(project)==420
    rcParams["pdf.fonttype"]=42
    results=[]
    with (step.parent/"slot_map.csv").open() as stream:
        slot_rows=list(csv.DictReader(stream))
    with PdfPages(output/"CAD01_G10_пробные_узлы.pdf",metadata={"Title":"CAD01 G10 REVIEW coupons"}) as pdf:
        for i,(tag,title,items,stages,notes) in enumerate(SPECS):
            shapes=[]
            group=cq.Assembly(name=tag)
            for name,b in items:
                shape=project[name] if b is None else project[name].intersect(solid_bounds(b))
                assert valid(shape), name
                shapes.append(shape)
                group.add(shape,name=name.split("/")[-1])
            root=cq.Assembly(name="CAD01_G10_REVIEW")
            root.add(group)
            roundtrip(output/f"{tag}_REVIEW.step",root,leaf_shapes(root))
            measurements=[]
            for title_stage,moving,offset,fixed,travel in stages:
                vmax=0
                assert cq.Vector(*offset).Length == travel
                samples=travel*2+1
                for n in range(samples):
                    shift=cq.Vector(*(v*n/(samples-1) for v in offset))
                    flowing=shapes[moving].translate(shift)
                    vmax=max(vmax,*(flowing.intersect(shapes[f]).Volume() for f in fixed))
                assert vmax<0.001,(tag,title_stage,vmax)
                measurements.append({"stage":title_stage,"moving":items[moving][0],
                                     "fixed":[items[f][0] for f in fixed],"steps":samples,
                                     "travel_mm":travel,"max_overlap_mm3":round(vmax,7)})
            results.append({"coupon":tag,"part_ids":[k for k,_ in items],"step_round_trip":"PASS",
                            "section_bounds_mm":[limits(shape) for shape in shapes],
                            "sampled_trajectory":measurements})
            fig=Figure(figsize=(11.69,8.27),layout="constrained")
            fig.suptitle(f"{tag} · {title} · REVIEW, ДЛЯ ТЕХНОЛОГИЧЕСКОЙ ПРОБЫ",fontsize=14)
            ax, description=fig.subplots(2,1,height_ratios=[1,1.3])
            colors=["#294f7d","#ae5424","#54723e","#88507c"]
            if i==0:
                plot_section(ax,shapes,colors,0,517,1,2)
            elif i==1:
                plot_section(ax,shapes,colors,2,1615,0,1)
            else:
                plot_section(ax,shapes,colors,0,15,1,2)
            ax.set_title("Разрез сборки из STEP. Синий — базовая труба, терракотовый — вводимая деталь")
            description.axis("off")
            description.text(0,0.98,"Детали: "+", ".join(k for k,_ in items)+"\n\n"
                             +"\n".join(notes)+"\n\nДопустимые отклонения и критерии нагрузки согласовать по пробе.",
                             va="top",fontsize=10,linespacing=1.5)
            pdf.savefig(fig)
            detail_page(pdf,tag,items,shapes,slot_rows)
    (output/"coupon-checks.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    checks_and_export(args.step,args.output)
