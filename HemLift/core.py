# HemLift — MMD 手提起裙插件
# Copyright (C) 2026 HemLift contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Core analysis, non-destructive setup and grab logic for HemLift."""

import math
import re

import bpy
from mathutils import Matrix, Vector

from . import gn

ATTR_MASK = "hemlift_mask"
ATTR_T = "hemlift_t"

ANCHOR_L = "HemLift_Hand.L"
ANCHOR_R = "HemLift_Hand.R"
ANCHOR_AXIS = "HemLift_Axis"
CONTROLS_COLLECTION = "HemLift_Controls"

SKIRT_NAME_RE = re.compile(r"(スカート|skirt|裙|ペチコート|petticoat)", re.IGNORECASE)
# Some rigs abbreviate "Skirt" as "Ski" (e.g. Ski親 / Ski1A_L / SkiA_F).
_SKI_ABBREV_RE = re.compile(r"(?:^|[_\s.\-])Ski(?:親|\d|[A-Z](?:_|$)|_(?:\d|親))")
FINGER_KEYWORDS = (
    "親指", "人指", "中指", "薬指", "小指",
    "thumb", "index", "middle", "ring", "pinky", "finger", "指",
)
_HAND_EXCLUDE = (
    "dummy", "shadow", "調整", "adjust", "捩", "先", "指", "finger", "target", "mmr", "ik調整",
)
_AXIS_CANDIDATES = (
    "下半身", "腰", "センター", "hips", "Hips", "hip", "pelvis", "Pelvis", "root", "全ての親",
)

_SCALAR_SOCKETS = (
    # socket name, property name, length in world units
    ("Grip L", "grip_l", False),
    ("Grip R", "grip_r", False),
    ("Width", "width_angle", False),
    ("Pin Top", "pin_top", False),
    ("Gather", "gather", False),
    ("Collision", "collision", True),
    ("Max Stretch", "max_stretch", True),
    ("Lift Scale", "lift_scale", False),
)


class HemLiftError(Exception):
    pass


# ---------------------------------------------------------------------------
# naming / detection helpers
# ---------------------------------------------------------------------------

def is_skirt_name(name):
    if not name:
        return False
    if name.startswith("_") or name.endswith("_MMR-Target"):
        return False
    return bool(SKIRT_NAME_RE.search(name) or _SKI_ABBREV_RE.search(name))


def _side_matches(name, side):
    low = name.lower()
    if side == "L":
        if re.search(r"[._\- ]l$", low) or "left" in low or "左" in name or re.match(r"^l[._\-]", low):
            return True
    else:
        if re.search(r"[._\- ]r$", low) or "right" in low or "右" in name or re.match(r"^r[._\-]", low):
            return True
    return False


def find_hand_bone(arm, side):
    best_name, best_score = "", -1e9
    for b in arm.data.bones:
        name = b.name
        low = name.lower()
        if name.startswith("_") or not _side_matches(name, side):
            continue
        if any(part in low or part in name for part in _HAND_EXCLUDE):
            continue
        if "手首" in name:
            score = 100.0
        elif "wrist" in low:
            score = 90.0
        elif "hand" in low:
            score = 80.0
        else:
            continue
        if low in ("hand.l", "hand.r", "hand_ik.l", "hand_ik.r", "hand_fk.l", "hand_fk.r", "wrist.l", "wrist.r"):
            score += 8.0
        if b.use_deform:
            score += 5.0
        if b.parent is not None:
            pname = b.parent.name
            if any(k in pname or k in pname.lower() for k in ("腕", "ひじ", "arm", "forearm", "elbow")):
                score += 4.0
        if re.search(r"[._\- ][lr]$", low):
            score += 2.0
        score -= len(name) * 0.01
        if score > best_score:
            best_score = score
            best_name = name
    return best_name


def find_skirt_bones(arm):
    bones = []
    for b in arm.data.bones:
        if not is_skirt_name(b.name):
            continue
        if "調整" in b.name or "adjust" in b.name.lower():
            continue
        bones.append(b)
    return bones


def find_axis_bone(arm, skirt_bones):
    """Return (axis bone name, root skirt bones)."""
    roots = []
    if skirt_bones:
        skirt_set = set(skirt_bones)
        roots = [b for b in skirt_bones if b.parent is None or b.parent not in skirt_set]
        if not roots:
            roots = list(skirt_bones)
        if roots:
            ancestor_sets = []
            for r in roots:
                names = set()
                p = r
                while p is not None:
                    names.add(p.name)
                    p = p.parent
                ancestor_sets.append(names)
            common = set.intersection(*ancestor_sets) if ancestor_sets else set()
            p = roots[0].parent
            while p is not None:
                if p.name in common and p not in skirt_set:
                    return p.name, roots
                p = p.parent
    # fall back to common MMD pelvis names
    for cand in _AXIS_CANDIDATES:
        if cand in arm.data.bones:
            return cand, roots
    for cand in _AXIS_CANDIDATES:
        low = cand.lower()
        for b in arm.data.bones:
            if b.name.lower() == low:
                return b.name, roots
    return "", roots


