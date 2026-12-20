"""The .gcode.3mf that Bambu Studio and Bambu Lab printers take: the G-code
plus a description of the printer, nozzle and filament it is for.

Bambu Studio 02.09 leaves the nozzle out of the 3MF it makes from a plain
.gcode, and the H2S stops that with error 0500-4046. Everything written here
comes from the CONFIG_BLOCK Bambu Studio put in the printer's start code, so
nothing is asked of the user. Checked against Bambu Studio 02.09.01.70 slices
for every printer in PRINTER_IDS. Print time and filament are estimates, the
thumbnails are blank, and only one filament is supported.

No bpy, so it also runs outside Blender (tests/test_bambu_3mf.py).
"""

import datetime
import hashlib
import io
import json
import math
import re
import struct
import zipfile
import zlib
from xml.sax.saxutils import quoteattr

STUDIO_VERSION = "02.09.01.70"  # the version whose 3MF layout this copies
# printer_model in the start code: Bambu Studio's model_id
# (resources/printers/*.json in its source).
PRINTER_IDS = {
    "Bambu Lab A1": "N2S",
    "Bambu Lab A1 mini": "N1",
    "Bambu Lab A2L": "N9",
    "Bambu Lab H2C": "O1C2",  # the H2C profile's id (O1C is the original hardware; Bambu Studio writes O1C2 for both)
    "Bambu Lab H2D": "O1D",
    "Bambu Lab H2D Pro": "O1E",
    "Bambu Lab H2S": "O1S",
    "Bambu Lab H3C": "N10",
    "Bambu Lab P1P": "C11",
    "Bambu Lab P1S": "C12",
    "Bambu Lab P2S": "N7",
    "Bambu Lab P3C": "N11",
    "Bambu Lab X1": "BL-P002",
    "Bambu Lab X1 Carbon": "BL-P001",
    "Bambu Lab X1E": "C13",
    "Bambu Lab X2D": "N6",
}
EXTRUDER_TYPES = {"Direct Drive": 0, "Bowden": 1}
VOLUME_TYPES = {"Standard": 0, "High Flow": 1}
PREPARE_SECONDS = 370  # heating and levelling in the start code, as Bambu Studio counts it

# Settings that are lists in project_settings.config. STRING_LISTS are written
# "a";"b" in the G-code, VALUE_LISTS a,b. The rest are single values.
STRING_LISTS = set("""
default_filament_colour default_filament_profile extruder_ams_count
extruder_colour extruder_nozzle_stats extruder_nozzle_stats_new
extruder_variant_list filament_colour filament_colour_type
filament_dev_ams_drying_ams_limitations filament_diameter_map
filament_end_gcode filament_extruder_variant filament_ids
filament_mixed_components filament_mixed_gradient_curve
filament_mixed_gradient_range filament_mixed_sublayer_ratios
filament_multi_colour filament_prime_tower_speed_factor_curve
filament_settings_id filament_start_gcode filament_type filament_vendor
post_process print_compatible_printers print_extruder_variant
printer_extruder_variant upward_compatible_machine
volumetric_speed_coefficients
""".split())

