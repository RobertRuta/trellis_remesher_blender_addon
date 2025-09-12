import random
import bpy


class SKETCH_REMESHER_OT_Threshold_Add(bpy.types.Operator):
    bl_idname = "sketch_remesher.threshold_add"
    bl_label = "Add Threshold"
    bl_description = "Add a new crease threshold"

    def execute(self, context):
        rprops = context.scene.sketch_remesher.remesher
        thresholds = rprops.multi_thresholds
        
        # Add new threshold
        if len(thresholds) > 0:
            new_angle = thresholds[-1].angle_deg / 2
        else:
            new_angle = 20
        random_color = (random.random(), random.random(), random.random(), 1.0)
        threshold = rprops.add_threshold(new_angle, random_color)
        rprops.sort_thresholds()
        
        # Select the newly added item
        rprops.thresholds_index = threshold.layer_id
        
        self.report({'INFO'}, f"Added threshold at {threshold.layer_id} with angle {threshold.angle_deg}°")
        return {'FINISHED'}


class SKETCH_REMESHER_OT_Threshold_Remove(bpy.types.Operator):
    bl_idname = "sketch_remesher.threshold_remove"
    bl_label = "Remove Threshold"
    bl_description = "Remove the selected threshold"

    def execute(self, context):
        rprops = context.scene.sketch_remesher.remesher
        thresholds = rprops.multi_thresholds
        idx = rprops.thresholds_index
        if 0 <= idx < len(thresholds):
            thresholds.remove(idx)
            rprops.thresholds_index = max(0, idx - 1)
            rprops.sort_thresholds()
        
        return {'FINISHED'}            


class SKETCH_REMESHER_OT_Generate_Finer_Detail(bpy.types.Operator):
    bl_idname = "sketch_remesher.generate_finer_detail"
    bl_label = "Show Finer Detail"
    bl_description = "Create two sub-thresholds at 1/2 and 1/4 of the current angle with darker shades, and switch to Multi mode"

    def execute(self, context):
        rprops = context.scene.sketch_remesher.remesher
        base_angle = float(rprops.crease_angle_threshold)
        base_color = rprops.single_threshold_color
        thresholds = rprops.multi_thresholds

        # Switch to multi mode
        rprops.is_single_threshold = False

        # Normalize color and create darker shades
        r, g, b, a = float(base_color[0]), float(base_color[1]), float(base_color[2]), float(base_color[3])
        shade1 = (max(0.0, r * 0.5), max(0.0, g * 0.5), max(0.0, b * 0.5), a)
        shade2 = (max(0.0, r * 0.25), max(0.0, g * 0.25), max(0.0, b * 0.25), a)

        # Clear existing thresholds
        thresholds.clear()

        # Add thresholds in list order: base, half, quarter
        rprops.add_threshold(base_angle, (r, g, b, a))
        rprops.add_threshold(base_angle * 0.5, shade1)
        last_added_threshold = rprops.add_threshold(base_angle * 0.25, shade2)

        # Update layer numbers after generating thresholds
        rprops.sort_thresholds()

        # Select the last added
        rprops.thresholds_index = last_added_threshold.layer_id

        self.report({'INFO'}, "Generated finer detail thresholds and switched to Multi mode")
        return {'FINISHED'}
    
    
class SKETCH_REMESHER_OT_Set_Threshold_Mode(bpy.types.Operator):
    bl_idname = "sketch_remesher.set_threshold_mode"
    bl_label = "Set Threshold Mode"

    use_single: bpy.props.BoolProperty()

    def execute(self, context):
        rprops = context.scene.sketch_remesher.remesher
        rprops.is_single_threshold = self.use_single
        return {'FINISHED'}