def palm_rest_point(arm, bone_name):
    """Palm centre in armature rest space."""
    b = arm.data.bones.get(bone_name)
    if b is None:
        return Vector((0.0, 0.0, 0.0))
    head = b.head_local.copy()
    tail = b.tail_local.copy()
    knuckles = []
    for child in b.children:
        cname = child.name
        low = cname.lower()
        if any(k in cname or k in low for k in FINGER_KEYWORDS):
            knuckles.append(child.head_local.copy())
    if len(knuckles) >= 2:
        avg = sum(knuckles, Vector()) / len(knuckles)
        return 0.5 * avg + 0.5 * (head + 0.8 * (tail - head))
    return head + 0.78 * (tail - head)


def pose_world_point(arm, bone_name, rest_point_arm):
    """Map a rest-space armature point through the current pose of a bone."""
    if not bone_name or bone_name not in arm.pose.bones or bone_name not in arm.data.bones:
        return arm.matrix_world @ rest_point_arm
    pb = arm.pose.bones[bone_name]
    rest_inv = arm.data.bones[bone_name].matrix_local.inverted()
    return arm.matrix_world @ (pb.matrix @ rest_inv @ rest_point_arm)


# ---------------------------------------------------------------------------
# mesh analysis
# ---------------------------------------------------------------------------

def _read_float_attribute(container, name, count):
    attr = container.attributes.get(name)
    if attr is None or attr.data_type != 'FLOAT' or attr.domain != 'POINT' or len(attr.data) != count:
        return None
    values = [0.0] * count
    attr.data.foreach_get("value", values)
    return values


def _write_float_attribute(mesh_data, name, values):
    old = mesh_data.attributes.get(name)
    if old is not None:
        mesh_data.attributes.remove(old)
    attr = mesh_data.attributes.new(name, 'FLOAT', 'POINT')
    attr.data.foreach_set("value", values)
    return attr


def skirt_weights(mesh):
    """Return (mask, cloth vertex indices, used skirt group names)."""
    me = mesh.data
    if me is None or len(me.vertices) == 0:
        return [0.0], [], set()
    skirt_groups = {g.index: g.name for g in mesh.vertex_groups if is_skirt_name(g.name)}
    count = len(me.vertices)
    mask = [0.0] * count
    cloth = []
    used_counts = {idx: 0 for idx in skirt_groups}
    if skirt_groups:
        for v in me.vertices:
            total = 0.0
            for ge in v.groups:
                if ge.group in skirt_groups:
                    w = ge.weight
                    total += w
                    if w > 0.0001:
                        used_counts[ge.group] += 1
            if total > 0.001:
                mask[v.index] = min(1.0, total)
                cloth.append(v.index)
    used = {skirt_groups[i] for i, c in used_counts.items() if c > 0}
    return mask, cloth, used


def _skirt_stats(names):
    first, second = set(), set()
    for name in names:
        m = re.search(r"_(\d+)_(\d+)$", name)
        if m:
            first.add(int(m.group(1)))
            second.add(int(m.group(2)))
            continue
        m = re.match(r"^Ski(\d+)([A-Z])_[LR]$", name)
        if m:
            first.add(int(m.group(1)))
            second.add(m.group(2))
    if not first or not second:
        return 0, 0
    a, b = len(first), len(second)
    return max(a, b), min(a, b)


def find_mesh_for_arm(arm):
    if arm is None:
        return None
    settings = getattr(arm, "hemlift", None)
    if settings is not None and settings.initialized and settings.mesh is not None:
        if settings.mesh.name in bpy.data.objects:
            return settings.mesh
    candidates = []
    for o in bpy.data.objects:
        if o.type != 'MESH':
            continue
        parented = o.parent == arm
        has_arm_mod = any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers)
        if not (parented or has_arm_mod):
            continue
        _mask, cloth, used = skirt_weights(o)
        candidates.append((len(cloth), 1 if parented else 0, len(used), o))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return candidates[0][3]


