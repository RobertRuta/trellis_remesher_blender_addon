import bpy


class VIEW3D_PT_Sketch_Remesher_Crease_Editor(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auto Remesher"
    bl_label = "Crease Editor"

    def draw(self, context):
        layout = self.layout
        props = context.scene.sketch_remesher
        rprops = props.remesher

        col = layout.column(align=True)
        col.label(text="Mask Color Attribute")
        col.prop(rprops, "mask_color_attribute_name", text="Attribute")

        # Operator control
        box = layout.box()
        box.label(text="Collapse Thick Creases")
        # Expose stable properties first (avoid flicker in redo panel)
        row = box.row(align=True)
        row.prop(rprops, "collapse_deviation_eps", text="Deviation Eps")
        row.prop(rprops, "collapse_cluster_radius", text="Cluster R")

        op = box.operator("sketch_remesher.collapse_thick_creases", text="Build Thin Edge Graph")
        if rprops.mask_color_attribute_name:
            op.color_attr_name = rprops.mask_color_attribute_name
        # Pass stable properties into operator to avoid UI flicker
        op.deviation_eps = rprops.collapse_deviation_eps
        op.cluster_radius = rprops.collapse_cluster_radius

        # Alternative: curve-through-space collapse via topology_generation
        box.separator()
        box.label(text="Alternative Collapse (Graph Topology)")
        op2 = box.operator("sketch_remesher.generate_topology_from_attribute", text="Generate Crisp Line Object")
        if rprops.mask_color_attribute_name:
            op2.color_attr_name = rprops.mask_color_attribute_name
        op2.deviation_eps = rprops.collapse_deviation_eps
        op2.cluster_radius = rprops.collapse_cluster_radius

        # Painter tools
        box.separator()
        box.label(text="Crease Painter")
        row = box.row(align=True)
        row.prop(rprops, "crease_painter_enabled", text="Enable Painter")
        sub = box.column(align=True)
        sub.enabled = rprops.crease_painter_enabled
        br = sub.operator("sketch_remesher.set_merge_to_edge_brush", text="Select Merge-To-Edge Brush")
        if rprops.mask_color_attribute_name:
            br.color_attr_name = rprops.mask_color_attribute_name
        ap = sub.operator("sketch_remesher.apply_merge_to_edge_paint", text="Apply Merge-To-Edge")
        if rprops.mask_color_attribute_name:
            ap.color_attr_name = rprops.mask_color_attribute_name
        ap.deviation_eps = rprops.collapse_deviation_eps
        ap.cluster_radius = rprops.collapse_cluster_radius
        ip = sub.operator("sketch_remesher.merge_painted_to_edge_inplace", text="Apply In-Place Merge")
        if rprops.mask_color_attribute_name:
            ip.color_attr_name = rprops.mask_color_attribute_name
        ip.deviation_eps = rprops.collapse_deviation_eps
        # box.prop(op, "output_object_name")