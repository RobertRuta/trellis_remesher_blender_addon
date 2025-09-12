import bpy
import numpy as np
from ..utils.bl_mesh_attribute import BlenderMeshAttribute
from ..utils.props_accessor import get_mesh, get_rprops


class SKETCH_REMESHER_OT_temp_paint_select(bpy.types.Operator):
    bl_idname = "sketch_remesher.temp_paint_select"
    bl_label = "Temporary Paint Select"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        # --- Setup ---
        mesh_obj = get_mesh(context)
        if mesh_obj is None:
            self.report({'ERROR'}, "No active mesh object")
            return {'CANCELLED'}

        mesh = mesh_obj.data

        # Switch to vertex paint mode
        bpy.ops.object.mode_set(mode='VERTEX_PAINT')
        bpy.ops.wm.tool_set_by_id(name="builtin_brush.Draw")

        # Ensure temp mask layer exists
        temp_paint_attr = BlenderMeshAttribute(
            mesh_obj,
            name="__temp_select_mask__",
            domain="CORNER",
            data_type="BYTE_COLOR"
        )

        # Fill with transparent white
        transparent_white = np.full((len(mesh.loops), 4), (1, 1, 1, 0), dtype=np.float32)
        temp_paint_attr.set_data(transparent_white)
        self.temp_paint_attr = temp_paint_attr
        temp_paint_attr.try_display()

        # Configure brush (yellow, low opacity)
        brush = context.tool_settings.vertex_paint.brush
        brush.color = (1.0, 1.0, 0.0)  # yellow
        brush.strength = 0.4
        brush.blend = 'MUL'

        # Start modal to watch for stroke end
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            # Stroke finished → process mask
            self.apply_effect(context)
            return {'FINISHED'}

        elif event.type in {'RIGHTMOUSE', 'ESC'}:
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def apply_effect(self, context):
        obj = context.object
        mesh = obj.data
        temp_paint_attr = self.temp_paint_attr

        # Example: collect affected vertices
        affected = set()
        data = temp_paint_attr.get_data()
        for loop_idx, col in enumerate(data):
            if col[0] > 0.01:  # threshold on red channel
                affected.add(mesh.loops[loop_idx].vertex_index)

        self.report({'INFO'}, f"Affected verts: {len(affected)}")

        # Clear mask so paint disappears
        transparent_white = np.full((len(mesh.loops), 4), (1, 1, 1, 0), dtype=np.float32)
        temp_paint_attr.set_data(transparent_white)