def analyze(arm, mesh):
    """Inspect skirt weights, hand bones and pelvis axis. Raises HemLiftError."""
    if arm is None or arm.type != 'ARMATURE':
        raise HemLiftError("请先选择一个 MMD 骨架")
    if mesh is None or mesh.type != 'MESH':
        raise HemLiftError("未找到与骨架关联的裙子网格（请确认骨架已绑定网格）")
    me = mesh.data
    mask, cloth, used_groups = skirt_weights(mesh)
    if not cloth:
        raise HemLiftError("没有在网格上找到裙子权重（顶点组名需包含 スカート / Skirt / 裙 / Ski 等）")

    mw = mesh.matrix_world
    world_z = [0.0] * len(me.vertices)
    for i in cloth:
        world_z[i] = (mw @ me.vertices[i].co).z
    zmax = max(world_z[i] for i in cloth)
    zmin = min(world_z[i] for i in cloth)
    height = zmax - zmin
    if height < 1e-4:
        raise HemLiftError("裙子高度异常（顶点都在同一水平面上），无法分析")

    tvals = [0.0] * len(me.vertices)
    inv_h = 1.0 / height
    for i in cloth:
        t = (zmax - world_z[i]) * inv_h
        tvals[i] = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)

    hand_l = find_hand_bone(arm, "L")
    hand_r = find_hand_bone(arm, "R")
    if not hand_l and not hand_r:
        raise HemLiftError("未找到 MMD 手骨（如 手首.L / 手首.R / 左手首 / 右手首）")

    skirt_bones = find_skirt_bones(arm)
    axis_bone, root_bones = find_axis_bone(arm, skirt_bones)
    if root_bones:
        pts = [b.head_local.copy() for b in root_bones]
        axis_rest_arm = sum(pts, Vector()) / len(pts)
    else:
        top = [i for i in cloth if tvals[i] <= 0.15] or cloth[:1]
        arm_inv = arm.matrix_world.inverted()
        acc = Vector((0.0, 0.0, 0.0))
        for i in top:
            acc += arm_inv @ (mw @ me.vertices[i].co)
        axis_rest_arm = acc / len(top)
    axis_world_rest = arm.matrix_world @ axis_rest_arm

    # Auto body guard radius: inner radius of the upper/middle skirt.
    radii = []
    for i in cloth:
        if 0.2 <= tvals[i] <= 0.55:
            w = mw @ me.vertices[i].co
            radii.append(math.hypot(w.x - axis_world_rest.x, w.y - axis_world_rest.y))
    if not radii:
        for i in cloth:
            w = mw @ me.vertices[i].co
            radii.append(math.hypot(w.x - axis_world_rest.x, w.y - axis_world_rest.y))
    radii.sort()
    p25 = radii[int(0.25 * (len(radii) - 1))] if radii else 0.2
    auto_collision = max(0.03, min(0.5, 0.55 * p25))
    auto_max_stretch = max(0.35, min(2.0, 1.8 * height))

    cols, rows = _skirt_stats(used_groups)
    if cols == 0 and skirt_bones:
        cols, rows = _skirt_stats(b.name for b in skirt_bones)

    return {
        "mask": mask,
        "t": tvals,
        "cloth_indices": cloth,
        "cloth_count": len(cloth),
        "zmin": zmin,
        "zmax": zmax,
        "height": height,
        "hand_l": hand_l,
        "hand_r": hand_r,
        "palm_l": palm_rest_point(arm, hand_l) if hand_l else Vector(),
        "palm_r": palm_rest_point(arm, hand_r) if hand_r else Vector(),
        "axis_bone": axis_bone,
        "axis_rest_arm": axis_rest_arm,
        "auto_collision": auto_collision,
        "auto_max_stretch": auto_max_stretch,
        "columns": cols,
        "rows": rows,
        "used_groups": sorted(used_groups),
    }


# ---------------------------------------------------------------------------
# anchors and collections
# ---------------------------------------------------------------------------

def ensure_controls_collection():
    coll = bpy.data.collections.get(CONTROLS_COLLECTION)
    if coll is None:
        coll = bpy.data.collections.new(CONTROLS_COLLECTION)
    scene = bpy.context.scene
    if scene is not None and coll.name not in scene.collection.children:
        try:
            scene.collection.children.link(coll)
        except RuntimeError:
            pass
    return coll


def _new_anchor(name, coll, display_type, display_size, color):
    old = bpy.data.objects.get(name)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    obj = bpy.data.objects.new(name, None)
    coll.objects.link(obj)
    obj.empty_display_type = display_type
    obj.empty_display_size = display_size
    obj.hide_render = True
    obj.color = color
    try:
        obj.show_in_front = True
    except AttributeError:
        pass
    for key in ("hemlift_anchor", "hemlift_managed"):
        obj[key] = True
    return obj


def parent_anchor(obj, arm, bone_name, world_pos):
    obj.parent = None
    obj.matrix_parent_inverse = Matrix.Identity(4)
    if bone_name and bone_name in arm.data.bones:
        obj.parent = arm
        obj.parent_type = 'BONE'
        obj.parent_bone = bone_name
    else:
        obj.parent = arm
        obj.parent_type = 'OBJECT'
        obj.parent_bone = ""
    obj.matrix_world = Matrix.Translation(world_pos)
    try:
        bpy.context.view_layer.update()
    except Exception:
        pass


def _valid_object(obj):
    return obj is not None and obj.name in bpy.data.objects


def _set_viewport_hidden(obj, hidden):
    if not _valid_object(obj):
        return
    try:
        obj.hide_set(bool(hidden))
    except Exception:
        obj.hide_viewport = bool(hidden)


def _refresh_depsgraph():
    try:
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()
    except Exception:
        pass