VALUE_LISTS = set("""
activate_air_filtration additional_cooling_fan_speed
additional_fan_full_speed_layer ams_nozzle_idx bed_exclude_area
bed_heat_soak_area bridge_speed chamber_temperatures circle_compensation_speed
close_additional_fan_first_x_layers close_fan_the_first_x_layers
close_optional_fan_first_x_layers complete_print_exhaust_fan_speed
cool_plate_temp cool_plate_temp_initial_layer
cooling_perimeter_transition_distance cooling_slowdown_logic counter_coef_1
counter_coef_2 counter_coef_3 counter_limit_max counter_limit_min
default_acceleration default_nozzle_volume_type deretraction_speed
diameter_limit during_print_exhaust_fan_speed enable_height_slowdown
enable_overhang_bridge_fan enable_overhang_speed enable_pressure_advance
eng_plate_temp eng_plate_temp_initial_layer extruder_max_nozzle_count
extruder_nozzle_count extruder_nozzle_diameter extruder_nozzle_slot
extruder_nozzle_volume_type extruder_offset extruder_printable_area
extruder_printable_height extruder_type fan_cooling_layer_time fan_max_speed
fan_min_speed filament_adaptive_volumetric_speed
filament_adhesiveness_category filament_bridge_speed filament_change_length
filament_change_length_nc filament_cooling_before_tower filament_cost
filament_density filament_deretraction_speed
filament_dev_ams_drying_heat_distortion_temperature
filament_dev_ams_drying_temperature filament_dev_ams_drying_time
filament_dev_chamber_drying_bed_temperature filament_dev_chamber_drying_time
filament_dev_drying_cooling_temperature
filament_dev_drying_softening_temperature filament_diameter
filament_enable_overhang_speed filament_extruder_compatibility
filament_flow_ratio filament_flush_temp filament_flush_temp_fast
filament_flush_volumetric_speed filament_idle_travel_cooling_enabled
filament_is_mixed filament_is_support filament_long_retractions_when_cut
filament_map filament_map_2 filament_max_volumetric_speed
filament_metal_stickiness filament_minimal_purge_on_wipe_tower
filament_mixed_gradient filament_mixed_gradient_per_part filament_nozzle_map
filament_overhang_1_4_speed filament_overhang_2_4_speed
filament_overhang_3_4_speed filament_overhang_4_4_speed
filament_overhang_totally_speed filament_pre_cooling_temperature
filament_pre_cooling_temperature_nc filament_pre_heating_enabled
filament_preheat_temperature_delta filament_prime_volume
filament_prime_volume_nc filament_printable filament_ramming_travel_time
filament_ramming_travel_time_nc filament_ramming_volumetric_speed
filament_ramming_volumetric_speed_nc filament_retract_before_wipe
filament_retract_length_nc filament_retract_length_toolchange
filament_retract_restart_extra filament_retract_restart_extra_toolchange
filament_retract_when_changing_layer filament_retraction_distances_when_cut
filament_retraction_length filament_retraction_minimum_travel
filament_retraction_speed filament_scarf_gap filament_scarf_height
filament_scarf_length filament_scarf_seam_type filament_self_index
filament_shrink filament_soluble filament_tower_interface_pre_extrusion_dist
filament_tower_interface_pre_extrusion_length
filament_tower_interface_print_temp filament_tower_interface_purge_volume
filament_tower_ironing_area filament_velocity_adaptation_factor
filament_volume_map filament_wipe filament_wipe_distance filament_z_hop
filament_z_hop_types fins_extrude_safe_temp first_layer_print_sequence
first_x_layer_fan_speed first_x_layer_optional_fan_speed
first_x_layer_part_fan_speed flush_multiplier flush_multiplier_fast
flush_volumes_matrix flush_volumes_vector full_fan_speed_layer
gap_infill_speed grab_length head_wrap_detect_zone hole_coef_1 hole_coef_2
hole_coef_3 hole_limit_max hole_limit_min hot_plate_temp
hot_plate_temp_initial_layer hotend_cooling_rate hotend_cooling_rate_on_rack
hotend_heating_rate impact_strength_z initial_layer_acceleration
initial_layer_infill_speed initial_layer_speed
initial_layer_travel_acceleration inner_wall_acceleration inner_wall_speed
internal_solid_infill_speed ironing_fan_speed long_retractions_when_cut
long_retractions_when_ec machine_max_acceleration_e
machine_max_acceleration_extruding machine_max_acceleration_retracting
machine_max_acceleration_travel machine_max_acceleration_x
machine_max_acceleration_y machine_max_acceleration_z machine_max_jerk_e
machine_max_jerk_x machine_max_jerk_y machine_max_jerk_z machine_max_speed_e
machine_max_speed_x machine_max_speed_y machine_max_speed_z
machine_min_extruding_rate machine_min_travel_rate max_layer_height
min_layer_height min_temperature_when_ec no_slow_down_for_cooling_on_outwalls
nozzle_diameter nozzle_flush_dataset nozzle_temperature
nozzle_temperature_initial_layer nozzle_temperature_range_high
nozzle_temperature_range_low nozzle_type nozzle_volume nozzle_volume_type
optional_cooling_fan_speed optional_fan_full_speed_layer
other_layers_print_sequence outer_wall_acceleration outer_wall_speed
overhang_1_4_speed overhang_2_4_speed overhang_3_4_speed overhang_4_4_speed
overhang_fan_speed overhang_fan_threshold
overhang_threshold_participating_cooling overhang_totally_speed
override_process_overhang_speed physical_extruder_map pre_start_fan_time
pressure_advance print_extruder_id printable_area printer_extruder_id
reduce_fan_stop_start_freq required_nozzle_HRC retract_before_wipe
retract_length_toolchange retract_lift_above retract_lift_below
retract_restart_extra retract_restart_extra_toolchange
retract_when_changing_layer retraction_distances_when_cut
retraction_distances_when_ec retraction_length retraction_minimum_travel
retraction_speed slow_down_for_layer_cooling slow_down_layer_time
slow_down_min_speed slowdown_end_acc slowdown_end_height slowdown_end_speed
slowdown_start_acc slowdown_start_height slowdown_start_speed
small_perimeter_speed small_perimeter_threshold sparse_infill_acceleration
sparse_infill_speed start_end_points supertack_plate_temp
supertack_plate_temp_initial_layer support_interface_speed support_speed
temperature_vitrification textured_plate_temp
textured_plate_temp_initial_layer thumbnail_size top_solid_infill_flow_ratio
top_surface_acceleration top_surface_speed travel_acceleration
travel_short_distance_acceleration travel_speed travel_speed_z
vertical_shell_speed wipe wipe_distance wipe_tower_x wipe_tower_y
wrapping_exclude_area z_hop z_hop_types
""".split())


