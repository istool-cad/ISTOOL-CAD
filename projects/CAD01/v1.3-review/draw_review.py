"""Generate a schematic review drawing from the checked assembly and parameters."""
import argparse
import csv
import json
from pathlib import Path

from matplotlib import rcParams
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle


def rect(ax, x, y, width, height, color, alpha=0.75):
    ax.add_patch(Rectangle((x, y), width, height, facecolor=color, edgecolor=color, alpha=alpha))


def draw(output, parameters):
    rcParams["pdf.fonttype"] = 42
    checks = json.loads((output / "checks.json").read_text())
    with (output / "bom.csv").open() as stream:
        parts = list(csv.DictReader(stream))
    with PdfPages(output / "CAD01_V13_assembly_REVIEW.pdf", metadata={"Title": "CAD01 V1.3 REVIEW"}) as pdf:
        sheet = Figure(figsize=(297 / 25.4, 210 / 25.4), layout="constrained")
        sheet.suptitle("CAD01  |  V1.3 REVIEW  |  НЕ ДЛЯ ПРОИЗВОДСТВА", fontsize=14)
        ax, plan = sheet.subplots(2)
        colors = {"A": "#325785", "B": "#3b7860", "C": "#8a5b37",
                  "Ceiling_extensions": "#64748b", "Ceiling_REVIEW": "#b12432"}
        for part in parts:
            group, name = part["id"].split("/")
            if not name.startswith(("T", "CPL_")):
                continue
            x, y, z, x2, y2, z2 = (float(part[k]) for k in ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax"))
            if name.startswith("CPL_") and group == "Ceiling_REVIEW":
                rect(plan, x, y, x2 - x, y2 - y, colors[group], 0.6)
            else:
                rect(ax, x, z, x2 - x, z2 - z, colors[group], 0.7)
        for split in (1730, 3005):
            ax.axvline(split, color="#444444", linestyle="--", linewidth=0.8)
            plan.axvline(split, color="#444444", linestyle="--", linewidth=0.8)
        for midpoint, text in [(865, "A  1730"), (2367, "B  1275"), (3855, "C  1700")]:
            ax.text(midpoint, -140, text, ha="center", fontsize=9)
        plan.add_patch(Rectangle((0, 0), 4705, 550, fill=False, linewidth=0.8))
        for node, geometry in checks["nodes"].items():
            x, y = geometry["xy_mm"]
            plan.text(x, y + (75 if y > 275 else -65), node, ha="center", fontsize=8)
        ax.set(xlim=(-200, 4905), ylim=(-260, 3550), title="Фасад каркаса и удлинителей",
               ylabel="Z, мм")
        plan.set(xlim=(-200, 4905), ylim=(-120, 690), title="План потолочных пластин, положение по шести осям",
                 xlabel="X, мм", ylabel="Y, мм")
        for item in (ax, plan):
            item.set_aspect("equal")
        pdf.savefig(sheet)

        detail = Figure(figsize=(297 / 25.4, 210 / 25.4), layout="constrained")
        detail.suptitle("CAD01  |  V1.3 REVIEW  |  УЗЕЛ ПОТОЛКА И ПРОНОС", fontsize=14)
        joint, notes = detail.subplots(1, 2, width_ratios=[1, 1.2])
        guide = parameters["upper_guide"]
        insert = parameters["lower_insert"]
        plate = parameters["plate"]
        point = checks["nodes"]["T137"]
        top = parameters["frame_top_z_mm"]
        extension_length = checks["extension_length_mm"]
        z_extension = top + extension_length
        z_roof = point["assumed_floor_to_ceiling_mm"] - parameters["estimated_frame_lift_mm"]
        # The two visible walls depict an axial section, not an exterior view.
        for start, stop, outer, wall, color in [
            (top - 260, top, 30, 2, "#325785"),
            (top, z_extension, 30, 2, "#64748b"),
            (top - insert["engagement_in_frame_mm"], top + insert["length_mm"] - insert["engagement_in_frame_mm"],
             insert["outer_mm"], insert["wall_mm_review_only"], "#dc8b1c"),
            (z_roof - plate["thickness_mm"] - guide["length_mm"], z_roof - plate["thickness_mm"],
             guide["outer_mm"], guide["wall_mm_review_only"], "#158392"),
        ]:
            for x in (-outer / 2, outer / 2 - wall):
                rect(joint, x, start, wall, stop - start, color)
        rect(joint, -plate["width_mm"] / 2, z_roof - plate["thickness_mm"], plate["width_mm"],
             plate["thickness_mm"], "#b12432")
        for z, label in [(top, "стык стойки и удлинителя"), (z_extension, "торец удлинителя"),
                         (z_roof, "верх пластины")]:
            joint.axhline(z, color="#444444", linestyle="--", linewidth=0.7)
            joint.text(24, z + 12, label, fontsize=8)
        joint.set(xlim=(-65, 112), ylim=(1730, 3450), xlabel="местная X, мм", ylabel="Z, мм",
                  title="Осевое сечение T137, масштабы осей различаются")
        notes.axis("off")
        notes.text(0, 0.97, f"""Номинальная сборка REVIEW
Каркас 4705 × 550 × 2030 мм без опор.
Удлинители 30 × 30 × 2, L{extension_length:g}, 6 шт.
Вкладыши и направляющие 25 × 25, L400, по 6 шт.
Стенка 2 мм для проверки геометрии.
Пластины 80 × 80 × 4, 6 шт., без отверстий.

Пример при отметке {point["assumed_floor_to_ceiling_mm"]:g} мм и подъёме рамы {parameters["estimated_frame_lift_mm"]:g} мм
Нижний вкладыш 200 + 200 мм.
Выход направляющей {point["guide_exposed_mm"]:g} мм, заход {point["guide_engagement_mm"]:g} мм.
Подтвердить ход, стопор, шов, опоры и анкеровку.

Транспортные огибающие A / B / C
1850 / 1395 / 1700 × 550 × 2030 мм.
Удлинители и потолочные детали отдельно.
Камера. Номинально 2030 вдоль 4200, ширина до
1850, высота 550. Замерить проём и подвес.
Лифт. Назначение 2099 / 1370 мм не подтверждено.
Необходима проверка обеих дверей и манёвра.

Материалы, допускаемые нагрузки, допуски,
крепёж и сварка подлежат согласованию.""", va="top", fontsize=10, linespacing=1.45)
        pdf.savefig(detail)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    parser.add_argument("--parameters", type=Path, default=Path(__file__).with_name("parameters.json"))
    args = parser.parse_args()
    draw(args.output_directory, json.loads(args.parameters.read_text()))
