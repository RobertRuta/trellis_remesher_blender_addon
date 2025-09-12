import bpy
import numpy as np

from ...utils import props_accessor as p
    


class SKETCH_REMESHER_OT_Edit_layer(bpy.types.Operator):
    bl_idname = "sketch_remesher.edit_layer"
    bl_label = "Edit Layer"
    bl_description = "Toggle crease layer editor for specified layer"
    
    layer_id: bpy.props.IntProperty(name="Layer Id", default=-1)
    
    
    def execute(self, context):
        layer_idx = self.layer_id
        
        rprops = p.get_rprops(context)
        rprops.edit_layer_id = layer_idx
        rprops.crease_layers_index = layer_idx
        rprops.is_edit_mode = True
        
        layers = p.get_crease_layers(context)
        layers[layer_idx].is_being_edited = True
        edit_layer_color = layers[layer_idx].color
        
        ctr = 0
        num_layers = len(layers)
        for idx, layer in enumerate(layers):
            if idx == layer_idx:
                layer.edit_color = edit_layer_color
                continue
            
            max_brightness = 0.8
            black = np.zeros(4, np.float32)
            monochrome_color = black + max_brightness * ctr/(num_layers-1)
            monochrome_color[-1] = 1.0
            
            layer.edit_color = monochrome_color
            
            ctr += 1
            
        self.report({'INFO'}, f"Editing layer {layer_idx}")
        return {'FINISHED'}
    


class SKETCH_REMESHER_OT_Exit_Edit_Mode(bpy.types.Operator):
    bl_idname = "sketch_remesher.exit_edit_mode"
    bl_label = "Exit"
    bl_description = "Exit edit mode"
    
    
    def execute(self, context):
        rprops = p.get_rprops(context)
        prev_edit_layer_id = rprops.edit_layer_id
        layer = p.get_crease_layers(context)[prev_edit_layer_id]
        layer.is_being_edited = False
        
        rprops.edit_layer_id = -1
        rprops.is_edit_mode = False
        self.report({'INFO'}, f"Finished editing crease layer {prev_edit_layer_id}")
        return {'FINISHED'}
    


class SKETCH_REMESHER_OT_Apply_Layer_Edits(bpy.types.Operator):
    bl_idname = "sketch_remesher.apply_layer_edits"
    bl_label = "Apply"
    bl_description = "Applies layer edits to final layer data"
    
    
    def execute(self, context):
        try:
            return bpy.ops.sketch_remesher.exit_edit_mode()
        
        except Exception as e:
            self.report({'ERROR'}, f"Failed to exit edit mode: {e}")
            return {'CANCELLED'}