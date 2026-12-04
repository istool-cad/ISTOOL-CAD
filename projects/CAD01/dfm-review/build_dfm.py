"""Experimental, full-assembly DFM geometry; verify before fabrication."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import sys

import cadquery as cq
from OCP.BRepCheck import BRepCheck_Analyzer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v1.3-review"))
from build_review import (
    VOLUME_EPS, box, cylinder_signature, cylinders, intersects_box, joint_rows,
    leaf_shapes, limits, nominal_cut_rows, profile_for, size, write_csv,
)

EPS = 1e-5


def solid_bounds(b):
    return box((b[0]+b[3])/2, (b[1]+b[4])/2, b[2], b[3]-b[0], b[4]-b[1], b[5]-b[2])


def valid(shape):
    return len(shape.Solids()) == 1 and BRepCheck_Analyzer(shape.wrapped).IsValid()


def collision_hits(candidate, parts, excluded):
    b = limits(candidate)
    return [
        key for key, shape in parts.items()
        if key not in excluded and intersects_box(b, limits(shape))
        and candidate.intersect(shape).Volume() > VOLUME_EPS
    ]


def record(rows, family, ids, source, before, after, check, blocker):
    rows.append([family, " | ".join(ids), source, before, after, check, blocker])


def through_tabs(parts, p, rows, slots):
    """Replace side-welded tabs with keyed through-plates reusing the original holes."""
    longitudinal = {
        key: limits(shape) for key, shape in parts.items()
        if key.split("/")[-1].startswith("T") and size(limits(shape))[0] > 30
    }
    for key in [key for key in parts if "/SupportShelf" in key]:
        tab = parts[key]
        x0, y0, z0, x1, y1, z1 = limits(tab)
        center_x = (x0 + x1) / 2
        front = "front" in key
        direction = 1 if front else -1
        near, free = (y0, y1) if front else (y1, y0)
        hosts = {
            k: b for k, b in longitudinal.items()
            if key.split("/")[0] == k.split("/")[0]
            and abs(b[4 if front else 1] - near) < EPS
            and b[0] + p["tab_slot_side_mm"] < x0 and x1 < b[3] - p["tab_slot_side_mm"]
            and b[2] + EPS < z0 < z1 < b[5] - p["tab_slot_top_mm"]
        }
        if len(hosts) != 1:
            record(rows, "shelf tab", [key], "IMG_8509 02:38–03:20", "side-welded",
                   "retain", f"unique receiver count {len(hosts)}", "find unambiguous slot receiver")
            continue
        host, b = next(iter(hosts.items()))
        far = b[1 if front else 4]
        added = solid_bounds((x0, min(far, near), z0, x1, max(far, near), z1))
        replacement = tab.fuse(added).clean()
        setback = p["tab_corner_setback_mm"]
        # Clip only the two exposed corners on the panel side; retain the drilled face.
        for edge_x, sign in ((x0, 1), (x1, -1)):
            cutter = (
                cq.Workplane("XY").workplane(offset=z0 - 1)
                .polyline([(edge_x, free), (edge_x + sign * setback, free),
                           (edge_x, free - direction * setback)])
                .close().extrude(z1 - z0 + 2).val()
            )
            replacement = replacement.cut(cutter)
        side = p["tab_slot_side_mm"]
        top = p["tab_slot_top_mm"]
        slot = solid_bounds((x0-side, b[1]-1, z0, x1+side, b[4]+1, z1+top))
        old_host = parts[host]
        receiver = old_host.cut(slot).clean()
        expected_cut = 4 * (x1 - x0 + 2 * side) * (z1 - z0 + top)
        envelope = solid_bounds((x0, min(far, free) if front else free-abs(near-far),
                                 z0, x1, free+abs(near-far) if front else max(far, free), z1))
        # Shelf panels are installed after the bare steel assembly.
        obstacles = collision_hits(envelope, parts, {key, host, *(k for k in parts if k.startswith("Panels/"))})
        ok = (valid(receiver) and valid(replacement) and not obstacles
              and abs(old_host.Volume() - receiver.Volume() - expected_cut) < VOLUME_EPS
              and cylinder_signature(tab) == cylinder_signature(replacement)
              and receiver.intersect(replacement).Volume() < VOLUME_EPS)
        if not ok:
            record(rows, "shelf tab", [key, host], "IMG_8509 02:38–03:20", "side-welded",
                   "retain", "blocked: " + ("; ".join(obstacles) or "geometry/bore/cut area"),
                   "verify local passage before cutting")
            continue
        parts[key], parts[host] = replacement, receiver
        for y in (b[1], b[4]):
            slots.append([host, key, "Y", y, round(center_x, 5), round(z0, 5),
                          round(x1-x0+2*side, 5), round(z1-z0+top, 5)])
        record(rows, "shelf tab", [key, host], "IMG_8509 02:38–03:20", "side-welded",
               "through both walls; far end flush; panel-side corners clipped",
               "two wall cut volumes, continuous insertion envelope and original hole checked",
               "measure seam, corner radii, kerf and back-side weld/grind access on coupon")


def stand_inserts(parts, p, rows, slots):
    """Extend to the far post face only where the existing insert nearly spans the post."""
    for key in [k for k in parts if "/insert_" in k]:
        group, name = key.split("/")
        stand, receiving_id = name.removeprefix("insert_").split("_")
        host = f"{group}/{stand}"
        (receiving,) = [k for k in parts if k.endswith("/" + receiving_id)]
        insert, post = parts[key], parts[host]
        x0, y0, z0, x1, y1, z1 = limits(insert)
        a = limits(post)
        linked = [key, host, receiving, f"{group}/spacer_{stand}_{receiving_id}"]
        if x1-x0 < 145:
            record(rows, "T joint end tier", linked, "IMG_8519 00:08–00:43", "short insert",
                   "retain geometry; dedicated stop jig",
                   "full-width passage would run close to adjoining tier and end jack",
                   "coupon and load check before introducing a second post window")
            continue
        assert abs(a[3]-a[0]-30) < EPS
        extended = insert.fuse(
            # Hollow continuation, only to the far outside face; receiving projection stays unchanged.
            solid_bounds((a[0], y0, z0, x0+0.01, y1, z1)).cut(
                solid_bounds((a[0]-1, y0+2, z0+2, x0+1, y1-2, z1-2))
            )
        ).clean() if x0 > a[0]+EPS else insert
        side, top = p["stand_slot_side_mm"], p["stand_slot_top_mm"]
        window = solid_bounds((a[0]-1, y0-side, z0, a[3]+1, y1+side, z1+top))
        receiver = post.cut(window).clean()
        # Insert from the aisle side before attaching neighboring rails; check the travel inside the post.
        passage = solid_bounds((a[0], y0, z0, a[3], y1, z1))
        obstacles = collision_hits(passage, parts, {host, key})
        if (not valid(extended) or not valid(receiver) or obstacles
            or receiver.intersect(extended).Volume() > VOLUME_EPS
            or cylinder_signature(extended) != cylinder_signature(insert)):
            record(rows, "T joint middle tier", linked, "IMG_8519 00:08–00:43", "insert into post",
                   "retain", f"blocked: {obstacles or 'solid or bore check'}", "propose alternate internal stop")
            continue
        parts[key], parts[host] = extended, receiver
        for x in (a[0], a[3]):
            slots.append([host, key, "X", x, round((y0+y1)/2, 5), z0, y1-y0+2*side, z1-z0+top])
        record(rows, "T joint middle tier", linked, "IMG_8519 00:08–00:43", "insert into post",
               "through both post walls; bottom datum on both; original receiving projection retained",
               "post passage and receiving bores checked", "validate two-wall cut strength, jig, seam and distortion")


def keyed_rungs(parts, p, rows, slots):
    """Key intermediate rungs on both ends; bring long rails onto the rung fixture."""
    posts = {key: limits(s) for key, s in parts.items() if key.split("/")[-1].startswith("T")
             and size(limits(s))[2] == 2030}
    rungs = {key: limits(s) for key, s in parts.items() if key.split("/")[-1].startswith("T")
             and size(limits(s))[1] == 490}
    for key, b in rungs.items():
        rung = parts[key]
        x0, y0, z0, x1, y1, z1 = b
        hosts = []
        for face, direction in ((y0, -1), (y1, 1)):
            found = [k for k, a in posts.items() if k.split("/")[0]==key.split("/")[0]
                     and abs(face-a[4 if direction<0 else 1]) < EPS
                     and abs(a[0]-x0) < EPS and abs(a[3]-x1) < EPS
                     and a[2]+2 < z0 and z1 < a[5]-2]
            if len(found)==1:
                hosts.append((found[0], face, direction))
        if len(hosts)!=2:
            record(rows, "transverse tube", [key], "IMG_8519 01:15–01:23; tall racks 00:03–01:02",
                   "butt", "retain butt plus fixture", f"intermediate-tier post count {len(hosts)}",
                   "keep post terminal ligaments around foot and ceiling zones")
            continue
        depth = p["rung_tongue_depth_mm"]
        width = p["rung_tongue_width_mm"]
        gap = p["rung_slot_side_mm"]
        x = (x0 + x1 - width)/2
        # The tongues are cut from the top and bottom walls of the longer rung blank.
        changes, new_slots = {}, []
        obstacles = []
        for host, y, d in hosts:
            start, end = sorted((y, y+d*depth))
            for z in (z0, z1-2):
                tongue = solid_bounds((x,start,z,x+width,end,z+2))
                opening = solid_bounds((x-gap,start-0.01,z-gap,x+width+gap,end+0.01,z+2+gap))
                obstacles.extend(collision_hits(tongue, parts, {key, host}))
                rung = rung.fuse(tongue).clean()
                changes[host] = changes.get(host, parts[host]).cut(opening).clean()
                new_slots.append([host,key,"Y",y,x+width/2,z-gap,width+2*gap,2+2*gap])
        ok = not obstacles and valid(rung) and all(valid(s) for s in changes.values())
        if ok:
            ok = all(
                abs(parts[host].Volume()-s.Volume()-4*(width+2*gap)*(2+2*gap)) < VOLUME_EPS
                and s.intersect(rung).Volume() < VOLUME_EPS for host,s in changes.items()
            )
        if ok:
            parts.update(changes)
            parts[key] = rung
            slots.extend(new_slots)
        record(rows, "transverse tube", [key, *(host for host, _, _ in hosts)],
               "IMG_8519 01:15–01:23; tall racks 00:03–01:02", "butt",
               "2 tongues each end and post slots" if ok else "retain butt plus fixture",
               "four wall-cut volumes and local Y insertion checked" if ok else repr(obstacles),
               "prove paired post fixture and actual laser corner/kerf and weld strength")



def remaining_interfaces(parts, rows):
    """Inventory neighboring nominal bodies that require separate DFM decisions."""
    bounds = {k: limits(s) for k, s in parts.items()}
    for key, s in parts.items():
        name = key.split("/")[-1]
        if name.startswith("CGD_"):
            ext = name.removeprefix("CGD_")
            record(rows, "ceiling slide", [f"Ceiling_extensions/{ext}", key,
                   f"Ceiling_REVIEW/CIN_{ext}", f"Ceiling_REVIEW/CPL_{ext}"],
                   "INPUT_TZ_10-12 §12 and approved L1110", "previous telescopic assembly",
                   "retain L1110 and nominal slides", "envelope and overlap held from checked input",
                   "field heights, fixation, weld, anchors and loads")
        elif name.startswith("T") and key.split("/")[0] in "ABC":
            b = bounds[key]
            axis = max(range(3), key=lambda i: b[i+3]-b[i])
            if axis == 2:
                record(rows, "stand foot/end", [key], "IMG_8509 03:39–03:49; INPUT_TZ_10-12 §12",
                       "nominal open post", "retain pending support and end closing decision",
                       f"end planes {b[2]:g}/{b[5]:g}",
                       "foot or ceiling-interface functions take precedence over cap/45°")
            for end in (axis, axis+3):
                contacts = [
                    other for other, a in bounds.items()
                    if other != key and other.split("/")[-1].startswith("T")
                    and abs(b[end]-a[axis+3 if end==axis else axis]) < EPS
                    and all(min(b[i+3],a[i+3])-max(b[i],a[i]) > EPS for i in range(3) if i!=axis)
                ]
                if contacts:
                    for other in contacts:
                        if key < other or not any(abs(bounds[other][i+3]-bounds[other][i]) > 30
                                                  and i==axis for i in range(3)):
                            record(rows, "tube end contact", [key, other], "V1.2 CAD; IMG_8519",
                                   f"shared {'XYZ'[axis]} plane {b[end]:g}", "see family-specific keyed-rung rows",
                                   "nominal end face envelope adjacency",
                                   "inspect weld faces and retain coplanarity in fixture")
                elif axis != 2:
                    record(rows, "unpaired tube end", [key], "V1.2 CAD; IMG_8509 03:39–03:49",
                           f"{'XYZ'[axis]}={b[end]:g}", "retain end geometry",
                           "no opposing tube found at envelope plane",
                           "check joint ownership before cap or 45° cut")

    fixing = []
    panels = {k: b for k, b in bounds.items() if k.startswith("Panels/")}
    for key, s in parts.items():
        if not key.split("/")[-1].startswith("T"):
            continue
        for d, axis, c in cylinders(s):
            if round(d,4) not in (5.5,9.0) or abs(abs(axis[2])-1)>EPS:
                continue
            candidates = [
                (round(lo-c[2],4), k)
                for k, (x0,y0,z0,x1,y1,z1) in panels.items()
                if min(x1-x0,y1-y0) < z1-z0 and x0-EPS <= c[0] <= x1+EPS
                and y0-EPS <= c[1] <= y1+EPS
                for lo in (z0,z1) if abs(lo-c[2]) < 8
            ]
            fixing.append([key, round(d, 4), *[round(x, 5) for x in c],
                           "; ".join(k for _, k in candidates),
                           "; ".join(str(gap) for gap, _ in candidates)])
            record(rows, "vertical panel fixing", [key, *(k for _, k in candidates)],
                   "V1.1 coordinates; IMG_8509 03:28–03:58", f"bore Ø{d:g}",
                   "preserve tube axis; hardware and panel hole pending selection",
                   f"panel edge offset from bore centre plane: {candidates}",
                   "confirm hardware thread, wood edge embedment and insertion order")
    assert len(fixing)==64, len(fixing)
    return fixing


def rebuild_assembly(original, parts):
    assembly = cq.Assembly(name="CAD01_FULL_DFM_REVIEW")
    for group in original.children:
        rebuilt = cq.Assembly(name=group.name)
        for child in group.children:
            rebuilt.add(parts[f"{group.name}/{child.name}"], name=child.name, color=child.color)
        assembly.add(rebuilt)
    return assembly


def roundtrip(path, assembly, parts):
    assembly.export(str(path), exportType="STEP")
    restored = leaf_shapes(cq.Assembly.importStep(str(path)))
    assert restored.keys() == parts.keys()
    for key, shape in parts.items():
        solid = restored[key]
        assert valid(solid), key
        assert abs(solid.Volume()-shape.Volume()) < VOLUME_EPS, key
        assert all(abs(a-b) < EPS for a,b in zip(limits(shape),limits(solid))), key
        assert all(abs(a-b) < EPS for a,b in zip(shape.Center().toTuple(),solid.Center().toTuple())), key
        assert cylinder_signature(shape) == cylinder_signature(solid), key


def analyze_collisions(parts, baseline):
    bounds = {k: limits(s) for k, s in parts.items()}
    found = []
    for a,b in itertools.combinations(parts,2):
        if not intersects_box(bounds[a],bounds[b]):
            continue
        volume = parts[a].intersect(parts[b]).Volume()
        if volume > VOLUME_EPS:
            initial = baseline[a].intersect(baseline[b]).Volume()
            found.append([a,b,round(volume,6),round(initial,6),volume > initial + VOLUME_EPS])
    return found


def run(source, output, config):
    with source.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == config["baseline_step_sha256"]
    original = cq.Assembly.importStep(str(source))
    baseline = leaf_shapes(original)
    assert len(baseline)==420
    parts = baseline.copy()
    rows, slots = [], []
    through_tabs(parts, config, rows, slots)
    print("through tabs evaluated", flush=True)
    stand_inserts(parts, config, rows, slots)
    print("stand inserts evaluated", flush=True)
    keyed_rungs(parts, config, rows, slots)
    print("rungs evaluated", flush=True)
    fixing = remaining_interfaces(parts, rows)
    changed = [key for key, shape in parts.items() if shape is not baseline[key]]
    assert all(valid(s) for s in parts.values())
    assert len(parts)==420
    assert joint_rows(parts) == joint_rows(baseline)
    sections = {}
    for group in ("A","B","C"):
        keys = [k for k in parts if k.startswith(group+"/")]
        before = limits(cq.Compound.makeCompound([baseline[k] for k in keys]))
        after = limits(cq.Compound.makeCompound([parts[k] for k in keys]))
        assert all(abs(a-b)<EPS for a,b in zip(before, after)), (group,before,after)
        sections[group] = size(after)
    collisions = analyze_collisions(parts, baseline)
    write_csv(output/"collisions.csv", ["part_a","part_b","volume_mm3","baseline_volume_mm3","new_or_increased"], collisions)
    assert not any(row[-1] for row in collisions), collisions
    assembly = rebuild_assembly(original, parts)
    roundtrip(output/"CAD01_FULL_DFM_REVIEW.step", assembly, parts)
    write_csv(output/"joint_map.csv", ["type","parts","source","before","after","check","blocker"], rows)
    write_csv(output/"slot_map.csv", ["receiver","keyed_part","normal_axis","plane_mm","other_axis_center_mm",
                                       "z0_mm","width_mm","height_mm"], slots)
    write_csv(output/"vertical_fixings.csv", ["tube","diameter_mm","x_mm","y_mm","z_mm","panel_candidates",
                                               "signed_panel_edge_offset_mm"], fixing)
    write_csv(output/"cut_register_REVIEW.csv", ["part","qty","profile","nominal_length_mm","status"],
              nominal_cut_rows(parts))
    write_csv(output/"bom.csv", ["part","qty","profile","status","bounds_mm","volume_mm3"],
              [[k,1,profile_for(k),"modified" if k in changed else "preserved",size(limits(s)),round(s.Volume(),5)]
               for k,s in parts.items()])
    write_csv(output/"modified.csv", ["part","before_mm3","after_mm3","before_bounds_mm","after_bounds_mm"],
              [[k,round(baseline[k].Volume(),5),round(parts[k].Volume(),5),
                list(limits(baseline[k])),list(limits(parts[k]))] for k in changed])
    report = {
        "status":"REVIEW – NOT FOR PRODUCTION", "bodies":len(parts),
        "modified":len(changed), "added":0, "transport_sections_mm":sections,
        "roundtrip":"PASS", "positive_collisions":len(collisions),
        "shelf_tabs_through":sum(r[0]=="shelf tab" and r[4].startswith("through") for r in rows),
        "T_joint_two_wall":sum(r[0]=="T joint middle tier" and r[4].startswith("through") for r in rows),
        "transverse_keyed":sum(r[0]=="transverse tube" and r[4].startswith("2 tongues") for r in rows),
        "slots":len(slots), "vertical_fixing_positions_reviewed":len(fixing),
        "vertical_fixing_positions_with_panel_edge":sum(bool(r[5]) for r in fixing)
    }
    (output/"checks.json").write_text(json.dumps(report,indent=2)+"\n")
    print(report, flush=True)
    return parts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    run(args.baseline,args.output,json.loads(Path(__file__).with_name("parameters.json").read_text()))