class WrapError(ValueError):
    """The G-code doesn't say enough to describe it in a 3MF."""


def unescape(text):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "r": "\r"}.get(m[1], m[1]), text, flags=re.S)


def split_strings(text):
    """Split a "a";"b" list; the quotes are optional, as in Bambu Studio."""
    items = re.findall(r'(?:^|;)(?:"((?:[^"\\]|\\.)*)"|([^;]*))', text)
    return [unescape(quoted) if quoted else plain for quoted, plain in items]


def read_config(text):
    """{setting: value} from Bambu Studio's CONFIG_BLOCK, {} without one."""
    block = re.search(r"^; CONFIG_BLOCK_START\s*$(.*?)^; CONFIG_BLOCK_END\s*$", text, re.S | re.M)
    if not block:
        return {}
    return dict(re.findall(r"^; (\w+) = ?(.*?)\r?$", block[1], re.M))


def is_bambu(text):
    """Whether the start code was sliced for a Bambu Lab printer."""
    return read_config(text).get("printer_model", "").startswith("Bambu Lab ")


def project_settings(config):
    out = {"from": "project", "name": "project_settings", "version": STUDIO_VERSION}
    for key, value in config.items():
        if key in ("different_settings_to_system", "inherits_group"):
            continue  # ambiguous in the G-code, and Bambu Studio doesn't need them
        if key in STRING_LISTS:
            out[key] = split_strings(value)
        elif key in VALUE_LISTS:
            out[key] = value.split(",")
        else:
            out[key] = unescape(value)
    return out


