import bpy

from ...utils import props_accessor as p


class SKETCH_REMESHER_OT_Init_Crease_Painter(bpy.types.Operator):
    bl_idname = "sketch_remesher.init_crease_painter"
    bl_label = "Toggle Painter"
    bl_description = "Toggle vertex paint mode and initialise painter settings"

    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = rprops.mesh
            if mesh_obj is None or getattr(mesh_obj, "type", None) != 'MESH':
                self.report({'WARNING'}, "No mesh loaded.")
                return {'CANCELLED'}

            # Ensure the mesh object is active
            try:
                if context.view_layer.objects.active is not mesh_obj:
                    context.view_layer.objects.active = mesh_obj
            except Exception:
                pass

            # Initialise painter visibility toggles if needed
            if not hasattr(rprops, "painter_show_creases"):
                # Safety for older saved files
                setattr(rprops, "painter_show_creases", True)
            if not hasattr(rprops, "painter_show_anchors"):
                setattr(rprops, "painter_show_anchors", True)

            # Toggle painter mode
            rprops.is_painter_mode = not bool(rprops.is_painter_mode)

            # The mode switch is handled by the property's update callback
            state = "ON" if rprops.is_painter_mode else "OFF"
            self.report({'INFO'}, f"Painter mode {state}")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Failed to toggle painter: {e}")
            return {'CANCELLED'}


class SKETCH_REMESHER_OT_Painter_Brush(bpy.types.Operator):
    bl_idname = "sketch_remesher.painter_brush"
    bl_label = "Painter Brush"
    bl_description = "Example painter brush operator (not implemented)"

    brush: bpy.props.StringProperty(name="Brush", default="example")

    def execute(self, context):
        self.report({'INFO'}, f"Brush '{self.brush}' not implemented yet.")
        return {'FINISHED'}

