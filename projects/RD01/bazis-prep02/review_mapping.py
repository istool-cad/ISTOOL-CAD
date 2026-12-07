"""Check RD01 mapping v1 against a neutral geometry export, without a native API."""
import argparse
import json
from pathlib import Path
import sys
from validate_neutral import unique_json, validate

BASE = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_json)


def errors_for(geometry, data, mapping):
    validate(geometry)
    if not isinstance(data, dict) or type(data.get("mapping_version")) is not int or data["mapping_version"] != mapping["mapping_version"]:
        return ["mapping_version: expected integer 1"]
    errors = []
    for field, rule in mapping["fields"].items():
        if field not in data:
            errors.append(f"{field}: missing")
        elif not isinstance(data[field], list):
            errors.append(f"{field}: expected array")
        else:
            for index, row in enumerate(data[field]):
                if not isinstance(row, dict):
                    errors.append(f"{field}[{index}]: expected object")
                    continue
                for name in rule["record_required"]:
                    if name not in row:
                        errors.append(f"{field}[{index}].{name}: missing")
    if errors:
        return errors

    ids = {p["id"] for p in geometry["parts"]}
    nodes = data["tree"]
    valid_id = lambda value: isinstance(value, str) and bool(value.strip())
    if not all(valid_id(n["id"]) and (n["parent_id"] is None or valid_id(n["parent_id"]))
               and (n["part_id"] is None or valid_id(n["part_id"])) for n in nodes):
        return ["tree: invalid ID"]
    index = {x["id"]: x for x in nodes}
    roots = [n for n in nodes if n["parent_id"] is None]
    if len(index) != len(nodes) or len(roots) != 1 or roots[0]["part_id"] is not None:
        return ["tree: expected one assembly root and unique IDs"]
    for node in nodes:
        if node["part_id"] is not None and node["part_id"] not in ids:
            errors.append(f"tree.{node['id']}: unknown part")
        seen = {node["id"]}
        parent = node["parent_id"]
        while parent is not None:
            if parent in seen or parent not in index or index[parent]["part_id"] is not None:
                errors.append(f"tree.{node['id']}: invalid ancestry")
                break
            seen.add(parent)
            parent = index[parent]["parent_id"]
    if {n["part_id"] for n in nodes if n["part_id"] is not None} != ids:
        errors.append("tree: occurrences must cover geometry parts")
    for field, key in (("materials", "material_code"), ("decor", "direction")):
        references = [row["part_id"] for row in data[field]]
        if not all(valid_id(ref) for ref in references) or set(references) != ids or len(references) != len(ids):
            errors.append(f"{field}: expected one row per geometry part")
        for i, row in enumerate(data[field]):
            valid = row[key] in ("X", "Y", "NONE") if field == "decor" else valid_id(row[key])
            if not valid:
                errors.append(f"{field}[{i}].{key}: invalid value")
    used = set()
    for i, entry in enumerate(data["fasteners"]):
        owner, article, qty = (entry[key] for key in ("assembly_id", "article", "quantity"))
        if not (valid_id(owner) and owner in index and index[owner]["part_id"] is None
                and valid_id(article) and type(qty) is int and qty > 0):
            errors.append(f"fasteners[{i}]: invalid assembly, article or quantity")
            continue
        if (owner, article) in used:
            errors.append(f"fasteners[{i}]: duplicate article in assembly")
        used.add((owner, article))
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geometry", type=Path)
    parser.add_argument("metadata", type=Path)
    args = parser.parse_args()
    try:
        problems = errors_for(read(args.geometry), read(args.metadata), read(BASE / "mapping-v1.json"))
    except (OSError, ValueError, OverflowError) as err:
        problems = [str(err)]
    if problems:
        print(json.dumps({"status":"BLOCKED","issues":problems}, ensure_ascii=False))
        return 2
    print(json.dumps({"status":"PASS","mapping_version":1,"native_import":"not tested"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