def estimate(text):
    """(seconds, filament mm) from moves and G4 pauses; no acceleration."""
    pos = dict.fromkeys("XYZE", 0.0)
    feed, seconds, filament = 0.0, 0.0, 0.0
    relative = relative_e = False
    for line in text.splitlines():
        words = line.split(";", 1)[0].split()
        if not words:
            continue
        code = words[0]
        if code in ("G90", "G91"):
            relative = code == "G91"
        elif code in ("M82", "M83"):
            relative_e = code == "M83"
        elif code == "G4":
            for word in words[1:]:
                if re.fullmatch(r"[SP][\d.]+", word):
                    seconds += float(word[1:]) / (1000 if word[0] == "P" else 1)
        elif code in ("G0", "G1", "G2", "G3", "G92"):
            args = {}
            for word in words[1:]:
                try:
                    args[word[0]] = float(word[1:])
                except ValueError:
                    pass
            if code == "G92":
                pos.update((a, v) for a, v in args.items() if a in pos)
                continue
            feed = args.get("F", feed)
            step = {}
            for axis in "XYZE":
                if axis in args:
                    rel = relative or (axis == "E" and relative_e)
                    step[axis] = args[axis] if rel else args[axis] - pos[axis]
                    pos[axis] += step[axis]
            length = math.hypot(*(step.get(a, 0.0) for a in "XYZ")) or abs(step.get("E", 0.0))
            if feed > 0:
                seconds += length / feed * 60
            filament += step.get("E", 0.0)
    return seconds, max(filament, 0.0)


def blank_png(size):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(1 + size * 4) * size))
            + chunk(b"IEND", b""))


def metadata(pairs):
    return "".join(f"    <metadata key={quoteattr(k)} value={quoteattr(str(v))}/>\n" for k, v in pairs)


