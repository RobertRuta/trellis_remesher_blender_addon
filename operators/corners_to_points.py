from ..utils import props_accesor as p, mesh_attribute_accessor as mesh_attr

import bpy
import numpy as np


class AUTO_REMESHER_OT_extract_marked_corners_to_points(bpy.types.Operator):
    bl_idname = "auto_remesher.extract_marked_corners"
    bl_label = "Extract Marked Corners To Points"
    bl_description = (
        "From selected crease layers, collect face-corner color data and create a point cloud "
        "mesh of vertices whose any corner color channel is < 1."
    )
    bl_options = {'REGISTER', 'UNDO'}

    # Input options
    layer_ids_csv: bpy.props.StringProperty(
        name="Layer IDs (CSV)",
        description="Comma-separated layer IDs. If empty, uses visible layers.",
        default="",
    )
    use_visible_layers: bpy.props.BoolProperty(
        name="Use Visible Layers",
        description="When true and no CSV provided, use layers marked visible in the UI.",
        default=True,
    )
    output_object_name: bpy.props.StringProperty(
        name="Output Object Name",
        description="Name for the generated point object.",
        default="MarkedVertices",
    )
    color_attr_name: bpy.props.StringProperty(
        name="Mask Color Attribute",
        description="Override: direct color attribute name to use as mask (CORNER color)",
        default="",
    )
    deviation_eps: bpy.props.FloatProperty(
        name="Deviation Epsilon",
        description="Per-channel minimum deviation from white (1.0) in RGB to consider marked",
        default=0.25, min=0.0, max=1.0,
    )

    @staticmethod
    def _parse_layer_ids(csv: str) -> list[int]:
        if not csv.strip():
            return []
        ids = []
        for token in csv.split(','):
            token = token.strip()
            if not token:
                continue
            try:
                ids.append(int(token))
            except ValueError:
                pass
        return ids

    def _determine_layer_ids(self, context) -> list[int]:
        explicit = self._parse_layer_ids(self.layer_ids_csv)
        if explicit:
            return sorted(set(explicit))
        if self.use_visible_layers:
            crease_layers = p.get_crease_layers(context)
            visible_ids = [layer.layer_id for layer in crease_layers if getattr(layer, 'is_visible', True)]
            if visible_ids:
                return sorted(set(visible_ids))
        # Fallback: use all defined layers
        try:
            crease_layers = p.get_crease_layers(context)
            return sorted({layer.layer_id for layer in crease_layers})
        except Exception:
            return []

    def execute(self, context):
        try:
            mesh_obj = p.get_mesh(context)
            mesh = mesh_obj.data

            layer_ids = self._determine_layer_ids(context)
            # If explicit color attribute name provided, ignore layer IDs
            use_attr_override = bool(self.color_attr_name.strip())
            if not layer_ids and not use_attr_override:
                self.report({'ERROR'}, "No layer IDs or mask attribute provided.")
                return {'CANCELLED'}

            # Switch mode if needed for safe data access
            was_edit = (mesh_obj.mode == 'EDIT')
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')

            # Prepare corner -> vertex index mapping
            num_corners = len(mesh.loops)
            corner_vertex_indices = np.empty(num_corners, dtype=np.int32)
            mesh.loops.foreach_get("vertex_index", corner_vertex_indices)

            # Accumulate corner mask from chosen layers using color attributes
            corner_mask = np.zeros(num_corners, dtype=bool)
            if use_attr_override:
                attrs = getattr(mesh, "color_attributes", None)
                attr = (attrs.get(self.color_attr_name)
                        if attrs is not None else mesh.attributes.get(self.color_attr_name))
                if attr is None:
                    self.report({'ERROR'}, f"Mask attribute '{self.color_attr_name}' not found.")
                    if was_edit:
                        bpy.ops.object.mode_set(mode='EDIT')
                    return {'CANCELLED'}
                color_flat = np.ones(num_corners * 4, dtype=np.float32)
                attr.data.foreach_get('color', color_flat)
                colors = color_flat.reshape(num_corners, 4)
                # Use only RGB channels; compute deviation from white
                rgb = colors[:, :3]
                dev = 1.0 - rgb
                # Mark if at least two channels deviate beyond epsilon OR total deviation is large
                per_channel = dev > float(self.deviation_eps)
                mask_local = (per_channel.sum(axis=1) >= 2) | (dev.sum(axis=1) >= 0.8)
                corner_mask |= mask_local
            else:
                for layer_id in layer_ids:
                    try:
                        attr = mesh_attr.get_corner_color_layer(mesh, layer_id, create=False)
                    except Exception:
                        # Skip missing attributes silently
                        continue
                    color_flat = np.ones(num_corners * 4, dtype=np.float32)
                    attr.data.foreach_get('color', color_flat)
                    colors = color_flat.reshape(num_corners, 4)
                    rgb = colors[:, :3]
                    dev = 1.0 - rgb
                    per_channel = dev > float(self.deviation_eps)
                    mask_local = (per_channel.sum(axis=1) >= 2) | (dev.sum(axis=1) >= 0.8)
                    corner_mask |= mask_local

            if not corner_mask.any():
                self.report({'WARNING'}, "No marked corners found for the given layers.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # Convert corner mask -> vertex mask
            num_verts = len(mesh.vertices)
            vertex_mask = np.zeros(num_verts, dtype=bool)
            marked_corner_vertices = corner_vertex_indices[corner_mask]
            if marked_corner_vertices.size > 0:
                vertex_mask[marked_corner_vertices] = True

            if not vertex_mask.any():
                self.report({'WARNING'}, "Corner mask produced no vertex selections.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # Gather vertex coordinates
            all_co = np.empty(num_verts * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", all_co)
            coords = all_co.reshape(num_verts, 3)[vertex_mask]

            # Create a new mesh with only point vertices
            new_mesh = bpy.data.meshes.new(self.output_object_name)
            new_mesh.from_pydata([tuple(v) for v in coords], [], [])
            new_mesh.update()

            new_obj = bpy.data.objects.new(self.output_object_name, new_mesh)
            # Match source object's transform so points align in the scene
            try:
                new_obj.matrix_world = mesh_obj.matrix_world.copy()
            except Exception:
                pass
            context.collection.objects.link(new_obj)

            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')

            self.report({'INFO'}, f"Created point object '{new_obj.name}' with {len(coords)} vertices.")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Extraction failed: {e}")
            return {'CANCELLED'}


