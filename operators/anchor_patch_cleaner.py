import bpy
import bmesh
import numpy as np
from ..utils import props_accessor as p
from ..utils.bl_mesh_attribute import BlenderMeshAttribute



class MESH_OT_clean_checkered_patches(bpy.types.Operator):
    """Clean checkered crease patches by marking degree-4 anchor clusters as dissolved"""
    bl_idname = "auto_remesher.clean_checkered_patches"
    bl_label = "Clean Checkered Crease Patches"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = p.get_mesh(context)
            mesh = mesh_obj.data
            
            layer_id = rprops.crease_layers_index

            ### Step 1: Load anchor IDs from custom attribute
            vert_anchor_attr = BlenderMeshAttribute(mesh_obj, attr_group="ANCHOR_ID")
            v_anchor_ids = vert_anchor_attr.get_data()
            edge_crease_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID")
            e_crease_ids = edge_crease_attr.get_data()
            
            e_crease_bounds_mask = np.ones(e_crease_ids.shape, dtype=np.bool_)
            if layer_id > 0:
                e_crease_bounds_mask = e_crease_ids < layer_id

            e_v_pair_ids = np.empty(len(mesh.edges) * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", e_v_pair_ids)
            e_v_pair_ids = e_v_pair_ids.reshape(-1, 2)
            crease_bound_v_pair_ids = e_v_pair_ids[e_crease_bounds_mask]
            
            v_crease_bounds_mask = np.zeros(len(mesh.vertices), dtype=np.bool_)
            for v_id in crease_bound_v_pair_ids.ravel():
                v_crease_bounds_mask[v_id] = True 

            ### Step 2: Find degree-4 anchors
            deg4_anchor_mask = v_anchor_ids == 4
            deg4_anchor_v_ids = np.flatnonzero(deg4_anchor_mask)

            if deg4_anchor_v_ids.size == 0:
                self.report({"INFO"}, "No degree-4 anchors found")
                return {"FINISHED"}

            ### Step 3: Group degree-4 anchors into clusters (using vertex IDs)
            bm = bmesh.new()
            bm.from_mesh(mesh)
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()

            visited = set()
            clusters = []

            for v_id in deg4_anchor_v_ids:
                if v_id in visited:
                    continue
                cluster = set()
                stack = [v_id]
                while stack:
                    cur_id = stack.pop()
                    if cur_id in visited:
                        continue
                    visited.add(cur_id)
                    cluster.add(cur_id)
                    cur_vert = bm.verts[cur_id]
                    for e in cur_vert.link_edges:
                        nbr = e.other_vert(cur_vert)
                        if v_anchor_ids[nbr.index] == 4 and nbr.index not in visited:
                            stack.append(nbr.index)
                clusters.append(cluster)

            ### Step 4: Process each cluster
            edge_crease_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID")
            edge_crease_ids = edge_crease_attr.get_data()

            for cluster in clusters:
                # Skip clusters of 1 (not clusters)
                if len(cluster) <= 1:
                    continue 
                
                # Find boundary verts (neighbors not in cluster)
                boundary_verts = set()
                for v_id in cluster:
                    v = bm.verts[v_id]
                    for e in v.link_edges:
                        nbr = e.other_vert(v)
                        if v_crease_bounds_mask[nbr.index] or nbr.index not in cluster:
                            boundary_verts.add(nbr)

                # Mark cluster verts as non-anchors
                for v_id in cluster:
                    if v_id in boundary_verts:
                        continue
                    # Remove anchor
                    v_anchor_ids[v_id] = 0
                    v = bm.verts[v_id]
                    for e in v.link_edges:
                        if not e_crease_bounds_mask[e.index]:
                            edge_crease_ids[e.index] = -1

            ### Step 5: Update attribute data on mesh
            vert_anchor_attr.set_data(v_anchor_ids)
            edge_crease_attr.set_data(edge_crease_ids)

            bm.free()
            
            try:
                bpy.ops.auto_remesher.vp_crease_vis()
            except Exception as e:
                self.report({'WARNING'}, "Failed to visualise creases.")
                
            self.report({"INFO"}, f"Cleaned {len(clusters)} checkered crease patches")
            return {"FINISHED"}
        
        except Exception as e:
            return {"CANCELLED"}