def wrap(text):
    """The .gcode.3mf for the G-code text, as bytes. Raises WrapError."""
    config = read_config(text)

    def need(key):
        if not config.get(key):
            raise WrapError(f"no {key} in the start code's CONFIG_BLOCK")
        return config[key]

    model = need("printer_model")
    if model not in PRINTER_IDS:
        raise WrapError(f"'{model}' isn't a printer it knows")
    # One value per extruder; filament_map is the extruder (from 1) that prints.
    try:
        volumes = [VOLUME_TYPES[v] for v in need("nozzle_volume_type").split(",")]
        extruder_types = [EXTRUDER_TYPES[v] for v in need("extruder_type").split(",")]
        diameters = [float(v) for v in need("nozzle_diameter").split(",")]
        extruder = int(need("filament_map"))
        volume, nozzle = volumes[extruder - 1], diameters[extruder - 1]
        # the nozzle (from 0): one per extruder, or a slot of the nozzle rack
        # (H3C, P3C), as Bambu Studio writes it
        nozzle_id = int(config.get("filament_nozzle_map") or extruder - 1)
    except WrapError:
        raise
    except (KeyError, IndexError, ValueError) as error:
        raise WrapError(f"can't read the nozzle settings in the start code ({error})")
    volume_name = next(name for name, value in VOLUME_TYPES.items() if value == volume)

    filament_ids = split_strings(need("filament_ids"))
    if len(filament_ids) != 1:
        raise WrapError(f"the start code has {len(filament_ids)} filaments, only one is supported")
    filament_type = split_strings(need("filament_type"))[0]
    colour = split_strings(need("filament_colour"))[0]

    seconds, filament_mm = estimate(text)
    seconds += PREPARE_SECONDS
    area = math.pi * (float(need("filament_diameter")) / 2) ** 2
    grams = filament_mm * area / 1000 * float(need("filament_density"))

    slice_info = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n  <header>\n'
        '    <header_item key="X-BBL-Client-Type" value="slicer"/>\n'
        f'    <header_item key="X-BBL-Client-Version" value="{STUDIO_VERSION}"/>\n'
        "  </header>\n  <plate>\n"
        + metadata([
            ("index", 1), ("extruder_type", " ".join(map(str, extruder_types))),
            ("nozzle_volume_type", " ".join(map(str, volumes))),
            ("printer_model_id", PRINTER_IDS[model]), ("nozzle_diameters", ",".join(f"{d:g}" for d in diameters)),
            ("timelapse_type", 0), ("prediction", round(seconds)), ("weight", f"{grams:.2f}"),
            ("pause_count", 0), ("outside", "false"), ("support_used", "false"),
            ("label_object_enabled", "false"), ("support_material_on_wipe_tower", "false"),
            ("enable_filament_dynamic_map", "false"), ("has_filament_switcher", "false"),
            ("multi_nozzle_diameter_mode", 0), ("filament_maps", extruder), ("limit_filament_maps", 0)])
        + f'    <filament id="1" tray_info_idx={quoteattr(filament_ids[0])} type={quoteattr(filament_type)}'
        f' color={quoteattr(colour)} used_m="{filament_mm / 1000:.2f}" used_g="{grams:.2f}" group_id="{nozzle_id}"'
        f' nozzle_diameter="{nozzle:.2f}" volume_type="{volume_name}" used_for_object="true"'
        ' used_for_support="false" directly_used="true" total_load_time="0.00" total_unload_time="0.00"/>\n'
        f'    <nozzle id="{nozzle_id}" extruder_id="{extruder}" nozzle_diameter="{nozzle:g}" volume_type="{volume_name}"/>\n'
        "  </plate>\n</config>\n")

    # Without filament_volume_maps Bambu Studio shows an empty preview.
    model_settings = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n  <plate>\n'
        + metadata([
            ("plater_id", 1), ("plater_name", ""), ("locked", "false"),
            ("filament_map_mode", "Manual" if len(volumes) > 1 else "Auto For Flush"),
            ("filament_maps", extruder),
            ("filament_volume_maps", volume), ("gcode_file", "Metadata/plate_1.gcode"),
            ("thumbnail_file", "Metadata/plate_1.png"),
            ("thumbnail_no_light_file", "Metadata/plate_no_light_1.png"),
            ("top_file", "Metadata/top_1.png"), ("pick_file", "Metadata/pick_1.png")])
        + "  </plate>\n</config>\n")

    today = datetime.date.today().isoformat()
    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US"'
        ' xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"'
        ' xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">\n'
        f' <metadata name="Application">BambuStudio-{STUDIO_VERSION}</metadata>\n'
        ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
        f' <metadata name="CreationDate">{today}</metadata>\n'
        f' <metadata name="ModificationDate">{today}</metadata>\n'
        " <resources>\n </resources>\n <build/>\n</model>\n")

    rels = '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
    root_rels = rels + (
        ' <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        ' <Relationship Target="/Metadata/plate_1.png" Id="rel-2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"/>\n'
        ' <Relationship Target="/Metadata/plate_1.png" Id="rel-4" Type="http://schemas.bambulab.com/package/2021/cover-thumbnail-middle"/>\n'
        ' <Relationship Target="/Metadata/plate_1_small.png" Id="rel-5" Type="http://schemas.bambulab.com/package/2021/cover-thumbnail-small"/>\n'
        "</Relationships>")
    gcode_rels = rels + (
        ' <Relationship Target="/Metadata/plate_1.gcode" Id="rel-1" Type="http://schemas.bambulab.com/package/2021/gcode"/>\n'
        "</Relationships>")
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        ' <Default Extension="png" ContentType="image/png"/>\n'
        ' <Default Extension="gcode" ContentType="text/x.gcode"/>\n</Types>')
    sequence = {"plate_1": {"nozzle_sequence": [nozzle_id], "optimal_assignment": [0], "sequence": [1]}}

    gcode = text.encode("utf-8")
    png = blank_png(512)
    files = {
        "[Content_Types].xml": content_types,
        "_rels/.rels": root_rels,
        "3D/3dmodel.model": model_xml,
        "Metadata/plate_1.png": png,
        "Metadata/plate_1_small.png": blank_png(128),
        "Metadata/plate_no_light_1.png": png,
        "Metadata/top_1.png": png,
        "Metadata/pick_1.png": png,
        "Metadata/plate_1.gcode": gcode,
        "Metadata/plate_1.gcode.md5": hashlib.md5(gcode).hexdigest().upper(),
        "Metadata/_rels/model_settings.config.rels": gcode_rels,
        "Metadata/model_settings.config": model_settings,
        "Metadata/project_settings.config": json.dumps(project_settings(config), indent=4, sort_keys=True),
        "Metadata/slice_info.config": slice_info,
        "Metadata/filament_sequence.json": json.dumps(sequence),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()
