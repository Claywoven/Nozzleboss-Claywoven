"""The Bambu Lab .gcode.3mf writer on made-up start codes: the nozzle and
filament details Bambu Studio and the printer need, for one and two nozzles,
the settings' list and text shapes, the time and filament estimate, and what
it refuses. With Design/ there, also every Bambu start code in it. Also checks
bambu_3mf.py imports no bpy.

Runs in Blender (tests/run.sh) or in any Python.
"""
import glob
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(HERE, "bambu_3mf.py")

source = open(PATH, encoding="utf-8").read()
assert not re.search(r"^\s*(import|from)\s+(bpy|mathutils)\b", source, re.M), \
    "bambu_3mf.py must not import bpy or mathutils"

spec = importlib.util.spec_from_file_location("bambu_3mf", PATH)
b3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b3)

H2S = {
    "printer_model": "Bambu Lab H2S", "nozzle_diameter": "0.8", "nozzle_volume_type": "High Flow",
    "extruder_type": "Direct Drive", "filament_map": "1", "filament_ids": "GFG01",
    "filament_type": "PETG", "filament_colour": "#C52C18", "filament_diameter": "1.75",
    "filament_density": "1.25", "printable_area": "0x0,340x0,340x320,0x320",
    "filament_settings_id": '"Bambu PETG; \\"HF\\""', "machine_start_gcode": "G28\\nM400",
    "different_settings_to_system": "spiral_mode;wall_loops;;", "filament_notes": "",
}
H2D = {**H2S, "printer_model": "Bambu Lab H2D", "nozzle_diameter": "0.4,0.8",
       "nozzle_volume_type": "Standard,High Flow", "extruder_type": "Direct Drive,Bowden",
       "filament_map": "2"}
MOVES = "G90\nM83\nG1 X0 Y0 Z1 F600\nG1 X10 E2 ; print\nG4 P1500\nG4 S2\nG1 E-0.5 F1800\n"


def gcode(config, moves=MOVES, newline="\n"):
    lines = ["; HEADER_BLOCK_START", "; BambuStudio 02.07.01.62", "; HEADER_BLOCK_END", "",
             "; CONFIG_BLOCK_START", *(f"; {k} = {v}" for k, v in config.items()),
             "; CONFIG_BLOCK_END", ""]
    return newline.join(lines) + newline + moves


def unwrap(text):
    """(slice_info, model_settings, project_settings, filament, nozzle, archive)"""
    archive = zipfile.ZipFile(io.BytesIO(b3.wrap(text)))
    assert archive.testzip() is None
    for name in archive.namelist():
        if name.endswith((".config", ".rels", ".model", ".xml")) and "project" not in name:
            ET.fromstring(archive.read(name))  # well-formed
    data = archive.read("Metadata/plate_1.gcode")
    assert data == text.encode(), "the G-code goes in unchanged"
    assert archive.read("Metadata/plate_1.gcode.md5").decode() == hashlib.md5(data).hexdigest().upper()
    info = ET.fromstring(archive.read("Metadata/slice_info.config")).find("plate")
    model = ET.fromstring(archive.read("Metadata/model_settings.config")).find("plate")
    values = [{m.get("key"): m.get("value") for m in plate.iter("metadata")} for plate in (info, model)]
    project = json.loads(archive.read("Metadata/project_settings.config"))
    return (*values, project, info.find("filament").attrib, info.find("nozzle").attrib, archive)


# one nozzle
info, model, project, filament, nozzle, archive = unwrap(gcode(H2S))
assert info["printer_model_id"] == "O1S" and info["nozzle_diameters"] == "0.8"
assert info["nozzle_volume_type"] == "1" and info["extruder_type"] == "0" and info["filament_maps"] == "1"
# blank, these stop the H2S with error 0500-4046
assert (filament["group_id"], filament["nozzle_diameter"], filament["volume_type"]) == ("0", "0.80", "High Flow")
assert nozzle == {"id": "0", "extruder_id": "1", "nozzle_diameter": "0.8", "volume_type": "High Flow"}
assert (filament["tray_info_idx"], filament["type"], filament["color"]) == ("GFG01", "PETG", "#C52C18")
# without this, Bambu Studio's preview is empty
assert model["filament_volume_maps"] == "1" and model["filament_maps"] == "1"
for key in ("gcode_file", "thumbnail_file", "thumbnail_no_light_file", "top_file", "pick_file"):
    assert model[key] in archive.namelist(), model[key]
assert archive.read("Metadata/plate_1.png").startswith(b"\x89PNG")

