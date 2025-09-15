# properties/inspector.py
import bpy


class SketchRemesherInspectorProperties(bpy.types.PropertyGroup):
    """UI/state for the Attribute Inspector panel."""
    __blender_context_target__ = ("WindowManager", "inspector")
    
    # Dynamic enum for attributes (runs each time the UI draws)
    def _attribute_enum_items(self, context):
        items = [("__ALL__", "All Attributes", "Show all attributes")]
        obj = getattr(context, "object", None)
        if not obj or obj.type != 'MESH':
            return items
        me = obj.data
        try:
            names = set(a.name for a in me.attributes)
            col_attrs = getattr(me, "color_attributes", None)
            if col_attrs:
                names |= {a.name for a in col_attrs}
            for n in sorted(names):
                items.append((n, n, f"Inspect attribute '{n}'"))
        except Exception:
            pass
        return items

    enabled: bpy.props.BoolProperty(
        name="Enable Inspector",
        default=True,
        description="Toggle on to use the Attribute Inspector",
    )

    report: bpy.props.StringProperty(
        name="Report",
        default="",
        description="Inspector output",
    )

    attr_name: bpy.props.EnumProperty(
        name="Attribute",
        description="Choose a single attribute to display (or All Attributes)",
        items=_attribute_enum_items,
        default=0,
    )