def apply_anchor_visibility(settings):
    show = bool(settings.initialized and settings.enabled and settings.show_anchors)
    for obj in (settings.hand_l_anchor, settings.hand_r_anchor, settings.axis_anchor):
        if _valid_object(obj):
            _set_viewport_hidden(obj, not show)
            obj.hide_render = True


# ---------------------------------------------------------------------------
# modifier / driver syncing
# ---------------------------------------------------------------------------

def _modifier(mesh):
    if not _valid_object(mesh):
        return None
    return mesh.modifiers.get(gn.MODIFIER_NAME)


def remove_drivers(mesh):
    if not _valid_object(mesh) or mesh.animation_data is None:
        return
    ad = mesh.animation_data
    prefix = 'modifiers["%s"]' % gn.MODIFIER_NAME
    for fc in list(ad.drivers):
        if fc.data_path.startswith(prefix):
            ad.drivers.remove(fc)
    if ad.action is None and len(ad.drivers) == 0 and len(ad.nla_tracks) == 0:
        try:
            mesh.animation_data_clear()
        except Exception:
            pass


def _create_drivers(arm, mesh, ng, settings):
    ids = gn.socket_identifiers(ng)
    inv_scale = 1.0 / max(float(settings.unit_scale), 1e-6)
    for socket_name, prop_name, is_length in _SCALAR_SOCKETS:
        path = 'modifiers["%s"]["%s"]' % (gn.MODIFIER_NAME, ids[socket_name])
        fc = mesh.driver_add(path)
        drv = fc.driver
        drv.type = 'SCRIPTED'
        var = drv.variables.new()
        var.name = "src"
        var.type = 'SINGLE_PROP'
        target = var.targets[0]
        target.id_type = 'OBJECT'
        target.id = arm
        target.data_path = "hemlift." + prop_name
        drv.expression = ("src*%.9g" % inv_scale) if is_length else "src"


def sync_inputs(arm, mesh, settings, create_drivers=False):
    mod = _modifier(mesh)
    if mod is None or mod.node_group is None:
        return
    ng = mod.node_group
    ids = gn.socket_identifiers(ng)
    if create_drivers:
        remove_drivers(mesh)
        mod.node_group = ng
        _create_drivers(arm, mesh, ng, settings)

    axis = settings.axis_anchor if _valid_object(settings.axis_anchor) else mesh
    hand_l = settings.hand_l_anchor if _valid_object(settings.hand_l_anchor) else axis
    hand_r = settings.hand_r_anchor if _valid_object(settings.hand_r_anchor) else axis
    mod[ids["Hand L"]] = hand_l
    mod[ids["Hand R"]] = hand_r
    mod[ids["Axis"]] = axis
    mod[ids["Seed L"]] = tuple(float(v) for v in settings.seed_l)
    mod[ids["Seed R"]] = tuple(float(v) for v in settings.seed_r)
    mod[ids["Hand Ref L"]] = tuple(float(v) for v in settings.hand_ref_l)
    mod[ids["Hand Ref R"]] = tuple(float(v) for v in settings.hand_ref_r)
    mod[ids["Seed T L"]] = float(settings.seed_t_l)
    mod[ids["Seed T R"]] = float(settings.seed_t_r)

    inv_scale = 1.0 / max(float(settings.unit_scale), 1e-6)
    for socket_name, prop_name, is_length in _SCALAR_SOCKETS:
        value = float(getattr(settings, prop_name))
        if is_length:
            value *= inv_scale
        mod[ids[socket_name]] = value
    mod.show_viewport = bool(settings.enabled)
    mod.show_render = bool(settings.enabled)
    try:
        arm.update_tag()
    except Exception:
        pass


def refresh_after_load(arm, settings=None):
    """Re-create drivers after a file load or a late add-on enable.

    Drivers saved in a .blend stay invalid if the add-on was not registered when the
    file was opened, and driven modifier sockets are saved as 0 in that state.
    """
    if settings is None:
        settings = getattr(arm, "hemlift", None)
    if settings is None or not settings.initialized:
        return False
    mesh = settings.mesh
    mod = _modifier(mesh)
    if mod is None or mod.node_group is None:
        return False
    sync_inputs(arm, mesh, settings, create_drivers=True)
    apply_anchor_visibility(settings)
    _refresh_depsgraph()
    return True


def refresh_loaded_models():
    count = 0
    for obj in list(bpy.data.objects):
        if obj.type != 'ARMATURE':
            continue
        settings = getattr(obj, "hemlift", None)
        if settings is None or not settings.initialized:
            continue
        try:
            if refresh_after_load(obj, settings):
                count += 1
        except Exception:
            pass
    return count


# ---------------------------------------------------------------------------
# setup / teardown
# ---------------------------------------------------------------------------

