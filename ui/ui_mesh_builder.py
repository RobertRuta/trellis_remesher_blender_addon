import bpy


class VIEW3D_PT_autoremesher_mesh_builder(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auto Remesher"
    bl_label = "Mesh Builder"

    def draw(self, context):
        layout = self.layout
        props = context.scene.auto_remesher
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
        op = layout.operator("auto_remesher.extract_marked_corners", text="Extract Points from Mask")
        if rprops.mask_color_attribute_name:
            op.color_attr_name = rprops.mask_color_attribute_name