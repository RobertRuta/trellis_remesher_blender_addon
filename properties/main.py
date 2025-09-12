import bpy
from .server import AutoRemesherServerProperties
from .generator import AutoRemesherGeneratorProperties
from .remesher import AutoRemesherRemesherProperties
from .painter import AutoRemesherPainterProperties
from .inspector import AutoRemesherInspectorProperties


class AutoRemesherProperties(bpy.types.PropertyGroup):
    __blender_context_target__ = ("Scene", "sketch_remesher")

    server: bpy.props.PointerProperty(type=AutoRemesherServerProperties)
    generator: bpy.props.PointerProperty(type=AutoRemesherGeneratorProperties)
    remesher: bpy.props.PointerProperty(type=AutoRemesherRemesherProperties)
    painter: bpy.props.PointerProperty(type=AutoRemesherPainterProperties)
    inspector: bpy.props.PointerProperty(type=AutoRemesherInspectorProperties)