# settings: lists, text with escapes, and the ones left out
assert project["nozzle_diameter"] == ["0.8"] and project["filament_ids"] == ["GFG01"]
assert project["printable_area"] == ["0x0", "340x0", "340x320", "0x320"]
assert project["filament_settings_id"] == ['Bambu PETG; "HF"'], project["filament_settings_id"]
assert project["machine_start_gcode"] == "G28\nM400" and project["filament_notes"] == ""
assert "different_settings_to_system" not in project

# two nozzles, printing with the second
info, model, project, filament, nozzle, _ = unwrap(gcode(H2D))
assert info["printer_model_id"] == "O1D" and info["nozzle_diameters"] == "0.4,0.8"
assert info["nozzle_volume_type"] == "0 1" and info["extruder_type"] == "0 1" and info["filament_maps"] == "2"
assert filament["group_id"] == "1" and filament["nozzle_diameter"] == "0.80"
assert nozzle == {"id": "1", "extruder_id": "2", "nozzle_diameter": "0.8", "volume_type": "High Flow"}
assert model["filament_maps"] == "2" and model["filament_volume_maps"] == "1"
assert project["nozzle_volume_type"] == ["Standard", "High Flow"]
assert unwrap(gcode({**H2D, "filament_map": "1"}))[3]["volume_type"] == "Standard"

# Windows line ends
assert unwrap(gcode(H2S, newline="\r\n"))[0]["printer_model_id"] == "O1S"
# a nozzle rack (H3C, P3C): the nozzle is the rack slot in filament_nozzle_map
_, _, _, filament, nozzle, _ = unwrap(gcode({**H2S, "printer_model": "Bambu Lab H3C", "filament_nozzle_map": "1"}))
assert nozzle["id"] == "1" and nozzle["extruder_id"] == "1" and filament["group_id"] == "1", (nozzle, filament)

# estimate: 1 mm + 10 mm at 10 mm/s, 3.5 s of pauses, 0.5 mm at 30 mm/s; 1.5 mm of filament
seconds, filament_mm = b3.estimate(MOVES)
assert math.isclose(seconds, 1.1 + 3.5 + 0.5 / 30) and math.isclose(filament_mm, 1.5), (seconds, filament_mm)
# absolute E, G92, and relative moves (E is relative too under G91, as in scan_printed)
assert math.isclose(b3.estimate("M82\nG1 X1 E5 F60\nG92 E0\nG1 X2 E3\nG91\nG1 X1 E1\n")[1], 9)
assert math.isclose(b3.estimate("M83\nG91\nG90\nG1 X1 E5 F60\nG1 X2 E5\n")[1], 10), "G90 keeps M83"

# what it recognises, and what it refuses
assert b3.is_bambu(gcode(H2S)) and b3.is_bambu(gcode({"printer_model": "Bambu Lab Z9"}))
assert not b3.is_bambu("G28\n") and not b3.is_bambu(gcode({"printer_model": "Creality Ender-3"}))
for change, expected in (({"printer_model": "Bambu Lab Z9"}, "Z9"),
                         ({"filament_ids": "GFG01;GFA00"}, "2 filaments"),
                         ({"nozzle_volume_type": "Odd"}, "Odd"),
                         ({"filament_map": "3"}, "nozzle settings"),
                         ({"nozzle_volume_type": ""}, "no nozzle_volume_type"),
                         ({"filament_density": ""}, "no filament_density")):
    try:
        b3.wrap(gcode({**H2S, **change}))
    except b3.WrapError as e:
        assert expected in str(e), e
    else:
        raise AssertionError(change)

# every Bambu start code there is (private repo only)
files = sorted(glob.glob(os.path.join(HERE, "Design", "bambu profile bulding", "*", "*", "Start.*.gcode")))
for path in files:
    text = open(path, encoding="utf-8").read()
    name = os.path.basename(path)
    assert b3.is_bambu(text), name
    info, model, project, filament, nozzle, _ = unwrap(text)
    assert filament["volume_type"] == ("High Flow" if " HF " in name else "Standard"), name
    assert nozzle["nozzle_diameter"] == ("0.8" if " 0.8 " in name else "0.4"), name
    assert filament["type"] == ("PETG" if "PETG" in name else "PLA"), name
    slot = b3.read_config(text).get("filament_nozzle_map")
    assert nozzle["id"] == filament["group_id"] == (slot or str(int(info["filament_maps"]) - 1)), name

print(f"bambu_3mf: all checks passed ({len(files)} start codes)")
