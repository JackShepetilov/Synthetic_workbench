import unreal
import json
import os

# Vertices are read from the imported static meshes rather than from the source scans for
# two reasons. Four of the twenty-one classes no longer have a source OBJ on disk, only
# their normalized FBX. And the resting poses derived from these vertices are applied as
# actor rotations, so they have to be expressed in the mesh frame the renderer actually
# uses — which is the frame after Blender's normalization and the FBX import, not the
# frame the scan was distributed in.

registry_path = os.path.join(
    unreal.Paths.project_dir(), "Config", "SyntheticWorkbench", "ycb_objects.json"
)
with open(registry_path, "r", encoding="utf-8") as handle:
    registry = json.load(handle)

entries = registry.get("objects", registry.get("entries", []))
report = {"objects": {}, "failures": {}}

for entry in entries:
    name = str(entry.get("class_name", entry.get("ycb_id", "")))
    mesh_path = entry.get("unreal_mesh")
    if not mesh_path:
        report["failures"][name] = "registry entry carries no mesh path"
        continue
    mesh = unreal.EditorAssetLibrary.load_asset(str(mesh_path).split(".")[0])
    if mesh is None:
        report["failures"][name] = "cannot load %s" % mesh_path
        continue

    vertices = []
    section = 0
    while True:
        try:
            result = unreal.ProceduralMeshLibrary.get_section_from_static_mesh(mesh, 0, section)
        except Exception as error:
            if section == 0:
                report["failures"][name] = "get_section_from_static_mesh failed: %s" % error
            break
        if result is None:
            break
        section_vertices = result[0]
        if not section_vertices:
            break
        for vertex in section_vertices:
            vertices.append([float(vertex.x), float(vertex.y), float(vertex.z)])
        section += 1
        if section > 16:
            break

    if not vertices:
        report["failures"].setdefault(name, "no vertices returned")
        continue
    report["objects"][name] = {
        "mesh": str(mesh_path),
        "vertex_count": len(vertices),
        "vertices": vertices,
    }

output_path = os.path.join(
    unreal.Paths.project_dir(), "Saved", "SyntheticWorkbench", "ycb_mesh_vertices.json"
)
os.makedirs(os.path.dirname(output_path), exist_ok=True)
with open(output_path, "w", encoding="utf-8") as handle:
    json.dump(report, handle)

print("DUMP_COMPLETE objects=%d failures=%d path=%s" % (
    len(report["objects"]), len(report["failures"]), output_path))
for key, value in report["failures"].items():
    print("FAILURE %s: %s" % (key, value))
