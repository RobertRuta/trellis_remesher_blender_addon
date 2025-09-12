import bpy
import numpy as np
from ..utils import props_accessor as p
from mathutils import kdtree


class SKETCH_REMESHER_OT_generate_topology_from_attribute(bpy.types.Operator):
    bl_idname = "sketch_remesher.generate_topology_from_attribute"
    bl_label = "Generate Topology From VC Attribute"
    bl_description = "Build a thin edge graph from a face-corner color attribute (post-collapsed)."
    bl_options = {'REGISTER', 'UNDO'}

    color_attr_name: bpy.props.StringProperty(
        name="Mask Color Attribute",
        description="Face-corner color attribute used as mask (CORNER color)",
        default="",
    )
    deviation_eps: bpy.props.FloatProperty(
        name="Deviation Epsilon",
        description="Per-channel minimum deviation from white (1.0) in RGB to consider marked",
        default=0.25, min=0.0, max=1.0,
    )
    cluster_radius: bpy.props.FloatProperty(
        name="Cluster Radius",
        description="Spatial radius to merge nearby marked vertices into one centerline node",
        default=0.02, min=0.0,
    )
    output_object_name: bpy.props.StringProperty(
        name="Output Object Name",
        description="Name for the collapsed edge object",
        default="CollapsedCreases",
    )

    def execute(self, context):
        try:
            mesh_obj = p.get_mesh(context)
            mesh = mesh_obj.data

            if not self.color_attr_name.strip():
                self.report({'ERROR'}, "Provide a mask color attribute name.")
                return {'CANCELLED'}

            was_edit = (mesh_obj.mode == 'EDIT')
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')

            # Read corner colors
            num_corners = len(mesh.loops)
            attrs = getattr(mesh, "color_attributes", None)
            attr = (attrs.get(self.color_attr_name) if attrs is not None else mesh.attributes.get(self.color_attr_name))
            if attr is None:
                self.report({'ERROR'}, f"Attribute '{self.color_attr_name}' not found.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}
            buf = np.ones(num_corners * 4, dtype=np.float32)
            attr.data.foreach_get('color', buf)
            colors = buf.reshape(num_corners, 4)

            # Mask
            rgb = colors[:, :3]
            dev = 1.0 - rgb
            per_channel = dev > float(self.deviation_eps)
            corner_mask = (per_channel.sum(axis=1) >= 2) | (dev.sum(axis=1) >= 0.8)

            # Corner -> vertex
            corner_vertex_indices = np.empty(num_corners, dtype=np.int32)
            mesh.loops.foreach_get("vertex_index", corner_vertex_indices)
            num_verts = len(mesh.vertices)
            vertex_mask = np.zeros(num_verts, dtype=bool)
            vertex_mask[corner_vertex_indices[corner_mask]] = True
            marked_vertex_indices = np.nonzero(vertex_mask)[0]
            if marked_vertex_indices.size == 0:
                self.report({'WARNING'}, "No marked vertices found.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # Edges fully in mask
            num_edges = len(mesh.edges)
            edge_indices = np.empty(num_edges * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", edge_indices)
            edges = edge_indices.reshape(num_edges, 2)
            marked_edges = edges[(vertex_mask[edges[:, 0]] & vertex_mask[edges[:, 1]])]
            if marked_edges.size == 0:
                self.report({'WARNING'}, "No edges fully within the marked region.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # Cluster vertices
            all_co = np.empty(num_verts * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", all_co)
            marked_coords = all_co.reshape(num_verts, 3)[marked_vertex_indices]
            kd = kdtree.KDTree(marked_coords.shape[0])
            for i, co in enumerate(marked_coords):
                kd.insert(co, i)
            kd.balance()
            cluster_id = np.full(marked_coords.shape[0], -1, dtype=np.int32)
            clusters = []
            for i in range(marked_coords.shape[0]):
                if cluster_id[i] != -1:
                    continue
                neighbors = [index for (co, index, dist) in kd.find_range(marked_coords[i], float(self.cluster_radius))]
                cid = len(clusters)
                for idx in neighbors:
                    if cluster_id[idx] == -1:
                        cluster_id[idx] = cid
                clusters.append(neighbors)
            centroids = np.zeros((len(clusters), 3), dtype=np.float32)
            for cid, members in enumerate(clusters):
                centroids[cid] = marked_coords[members].mean(axis=0)
            vertex_to_cluster_local = cluster_id

            vertex_to_cluster = np.full(num_verts, -1, dtype=np.int32)
            vertex_to_cluster[marked_vertex_indices] = vertex_to_cluster_local
            collapsed_edges_set = set()
            for v0, v1 in marked_edges:
                c0 = int(vertex_to_cluster[v0]); c1 = int(vertex_to_cluster[v1])
                if c0 == -1 or c1 == -1 or c0 == c1:
                    continue
                a, b = (c0, c1) if c0 < c1 else (c1, c0)
                collapsed_edges_set.add((a, b))
            if not collapsed_edges_set:
                self.report({'WARNING'}, "No collapsed edges resulted from clustering.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}
            collapsed_edges = list(collapsed_edges_set)

            new_mesh = bpy.data.meshes.new(self.output_object_name)
            new_mesh.from_pydata([tuple(v) for v in centroids], collapsed_edges, [])
            new_mesh.update()
            new_obj = bpy.data.objects.new(self.output_object_name, new_mesh)
            try:
                new_obj.matrix_world = mesh_obj.matrix_world.copy()
            except Exception:
                pass
            context.collection.objects.link(new_obj)

            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')

            self.report({'INFO'}, f"Created '{new_obj.name}' with {len(centroids)} verts and {len(collapsed_edges)} edges.")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Generation failed: {e}")
            return {'CANCELLED'}