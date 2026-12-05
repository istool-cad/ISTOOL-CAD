"""Crop measured CAD joints for assembled, exploded and section views."""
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
from build_dfm import limits,solid_bounds

CASES={
    "9c158813":[(71,[95],"Непрерывная горизонталь над стойкой"),
                (166,[95,144,164],"Две горизонтали и отдельное короткое тело")],
    "475adcfb":[(73,[5],"Продолжение стойки; верх короткого тела замкнут в B-rep")],
    "c7bd83ed":[(74,[86],"Горизонталь полностью перекрывает торец"),
                (91,[110],"Короткая вставка у торца; перекрытие неполное")],
    "07de1af9":[(19,[38,39],"Короткие верхние детали; остаётся открытая зона"),
                (144,[65,140],"Вставка и горизонталь; перекрытие неполное")],
}
COLORS=["#264e76","#bc522c","#4b783c","#865a88"]


def draw_edges(ax,shape,project,color):
    for edge in shape.Edges():
        vertices,_=edge.sample(2 if edge.geomType()=="LINE" else 24)
        xy=[project(*v.toTuple()) for v in vertices]
        if edge.IsClosed():
            xy.append(xy[0])
        ax.plot([v[0] for v in xy],[v[1] for v in xy],color=color,linewidth=.7)


def draw(references,survey,output):
    rcParams["pdf.fonttype"]=42
    table={row["sha256"][:8]:row for row in json.loads(survey.read_text())}
    with PdfPages(output,metadata={"Title":"CAD01 G11 surveyed upper junctions"}) as pdf:
        for path in sorted(references.glob("*.step")):
            with path.open("rb") as stream:
                short=hashlib.file_digest(stream,"sha256").hexdigest()[:8]
            parts=cq.importers.importStep(str(path)).solids().vals()
            for host,mates,title in CASES[short]:
                b=limits(parts[host-1])
                x,y,z=(b[0]+b[3])/2,(b[1]+b[4])/2,b[5]
                roi=solid_bounds((b[0]-50,b[1]-50,z-65,b[3]+50,b[4]+50,z+85))
                geoms=[parts[i-1].intersect(roi) for i in [host,*mates]]
                actual=next(r for r in table[short]["tops"] if r["upright"]==host)
                fig=Figure(figsize=(11.69,8.27),layout="constrained")
                grid=fig.add_gridspec(2,3,height_ratios=[4,1])
                fig.suptitle(f"STEP {short} · {host} / {', '.join(map(str,mates))} · {title}",fontsize=13)
                for col,caption in enumerate(("Собрано","Разнесено условно","Вертикальный разрез")):
                    ax=fig.add_subplot(grid[0,col])
                    ax.set_title(caption); ax.set_aspect("equal")
                    ax.set_xlabel("мм"); ax.set_ylabel("мм")
                    for index,shape in enumerate(geoms):
                        color=COLORS[index]
                        if col==2:
                            cutting=cq.Face.makePlane(basePnt=(x,y,z),dir=(0,1,0))
                            cut=shape.intersect(cutting)
                            draw_edges(ax,cut,lambda xx,yy,zz:(xx-x,zz-z),color)
                        else:
                            offset=index*26 if col else 0
                            draw_edges(ax,shape,lambda xx,yy,zz:
                                       (xx-x-0.54*(yy-y),zz-z+0.30*(xx-x+yy-y)+offset),color)
                notes=fig.add_subplot(grid[1,:]); notes.axis("off")
                values=[f"Стойка {host}: сечение по габариту {b[3]-b[0]:.2f} × {b[4]-b[1]:.2f} мм; верх Z={z:.2f} мм.",
                        f"Площадь отверстия {actual.get('interior_mm2',0):.3f} мм²; покрытие соседями (объединение) "
                        f"{actual.get('combined_cover_percent',0):.3f}%."]
                for mate,shape in zip(mates,geoms[1:]):
                    a=limits(shape)
                    values.append(f"{mate}: фрагмент {a[3]-a[0]:.2f} × {a[4]-a[1]:.2f} × {a[5]-a[2]:.2f} мм.")
                notes.text(0,.98,"\n".join(values)+"\nЦвета различают исходные тела. Разнесение показывает детали, "
                           "последовательность и швы исходника не подтверждены.",va="top",fontsize=9)
                pdf.savefig(fig)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references",type=Path)
    parser.add_argument("survey",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    draw(args.references,args.survey,args.output)
