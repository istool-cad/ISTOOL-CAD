"""Write SketchUp-friendly COLLADA with independent part nodes, then verify the file."""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import cadquery as cq
from build_dfm import leaf_shapes, limits

NS = "http://www.collada.org/2005/11/COLLADASchema"
COLORS = {
    "A":"0.20 0.34 0.52 1", "B":"0.23 0.47 0.38 1", "C":"0.54 0.36 0.22 1",
    "Panels":"0.68 0.58 0.42 1", "Ceiling_extensions":"0.36 0.39 0.42 1", "Ceiling_REVIEW":"0.15 0.63 0.68 1",
}


def numbers(xs):
    return " ".join(f"{x:.8g}" for x in xs)


def export(path, parts, assembly_name="CAD01_FULL_DFM_REVIEW"):
    root = ET.Element("COLLADA", xmlns=NS, version="1.4.1")
    asset = ET.SubElement(root,"asset")
    for tag in ("created","modified"):
        ET.SubElement(asset,tag).text = "2026-12-04T00:00:00Z"
    ET.SubElement(asset,"unit",name="millimeter",meter="0.001")
    ET.SubElement(asset,"up_axis").text = "Z_UP"
    effects = ET.SubElement(root,"library_effects")
    materials = ET.SubElement(root,"library_materials")
    for group,color in COLORS.items():
        effect = ET.SubElement(effects,"effect",id=f"{group}-effect")
        profile = ET.SubElement(effect,"profile_COMMON")
        tech = ET.SubElement(profile,"technique",sid="common")
        diffuse = ET.SubElement(ET.SubElement(tech,"lambert"),"diffuse")
        ET.SubElement(diffuse,"color").text = color
        material = ET.SubElement(materials,"material",id=f"{group}-material")
        ET.SubElement(material,"instance_effect",url=f"#{group}-effect")
    geometries = ET.SubElement(root,"library_geometries")
    scenes = ET.SubElement(root,"library_visual_scenes")
    scene = ET.SubElement(scenes,"visual_scene",id="Scene")
    assembly = ET.SubElement(scene,"node",id="Assembly",name=assembly_name)
    groups = {name:ET.SubElement(assembly,"node",id=f"grp-{name}",name=name) for name in COLORS}
    for key,shape in parts.items():
        group,name = key.split("/")
        prefix = f"{group}-{name}"
        origin = limits(shape)[:3]
        coords, indices = shape.tessellate(0.10,0.12)
        assert coords and indices
        node = ET.SubElement(groups[group],"node",id=f"node-{prefix}",name=name)
        ET.SubElement(node,"translate").text = numbers(origin)
        instance = ET.SubElement(node,"instance_geometry",url=f"#mesh-{prefix}")
        binding = ET.SubElement(ET.SubElement(instance,"bind_material"),"technique_common")
        ET.SubElement(binding,"instance_material",symbol="part",target=f"#{group}-material")
        geom = ET.SubElement(geometries,"geometry",id=f"mesh-{prefix}",name=name)
        mesh = ET.SubElement(geom,"mesh")
        source = ET.SubElement(mesh,"source",id=f"positions-{prefix}")
        array = ET.SubElement(source,"float_array",id=f"points-{prefix}",count=str(3*len(coords)))
        array.text = numbers(v-o for xyz in coords for v,o in zip(xyz.toTuple(),origin))
        accession = ET.SubElement(ET.SubElement(source,"technique_common"),"accessor",
                                  source=f"#points-{prefix}",count=str(len(coords)),stride="3")
        for axis in "XYZ":
            ET.SubElement(accession,"param",name=axis,type="float")
        vertices = ET.SubElement(mesh,"vertices",id=f"vertices-{prefix}")
        ET.SubElement(vertices,"input",semantic="POSITION",source=f"#positions-{prefix}")
        triangles = ET.SubElement(mesh,"triangles",count=str(len(indices)),material="part")
        ET.SubElement(triangles,"input",semantic="VERTEX",source=f"#vertices-{prefix}",offset="0")
        ET.SubElement(triangles,"p").text = " ".join(str(i) for triangle in indices for i in triangle)
    ET.SubElement(ET.SubElement(root,"scene"),"instance_visual_scene",url="#Scene")
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)


def validate(path, parts):
    ns = {"c":NS}
    root = ET.parse(path).getroot()
    assert root.find("c:asset/c:unit",ns).get("meter") == "0.001"
    assert root.findtext("c:asset/c:up_axis",namespaces=ns) == "Z_UP"
    geoms = {g.get("id"):g for g in root.findall("c:library_geometries/c:geometry",ns)}
    groups = root.findall("c:library_visual_scenes/c:visual_scene/c:node/c:node",ns)
    seen, referenced = set(), set()
    total_triangles = 0
    for group in groups:
        for component in group.findall("c:node",ns):
            key = f"{group.get('name')}/{component.get('name')}"
            assert key not in seen
            seen.add(key)
            ref = component.find("c:instance_geometry",ns).get("url")[1:]
            assert ref not in referenced
            referenced.add(ref)
            geometry = geoms[ref]
            offset = list(map(float,component.findtext("c:translate",namespaces=ns).split()))
            array = geometry.find("c:mesh/c:source/c:float_array",ns)
            coords = list(map(float,array.text.split()))
            assert len(coords)==int(array.get("count")) and len(coords)%3==0
            tris = geometry.find("c:mesh/c:triangles",ns)
            indices = list(map(int,tris.findtext("c:p",namespaces=ns).split()))
            assert len(indices)==3*int(tris.get("count")) and min(indices)>=0 and max(indices)<len(coords)//3
            total_triangles += len(indices)//3
            bbox = [fn(coords[i::3])+offset[i] for fn in (min,max) for i in range(3)]
            assert all(abs(a-b)<0.12 for a,b in zip(bbox,limits(parts[key]))),key
    assert seen==parts.keys() and referenced==geoms.keys()
    return {"check":"PASS XML hierarchy, part geometry references, indices and world bounds",
            "model_units":"millimeter", "Z_up":True, "parts":len(seen), "groups":len(groups),
            "triangles":total_triangles,"SketchUp_GUI_import":"not tested"}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step",type=Path)
    parser.add_argument("dae",type=Path)
    args=parser.parse_args()
    solids=leaf_shapes(cq.Assembly.importStep(str(args.step)))
    export(args.dae,solids)
    checks=validate(args.dae,solids)
    args.dae.with_name("dae_checks.json").write_text(json.dumps(checks,indent=2)+"\n")
    print(checks)
