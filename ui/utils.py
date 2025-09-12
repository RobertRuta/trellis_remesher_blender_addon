import bpy

from ..utils import props_accessor as p


# TODO: Need to ensure these are locked to multi mode
class SKETCH_REMESHER_UL_Thresholds(bpy.types.UIList):
    bl_idname = "SKETCH_REMESHER_UL_thresholds"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if item is None:
            return
        row = layout.row(align=True)
        layer_id = row.row(align=True)
        layer_id.ui_units_x = 15
        layer_id.label(text=f"L{item.layer_id}")
        angle = row.row(align=True)
        angle.ui_units_x = 20
        angle.prop(item, "angle_deg", text="°")
        row.prop(item, "color", text="")