def _reset_capture_state(settings):
    settings.captured_l = False
    settings.captured_r = False
    settings.grip_l = 0.0
    settings.grip_r = 0.0
    settings.seed_l = (0.0, 0.0, 0.0)
    settings.seed_r = (0.0, 0.0, 0.0)
    settings.hand_ref_l = (0.0, 0.0, 0.0)
    settings.hand_ref_r = (0.0, 0.0, 0.0)
    settings.seed_t_l = 0.0
    settings.seed_t_r = 0.0
    settings.grab_dist_l = 0.0
    settings.grab_dist_r = 0.0


def teardown(arm, settings):
    """Remove everything HemLift added for this model; keep shape settings."""
    mesh = settings.mesh if _valid_object(settings.mesh) else None
    if mesh is not None:
        remove_drivers(mesh)
        for mod in list(mesh.modifiers):
            if mod.name == gn.MODIFIER_NAME:
                mesh.modifiers.remove(mod)
        for attr_name in (ATTR_MASK, ATTR_T):
            attr = mesh.data.attributes.get(attr_name)
            if attr is not None:
                mesh.data.attributes.remove(attr)
    for obj in (settings.hand_l_anchor, settings.hand_r_anchor, settings.axis_anchor):
        if _valid_object(obj):
            bpy.data.objects.remove(obj, do_unlink=True)
    for name in (ANCHOR_L, ANCHOR_R, ANCHOR_AXIS):
        obj = bpy.data.objects.get(name)
        if obj is not None and obj.get("hemlift_managed"):
            bpy.data.objects.remove(obj, do_unlink=True)
    coll = bpy.data.collections.get(CONTROLS_COLLECTION)
    if coll is not None and len(coll.objects) == 0:
        bpy.data.collections.remove(coll)
    gn.remove_node_group_if_unused()

    settings.initialized = False
    settings.armature = None
    settings.mesh = None
    settings.hand_l_anchor = None
    settings.hand_r_anchor = None
    settings.axis_anchor = None
    settings.hand_l_bone = ""
    settings.hand_r_bone = ""
    settings.axis_bone = ""
    settings.cloth_count = 0
    settings.skirt_columns = 0
    settings.skirt_rows = 0
    _reset_capture_state(settings)


def setup_model(context, arm, mesh=None):
    """Analyze the model, build attributes/anchors/GN modifier. Raises HemLiftError."""
    if arm is None or arm.type != 'ARMATURE':
        raise HemLiftError("请先选择一个 MMD 骨架")
    if mesh is None:
        mesh = find_mesh_for_arm(arm)
    if mesh is None:
        raise HemLiftError("未找到与骨架关联的网格")
    settings = arm.hemlift
    info = analyze(arm, mesh)  # raises before touching the old setup

    was_initialized = bool(settings.initialized)
    old_collision = float(settings.collision)
    old_max_stretch = float(settings.max_stretch)
    old_auto_collision = float(settings.auto_collision)
    old_auto_max_stretch = float(settings.auto_max_stretch)
    old_enabled = bool(settings.enabled)
    old_show_anchors = bool(settings.show_anchors)

    if was_initialized:
        teardown(arm, settings)
    else:
        settings.width_angle = math.radians(75.0)
        settings.gather = 0.15
        settings.pin_top = 0.03
        settings.lift_scale = 1.0
        settings.enabled = True
        settings.show_anchors = True
    settings.enabled = old_enabled
    settings.show_anchors = old_show_anchors
    if not was_initialized:
        settings.collision = info["auto_collision"]
        settings.max_stretch = info["auto_max_stretch"]
    else:
        if abs(old_collision - old_auto_collision) < 1e-4:
            settings.collision = info["auto_collision"]
        if abs(old_max_stretch - old_auto_max_stretch) < 1e-4:
            settings.max_stretch = info["auto_max_stretch"]
    settings.auto_collision = info["auto_collision"]
    settings.auto_max_stretch = info["auto_max_stretch"]

    try:
        unit_scale = sum(abs(v) for v in mesh.matrix_world.to_scale()) / 3.0
        settings.unit_scale = unit_scale if unit_scale > 1e-6 else 1.0
        settings.cloth_count = info["cloth_count"]
        settings.skirt_columns = info["columns"]
        settings.skirt_rows = info["rows"]
        settings.skirt_height = info["height"]
        settings.armature = arm
        settings.mesh = mesh

        _write_float_attribute(mesh.data, ATTR_MASK, info["mask"])
        _write_float_attribute(mesh.data, ATTR_T, info["t"])

        coll = ensure_controls_collection()
        axis_world = (
            pose_world_point(arm, info["axis_bone"], info["axis_rest_arm"])
            if info["axis_bone"] else arm.matrix_world @ info["axis_rest_arm"]
        )
        axis_anchor = _new_anchor(ANCHOR_AXIS, coll, 'PLAIN_AXES', 0.07, (0.25, 0.8, 0.45, 1.0))
        parent_anchor(axis_anchor, arm, info["axis_bone"], axis_world)
        settings.axis_anchor = axis_anchor

        anchors = {"L": None, "R": None}
        for side in ("L", "R"):
            bone_name = info["hand_" + side.lower()]
            if not bone_name:
                continue
            world_pos = pose_world_point(arm, bone_name, info["palm_" + side.lower()])
            color = (1.0, 0.58, 0.15, 1.0) if side == "L" else (0.25, 0.55, 1.0, 1.0)
            anchor = _new_anchor(ANCHOR_L if side == "L" else ANCHOR_R, coll, 'SPHERE', 0.035, color)
            parent_anchor(anchor, arm, bone_name, world_pos)
            anchors[side] = anchor
            setattr(settings, "hand_%s_anchor" % side.lower(), anchor)

        ng = gn.build_node_group()
        mod = mesh.modifiers.new(gn.MODIFIER_NAME, 'NODES')
        mod.node_group = ng
        while mesh.modifiers[-1] != mod:
            mesh.modifiers.move(len(mesh.modifiers) - 1, len(mesh.modifiers) - 2)

        settings.axis_bone = info["axis_bone"]
        settings.hand_l_bone = info["hand_l"]
        settings.hand_r_bone = info["hand_r"]
        _reset_capture_state(settings)
        settings.initialized = True

        sync_inputs(arm, mesh, settings, create_drivers=True)
        apply_anchor_visibility(settings)
        _refresh_depsgraph()
        return info
    except Exception:
        try:
            teardown(arm, settings)
        except Exception:
            pass
        raise


