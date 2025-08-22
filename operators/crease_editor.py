from ..utils import props_accesor as p, mesh_attribute_accessor as mesh_attr

import bpy
import numpy as np
from collections import deque


class AUTO_REMESHER_OT_collapse_thick_creases(bpy.types.Operator):
    bl_idname = "auto_remesher.collapse_thick_creases"
    bl_label = "Collapse Thick Creases (Attribute)"
    bl_description = (
        "Collapse thick painted crease bands directly in a face-corner color attribute. "
        "Duplicates original to *_edit, writes collapsed result to the original layer, and displays it."
    )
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
        description="Spatial radius to merge nearby marked corners to a single representative",
        default=0.02, min=0.0,
    )

    @staticmethod
    def _parse_layer_id_from_attr_name(name: str) -> int:
        if name.startswith("L"):
            # L{int}_...
            try:
                num = "".join(ch for ch in name[1:] if ch.isdigit())
                return int(num)
            except Exception:
                pass
        if name.startswith("all"):
            return -1
        if name.startswith("display"):
            return -2
        # Default to all
        return -1


class AUTO_REMESHER_OT_set_merge_to_edge_brush(bpy.types.Operator):
    bl_idname = "auto_remesher.set_merge_to_edge_brush"
    bl_label = "Set Merge-To-Edge Brush"
    bl_description = "Prepare a faint transparent brush for painting a collapse mask"
    bl_options = {'REGISTER', 'UNDO'}

    color_attr_name: bpy.props.StringProperty(
        name="Mask Color Attribute",
        default="",
    )

    def execute(self, context):
        try:
            mesh_obj = p.get_mesh(context)
            # Switch to vertex paint if not already
            if mesh_obj.mode != 'VERTEX_PAINT':
                try:
                    bpy.ops.object.mode_set(mode='VERTEX_PAINT')
                except Exception:
                    pass
            # Ensure a brush exists and is visible
            try:
                tool_settings = context.tool_settings
                vpaint = tool_settings.vertex_paint
                brush = vpaint.brush
                if brush is None:
                    brush = bpy.data.brushes.new(name="MergeToEdgeBrush", mode='VERTEX_PAINT')
                    vpaint.brush = brush
                brush.size = 80
                brush.strength = 0.6
                brush.color = (0.2, 0.8, 1.0)
                brush.use_alpha = True
                brush.alpha = 0.35
                brush.blend = 'MIX'
            except Exception:
                pass
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to set brush: {e}")
            return {'CANCELLED'}



class AUTO_REMESHER_OT_apply_merge_to_edge_paint(bpy.types.Operator):
    bl_idname = "auto_remesher.apply_merge_to_edge_paint"
    bl_label = "Apply Merge-To-Edge"
    bl_description = "Collapse painted region into a single edge following the original shape"
    bl_options = {'REGISTER', 'UNDO'}

    color_attr_name: bpy.props.StringProperty(
        name="Mask Color Attribute",
        default="",
    )

    deviation_eps: bpy.props.FloatProperty(
        name="Deviation Epsilon",
        default=0.25, min=0.0, max=1.0,
    )
    cluster_radius: bpy.props.FloatProperty(
        name="Cluster Radius",
        default=0.02, min=0.0,
    )

    def execute(self, context):
        try:
            # Reuse topology generation to get a crisp line object
            op = bpy.ops.auto_remesher.generate_topology_from_attribute
            kw = dict(color_attr_name=self.color_attr_name,
                      deviation_eps=self.deviation_eps,
                      cluster_radius=self.cluster_radius,
                      )
            result = op(**kw)
            if {'FINISHED'} != set(result):
                return {'CANCELLED'}
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Apply failed: {e}")
            return {'CANCELLED'}


