from ..blender_register_helper import collect_and_hoist_from_modules, iter_submodules
import bpy, sys



_this_module = sys.modules[__name__]

_discovered = tuple(iter_submodules(_this_module))
_by_basename = {m.__name__.rsplit('.', 1)[-1]: m for m in _discovered}
_ordered_names = (
    "thresholds",
    "server",
    "generator",
    "painter",
    "inspector",
    "remesher",
    "main",
)

_modules_to_hoist = tuple(_by_basename[name] for name in _ordered_names if name in _by_basename)


_classes_to_export = collect_and_hoist_from_modules(
    _this_module,
    _modules_to_hoist,
    bpy.types.PropertyGroup,
)


__all__ = [cls.__name__ for cls in _classes_to_export]
