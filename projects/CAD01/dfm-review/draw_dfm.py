"""Generate review drawings with measured sections from the reimported STEP."""
import argparse
import csv
import json
from pathlib import Path

import cadquery as cq
from matplotlib import rcParams
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

from build_dfm import leaf_shapes, limits


def plot_section(ax, parts, colors, cut_axis, at, horizontal, vertical):
    point = [0,0,0]
    point[cut_axis] = at
    normal = [0,0,0]
    normal[cut_axis] = 1
    plane = cq.Face.makePlane(basePnt=tuple(point), dir=tuple(normal))
    origin = limits(parts[0])
    for shape,color in zip(parts,colors):
        section = shape.intersect(plane)
        assert section.Edges(), (cut_axis, at)
        for edge in section.Edges():
            line = edge.geomType()=="LINE"
            vertices,_ = edge.sample(2 if line else 40)
            coords = [v.toTuple() for v in vertices]
            if edge.IsClosed():
                coords.append(coords[0])
            ax.plot([v[horizontal]-origin[horizontal] for v in coords],
                    [v[vertical]-origin[vertical] for v in coords], color=color, linewidth=1.2)
    ax.set_aspect("equal")
    ax.grid(alpha=0.16)
    ax.set(xlabel=f"местная {'XYZ'[horizontal]}, мм", ylabel=f"местная {'XYZ'[vertical]}, мм")


def write_pdf(output):
    rcParams["pdf.fonttype"] = 42
    parts = leaf_shapes(cq.Assembly.importStep(str(output/"CAD01_FULL_DFM_REVIEW.step")))
    summary = json.loads((output/"checks.json").read_text())
    with (output/"joint_map.csv").open() as f:
        joints = list(csv.DictReader(f))
    colors = ["#294f7d","#ae5424"]
    with PdfPages(output/"CAD01_FULL_DFM_REVIEW.pdf",metadata={"Title":"CAD01 DFM REVIEW"}) as pdf:
        fig = Figure(figsize=(11.69,8.27),layout="constrained")
        fig.suptitle("CAD01 · DFM REVIEW · НЕ ДЛЯ ПРОИЗВОДСТВА",fontsize=15)
        ax = fig.subplots()
        for key,shape in parts.items():
            group,name = key.split("/")
            if not name.startswith("T"):
                continue
            x, _, z, xx, _, zz = limits(shape)
            ax.fill([x,xx,xx,x],[z,z,zz,zz],
                    color={"A":"#325785","B":"#3b7860","C":"#8a5b37","Ceiling_extensions":"#64748b"}[group],
                    alpha=0.65)
        for boundary in (1730,3005):
            ax.axvline(boundary,color="#303946",linestyle="--",linewidth=1)
        for x,text in ((865,"A  1730"),(2367,"B  1275"),(3855,"C  1700")):
            ax.text(x,-130,text,ha="center")
        ax.set(xlim=(-160,4865),ylim=(-250,3370),xlabel="X, мм",ylabel="Z, мм",aspect="equal",
               title="Фасад каркаса. Стыки секций X=1730 и 3005 мм")
        ax.text(0.01,0.98,f"{summary['modified']} изменённых тел · {summary['bodies']} тел после импорта STEP",
                transform=ax.transAxes,va="top")
        pdf.savefig(fig)

        fig = Figure(figsize=(11.69,8.27),layout="constrained")
        fig.suptitle("CAD01 · РАЗРЕЗЫ ФАКТИЧЕСКОЙ ГЕОМЕТРИИ · REVIEW",fontsize=14)
        axes = fig.subplots(2,2)
        tab = next(r for r in joints if r["type"]=="shelf tab" and r["after"].startswith("through"))
        tab_id,host = tab["parts"].split(" | ")
        a = limits(parts[tab_id])
        ax=axes[0,0]
        plot_section(ax,[parts[host],parts[tab_id]],colors,0,(a[0]+a[3])/2,1,2)
        ax.set_title(f"Сквозное ушко · {tab_id.split('/')[1]} / {host.split('/')[1]}",fontsize=10)
        ax.set_ylim(a[2]-limits(parts[host])[2]-7,a[2]-limits(parts[host])[2]+9)
        joint = next(r for r in joints if r["type"]=="T joint middle tier" and r["after"].startswith("through"))
        insert,stand,_,_ = joint["parts"].split(" | ")
        a=limits(parts[insert]); b=limits(parts[stand])
        ax=axes[0,1]
        plot_section(ax,[parts[stand],parts[insert]],colors,1,(a[1]+a[4])/2,0,2)
        ax.set_xlim(-5,70); ax.set_ylim(a[2]-b[2]-8,a[5]-b[2]+8)
        ax.set_title(f"Закладная / стойка · {stand.split('/')[1]}",fontsize=10)
        rung = next((r for r in joints if r["type"]=="transverse tube" and r["after"].startswith("2 tongues")),None)
        ax=axes[1,0]
        if rung:
            member,post,_=rung["parts"].split(" | ")
            a=limits(parts[member]); b=limits(parts[post])
            plot_section(ax,[parts[post],parts[member]],colors,0,(a[0]+a[3])/2,1,2)
            ax.set_xlim(16,54); ax.set_ylim(a[2]-b[2]-6,a[5]-b[2]+6)
            ax.set_title(f"Два шипа поперечины · {member.split('/')[1]} / {post.split('/')[1]}",fontsize=10)
        else:
            ax.axis("off")
        ax=axes[1,1]
        ax.axis("off")
        ax.text(0,0.98,"Синий — труба или стойка\nТерракотовый — вводимая деталь\n\n"
                "Посадки в идеализированном STEP.\n"
                "До резки проверить реальный шов, радиусы,\n"
                "ширину реза, углы, покрытие и базирование.\n"
                "Сварочные размеры не назначены.",va="top",linespacing=1.5)
        pdf.savefig(fig)

        fig = Figure(figsize=(11.69,8.27),layout="constrained")
        fig.suptitle("CAD01 · СБОРКА И КОНТРОЛЬ ОПЕРАЦИЙ · REVIEW",fontsize=14)
        ax=fig.subplots()
        ax.axis("off")
        blocks=[
            ("Ушки и закладные", "Разнести операции для свободного доступа. Ушко вводить с внутренней стороны через две стенки.\n"
             "Базировать по нижней кромке и контролировать вылет и ось Ø5,5. Прихватить с дальней стороны.\n"
             "Для закладной выставить вылет по упору, прихватить при опоре на обе стенки.\n"
             "Доступ, режим сварки и плоскую зачистку проверить на образце."),
            ("Поперечины и рамы", "Разложить поперечины в кондукторе. Подвести стойки навстречу вдоль Y, затем зафиксировать.\n"
             "Замерить диагонали и щели, прихватывать симметрично. Контролировать увод после остывания.\n"
             "Верхние и нижние поперечины оставлены стыковыми возле торцов стоек."),
            ("Панели и монтаж", "После сварки и зачистки проверить фактическую ось отверстия относительно торца панели.\n"
             "Согласовать крепёж и присадку. Подтвердить пронос через обе двери лифта и подвес камеры.\n"
             "Удлинители L1110 монтируются отдельно. Стопор и анкеры требуют согласования."),
        ]
        for y,(title,body) in zip((0.93,0.62,0.32),blocks):
            ax.text(0.03,y,title,fontsize=13,weight="bold",va="top")
            ax.text(0.03,y-0.055,body,fontsize=10,va="top",linespacing=1.5)
        pdf.savefig(fig)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    write_pdf(parser.parse_args().output)
