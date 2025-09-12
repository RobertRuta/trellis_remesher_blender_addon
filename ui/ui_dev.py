import bpy
from ..utils import props_accessor as p

class VIEW3D_PT_Teting_Panel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auto Remesher Dev"
    bl_label = "Experimental Features"

    def draw(self, context):
        layout = self.layout
        rprops = p.get_rprops(context)

        box = layout.box()
        box.prop(rprops, "edge_crease_attr_to_merge_name")
        op = box.operator("sketch_remesher.merge_neighbour_parallel_creases", text="Merge Creases")
        
        box2 = layout.box()
        box2.operator("sketch_remesher.corner_color_majority_fill", text="Clean Painted Verts")
        
        self.draw_utils(rprops, layout)
        self.draw_polyrail_tools(rprops, layout)
        self.draw_anchor_tools(rprops, layout)
        self.draw_paint_tools(rprops, layout)

        
    def draw_paint_tools(self, rprops, ui_parent):
        paint_box = ui_parent.box()
        paint_box.operator_context = 'INVOKE_DEFAULT'
        # paint_box.operator("sketch_remesher.temp_paint_select", text="Paint")
        # paint_box.operator("paint.vertex_monitor", text="Paint 2")
        paint_box.operator("sketch_remesher.init_painter_selection", text="Paint")
        
        
        
    def draw_utils(self, rprops, ui_parent):
        utils_box = ui_parent.box()
        
        paint_red = utils_box.operator("sketch_remesher.paint_selected_vertices_red", text="Paint Selected Red")
        utils_box.operator("sketch_remesher.build_crease_anchors_from_color", text="Mark anchors")

        # --- Anchored Topology Generator UI ---
        topo_box = ui_parent.box()
        topo_box.label(text="Generate Anchored Topology", icon="OUTLINER_OB_CURVE")

        op = topo_box.operator("sketch_remesher.generate_topology_from_attribute_anchored", text="Generate Anchored Creases")
        op.mask_color_attr_name = "temp_color"
        op.deviation_eps = 0.25
        op.anchor_color_attr_name = "anchored_color"
        op.anchor_green_thresh = 0.5
        op.anchor_dominance = 0.15
        op.anchor_cluster_radius = 0.02
        op.step_length = 0.05
        op.output_object_name = "AnchoredCreases"

        utils_box.operator("sketch_remesher.select_verts_from_color_attr", text="Select from Vertex Paint")
        
    def draw_polyrail_tools(self, rprops, ui_parent):

        # ---------------- Polyrails tools ----------------
        polyrails_box = ui_parent.box()
        polyrails_box.label(text="Polyrails", icon="CURVE_PATH")

        # Build rails
        row_build = polyrails_box.row(align=True)
        op = row_build.operator("sketch_remesher.build_polyrails_from_edges", text="Build Polyrails", icon='MOD_CURVE')
        try:
            op.selected_layer_id = int(rprops.active_crease_layer_display)
        except Exception:
            op.selected_layer_id = -1

        # Merge rails
        row_merge = polyrails_box.row(align=True)
        opm = row_merge.operator("sketch_remesher.merge_parallel_polyrails", text="Merge Parallel Rails", icon='AUTOMERGE_ON')
        try:
            opm.selected_layer_id = int(rprops.active_crease_layer_display)
        except Exception:
            opm.selected_layer_id = -1

        # Show rails (new)
        show_box = polyrails_box.box()
        show_box.label(text="Visualize Polyrails", icon="HIDE_OFF")

        # expose as INVOKE so user can tweak seed/attr name via F9 redo
        show_box.operator_context = 'INVOKE_DEFAULT'
        ops = show_box.row(align=True)
        ops.operator("sketch_remesher.show_polyrails", text="Show Polyrails", icon='COLORSET_03_VEC')
        ops.operator("sketch_remesher.set_shading_mode_to_attribute", text="", icon='SHADING_SOLID')
        show_box.operator_context = 'EXEC_DEFAULT'
        
        row = polyrails_box.row(align=True)
        opc = row.operator("sketch_remesher.cluster_edges_to_rails", text="Cluster Edges → Rails", icon='OUTLINER_OB_CURVES')
        try:
            opc.selected_layer_id = int(rprops.active_crease_layer_display)
        except Exception:
            opc.selected_layer_id = -1
        
        
    def draw_anchor_tools(self, rprops, ui_parent):
        anchor_box = ui_parent.box()
        # Add color picker here
        ...
        anchor_box.operator("sketch_remesher.build_anchor_network", text="Build Anchors")
        anchor_box.operator("sketch_remesher.project_creased_from_anchor_endpoints", text="Close Crease Gaps")
        anchor_box.operator("sketch_remesher.clean_checkered_patches", text="Clean Anchor Patches")
        anchor_box.operator("sketch_remesher.clean_striped_patches", text="Clean Anchor Stripes")
        anchor_box.operator("sketch_remesher.build_topology_from_anchors", text="Build Topology From Anchors")



class SKETCH_REMESHER_PT_attr_inspector(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Auto Remesher Dev"
    bl_label = "Attribute Inspector"

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj and obj.type == 'MESH' and obj.mode == 'EDIT'

    def draw(self, context):
        layout = self.layout
        wm_props = context.window_manager.inspector
        row = layout.row(align=True)
        row.prop(wm_props, "enabled", text="Enable", toggle=True)
        row.operator("sketch_remesher.attr_inspector_refresh", icon="FILE_REFRESH", text="Refresh")

        # Report box with enum at the top
        box = layout.box()
        box.prop(wm_props, "attr_name", text="Attribute")
        for line in (wm_props.report.splitlines() or ["(no data)"]):
            box.label(text=line)
            
            
class VIEW3D_PT_autoremesher_mesh_builder(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auto Remesher Dev"
    bl_label = "Mesh Builder"

    def draw(self, context):
        layout = self.layout
        props = context.scene.sketch_remesher
        rprops = props.remesher

        col = layout.column(align=True)
        col.label(text="Mask Color Attribute (temporary)")
        # Simple text field to type the attribute name
        col.prop(rprops, "mask_color_attribute_name", text="Attribute Name")

        # Convenience: show available CORNER color attributes
        box = layout.box()
        box.label(text="Available CORNER color attributes:")
        try:
            mesh_obj = rprops.mesh
            if mesh_obj and mesh_obj.type == 'MESH':
                mesh = mesh_obj.data
                attrs = getattr(mesh, 'attributes', [])
                for attr in attrs:
                    if getattr(attr, 'domain', None) == 'CORNER' and getattr(attr, 'data_type', None) in ("BYTE_COLOR", "FLOAT_COLOR"):
                        row = box.row()
                        row.label(text=attr.name)
            else:
                box.label(text="No mesh set.")
        except Exception:
            box.label(text="(Failed to enumerate attributes)")

        # Operator call with override if provided
        op = layout.operator("sketch_remesher.extract_marked_corners", text="Extract Points from Mask")
        if rprops.mask_color_attribute_name:
            op.color_attr_name = rprops.mask_color_attribute_name