# ---------------------------------------------------------------------------
# grabbing / releasing
# ---------------------------------------------------------------------------

def _evaluate_base(mesh, mod, settings):
    """Evaluate armature-deformed mesh with HemLift hidden. Returns local coords, attrs, matrices."""
    prev_viewport = mod.show_viewport if mod is not None else None
    if mod is not None:
        mod.show_viewport = False
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = mesh.evaluated_get(dg)
    em = ev.to_mesh()
    count = len(em.vertices)
    coords = [v.co.copy() for v in em.vertices]
    masks = _read_float_attribute(em, ATTR_MASK, count)
    ts = _read_float_attribute(em, ATTR_T, count)
    if masks is None or ts is None:
        orig_count = len(mesh.data.vertices)
        masks_o = _read_float_attribute(mesh.data, ATTR_MASK, orig_count)
        ts_o = _read_float_attribute(mesh.data, ATTR_T, orig_count)
        if masks_o is not None and ts_o is not None and orig_count == count:
            masks, ts = masks_o, ts_o
    mats = {"mesh": mesh.matrix_world.copy()}
    for key, obj in (
        ("axis", settings.axis_anchor),
        ("hand_l", settings.hand_l_anchor),
        ("hand_r", settings.hand_r_anchor),
    ):
        if _valid_object(obj):
            mats[key] = obj.evaluated_get(dg).matrix_world.copy()
    ev.to_mesh_clear()
    if mod is not None:
        mod.show_viewport = prev_viewport
    _refresh_depsgraph()
    if masks is None or ts is None:
        raise HemLiftError("网格缺少 HemLift 数据，请点击“重新分析裙子”")
    return coords, masks, ts, mats


def _iter_action_fcurves(action, slot=None):
    fcurves = []
    try:
        fcurves = list(action.fcurves)
    except Exception:
        fcurves = []
    if fcurves:
        return fcurves
    try:
        for layer in action.layers:
            for strip in layer.strips:
                for channelbag in strip.channelbags:
                    if slot is None or channelbag.slot == slot:
                        fcurves.extend(channelbag.fcurves)
    except Exception:
        pass
    return fcurves


def _make_key_constant(arm, data_path, frame):
    """Hold grab/release values until the next key (auto-key workflow)."""
    ad = arm.animation_data
    if ad is None or ad.action is None:
        return
    for fc in _iter_action_fcurves(ad.action, getattr(ad, "action_slot", None)):
        if fc.data_path != data_path:
            continue
        for kp in fc.keyframe_points:
            if abs(kp.co.x - frame) < 1e-3:
                kp.interpolation = 'CONSTANT'
        try:
            fc.update()
        except Exception:
            pass


def _auto_key(arm, data_path, context):
    if context is None or context.scene is None:
        return
    if not context.scene.tool_settings.use_keyframe_insert_auto:
        return
    frame = context.scene.frame_current
    try:
        arm.keyframe_insert(data_path=data_path, frame=frame)
        _make_key_constant(arm, data_path, frame)
    except Exception:
        pass


def reset_side_capture(arm, settings, side):
    s = side.lower()
    setattr(settings, "captured_" + s, False)
    setattr(settings, "grip_" + s, 0.0)
    setattr(settings, "seed_" + s, (0.0, 0.0, 0.0))
    setattr(settings, "hand_ref_" + s, (0.0, 0.0, 0.0))
    setattr(settings, "seed_t_" + s, 0.0)
    setattr(settings, "grab_dist_" + s, 0.0)
    mod = _modifier(settings.mesh)
    if mod is not None and mod.node_group is not None:
        ids = gn.socket_identifiers(mod.node_group)
        upper = s.upper()
        try:
            mod[ids["Seed " + upper]] = (0.0, 0.0, 0.0)
            mod[ids["Hand Ref " + upper]] = (0.0, 0.0, 0.0)
            mod[ids["Seed T " + upper]] = 0.0
        except Exception:
            pass


