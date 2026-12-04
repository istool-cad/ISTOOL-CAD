"""Build a REVIEW assembly over the exact V1.2 solid geometry."""
import argparse
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path

import cadquery as cq
from OCP.BRepCheck import BRepCheck_Analyzer

# Numerical comparison thresholds for nominal CAD only, not shop tolerances.
LINEAR_EPS = 1e-5
VOLUME_EPS = 1e-3
BASE_SECTIONS = {"A": 115, "B": 130, "C": 97, "Ceiling_extensions": 6, "Panels": 54}


def limits(shape):
    box = shape.BoundingBox()
    return (box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax)


def intersects_box(a, b):
    return all(min(a[i + 3], b[i + 3]) - max(a[i], b[i]) > LINEAR_EPS for i in range(3))


def size(bounds):
    return [round(bounds[i + 3] - bounds[i], 6) for i in range(3)]


def tube(x, y, z, profile):
    outer, wall, length = (
        profile["outer_mm"], profile["wall_mm_review_only"], profile["length_mm"]
    )
    assert 0 < 2 * wall < outer and length > 0
    inner = outer - 2 * wall
    return (
        cq.Workplane("XY").rect(outer, outer).rect(inner, inner)
        .extrude(length).translate((x, y, z)).val()
    )


def box(x, y, z, width, depth, height):
    return cq.Workplane("XY").box(width, depth, height, centered=(True, True, False)).translate(
        (x, y, z)
    ).val()


def leaf_shapes(assembly):
    return {
        f"{group.name}/{child.name}": child.obj.moved(group.loc * child.loc)
        for group in assembly.children for child in group.children
    }


def cylinders(shape):
    for face in shape.Faces():
        if face.geomType() == "CYLINDER":
            cylinder = face._geomAdaptor().Cylinder()
            axis = cylinder.Axis().Direction()
            yield cylinder.Radius() * 2, (axis.X(), axis.Y(), axis.Z()), face.Center().toTuple()


def cylinder_signature(shape):
    return sorted(
        (round(diameter, 5), *(round(value, 5) + 0.0 for value in axis + center))
        for diameter, axis, center in cylinders(shape)
    )


def joint_rows(parts):
    rows = []
    for insert_key, insert in parts.items():
        if "/insert_" not in insert_key:
            continue
        section, name = insert_key.split("/")
        stand, receiver = name.removeprefix("insert_").split("_")
        spacer_key = f"{section}/spacer_{stand}_{receiver}"
        (receiver_key,) = [key for key in parts if key.endswith("/" + receiver)]
        locations = []
        for shape, expected in ((insert, 9.3), (parts[spacer_key], 15), (parts[receiver_key], 6.5)):
            axes = sorted(
                (round(center[0], 5), round(center[2], 5))
                for diameter, axis, center in cylinders(shape)
                if abs(diameter - expected) < LINEAR_EPS and abs(abs(axis[1]) - 1) < LINEAR_EPS
            )
            locations.append(axes)
        assert len(locations[0]) == 2 and locations[0] == locations[1] == locations[2], insert_key
        rows.extend([insert_key, spacer_key, receiver_key, x, z, 9.3, 15, 6.5] for x, z in locations[0])
    assert len(rows) == 44, len(rows)
    return rows


def nominal_cut_rows(parts):
    for key, shape in parts.items():
        _, name = key.split("/")
        dims = size(limits(shape))
        if name.startswith(("T", "CIN_", "CGD_", "insert_")):
            yield [key, 1, profile_for(key), max(dims), "REVIEW envelope only"]
        elif name.startswith("CPL_"):
            yield [key, 1, profile_for(key), "", "blank only; no anchor drilling"]


def write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(rows)