class AUTO_REMESHER_OT_merge_painted_to_edge_inplace(bpy.types.Operator):
    bl_idname = "auto_remesher.merge_painted_to_edge_inplace"
    bl_label = "Merge Painted To Edge (In-Place)"
    bl_description = "Collapse painted crease region in-place on the attribute, guided by the brush mask"
    bl_options = {'REGISTER', 'UNDO'}

    color_attr_name: bpy.props.StringProperty(
        name="Mask Color Attribute",
        default="",
    )
    deviation_eps: bpy.props.FloatProperty(
        name="Source Deviation Eps",
        description="Deviation from white to consider a corner as part of the original crease",
        default=0.25, min=0.0, max=1.0,
    )
    brush_eps: bpy.props.FloatProperty(
        name="Brush Deviation Eps",
        description="Deviation from white on the *_edit layer to consider it painted",
        default=0.05, min=0.0, max=1.0,
    )

    def execute(self, context):
        try:
            mesh_obj = p.get_mesh(context)
            mesh = mesh_obj.data

            attr_name = self.color_attr_name.strip()
            if not attr_name:
                self.report({'ERROR'}, "Provide a mask color attribute name.")
                return {'CANCELLED'}

            was_edit = (mesh_obj.mode == 'EDIT')
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')

            # Resolve attributes
            attrs = getattr(mesh, "color_attributes", None)
            src_attr = (attrs.get(attr_name) if attrs is not None else mesh.attributes.get(attr_name))
            if src_attr is None:
                self.report({'ERROR'}, f"Attribute '{attr_name}' not found.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}
            edit_name = f"{attr_name}_edit"
            edit_attr = (attrs.get(edit_name) if attrs is not None else mesh.attributes.get(edit_name))
            if edit_attr is None:
                self.report({'ERROR'}, f"Edit attribute '{edit_name}' not found. Paint your mask first.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            num_corners = len(mesh.loops)
            src_buf = np.ones(num_corners * 4, dtype=np.float32)
            src_attr.data.foreach_get('color', src_buf)
            src_colors = src_buf.reshape(num_corners, 4)
            edit_buf = np.ones(num_corners * 4, dtype=np.float32)
            edit_attr.data.foreach_get('color', edit_buf)
            edit_colors = edit_buf.reshape(num_corners, 4)

            # Masks
            rgb_src = src_colors[:, :3]
            dev_src = 1.0 - rgb_src
            src_mask = (dev_src > float(self.deviation_eps)).sum(axis=1) >= 1

            rgb_edit = edit_colors[:, :3]
            dev_edit = 1.0 - rgb_edit
            brush_mask = (dev_edit > float(self.brush_eps)).sum(axis=1) >= 1

            region_mask = src_mask & brush_mask
            if not region_mask.any():
                self.report({'WARNING'}, "Painted region contains no crease corners to collapse.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # Geometry arrays
            corner_vertex_indices = np.empty(num_corners, dtype=np.int32)
            mesh.loops.foreach_get("vertex_index", corner_vertex_indices)
            corner_edge_indices = np.empty(num_corners, dtype=np.int32)
            mesh.loops.foreach_get("edge_index", corner_edge_indices)
            num_verts = len(mesh.vertices)
            num_edges = len(mesh.edges)
            edge_indices = np.empty(num_edges * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", edge_indices)
            edges = edge_indices.reshape(num_edges, 2)

            # Vertex mask from region
            vertex_mask = np.zeros(num_verts, dtype=bool)
            vertex_mask[corner_vertex_indices[region_mask]] = True

            # Subgraph restricted to region vertices
            marked_u = vertex_mask[edges[:, 0]]
            marked_v = vertex_mask[edges[:, 1]]
            sub_mask = marked_u & marked_v
            sub_edges = edges[sub_mask]
            sub_edge_ids = np.nonzero(sub_mask)[0]
            if sub_edges.shape[0] == 0:
                self.report({'WARNING'}, "No edges fully within the painted region.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # CSR adjacency for subgraph
            head = np.concatenate([sub_edges[:, 0], sub_edges[:, 1]])
            nbrs = np.concatenate([sub_edges[:, 1], sub_edges[:, 0]])
            order = np.argsort(head, kind='mergesort')
            head = head[order]
            nbrs = nbrs[order]
            counts = np.bincount(head, minlength=num_verts)
            offsets = np.zeros(num_verts + 1, dtype=np.int32)
            np.cumsum(counts, out=offsets[1:])

            marked_vertices = np.nonzero(vertex_mask)[0]

            # Boundary within region
            b_u = vertex_mask[edges[:, 0]] & (~vertex_mask[edges[:, 1]])
            b_v = vertex_mask[edges[:, 1]] & (~vertex_mask[edges[:, 0]])
            boundary_counts = np.bincount(edges[:, 0][b_u], minlength=num_verts) + \
                              np.bincount(edges[:, 1][b_v], minlength=num_verts)
            boundary = np.nonzero((boundary_counts > 0) & vertex_mask)[0].tolist()
            if len(boundary) == 0 and len(marked_vertices) > 0:
                boundary = [int(marked_vertices[0])]

            # Distance transform in region
            dist = np.full(num_verts, -1, dtype=np.int32)
            dq = deque()
            for v in boundary:
                dist[v] = 0
                dq.append(v)
            while dq:
                u = dq.popleft()
                s = offsets[u]; e = offsets[u+1]
                for w in nbrs[s:e]:
                    if dist[w] == -1:
                        dist[w] = dist[u] + 1
                        dq.append(int(w))

            # Thin-band detection
            thin_band = True
            if marked_vertices.size > 0:
                try:
                    thin_band = int(dist[marked_vertices].max()) <= 0
                except Exception:
                    thin_band = True

            # Centerline edges inside region
            if thin_band and sub_edges.shape[0] > 0:
                centerline_mask_local = np.ones(sub_edges.shape[0], dtype=bool)
            else:
                dist_u = dist[sub_edges[:, 0]].astype(np.int32)
                dist_v = dist[sub_edges[:, 1]].astype(np.int32)
                centerline_mask_local = (dist_u == dist_v) & (dist_u >= 1)
                if not centerline_mask_local.any():
                    # Fallback to endpoints that are local maxima
                    kept_vertices = set()
                    for v in marked_vertices.tolist():
                        s = offsets[v]; e = offsets[v+1]
                        neigh = nbrs[s:e]
                        if neigh.size == 0 or int(dist[v]) >= int(dist[neigh].max()):
                            kept_vertices.add(int(v))
                    if len(kept_vertices) > 0:
                        kept_mask = np.zeros(num_verts, dtype=bool)
                        kept_mask[np.fromiter(kept_vertices, dtype=np.int32, count=len(kept_vertices))] = True
                        centerline_mask_local = kept_mask[sub_edges[:, 0]] & kept_mask[sub_edges[:, 1]]

            kept_edge_ids = sub_edge_ids[centerline_mask_local] if centerline_mask_local.any() else np.array([], dtype=np.int32)
            edge_keep_mask = np.zeros(num_edges, dtype=bool)
            if kept_edge_ids.size:
                edge_keep_mask[kept_edge_ids] = True

            centerline_corner_mask = edge_keep_mask[corner_edge_indices]

            # Build collapsed colors in-place: reset region to white, then keep original on centerline
            collapsed = src_colors.copy()
            collapsed[region_mask] = 1.0
            collapsed[centerline_corner_mask] = src_colors[centerline_corner_mask]

            # Write back and update display
            try:
                src_attr.data.foreach_set('color', collapsed.ravel())
            except Exception:
                pass
            try:
                layer_id = AUTO_REMESHER_OT_collapse_thick_creases._parse_layer_id_from_attr_name(attr_name)
                mesh_attr.set_corner_layer_color(mesh, layer_id, data=collapsed.ravel(), edit=False)
                mesh_attr.display_chosen_layer(mesh, layer_id)
            except Exception:
                pass

            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')

            self.report({'INFO'}, "Painted region merged to single edge in-place.")
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Merge failed: {e}")
            return {'CANCELLED'}