def capture_hand(arm, settings, side, context=None):
    """Record the closest skirt point to this hand and start gripping."""
    side = side.upper()
    mesh = settings.mesh
    if not _valid_object(mesh):
        raise HemLiftError("模型尚未初始化，请先点击初始化")
    anchor = settings.hand_l_anchor if side == "L" else settings.hand_r_anchor
    axis = settings.axis_anchor
    if not _valid_object(anchor) or not _valid_object(axis):
        raise HemLiftError("没有找到%s手的手骨锚点" % ("左" if side == "L" else "右"))
    mod = _modifier(mesh)
    if mod is None:
        raise HemLiftError("HemLift 修改器丢失，请点击“重新分析裙子”")
    if context is not None and context.screen is not None and context.screen.is_animation_playing:
        raise HemLiftError("动画播放中无法抓取，请先停止播放")

    coords, masks, ts, mats = _evaluate_base(mesh, mod, settings)
    if "axis" not in mats or ("hand_" + side.lower()) not in mats:
        raise HemLiftError("锚点丢失，请点击“重新分析裙子”")
    mesh_mw = mats["mesh"]
    mesh_inv = mesh_mw.inverted()
    axis_rel = mesh_inv @ mats["axis"]
    axis_loc = axis_rel.translation.copy()
    axis_inv = axis_rel.to_quaternion().inverted()
    hand_world = mats["hand_" + side.lower()].translation.copy()
    hand_local = mesh_inv @ hand_world

    best_i, best_d2 = -1, 1e30
    for i in range(len(coords)):
        if masks[i] > 0.01:
            d2 = (coords[i] - hand_local).length_squared
            if d2 < best_d2:
                best_d2 = d2
                best_i = i
    if best_i < 0:
        raise HemLiftError("没有找到可抓取的裙面顶点")

    seed_local = coords[best_i].copy()
    seed_world = mesh_mw @ seed_local
    distance = (seed_world - hand_world).length
    limit = max(0.25, 0.55 * max(float(settings.skirt_height), 0.1))
    if distance > limit:
        raise HemLiftError(
            "手离裙面太远（%.0f cm），请把手放到裙子附近再抓取" % (distance * 100.0)
        )

    seed_off = axis_inv @ (seed_local - axis_loc)
    hand_off = axis_inv @ (hand_local - axis_loc)
    s = side.lower()
    setattr(settings, "seed_" + s, tuple(float(v) for v in seed_off))
    setattr(settings, "hand_ref_" + s, tuple(float(v) for v in hand_off))
    setattr(settings, "seed_t_" + s, float(ts[best_i]))
    setattr(settings, "grab_dist_" + s, float(distance))
    setattr(settings, "captured_" + s, True)
    setattr(settings, "grip_" + s, 1.0)
    sync_inputs(arm, mesh, settings)
    _auto_key(arm, "hemlift.grip_" + s, context)
    _refresh_depsgraph()
    return {
        "side": side,
        "distance": distance,
        "vertex": best_i,
        "seed_t": float(ts[best_i]),
    }


def release_hand(arm, settings, side, context=None):
    s = side.lower()
    setattr(settings, "grip_" + s, 0.0)
    sync_inputs(arm, settings.mesh, settings)
    _auto_key(arm, "hemlift.grip_" + s, context)
    _refresh_depsgraph()


# ---------------------------------------------------------------------------
# property update callbacks
# ---------------------------------------------------------------------------

def on_enabled_changed(settings):
    mod = _modifier(settings.mesh)
    if mod is not None:
        mod.show_viewport = bool(settings.enabled)
        mod.show_render = bool(settings.enabled)
    apply_anchor_visibility(settings)


def on_show_anchors_changed(settings):
    apply_anchor_visibility(settings)


def on_hand_bone_changed(settings, side):
    arm = settings.armature
    if not settings.initialized or not _valid_object(arm) or not _valid_object(settings.mesh):
        return
    bone_name = settings.hand_l_bone if side == "L" else settings.hand_r_bone
    if not bone_name or bone_name not in arm.data.bones:
        return
    attr = "hand_l_anchor" if side == "L" else "hand_r_anchor"
    anchor = getattr(settings, attr)
    coll = ensure_controls_collection()
    if not _valid_object(anchor):
        color = (1.0, 0.58, 0.15, 1.0) if side == "L" else (0.25, 0.55, 1.0, 1.0)
        anchor = _new_anchor(ANCHOR_L if side == "L" else ANCHOR_R, coll, 'SPHERE', 0.035, color)
        setattr(settings, attr, anchor)
    world_pos = pose_world_point(arm, bone_name, palm_rest_point(arm, bone_name))
    parent_anchor(anchor, arm, bone_name, world_pos)
    reset_side_capture(arm, settings, side)
    sync_inputs(arm, settings.mesh, settings)
    apply_anchor_visibility(settings)
    _refresh_depsgraph()


