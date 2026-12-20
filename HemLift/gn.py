# HemLift — MMD 手提起裙插件
# Copyright (C) 2026 HemLift contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Geometry Nodes graph builder for HemLift.

The node group works on evaluated mesh geometry (after the MMD armature
modifier) and never touches bones, weights or physics data.
"""

import bpy


GROUP_NAME = "HemLift_Deform"
MODIFIER_NAME = "HemLift"

# Inputs that are mirrored from the add-on RNA properties to modifier sockets
# through drivers (scalar only; object/vector sockets are written directly).
DRIVEN_SOCKETS = (
    "Grip L",
    "Grip R",
    "Width",
    "Pin Top",
    "Gather",
    "Collision",
    "Max Stretch",
    "Lift Scale",
)

_FLOAT_INPUTS = (
    # name, default, min, max, subtype, description
    ("Grip L", 0.0, 0.0, 1.0, 'NONE', "Left hand grip amount"),
    ("Grip R", 0.0, 0.0, 1.0, 'NONE', "Right hand grip amount"),
    ("Width", 1.05, 0.12, 2.8, 'NONE', "Angular influence around the grip"),
    ("Pin Top", 0.03, 0.0, 0.3, 'NONE', "Waist pin start (0 = top of skirt)"),
    ("Gather", 0.15, 0.0, 0.8, 'NONE', "Fabric gathering toward the grip"),
    ("Collision", 0.14, 0.0, 1.0, 'NONE', "Horizontal body guard radius"),
    ("Max Stretch", 0.9, 0.1, 3.0, 'NONE', "Release distance from the grab point"),
    ("Lift Scale", 1.0, 0.0, 2.0, 'NONE', "Global lift strength"),
    ("Seed T L", 0.0, 0.0, 1.0, 'NONE', "Rest height of left grip point"),
    ("Seed T R", 0.0, 0.0, 1.0, 'NONE', "Rest height of right grip point"),
)

_VECTOR_INPUTS = (
    ("Seed L", "Offset of left grip point from pelvis axis"),
    ("Hand Ref L", "Left hand reference offset from pelvis axis"),
    ("Seed R", "Offset of right grip point from pelvis axis"),
    ("Hand Ref R", "Right hand reference offset from pelvis axis"),
)

_OBJECT_INPUTS = (
    ("Hand L", "Left hand anchor"),
    ("Hand R", "Right hand anchor"),
    ("Axis", "Pelvis axis anchor"),
)

_EPS = 0.00001


def socket_identifiers(node_group):
    return {
        item.name: item.identifier
        for item in node_group.interface.items_tree
        if item.in_out == 'INPUT'
    }


def socket_id(node_group, name):
    for item in node_group.interface.items_tree:
        if item.in_out == 'INPUT' and item.name == name:
            return item.identifier
    raise KeyError("HemLift node group has no input named %r" % name)


class _Builder:
    def __init__(self, ng):
        self.ng = ng
        self.nodes = ng.nodes
        self.links = ng.links
        self.gin = self.nodes.new("NodeGroupInput")
        self.gout = self.nodes.new("NodeGroupOutput")
        self.gin.location = (-1500, 0)
        self.gout.location = (1800, 0)
        self._col = 0
        self._row = 0

    def _place(self, node):
        node.location = (-1250 + self._col * 190, 420 - self._row * 170)
        self._col += 1
        if self._col >= 9:
            self._col = 0
            self._row += 1
        return node

    def inp(self, name):
        return self.gin.outputs[name]

    def _set(self, sock, value):
        if value is None:
            return
        if isinstance(value, bpy.types.NodeSocket):
            self.links.new(value, sock)
            return
        if sock.type == 'VECTOR':
            sock.default_value = tuple(value)
        elif sock.type == 'RGBA':
            sock.default_value = tuple(value)
        else:
            sock.default_value = value

    def node(self, ntype, **props):
        n = self.nodes.new(ntype)
        for key, value in props.items():
            setattr(n, key, value)
        return self._place(n)

    # ---- scalars -----------------------------------------------------
    def math(self, op, a, b=None, c=None, clamp=False):
        n = self.node("ShaderNodeMath", operation=op, use_clamp=clamp)
        self._set(n.inputs[0], a)
        self._set(n.inputs[1], b)
        self._set(n.inputs[2], c)
        return n.outputs[0]

    def map_range(self, value, from_min, from_max, to_min, to_max):
        n = self.node("ShaderNodeMapRange", interpolation_type='SMOOTHSTEP', clamp=True)
        self._set(n.inputs[0], value)
        self._set(n.inputs[1], from_min)
        self._set(n.inputs[2], from_max)
        self._set(n.inputs[3], to_min)
        self._set(n.inputs[4], to_max)
        return n.outputs[0]

    # ---- vectors -----------------------------------------------------
    def _vmath(self, op, a, b=None, scale=None):
        n = self.node("ShaderNodeVectorMath", operation=op)
        self._set(n.inputs[0], a)
        if b is not None:
            self._set(n.inputs[1], b)
        if scale is not None:
            self._set(n.inputs[3], scale)
        return n

    def v_add(self, a, b):
        return self._vmath('ADD', a, b).outputs[0]

    def v_sub(self, a, b):
        return self._vmath('SUBTRACT', a, b).outputs[0]

    def v_scale(self, a, scale):
        return self._vmath('SCALE', a, scale=scale).outputs[0]

    def v_len(self, a):
        return self._vmath('LENGTH', a).outputs[1]

    def v_dot(self, a, b):
        return self._vmath('DOT_PRODUCT', a, b).outputs[1]

    def v_norm(self, a):
        return self._vmath('NORMALIZE', a).outputs[0]

    def separate(self, v):
        n = self.node("ShaderNodeSeparateXYZ")
        self._set(n.inputs[0], v)
        return n.outputs[0], n.outputs[1], n.outputs[2]

    def combine(self, x, y, z):
        n = self.node("ShaderNodeCombineXYZ")
        self._set(n.inputs[0], x)
        self._set(n.inputs[1], y)
        self._set(n.inputs[2], z)
        return n.outputs[0]

    def switch_vec(self, cond, if_false, if_true):
        n = self.node("GeometryNodeSwitch", input_type='VECTOR')
        self._set(n.inputs[0], cond)
        self._set(n.inputs[1], if_false)
        self._set(n.inputs[2], if_true)
        return n.outputs[0]

    def object_info(self, obj_socket):
        n = self.node("GeometryNodeObjectInfo", transform_space='RELATIVE')
        self.links.new(obj_socket, n.inputs[0])
        return n.outputs[1], n.outputs[2]  # Location, Rotation

    def rotate_vec(self, vec, rotation):
        n = self.node("FunctionNodeRotateVector")
        self._set(n.inputs[0], vec)
        self._set(n.inputs[1], rotation)
        return n.outputs[0]

    def invert_rotation(self, rotation):
        n = self.node("FunctionNodeInvertRotation")
        self._set(n.inputs[0], rotation)
        return n.outputs[0]

    def named_float(self, name):
        n = self.node("GeometryNodeInputNamedAttribute", data_type='FLOAT')
        self._set(n.inputs[0], name)
        return n.outputs[0]


def _horizontal_xy(b, vec):
    x, y, _ = b.separate(vec)
    return b.combine(x, y, 0.0)


def _build_hand_branch(b, suffix, hand_socket, pos, mask, t, axis_loc, axis_rot, axis_rot_inv,
                       seed_off, seed_t, hand_ref, grip, width, pin_top, gather, collision,
                       max_stretch, lift_scale):
    """Returns (weight, weighted_displacement_vector) fields for one hand."""
    hand_loc, _hand_rot = b.object_info(hand_socket)
    hand_off = b.v_sub(hand_loc, axis_loc)

    # Measure the hand motion in the pelvis frame so root motion, walking and
    # pelvis tilt do not disturb the grab, then rotate the delta back to mesh space.
    hand_off_axis = b.rotate_vec(hand_off, axis_rot_inv)
    delta_local_raw = b.v_scale(b.v_sub(hand_off_axis, hand_ref), lift_scale)
    dist = b.v_len(delta_local_raw)

    # Fade out when the hand is pulled absurdly far away (safety release).
    fade_from = b.math('MULTIPLY', max_stretch, 0.8)
    fade = b.map_range(dist, fade_from, max_stretch, 1.0, 0.0)
    delta_local = b.v_scale(delta_local_raw, fade)
    delta = b.rotate_vec(delta_local, axis_rot)

    seed_cur = b.v_add(axis_loc, b.rotate_vec(seed_off, axis_rot))
    s_vec = b.v_sub(seed_cur, axis_loc)

    # Angular falloff around the pelvis axis.
    v_xy = _horizontal_xy(b, b.v_sub(pos, axis_loc))
    s_xy = _horizontal_xy(b, s_vec)
    dot = b.v_dot(b.v_norm(v_xy), b.v_norm(s_xy))
    dot = b.math('MAXIMUM', dot, -1.0)
    dot = b.math('MINIMUM', dot, 1.0)
    angle = b.math('ARCCOSINE', dot)
    w_angle = b.map_range(angle, 0.0, width, 1.0, 0.0)

    # Waist pin relative to the grab height: everything below the grab
    # moves as one panel, cloth between waist and grab fades smoothly.
    pin_shift = b.math('ADD', pin_top, 0.025)
    pin_end = b.math('MAXIMUM', seed_t, pin_shift)
    w_pin = b.map_range(t, pin_top, pin_end, 0.0, 1.0)
    active = b.math('GREATER_THAN', seed_t, 0.001)

    w = b.math('MULTIPLY', mask, w_angle)
    w = b.math('MULTIPLY', w, w_pin)
    w = b.math('MULTIPLY', w, active)
    w = b.math('MULTIPLY', w, grip)
    w = b.math('MULTIPLY', w, fade)

    # Local gathering around the grab point + translation with the hand.
    # Gathering ramps in with the lift so clicking "Grab" while touching the
    # skirt does not make the cloth jump toward the palm.
    gather_on = b.map_range(dist, 0.0, b.math('MULTIPLY', max_stretch, 0.15), 0.0, 1.0)
    eff_gather = b.math('MULTIPLY', gather, gather_on)
    rel = b.v_sub(pos, seed_cur)
    neg_gather = b.math('MULTIPLY', eff_gather, -1.0)
    gather_disp = b.v_scale(rel, neg_gather)
    d_patch = b.v_add(delta, gather_disp)
    d_weighted = b.v_scale(d_patch, w)
    return w, d_weighted, seed_cur


def build_node_group():
    """Create (or return) the HemLift geometry node group."""
    existing = bpy.data.node_groups.get(GROUP_NAME)
    if existing is not None and existing.get("hemlift_version") == 3:
        return existing
    if existing is not None:
        bpy.data.node_groups.remove(existing)

    ng = bpy.data.node_groups.new(GROUP_NAME, "GeometryNodeTree")
    ng["hemlift_version"] = 3
    ng.use_fake_user = False

    ng.interface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    for name, _desc in _OBJECT_INPUTS:
        s = ng.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketObject')
        s.description = _desc
    for name, desc in _VECTOR_INPUTS:
        s = ng.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketVector')
        s.description = desc
        s.default_value = (0.0, 0.0, 0.0)
    for name, default, minv, maxv, subtype, desc in _FLOAT_INPUTS:
        s = ng.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
        s.default_value = default
        s.min_value = minv
        s.max_value = maxv
        s.subtype = subtype
        s.description = desc
    ng.interface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')

    b = _Builder(ng)

    geo_in = b.inp("Geometry")
    pos = b.node("GeometryNodeInputPosition").outputs[0]
    mask = b.named_float("hemlift_mask")
    t_attr = b.named_float("hemlift_t")
    axis_loc, axis_rot = b.object_info(b.inp("Axis"))
    axis_rot_inv = b.invert_rotation(axis_rot)

    width = b.inp("Width")
    pin_top = b.inp("Pin Top")
    gather = b.inp("Gather")
    collision = b.inp("Collision")
    max_stretch = b.inp("Max Stretch")
    lift_scale = b.inp("Lift Scale")

    w_l, d_l, seed_l = _build_hand_branch(
        b, "L", b.inp("Hand L"), pos, mask, t_attr, axis_loc, axis_rot, axis_rot_inv,
        b.inp("Seed L"), b.inp("Seed T L"), b.inp("Hand Ref L"), b.inp("Grip L"),
        width, pin_top, gather, collision, max_stretch, lift_scale)
    w_r, d_r, seed_r = _build_hand_branch(
        b, "R", b.inp("Hand R"), pos, mask, t_attr, axis_loc, axis_rot, axis_rot_inv,
        b.inp("Seed R"), b.inp("Seed T R"), b.inp("Hand Ref R"), b.inp("Grip R"),
        width, pin_top, gather, collision, max_stretch, lift_scale)

    # Combine both hands: probability-union of weights and a weighted mean of
    # the displacement directions, so overlapping influence stays stable.
    w_sum = b.math('ADD', w_l, w_r)
    w_union = b.math('SUBTRACT', w_sum, b.math('MULTIPLY', w_l, w_r))
    w_safe = b.math('MAXIMUM', w_sum, _EPS)
    inv_w = b.math('DIVIDE', 1.0, w_safe)
    d_sum = b.v_add(d_l, d_r)
    d_avg = b.v_scale(d_sum, inv_w)
    disp = b.v_scale(d_avg, w_union)
    pos_after = b.v_add(pos, disp)

    # Horizontal guard around the pelvis axis: cloth may never be pulled
    # inside the body envelope, and never beyond its own starting radius.
    ax, ay, _az = b.separate(axis_loc)
    px, py, pz = b.separate(pos_after)
    bx, by, _bz = b.separate(pos)
    axis_xy = b.combine(ax, ay, 0.0)
    q_rel_xy = b.combine(b.math('SUBTRACT', px, ax), b.math('SUBTRACT', py, ay), 0.0)
    base_rel_xy = b.combine(b.math('SUBTRACT', bx, ax), b.math('SUBTRACT', by, ay), 0.0)
    r_q = b.v_len(q_rel_xy)
    r_base = b.v_len(base_rel_xy)
    r_floor = b.math('MINIMUM', collision, r_base)
    r_clamped = b.math('MAXIMUM', r_q, r_floor)

    q_dir = b.v_scale(q_rel_xy, b.math('DIVIDE', 1.0, b.math('MAXIMUM', r_q, 0.0005)))
    base_safe = b.math('MAXIMUM', r_base, 0.0005)
    base_dir = b.v_scale(base_rel_xy, b.math('DIVIDE', 1.0, base_safe))
    use_base = b.math('LESS_THAN', r_q, 0.0005)
    out_dir = b.switch_vec(use_base, q_dir, base_dir)
    fixed_xy = b.v_scale(out_dir, r_clamped)
    final_xy = b.v_add(axis_xy, fixed_xy)
    fx, fy, _fz = b.separate(final_xy)
    final_pos = b.combine(fx, fy, pz)

    set_pos = b.node("GeometryNodeSetPosition")
    b.links.new(geo_in, set_pos.inputs["Geometry"])
    b._set(set_pos.inputs["Selection"], b.math('GREATER_THAN', mask, 0.001))
    b._set(set_pos.inputs["Position"], final_pos)
    b.links.new(set_pos.outputs[0], b.gout.inputs[0])

    return ng


def remove_node_group_if_unused():
    ng = bpy.data.node_groups.get(GROUP_NAME)
    if ng is not None and ng.users == 0:
        bpy.data.node_groups.remove(ng)
