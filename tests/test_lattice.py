"""Export the lattice builder files and check them:
- Design/release assets/node groups/gcode builders/Lattice G-code
  Builder.blend, the master copy of the (spiral) Lattice G-code Builder,
  edited by hand in Blender (the build scripts are retired): one unbroken
  path. It holds no printer; the test appends the A1 Mini from the layered
  file;
- Design/dev_assets/latice layers a1 mini.blend, the Lattice Layers G-code
  Builder (prototype): one closed loop per layer, a travel between them.
These files are edited by hand, so this test is what catches a change that
alters the print.

Two kinds of check:
- invariants that hold for any settings: every V and top ring move extrudes
  the nozzle's area (ribbon width x line width = pi d^2 / 4, so line width
  cancels out); where the bottom ring's ribbon goes down to the bed it is a
  normal first-layer bead (line width x first layer height);
  the path is one unbroken run (spiral) or one run per layer, each the same
  length (layers), and each V bottom / V top snippet is written once per V
  point;
- the G-code body against a saved reference in Design/dev_assets
  (<file name>.reference.gcode). A tidy-up in the node
  tree (labels, reroutes, Boolean nodes in place of Math) must leave it
  byte-for-byte the same. After an intended change, rewrite it with
  NB_UPDATE_REFERENCE=1 and look at the diff before committing it.

Skipped when Design/ isn't there (the public repo). Run: tests/run.sh
"""
import sys, os, importlib, math, re, shutil, tempfile, zipfile
import bpy
import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.basename(REPO)
DESIGN = os.path.join(REPO, "Design")
ASSETS = os.path.join(DESIGN, "dev_assets")  # the references live here
BUILDERS = os.path.join("release assets", "node groups", "gcode builders")
LAYERED = os.path.join("dev_assets", "latice layers a1 mini")
# (file in Design/ without .blend, builder node group, one run per layer,
#  bottom ring's ribbon down to the bed)
FILES = ((os.path.join(BUILDERS, "Lattice G-code Builder"), "Lattice G-code Builder", False, True),
         (LAYERED, "Lattice Layers G-code Builder", True, False))
# The master file holds no printer (the printer is a separate asset): the
# test appends this one and links it to the builder.
PRINTER_SOURCE = (LAYERED, "A1 Mini")
NOZZLE_INPUT = "Nozzle Diameter"
# face selections the builder stores; each has one snippet staging group
# (any label) whose mask is that selection
V_SELECTIONS = ("v_bottom", "v_top")
E_TOLERANCE = 0.005  # relative; a warped wrapper may stretch the ribbon a little


class Reporter:
    def __init__(self):
        self.reports = []

    def report(self, kind, message):
        self.reports.append((kind, message))


def modifier_input(mod, name):
    for item in mod.node_group.interface.items_tree:
        if item.item_type == 'SOCKET' and item.in_out == 'INPUT' and item.name == name:
            return getattr(mod.properties.inputs, item.identifier).value
    raise KeyError(f"{mod.name} has no input '{name}'")


def append_printer(builder):
    """Append the PRINTER_SOURCE printer into the open file and set it as the
    builder's Printer input."""
    name, obj_name = PRINTER_SOURCE
    with bpy.data.libraries.load(os.path.join(DESIGN, name + ".blend")) as (src, dst):
        assert obj_name in src.objects, f"no '{obj_name}' in {name}.blend"
        dst.objects = [obj_name]
    printer = dst.objects[0]
    bpy.context.scene.collection.objects.link(printer)
    for item in builder.node_group.interface.items_tree:
        if item.item_type == 'SOCKET' and item.in_out == 'INPUT' and item.name == "Printer":
            getattr(builder.properties.inputs, item.identifier).value = printer
    return printer


def main():
    if not os.path.exists(os.path.join(DESIGN, FILES[0][0] + ".blend")):
        print("SKIP: no lattice files in", DESIGN)
        return
    sys.path.insert(0, os.path.dirname(REPO))
    nb = importlib.import_module(PKG)
    nb.register()
    for name, builder_name, layered, ring_on_bed in FILES:
        print(f"--- {os.path.basename(name)}")
        check(nb, name, builder_name, layered, ring_on_bed)
    nb.unregister()
    print("ALL OK")


