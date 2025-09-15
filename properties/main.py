import bpy
from .server import SketchRemesherServerProperties
from .generator import SketchRemesherGeneratorProperties
from .remesher import SketchRemesherRemesherProperties
from .painter import SketchRemesherPainterProperties
from .inspector import SketchRemesherInspectorProperties


class SketchRemesherProperties(bpy.types.PropertyGroup):
    __blender_context_target__ = ("Scene", "sketch_remesher")

    server: bpy.props.PointerProperty(type=SketchRemesherServerProperties)
    generator: bpy.props.PointerProperty(type=SketchRemesherGeneratorProperties)
    remesher: bpy.props.PointerProperty(type=SketchRemesherRemesherProperties)
    painter: bpy.props.PointerProperty(type=SketchRemesherPainterProperties)
    inspector: bpy.props.PointerProperty(type=SketchRemesherInspectorProperties)