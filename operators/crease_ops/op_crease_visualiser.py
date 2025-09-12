import bpy
import numpy as np

from trellis_remesher_blender_addon.utils.bl_attributes_manager import get_manager
from ...utils import mesh_attr_utils as attr_util, props_accessor as p
from ...utils.bl_mesh_attribute import BlenderMeshAttribute



class SKETCH_REMESHER_OT_Visualise_Creases(bpy.types.Operator):
    bl_idname = "sketch_remesher.visualise_creases"
    bl_label = "Apply VP Crease Visualiser"
    bl_description = "Apply vertex paint visualization of crease edges using face corner colors"

    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = p.get_mesh(context)
            mesh = mesh_obj.data  
            
            crease_layers = p.get_crease_layers(context)
            
            # Ensure we're in object mode for mesh operations
            was_edit = mesh_obj.mode == 'EDIT'
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')

            face_corner_layers = attr_util.extract_corner_layer_ids(mesh_obj)
            
            # Init/Reset face corner color attributes used for painting
            for layer_id in range(len(crease_layers)):
                BlenderMeshAttribute(mesh_obj, attr_group="COLOR_LAYER", layer_index=layer_id, create=True)

            ###### Paint creased verts
            mask = np.zeros(len(face_corner_layers), dtype=bool)
            # should_accumulate = rprops.accumulate_lower_layers
            should_accumulate = False
            combined_layer_colors = np.ones((len(face_corner_layers), 4), dtype=np.float32)
            
            for layer in crease_layers:
                current_layer_mask = (face_corner_layers == layer.layer_id)
                mask = mask | current_layer_mask if should_accumulate else current_layer_mask    
                if layer.is_visible:
                    layer_attr = BlenderMeshAttribute(mesh_obj, attr_group="COLOR_LAYER", layer_index=int(layer.layer_id), create=True)
                    layer_colors = np.ones((len(face_corner_layers), 4), dtype=np.float32)
                    color = layer.edit_color if rprops.is_edit_mode else layer.color
                    if np.isscalar(color) or (hasattr(color, "__len__") and len(color) == 4):
                        layer_colors[current_layer_mask] = color
                    layer_attr.set_data(layer_colors)
                    combined_layer_colors[current_layer_mask] = color
            
            # Set face corner color data for combined color layer
            final_color_attr = BlenderMeshAttribute(mesh_obj, attr_group='COLOR_FINAL')
            final_color_attr.set_data(combined_layer_colors)
            if not final_color_attr.try_display():
                self.report({'WARNING'}, f"Failed to set {final_color_attr.name} as displayed colour layer")            
            
            mesh.update()    
            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')
            
            bpy.ops.sketch_remesher.set_shading_mode_to_attribute()
            # bpy.ops.sketch_remesher.corner_color_majority_fill(
            #     color_attr_name="ar_L0_crease_color"
            # )
            self.report({'INFO'}, "Successfully created attributes.")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Vertex paint visualization failed: {e}")
            return {'CANCELLED'}



class SKETCH_REMESHER_OT_clear_vp_visualisation(bpy.types.Operator):
    bl_idname = "sketch_remesher.clear_vp_vis"
    bl_label = "Clear VP Visualisation"
    bl_description = "Delete all vertex paint visualization attributes ending with '_crease_color'"

    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = p.get_mesh(context)
            # Clear created attributes attached to mesh
            manager = get_manager(mesh_obj)
            removed_count = manager.delete_custom_attributes(["COLOR_LAYER", "DISPLAY"])
            crease_layers_prop = p.get_crease_layers(context)
            crease_layers_prop.clear()
            rprops.crease_layers_index = 0
        except Exception as e:
            self.report({'ERROR'}, e)
            return {'CANCELLED'}
        
        if removed_count < 1:
            self.report({'WARNING'}, f"Removed {removed_count} attributes. Should be greater than 0.")
        else:
            self.report({'INFO'}, f"Removed {removed_count} attributes and reset relevant props.")
        return {'FINISHED'}



class SKETCH_REMESHER_OT_draw_selected_layer(bpy.types.Operator):
    bl_idname = "sketch_remesher.draw_selected_layer"
    bl_label = "Draw Selected Layer"
    
    selected_layer_id: bpy.props.IntProperty(default=-1)
    
    def execute(self, context):
        props = context.scene.sketch_remesher
        rprops = props.remesher
        
        layer_id = self.selected_layer_id
        
        mesh_obj = rprops.mesh
        try:
            color_layer_attr = BlenderMeshAttribute(mesh_obj, attr_group="COLOR_LAYER", layer_index=layer_id)
            color_data = color_layer_attr.get_data()
            mask = color_data.sum(axis=1) < 4

            final_color_attr = BlenderMeshAttribute(mesh_obj, attr_group="COLOR_FINAL", layer_index=layer_id)
            final_color_attr.set_data(color_data, mask)
            final_color_attr.try_display()
        except:
            self.report({'ERROR'}, f"Failed to draw specified layer: {color_layer_attr.name}")
            return {'CANCELLED'}
        
        return {'FINISHED'}
        
        
        
class SKETCH_REMESHER_OT_hide_selected_layer(bpy.types.Operator):
    bl_idname = "sketch_remesher.clear_selected_layer"
    bl_label = "Clear Selected Layer"
    
    selected_layer_id: bpy.props.IntProperty(default=-1)
    
    def execute(self, context):
        layer_id = self.selected_layer_id
        
        mesh_obj = p.get_mesh(context)
        mesh = mesh_obj.data
        try:
            # No data provided -> reset to white
            nloops = len(mesh.loops)
            white = np.ones((nloops, 4), dtype=np.float32)
            color_layer_attr = BlenderMeshAttribute(mesh_obj, attr_group="COLOR_LAYER", layer_index=layer_id, create=False)
            mask = color_layer_attr.get_data().sum(axis=1) < 4
            final_color_attr = BlenderMeshAttribute(mesh_obj, attr_group="COLOR_FINAL", create=False)
            final_color_attr.set_data(white, mask)
            if final_color_attr.try_display():
                self.report({'INFO'}, f"Successfully cleared layer {self.selected_layer_id}")
            else:
                self.report({'WARNING'}, f"Failed to display.")
        except Exception as e:
            self.report({'ERROR'}, f"Failed to clear layer {self.selected_layer_id}: {e}")
        return {'FINISHED'}
    
    
    
class SKETCH_REMESHER_OT_set_shading_mode(bpy.types.Operator):
    bl_idname = "sketch_remesher.set_shading_mode_to_attribute"
    bl_label = "Set Viewport Shading to Attribute"
    bl_description = "Set Solid mode color to 'Attribute' in the active 3D View"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.space_data and context.space_data.type == 'VIEW_3D'

    def execute(self, context):
        shading = context.space_data.shading
        shading.type = 'SOLID'
        shading.color_type = 'VERTEX'
        self.report({'INFO'}, "Viewport shading color set to Attribute")
        return {'FINISHED'}



# Helper function
def _set_active_color_attr(self, mesh):
    color_attributes = getattr(mesh, "color_attributes", None)
    if color_attributes is None:
        self.report({'WARNING'}, "No color attributes found in mesh.")
        display_attr = mesh.attributes.get("display_crease_color")
        mesh.attributes.active_color = display_attr
        return
    
    display_attribute = color_attributes.get("display_crease_color")
    if display_attribute is None:
        self.report({'WARNING'}, "Display crease color attribute not found. No active color attribute set.")
        return
    color_attributes.active_color = display_attribute