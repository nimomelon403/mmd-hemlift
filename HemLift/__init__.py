# HemLift — 用手自然提起 MMD 裙摆的 Blender 插件
# Copyright (C) 2026 HemLift contributors
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

bl_info = {
    "name": "HemLift",
    "author": "HemLift contributors",
    "version": (1, 0, 0),
    "blender": (4, 5, 0),
    "location": "3D 视图 > 侧栏 (N) > HemLift",
    "description": "MMD 裙摆自然提起工具：用手抓住并提起裙子，非破坏性，兼容 MikuMikuRig 与 mmd_tools",
    "category": "Animation",
    "license": "GPL-3.0-or-later",
}

import bpy
from bpy.app.handlers import persistent
from bpy.props import PointerProperty

from . import core, gn, operators, panels, properties

CLASSES = (
    properties.HemLiftSettings,
) + operators.CLASSES + panels.CLASSES


@persistent
def _hemlift_load_post(_dummy, _depsgraph=None):
    try:
        core.refresh_loaded_models()
    except Exception:
        pass


def _hemlift_deferred_refresh():
    try:
        core.refresh_loaded_models()
    except Exception:
        pass
    return None


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.hemlift = PointerProperty(type=properties.HemLiftSettings)
    handlers = bpy.app.handlers.load_post
    if _hemlift_load_post not in handlers:
        handlers.append(_hemlift_load_post)
    if not bpy.app.timers.is_registered(_hemlift_deferred_refresh):
        bpy.app.timers.register(_hemlift_deferred_refresh, first_interval=0.0)


def unregister():
    handlers = bpy.app.handlers.load_post
    if _hemlift_load_post in handlers:
        handlers.remove(_hemlift_load_post)
    if bpy.app.timers.is_registered(_hemlift_deferred_refresh):
        try:
            bpy.app.timers.unregister(_hemlift_deferred_refresh)
        except Exception:
            pass
    if hasattr(bpy.types.Object, "hemlift"):
        del bpy.types.Object.hemlift
    for cls in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