def check(nb, name, builder_name, layered, ring_on_bed):
    source = os.path.join(DESIGN, name + ".blend")
    reference_file = os.path.join(ASSETS, os.path.basename(name) + ".reference.gcode")
    # Work on a copy: the G-code is written next to the .blend.
    here = tempfile.mkdtemp(prefix="nb_lattice_test_")
    blend = os.path.join(here, "lattice.blend")
    shutil.copy(source, blend)
    bpy.ops.wm.open_mainfile(filepath=blend)
    gcode_source = importlib.import_module(PKG + ".gcode_source")
    mesh_read = nb.mesh_read
    context = bpy.context

    builders = [(o, m) for o in bpy.data.objects for m in o.modifiers
                if m.type == 'NODES' and m.node_group and m.node_group.name == builder_name]
    assert len(builders) == 1, builders
    obj, builder = builders[0]
    printers = [o for o in bpy.data.objects if nb.printer.is_printer(o)]
    if not printers:
        printers = [append_printer(builder)]
    assert len(printers) == 1, [o.name for o in printers]
    printer = printers[0]
    # A file saved with a printer must have it linked; check rather than link
    # it, so one saved unlinked fails here and not as a confusing export error.
    assert modifier_input(builder, "Printer") == printer, "builder's Printer input isn't the printer"
    nozzle = modifier_input(builder, NOZZLE_INPUT)

    context.view_layer.objects.active = printer
    printer.select_set(True)
    targets = nb.export.export_targets(context, printer)[1]
    assert targets == [obj], [o.name for o in targets]

    rep = Reporter()
    assert nb.export.export_gcode(context, rep) == {'FINISHED'}
    assert rep.reports[-1][0] == {'INFO'}, rep.reports
    with zipfile.ZipFile(os.path.join(here, "lattice.gcode.3mf")) as archive:
        text = archive.read("Metadata/plate_1.gcode").decode()
    start, end = gcode_source.start_end(printer)
    assert text.startswith(start) and text.rstrip().endswith(end.rstrip())
    body = text[len(start):len(text) - len(end)]

    # every move extrudes the nozzle's area: line width cancels out
    width = nb.printer.printer_value(printer, "line_width")
    moves = mesh_read.read_object_moves(context, obj, width)
    live = ~moves["zero"]
    assert not moves["zero"].any(), f"{np.count_nonzero(moves['zero'])} zero-length moves"
    runs = np.cumsum(moves["new_run"]) - 1
    dist = np.linalg.norm(moves["P2"] - moves["P1"], axis=1)
    E_per_mm = moves["E"][live] / dist[live]
    nozzle_area = math.pi * nozzle ** 2 / 4
    expected = nozzle_area / nb.gcode_write.FILAMENT_AREA
    with mesh_read.evaluated_world_mesh(context, obj) as (mesh, verts):
        _, face, _ = mesh_read.read_path_moves(mesh, verts, mesh_read.read_edges(mesh))
        flow = mesh_read.read_face_values(mesh, nb.attributes.FLOW_VALUE)[face]
        layer = mesh_read.read_face_values(mesh, "layer")[face]
        masks = {stage.label: mesh_read.read_face_mask(mesh, stage.mask)[face]
                 for stage in nb.attributes.masked_stages(mesh)}
        # snippet label -> how many V points it is written at
        selected = {}
        for name in V_SELECTIONS:
            sel = mesh_read.read_face_mask(mesh, name)[face]
            assert sel.any(), f"no faces in '{name}'"
            assert not (sel[1:] & sel[:-1]).any(), f"'{name}' has two V points in a row"
            labels = [label for label, mask in masks.items() if np.array_equal(mask, sel)]
            assert len(labels) == 1, f"'{name}': snippets with that mask: {labels}"
            selected[labels[0]] = int(np.count_nonzero(sel))
    if layered:
        # one closed loop per layer: a run per layer, all the same length
        assert runs.max() + 1 == len(np.unique(layer)), (runs.max() + 1, len(np.unique(layer)))
        assert all(len(np.unique(layer[runs == k])) == 1 for k in range(runs.max() + 1)), \
            "a layer number changes within a loop"
        assert len(np.unique(np.bincount(runs))) == 1, f"loops of different lengths: {np.bincount(runs)}"
    else:
        assert runs.max() == 0, "the lattice should be one unbroken path"
    per_mm = np.full(len(dist), expected)
    if ring_on_bed:
        # layer 1 is the bottom ring, a bead on the bed: its ribbon (the
        # height the exporter uses) runs from the path down to Z 0
        ring = layer == 1
        assert ring.any(), "no layer 1 moves"
        per_mm[ring] = width * moves["P1"][ring, 2] / nb.gcode_write.FILAMENT_AREA
    ratio = E_per_mm / (per_mm[live] * flow[live])
    assert np.all(np.abs(ratio - 1) < E_TOLERANCE), (
        f"E per mm off the nozzle area (or the first-layer bead) by up to {np.max(np.abs(ratio - 1)):.2%}")

    # the moves in the G-code are the ones read from the mesh
    E = [float(x) for x in re.findall(r"^G1 [XYZ][^;\n]* E([\d.]+)", body, re.M)]
    assert len(E) == len(dist), (len(E), len(dist))
    assert abs(sum(E) - float(moves["E"].sum())) < 1e-4 * len(E), (sum(E), moves["E"].sum())

    # each V bottom / V top snippet written once per V point
    templates = gcode_source.masked_templates(obj)
    for label, count in selected.items():
        first = next(l for l in templates[label][0].splitlines() if l.strip())
        pattern = "^" + r"-?[\d.]+".join(
            re.escape(p) for p in re.split(r"\{[^}]*\}", first.rstrip())) + "$"
        written = len(re.findall(pattern, body, re.M))
        assert written == count, (label, count, written)

    # the whole body against the saved reference
    if os.environ.get("NB_UPDATE_REFERENCE") == "1":
        with open(reference_file, "w", newline="\n") as f:
            f.write(body)
        print("reference rewritten:", reference_file)
    else:
        assert os.path.exists(reference_file), f"no {reference_file}: run once with NB_UPDATE_REFERENCE=1"
        with open(reference_file, newline="\n") as f:
            reference = f.read()
        if body != reference:
            got, ref = body.splitlines(), reference.splitlines()
            line = next((i for i, (a, b) in enumerate(zip(got, ref)) if a != b), min(len(got), len(ref)))
            raise AssertionError(
                f"G-code differs from the reference at body line {line + 1} "
                f"({len(got)} lines, reference {len(ref)}):\n"
                f"  got:       {got[line] if line < len(got) else '<end>'}\n"
                f"  reference: {ref[line] if line < len(ref) else '<end>'}\n"
                "If the change is intended, rerun with NB_UPDATE_REFERENCE=1.")

    print(f"{len(E)} moves, E {sum(E):.2f}, E/mm {expected:.5f} x flow (nozzle {nozzle:g}, "
          f"line width {width:g}), snippets {selected}, runs {runs.max() + 1}")


main()