def on_axis_bone_changed(settings):
    arm = settings.armature
    if not settings.initialized or not _valid_object(arm) or not _valid_object(settings.mesh):
        return
    anchor = settings.axis_anchor
    if not _valid_object(anchor):
        return
    bone_name = settings.axis_bone
    if bone_name and bone_name not in arm.data.bones:
        return
    world_pos = anchor.matrix_world.translation.copy()
    parent_anchor(anchor, arm, bone_name, world_pos)
    for side in ("L", "R"):
        reset_side_capture(arm, settings, side)
    sync_inputs(arm, settings.mesh, settings)
    apply_anchor_visibility(settings)
    _refresh_depsgraph()


# ---------------------------------------------------------------------------
# target resolution
# ---------------------------------------------------------------------------

def _initialized_arm_from_obj(obj):
    if obj is None:
        return None
    cur = obj
    for _ in range(8):
        if cur is None:
            break
        if cur.type == 'ARMATURE' and cur.name in bpy.data.objects:
            if cur.hemlift.initialized and _valid_object(cur.hemlift.mesh):
                return cur
            if cur.name.startswith("RIG-"):
                cand = bpy.data.objects.get(cur.name[4:])
                if cand is not None and cand.type == 'ARMATURE' and cand.hemlift.initialized and _valid_object(cand.hemlift.mesh):
                    return cand
        if cur.type == 'MESH':
            for mod in cur.modifiers:
                if mod.type == 'ARMATURE' and mod.object is not None:
                    arm = mod.object
                    if arm.hemlift.initialized and _valid_object(arm.hemlift.mesh):
                        return arm
        cur = cur.parent
    return None


def find_target(context):
    """Find the initialized HemLift model relevant to the current context."""
    if context is None:
        return None, None
    act = context.active_object
    arm = _initialized_arm_from_obj(act)
    if arm is not None:
        return arm, arm.hemlift.mesh
    for obj in context.selected_objects:
        arm = _initialized_arm_from_obj(obj)
        if arm is not None:
            return arm, arm.hemlift.mesh
    scene = context.scene
    if scene is not None:
        for obj in scene.objects:
            if obj.type == 'ARMATURE' and obj.hemlift.initialized and _valid_object(obj.hemlift.mesh):
                return obj, obj.hemlift.mesh
    return None, None


def _armature_from_object(obj):
    cur = obj
    seen = set()
    for _ in range(8):
        if cur is None or cur.name in seen:
            break
        seen.add(cur.name)
        if cur.type == 'ARMATURE':
            if cur.name.startswith("RIG-"):
                cand = bpy.data.objects.get(cur.name[4:])
                if cand is not None and cand.type == 'ARMATURE':
                    return cand
            return cur
        if cur.type == 'MESH':
            for mod in cur.modifiers:
                if mod.type == 'ARMATURE' and mod.object is not None and mod.object.type == 'ARMATURE':
                    target = mod.object
                    if target.name.startswith("RIG-"):
                        cand = bpy.data.objects.get(target.name[4:])
                        if cand is not None and cand.type == 'ARMATURE':
                            return cand
                    return target
        if cur.parent is not None:
            cur = cur.parent
            continue
        if cur.type == 'EMPTY':
            for child in cur.children_recursive:
                if child.type == 'ARMATURE' and not child.name.startswith("RIG-"):
                    return child
        break
    return None


def resolve_setup_target(context):
    """Pick (armature, mesh_hint) for the Initialize operator."""
    arm = None
    mesh_hint = None
    act = context.active_object if context is not None else None
    if act is not None:
        arm = _armature_from_object(act)
        if act.type == 'MESH':
            mesh_hint = act
    if arm is None and context is not None:
        for obj in context.selected_objects:
            arm = _armature_from_object(obj)
            if arm is not None:
                if obj.type == 'MESH':
                    mesh_hint = obj
                break
    if arm is None and context is not None and context.scene is not None:
        # already initialized model in this scene?
        for obj in context.scene.objects:
            if obj.type == 'ARMATURE' and obj.hemlift.initialized and _valid_object(obj.hemlift.mesh):
                return obj, obj.hemlift.mesh
        # exactly one armature with a skirt mesh?
        found = []
        for obj in context.scene.objects:
            if obj.type == 'ARMATURE':
                m = find_mesh_for_arm(obj)
                if m is not None:
                    _mask, cloth, _used = skirt_weights(m)
                    if cloth:
                        found.append((obj, m))
        if len(found) == 1:
            return found[0]
    if arm is None:
        return None, None
    if mesh_hint is not None and not _valid_object(arm.hemlift.mesh):
        mesh_hint = mesh_hint if arm.parent is None or mesh_hint.parent is arm else None
    mesh = find_mesh_for_arm(arm) or mesh_hint
    return arm, mesh
