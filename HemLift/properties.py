# HemLift — MMD 手提起裙插件
# Copyright (C) 2026 HemLift contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import math

import bpy
from bpy.props import (
    BoolProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from . import core


def _update_enabled(self, context):
    core.on_enabled_changed(self)


def _update_show_anchors(self, context):
    core.on_show_anchors_changed(self)


def _update_hand_l(self, context):
    core.on_hand_bone_changed(self, "L")


def _update_hand_r(self, context):
    core.on_hand_bone_changed(self, "R")


def _update_axis_bone(self, context):
    core.on_axis_bone_changed(self)


def _update_tag_drivers(self, context):
    # Mirroring sockets are driven from these properties; tag the owning
    # armature so the dependency graph re-evaluates the drivers on the mesh.
    try:
        self.id_data.update_tag()
    except Exception:
        pass


class HemLiftSettings(bpy.types.PropertyGroup):
    # -- internal state -------------------------------------------------
    initialized: BoolProperty(default=False, options={'HIDDEN'})
    armature: PointerProperty(name="Armature", type=bpy.types.Object, options={'HIDDEN'})
    mesh: PointerProperty(name="Mesh", type=bpy.types.Object, options={'HIDDEN'})
    hand_l_anchor: PointerProperty(type=bpy.types.Object, options={'HIDDEN'})
    hand_r_anchor: PointerProperty(type=bpy.types.Object, options={'HIDDEN'})
    axis_anchor: PointerProperty(type=bpy.types.Object, options={'HIDDEN'})

    unit_scale: FloatProperty(default=1.0, options={'HIDDEN'})
    auto_collision: FloatProperty(default=0.14, options={'HIDDEN'})
    auto_max_stretch: FloatProperty(default=0.9, options={'HIDDEN'})
    cloth_count: IntProperty(default=0, options={'HIDDEN'})
    skirt_columns: IntProperty(default=0, options={'HIDDEN'})
    skirt_rows: IntProperty(default=0, options={'HIDDEN'})
    skirt_height: FloatProperty(default=0.0, options={'HIDDEN'})

    # -- main switches --------------------------------------------------
    enabled: BoolProperty(
        name="启用 HemLift",
        description="开启或临时关闭裙摆提起效果（不删除任何设置）",
        default=True,
        update=_update_enabled,
    )
    show_anchors: BoolProperty(
        name="显示锚点",
        description="显示左手、右手和骨盆轴的小锚点（仅视口参考，不参与渲染）",
        default=True,
        update=_update_show_anchors,
    )

    # -- grab and lift --------------------------------------------------
    grip_l: FloatProperty(
        name="左手抓握",
        description="左手抓住裙摆的强度。0 = 松开，1 = 抓住；可打关键帧",
        min=0.0,
        max=1.0,
        default=0.0,
        subtype='FACTOR',
        update=_update_tag_drivers,
    )
    grip_r: FloatProperty(
        name="右手抓握",
        description="右手抓住裙摆的强度。0 = 松开，1 = 抓住；可打关键帧",
        min=0.0,
        max=1.0,
        default=0.0,
        subtype='FACTOR',
        update=_update_tag_drivers,
    )
    captured_l: BoolProperty(default=False, options={'HIDDEN'})
    captured_r: BoolProperty(default=False, options={'HIDDEN'})
    seed_l: FloatVectorProperty(size=3, default=(0.0, 0.0, 0.0), options={'HIDDEN'})
    seed_r: FloatVectorProperty(size=3, default=(0.0, 0.0, 0.0), options={'HIDDEN'})
    hand_ref_l: FloatVectorProperty(size=3, default=(0.0, 0.0, 0.0), options={'HIDDEN'})
    hand_ref_r: FloatVectorProperty(size=3, default=(0.0, 0.0, 0.0), options={'HIDDEN'})
    seed_t_l: FloatProperty(default=0.0, options={'HIDDEN'})
    seed_t_r: FloatProperty(default=0.0, options={'HIDDEN'})
    grab_dist_l: FloatProperty(default=0.0, options={'HIDDEN'})
    grab_dist_r: FloatProperty(default=0.0, options={'HIDDEN'})

    # -- shape tuning ---------------------------------------------------
    width_angle: FloatProperty(
        name="影响范围",
        description="以抓取点为中心、沿身体一圈带动布料的角度范围；越大整片裙摆提得越完整",
        min=math.radians(12.0),
        max=math.radians(170.0),
        default=math.radians(75.0),
        subtype='ANGLE',
        update=_update_tag_drivers,
    )
    gather: FloatProperty(
        name="聚拢褶皱",
        description="布料向抓取点收拢的程度，产生被手捏住、堆叠的褶皱感",
        min=0.0,
        max=0.5,
        default=0.15,
        subtype='FACTOR',
        update=_update_tag_drivers,
    )
    pin_top: FloatProperty(
        name="腰口保护",
        description="靠近裙腰不跟随手部的范围（按裙高比例，0 = 只固定最顶端，0.1 = 固定上方 10%）",
        min=0.0,
        max=0.3,
        default=0.03,
        subtype='FACTOR',
        update=_update_tag_drivers,
    )
    collision: FloatProperty(
        name="防穿模半径",
        description="裙料不会被拉进以骨盆轴为中心的这个半径内，避免穿进腿部；单位：米。0 = 关闭",
        min=0.0,
        max=1.0,
        default=0.14,
        unit='LENGTH',
        update=_update_tag_drivers,
    )
    max_stretch: FloatProperty(
        name="最大跟随距离",
        description="手离抓取点超过约 80% 此距离后布料逐渐脱手，防止异常拉伸；单位：米",
        min=0.15,
        max=3.0,
        default=0.9,
        unit='LENGTH',
        update=_update_tag_drivers,
    )
    lift_scale: FloatProperty(
        name="提起强度",
        description="缩放由手部移动产生的提起幅度。1 = 跟手，1.2 = 更夸张",
        min=0.0,
        max=1.5,
        default=1.0,
        subtype='FACTOR',
        update=_update_tag_drivers,
    )

    # -- bone overrides -------------------------------------------------
    hand_l_bone: StringProperty(
        name="左手骨",
        description="手掌锚点跟随的骨骼（默认自动识别）",
        default="",
        update=_update_hand_l,
    )
    hand_r_bone: StringProperty(
        name="右手骨",
        description="手掌锚点跟随的骨骼（默认自动识别）",
        default="",
        update=_update_hand_r,
    )
    axis_bone: StringProperty(
        name="骨盆骨",
        description="裙子轴心跟随的骨盆骨骼（默认自动识别）",
        default="",
        update=_update_axis_bone,
    )
