# HemLift — MMD 手提起裙插件
# Copyright (C) 2026 HemLift contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import bpy

from . import core, gn


class HEMLIFT_PT_main(bpy.types.Panel):
    bl_idname = "HEMLIFT_PT_main"
    bl_label = "HemLift · 手提起裙"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "HemLift"

    def draw(self, context):
        layout = self.layout
        arm, mesh = core.find_target(context)

        if arm is None or not arm.hemlift.initialized:
            box = layout.box()
            col = box.column(align=True)
            col.label(text="MMD 裙摆 · 用手自然提起", icon='INFO')
            col.label(text="1. 选中已导入的 MMD 骨架或模型")
            col.label(text="2. 点击下方按钮完成初始化")
            col.label(text="非破坏性：不改骨骼、权重与物理")
            layout.operator("hemlift.setup", text="初始化 HemLift", icon='MODIFIER')
            return

        s = arm.hemlift

        # ---- status -----------------------------------------------------
        box = layout.box()
        row = box.row(align=True)
        row.prop(s, "enabled", text="启用", toggle=True)
        row.prop(s, "show_anchors", text="锚点", toggle=True)

        col = box.column(align=True)
        col.label(text="骨架: %s" % arm.name, icon='ARMATURE_DATA')
        if mesh is not None:
            col.label(text="网格: %s" % mesh.name, icon='MESH_DATA')
        else:
            warn = col.row(align=True)
            warn.alert = True
            warn.label(text="网格丢失，请重新分析", icon='ERROR')

        if s.skirt_columns and s.skirt_rows:
            col.label(text="裙面: %d 顶点  ·  %d 列 × %d 行" % (s.cloth_count, s.skirt_columns, s.skirt_rows))
        else:
            col.label(text="裙面: %d 个受裙子权重控制的顶点" % s.cloth_count)
        col.label(text="裙高: %.0f cm  ·  防穿模: %.0f cm" % (s.skirt_height * 100.0, s.collision * 100.0))

        if mesh is None or mesh.modifiers.get(gn.MODIFIER_NAME) is None:
            row = box.row(align=True)
            row.alert = True
            row.label(text="HemLift 修改器丢失，请点“重新分析”", icon='ERROR')

        row = box.row(align=True)
        row.operator("hemlift.setup", text="重新分析", icon='FILE_REFRESH')
        row.operator("hemlift.remove", text="清理", icon='TRASH')

        # ---- grab -------------------------------------------------------
        box = layout.box()
        box.label(text="① 抓取与提起", icon='MODIFIER')
        hint = box.column(align=True)
        hint.label(text="先把手放到裙子附近（可直接摆姿势）")
        hint.label(text="点“抓住裙摆”，再抬手 / 移手")

        for side, label in (("l", "左手"), ("r", "右手")):
            captured = bool(getattr(s, "captured_" + side))
            grip = float(getattr(s, "grip_" + side))
            dist = float(getattr(s, "grab_dist_" + side))
            bone = s.hand_l_bone if side == "l" else s.hand_r_bone
            op_side = side.upper()

            sub = box.box()
            head = sub.row(align=True)
            head.label(
                text="%s  ·  %s" % (label, bone if bone else "未找到手骨"),
                icon='CHECKBOX_HLT' if captured else 'CHECKBOX_DEHLT',
            )
            row = sub.row(align=True)
            row.enabled = bool(bone) and bool(s.enabled)
            op = row.operator("hemlift.grab", text="抓住裙摆", icon='ADD')
            op.side = op_side
            op = row.operator("hemlift.release", text="松开", icon='REMOVE')
            op.side = op_side

            if captured:
                sub.prop(s, "grip_" + side, text="抓握", slider=True)
                if grip > 0.01:
                    status = "已抓住并提起 · 距裙面 %.1f cm" % (dist * 100.0)
                else:
                    status = "已记录抓取点（已松开）· 距裙面 %.1f cm" % (dist * 100.0)
                sub.label(text=status, icon='INFO')
            else:
                sub.label(text="未抓取：把手靠近裙子后点“抓住裙摆”")

        row = box.row(align=True)
        row.enabled = bool(s.enabled)
        op = row.operator("hemlift.grab", text="双手一起抓", icon='DUPLICATE')
        op.side = 'BOTH'
        op = row.operator("hemlift.release", text="双手松开", icon='CANCEL')
        op.side = 'BOTH'

        note = box.column(align=True)
        note.label(text="移动手即可提起裙子")
        note.label(text="抓握与形状参数可打关键帧")
        note.label(text="自动关键帧：抓取/松开写入常量帧")
        note.label(text="超过“最大跟随距离”会自动脱手")

        # ---- shape ------------------------------------------------------
        box = layout.box()
        box.label(text="② 形状微调", icon='OPTIONS')
        col = box.column(align=True)
        col.prop(s, "width_angle")
        col.prop(s, "gather")
        col.prop(s, "pin_top")
        col.prop(s, "lift_scale")
        col.separator()
        col.prop(s, "collision")
        col.prop(s, "max_stretch")

        # ---- advanced ---------------------------------------------------
        box = layout.box()
        box.label(text="③ 手骨绑定（自动识别，可手动改）", icon='SETTINGS')
        col = box.column(align=True)
        col.prop_search(s, "hand_l_bone", arm.data, "bones", text="左手骨")
        col.prop_search(s, "hand_r_bone", arm.data, "bones", text="右手骨")
        col.prop_search(s, "axis_bone", arm.data, "bones", text="骨盆骨")
        if any(b and b not in arm.data.bones for b in (s.hand_l_bone, s.hand_r_bone, s.axis_bone)):
            row = col.row(align=True)
            row.alert = True
            row.label(text="存在无效骨骼名，请重新选择", icon='ERROR')
        box.label(text="改动绑定会重置已记录的抓取点")


CLASSES = (HEMLIFT_PT_main,)
