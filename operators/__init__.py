from ..blender_register_helper import collect_and_export_hoist_from_modules
import bpy, sys

from . import generation as _generation
from . import import_mesh as _import_mesh
from . import connection as _connection
from . import crease_builder as _crease_builder
from . import crease_cleaner as _crease_cleaner
from . import topology_generation as _topology_generation
from . import crease_visualiser as _vis
from . import thresholds_ui as _thr_ui
from . import anchor_mesh_builder as _anch_mesh_builder
from . import anchor_patch_cleaner as _patch_cleaner
from . import crease_editor as _crease_editor
from . import _experimental as _exper


_this_module = sys.modules[__name__]
_modules = (_generation, _import_mesh, _connection, _crease_builder, _crease_cleaner, _patch_cleaner, _crease_editor,
            _vis, _thr_ui, _topology_generation, _exper, _anch_mesh_builder)

_classes_to_export = collect_and_export_hoist_from_modules(_this_module, 
                                                           _modules, 
                                                           bpy.types.Operator)

__all__ = [cls.__name__ for cls in _classes_to_export]