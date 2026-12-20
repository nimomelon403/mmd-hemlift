# HemLift — MMD 手提起裙插件
# Copyright (C) 2026 HemLift contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import bpy
from bpy.props import EnumProperty

from . import core


_SIDE_ITEMS = (
    ('L', "左手", "只操作左手"),
    ('R', "右手", "只操作右手"),
    ('BOTH', "双手", "同时操作左右手"),
)


class HEMLIFT_OT_setup(bpy.types.Operator):
    """分析 MMD 裙子和手骨，创建非破坏性的裙摆提起系统"""

    bl_idname = "hemlift.setup"
    bl_label = "初始化 / 重新分析 HemLift"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm, mesh = core.resolve_setup_target(context)
        if arm is None:
            self.report({'ERROR'}, "请先选中已导入的 MMD 骨架或模型网格，再初始化 HemLift")
            return {'CANCELLED'}
        try:
            info = core.setup_model(context, arm, mesh)
        except core.HemLiftError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        except Exception as exc:  # pragma: no cover - defensive for live Blender
            self.report({'ERROR'}, "HemLift 初始化失败: %s" % exc)
            return {'CANCELLED'}
        cols, rows = info["columns"], info["rows"]
        shape_txt = ("，%d 列 × %d 行" % (cols, rows)) if cols and rows else ""
        self.report(
            {'INFO'},
            "HemLift 已就绪：%d 个裙面顶点%s；手骨：%s / %s" % (
                info["cloth_count"], shape_txt,
                info["hand_l"] or "未找到", info["hand_r"] or "未找到",
            ),
        )
        return {'FINISHED'}


class HEMLIFT_OT_remove(bpy.types.Operator):
    """移除 HemLift 添加的修改器、锚点、属性和驱动，恢复原始模型"""

    bl_idname = "hemlift.remove"
    bl_label = "清理 HemLift"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        arm, _mesh = core.find_target(context)
        return arm is not None

    def execute(self, context):
        arm, _mesh = core.find_target(context)
        if arm is None:
            self.report({'WARNING'}, "当前场景没有已初始化的 HemLift")
            return {'CANCELLED'}
        core.teardown(arm, arm.hemlift)
        self.report({'INFO'}, "HemLift 已清理，模型已恢复")
        return {'FINISHED'}


class HEMLIFT_OT_grab(bpy.types.Operator):
    """把当前手的位置记录为抓取点并抓住裙摆；之后移动手即可提起裙子"""

    bl_idname = "hemlift.grab"
    bl_label = "抓住裙摆"
    bl_options = {'REGISTER', 'UNDO'}

    side: EnumProperty(name="手", items=_SIDE_ITEMS, default='BOTH')

    @classmethod
    def poll(cls, context):
        arm, _mesh = core.find_target(context)
        return arm is not None

    def execute(self, context):
        arm, _mesh = core.find_target(context)
        if arm is None:
            self.report({'ERROR'}, "请先初始化 HemLift")
            return {'CANCELLED'}
        settings = arm.hemlift
        sides = ('L', 'R') if self.side == 'BOTH' else (self.side,)
        ok, errors = [], []
        for side in sides:
            bone = settings.hand_l_bone if side == 'L' else settings.hand_r_bone
            label = "左手" if side == 'L' else "右手"
            if not bone:
                errors.append("%s未识别到手骨" % label)
                continue
            try:
                res = core.capture_hand(arm, settings, side, context)
                ok.append("%s已抓住（距裙面 %.1f cm）" % (label, res["distance"] * 100.0))
            except core.HemLiftError as exc:
                errors.append(str(exc))
            except Exception as exc:  # pragma: no cover
                errors.append("%s抓取失败: %s" % (label, exc))
        if ok:
            self.report({'INFO'}, "；".join(ok))
        if errors:
            self.report({'WARNING'}, "；".join(errors))
        return {'FINISHED'} if ok else {'CANCELLED'}


class HEMLIFT_OT_release(bpy.types.Operator):
    """松开裙摆，让布料回到骨架/物理驱动的原始位置"""

    bl_idname = "hemlift.release"
    bl_label = "松开裙摆"
    bl_options = {'REGISTER', 'UNDO'}

    side: EnumProperty(name="手", items=_SIDE_ITEMS, default='BOTH')

    @classmethod
    def poll(cls, context):
        arm, _mesh = core.find_target(context)
        return arm is not None

    def execute(self, context):
        arm, _mesh = core.find_target(context)
        if arm is None:
            self.report({'ERROR'}, "请先初始化 HemLift")
            return {'CANCELLED'}
        settings = arm.hemlift
        sides = ('L', 'R') if self.side == 'BOTH' else (self.side,)
        for side in sides:
            core.release_hand(arm, settings, side, context)
        labels = "双手" if self.side == 'BOTH' else ("左手" if self.side == 'L' else "右手")
        self.report({'INFO'}, "%s已松开" % labels)
        return {'FINISHED'}


CLASSES = (
    HEMLIFT_OT_setup,
    HEMLIFT_OT_remove,
    HEMLIFT_OT_grab,
    HEMLIFT_OT_release,
)
