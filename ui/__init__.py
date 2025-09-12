from ..blender_register_helper import collect_and_hoist_from_modules, iter_submodules
import bpy, sys


_this_module = sys.modules[__name__]
_modules = tuple(iter_submodules(_this_module))

_classes_to_export = collect_and_hoist_from_modules(
    _this_module,
    _modules,
    (bpy.types.Panel, bpy.types.UIList),
)

__all__ = [cls.__name__ for cls in _classes_to_export]