def collisions(parts):
    bounds = {key: limits(shape) for key, shape in parts.items()}
    overlaps = []
    candidates = 0
    for key_a, key_b in itertools.combinations(parts, 2):
        if intersects_box(bounds[key_a], bounds[key_b]):
            candidates += 1
            volume = parts[key_a].intersect(parts[key_b]).Volume()
            if volume > VOLUME_EPS:
                inherited = not (key_a.startswith("Ceiling_REVIEW/") or key_b.startswith("Ceiling_REVIEW/"))
                overlaps.append([key_a, key_b, round(volume, 6), inherited])
    return candidates, overlaps


def profile_for(key):
    group, name = key.split("/")
    if group == "Panels":
        return "panel, baseline; grade unverified"
    if name.startswith("T"):
        return "30x30x2 structural tube; grade unverified"
    if name.startswith("insert_"):
        return "20x20x2 nominal tube; grade unverified"
    if name.startswith("CPL_"):
        return "80x80x4 REVIEW plate; grade unverified"
    if name.startswith(("CIN_", "CGD_")):
        return "REVIEW square tube; grade unverified"
    return "baseline accessory; grade unverified"


def build(source, config, output):
    with source.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == config["baseline_step_sha256"]
    original = cq.Assembly.importStep(str(source))
    assert {g.name: len(g.children) for g in original.children} == BASE_SECTIONS
    base = leaf_shapes(original)
    assert len(base) == 402 and all(len(s.Solids()) == 1 for s in base.values())
    assert sum("SupportShelf" in name for name in base) == 162
    floor_lift = config["estimated_frame_lift_mm"]
    lower = config["lower_insert"]
    upper = config["upper_guide"]
    plate = config["plate"]
    frame_top = config["frame_top_z_mm"]
    assert set(config["drive_axes"]) == {f"T{i}" for i in range(137, 143)}
    assert set(config["point_heights_mm"]) <= set(config["drive_axes"])
    assert 0 < lower["engagement_in_frame_mm"] < lower["length_mm"]
    assert 0 < lower["outer_mm"] < 26 and 0 < upper["outer_mm"] < 26

    extension_config = config["extension"]
    baseline_length = extension_config["baseline_length_mm"]
    shortening = extension_config["shorten_from_top_mm"]
    assert 0 <= shortening < baseline_length
    extension_length = baseline_length - shortening
    z_top = frame_top + extension_length
    extension_group = original.objects["Ceiling_extensions"]

    nodes = {}
    hardware = cq.Assembly(name="Ceiling_REVIEW")
    for extension, (x, y) in config["drive_axes"].items():
        extension_key = f"Ceiling_extensions/{extension}"
        original_extension = base[extension_key]
        extension_box = limits(original_extension)
        assert all(math.isclose(actual, expected, abs_tol=LINEAR_EPS) for actual, expected in zip(
            extension_box, (x - 15, y - 15, frame_top, x + 15, y + 15, frame_top + baseline_length)
        ))
        if shortening:
            # Trim the actual V1.2 solid at the upper end, preserving its position and section.
            trim_tool = box(x, y, z_top, 32, 32, shortening + 1)
            trimmed = original_extension.cut(trim_tool)
            assert len(trimmed.Solids()) == 1
            trimmed_box = limits(trimmed)
            assert all(math.isclose(a, b, abs_tol=LINEAR_EPS)
                       for a, b in zip(trimmed_box, (*extension_box[:5], z_top)))
            leaf = original.objects[extension_key]
            leaf.obj = trimmed.moved((extension_group.loc * leaf.loc).inverse)
            base[extension_key] = trimmed
        height = config["point_heights_mm"].get(extension, config["review_reference_height_mm"])
        plate_top = height - floor_lift
        plate_bottom = plate_top - plate["thickness_mm"]
        protrusion = plate_bottom - z_top
        engagement = upper["length_mm"] - protrusion
        end_of_lower_insert = frame_top + lower["length_mm"] - lower["engagement_in_frame_mm"]
        guide_bottom = plate_bottom - upper["length_mm"]
        assert 0 <= protrusion < upper["length_mm"] and guide_bottom > end_of_lower_insert
        lower_z = frame_top - lower["engagement_in_frame_mm"]
        hardware.add(tube(x, y, lower_z, lower), name=f"CIN_{extension}", color=cq.Color(0.95, 0.60, 0.13))
        hardware.add(tube(x, y, guide_bottom, upper), name=f"CGD_{extension}", color=cq.Color(0.2, 0.75, 0.85))
        hardware.add(box(x, y, plate_bottom, plate["width_mm"], plate["width_mm"], plate["thickness_mm"]),
                     name=f"CPL_{extension}", color=cq.Color(0.2, 0.75, 0.85))
        nodes[extension] = {
            "xy_mm": [x, y], "assumed_floor_to_ceiling_mm": height,
            "height_point_supplied": extension in config["point_heights_mm"],
            "guide_exposed_mm": protrusion, "guide_engagement_mm": engagement,
            "lower_overlap_frame_and_extension_mm": [
                lower["engagement_in_frame_mm"], lower["length_mm"] - lower["engagement_in_frame_mm"]
            ],
            "ideal_clearance_per_side_lower_upper_mm": [(26 - lower["outer_mm"]) / 2, (26 - upper["outer_mm"]) / 2],
            "plate_has_anchor_holes": False,
            "nominal_plate_to_guide_contact_area_mm2": (
                upper["outer_mm"] ** 2 - (upper["outer_mm"] - 2 * upper["wall_mm_review_only"]) ** 2
            ),
            "plate_edge_to_guide_outer_face_mm": (plate["width_mm"] - upper["outer_mm"]) / 2,
            "ideal_overhead_to_drop_sleeve_over_lower_insert_mm": (
                plate_top - (z_top + end_of_lower_insert - frame_top)
            )
        }
        # A filled section is a conservative axial envelope for each hollow insert.
        for label, width, start_z, end_z in [
            ("lower_drop_into_frame", lower["outer_mm"], lower_z, frame_top),
            ("extension_lower_interface", lower["outer_mm"], frame_top, end_of_lower_insert),
            ("guide_drop_into_extension", upper["outer_mm"], guide_bottom, z_top),
        ]:
            envelope = box(x, y, start_z, width, width, end_z - start_z)
            matches = [
                key for key, shape in base.items()
                if intersects_box(limits(envelope), limits(shape))
                and envelope.intersect(shape).Volume() > VOLUME_EPS
            ]
            nodes[extension][label + "_obstructions"] = matches

    sensitivity = []
    for height in config["ceiling_measurements_mm_unmapped"]:
        ceiling_z = height - floor_lift
        protrusion = ceiling_z - plate["thickness_mm"] - z_top
        sensitivity.append({
            "unmapped_height_mm": height, "exposed_guide_mm": protrusion,
            "guide_engagement_mm": upper["length_mm"] - protrusion,
            "bare_sleeve_drop_overhead_mm": ceiling_z - (
                z_top + lower["length_mm"] - lower["engagement_in_frame_mm"]
            )
        })
    original.name = "CAD01_V13_REVIEW_NOT_FOR_PRODUCTION"
    original.add(hardware)
    parts = leaf_shapes(original)
    assert len(parts) == 420
    invalid = [key for key, shape in parts.items() if not BRepCheck_Analyzer(shape.wrapped).IsValid()]
    assert not invalid, invalid
    sections = {}
    for section in ("A", "B", "C"):
        shapes = [shape for key, shape in base.items() if key.startswith(section + "/")]
        sections[section] = size(limits(cq.Compound.makeCompound(shapes)))
    assert list(sections.values()) == [[1850, 550, 2030], [1395, 550, 2030], [1700, 550, 2030]]
    step = output / "CAD01_V13_REVIEW.step"
    original.export(str(step), exportType="STEP")
    restored = leaf_shapes(cq.Assembly.importStep(str(step)))
    assert restored.keys() == parts.keys()
    for key, shape in parts.items():
        reloaded = restored[key]
        assert len(reloaded.Solids()) == 1 and BRepCheck_Analyzer(reloaded.wrapped).IsValid(), key
        assert math.isclose(shape.Volume(), reloaded.Volume(), rel_tol=1e-8, abs_tol=VOLUME_EPS), key
        for a, b in [
            (limits(shape), limits(reloaded)),
            (shape.Center().toTuple(), reloaded.Center().toTuple()),
        ]:
            assert all(math.isclose(x, y, abs_tol=LINEAR_EPS) for x, y in zip(a, b)), key
        assert cylinder_signature(shape) == cylinder_signature(reloaded), key

    joint_locations = joint_rows(parts)
    write_csv(output / "joint_hole_axes.csv", ["insert", "spacer", "receiver", "x_mm", "z_mm",
              "insert_diameter_mm", "spacer_diameter_mm", "receiver_diameter_mm"], joint_locations)
    write_csv(output / "cut_register_REVIEW.csv", ["part", "qty", "profile", "nominal_length_mm", "status"],
              nominal_cut_rows(parts))
    candidates, overlaps = collisions(parts)
    write_csv(output / "collisions.csv", ["part_a", "part_b", "intersection_mm3", "both_inherited"], overlaps)
    write_csv(output / "bom.csv", ["id", "qty", "profile_material_status", "xmin", "ymin", "zmin",
                                             "xmax", "ymax", "zmax", "nominal_volume_mm3"],
              [[key, 1, profile_for(key), *[round(x, 5) for x in limits(shape)], round(shape.Volume(), 5)]
               for key, shape in parts.items()])
    hole_rows = [
        [key, round(diameter, 5), *map(lambda value: round(value, 6), axis),
         *map(lambda value: round(value, 5), center)]
        for key, shape in parts.items() for diameter, axis, center in cylinders(shape)
    ]
    write_csv(output / "cylindrical_faces.csv", ["part", "diameter_mm", "axis_dx", "axis_dy", "axis_dz",
                                                            "face_center_x", "face_center_y", "face_center_z"], hole_rows)
    report = {
        "revision": config["revision"], "release": "BLOCKED",
        "baseline_sha256": config["baseline_step_sha256"], "baseline_retained_ids": len(base),
        "unmodified_baseline_bodies": len(base) - (len(nodes) if shortening else 0),
        "extension_baseline_length_mm": baseline_length,
        "extension_length_mm": extension_length,
        "extension_shortened_from_top_mm": shortening,
        "components": len(parts), "baseline_group_counts": BASE_SECTIONS,
        "transport_sections_A_B_C_mm": sections,
        "baseline_frame_mm": size(limits(cq.Compound.makeCompound(
            [shape for key, shape in base.items() if not key.startswith("Ceiling_extensions/")]
        ))),
        "installed_review_envelope_without_feet_mm": size(limits(cq.Compound.makeCompound(list(parts.values())))),
        "step_roundtrip": "PASS: all named bodies preserved, valid, with matching bounds, centroids, volumes and cylindrical geometry",
        "volume_collision_pairs_examined": candidates, "positive_volume_collisions": len(overlaps),
        "inherited_collision_pairs": sum(row[3] for row in overlaps),
        "new_parts_collision_pairs": sum(not row[3] for row in overlaps),
        "verified_coaxial_T_joint_fastener_paths": len(joint_locations),
        "cylindrical_face_rows_not_hole_count": len(hole_rows),
        "unmapped_height_sensitivity_no_tool_or_hand_allowance": sensitivity,
        "nodes": nodes
    }
    (output / "checks.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline_step", type=Path)
    parser.add_argument("output_directory", type=Path)
    parser.add_argument("--parameters", type=Path, default=Path(__file__).with_name("parameters.json"))
    args = parser.parse_args()
    args.output_directory.mkdir(parents=True, exist_ok=True)
    build(args.baseline_step, json.loads(args.parameters.read_text()), args.output_directory)
