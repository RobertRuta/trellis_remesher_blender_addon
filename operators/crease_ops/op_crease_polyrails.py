import bpy
import numpy as np

from ..utils import build_vertex_neighbours, build_anchor_adjacency
from ...utils import props_accessor as p
from ...utils.bl_mesh_attribute import BlenderMeshAttribute



class SKETCH_REMESHER_OT_Build_Polyrails_From_Anchors(bpy.types.Operator):
    bl_idname = "sketch_remesher.build_polyrails_from_anchors"
    bl_label = "Build Polyrails from Anchors"
    bl_description = "Build polyrail IDs from existing anchors. Each crease chain connecting two anchors will be assigned a unique polyrail ID."
    
    
    def execute(self, context):
        try:
            mesh_obj = p.get_mesh(context)
            mesh = mesh_obj.data
            rprops = p.get_rprops(context)
            layer_id = rprops.edit_layer_id
            
            nV = len(mesh.vertices)
            nE = len(mesh.edges)
            
            polyrails_attr = BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_ID", create=True)
            polyrails_attr.set_data(np.ones(nV, dtype=np.int16))
            
            crease_ids = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID", create=False).get_data()
            e_vert_pairs = np.empty(nE * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", e_vert_pairs)
            e_vert_pairs = e_vert_pairs.reshape((nE, 2))
            creased_vert_pairs = e_vert_pairs[crease_ids == layer_id]
            
            neighbours, offsets, _ = build_vertex_neighbours(creased_vert_pairs, nV)
            
            anchor_ids = BlenderMeshAttribute(mesh_obj, attr_group="ANCHOR_ID", create=False).get_data()
            v_anchored_mask = anchor_ids > 0
            
            anchor_adjacency = build_anchor_adjacency(v_anchored_mask, neighbours, offsets)
            
            polyrail_ids = self.assign_polyrail_ids(anchor_ids, neighbours, offsets, anchor_adjacency)
            polyrails_attr.set_data(polyrail_ids.astype(np.int32))
            
            return {'FINISHED'}
        
        except Exception as e:
            self.report({'ERROR'}, f"Failed to build polyrails from anchors: {e}")
            return {'CANCELLED'}
        
        
    def assign_polyrail_ids(self, anchor_ids, neighbours, offsets, anchor_vid_adjacency):
        """
        Assigns polyrail IDs to vertices belonging to crease chains that connect anchors.
        
        Parameters
        ----------
        anchored_vert_mask : np.ndarray (bool)
            Mask of which vertices are anchors.
        neighbours : np.ndarray
            Flattened neighbour list.
        offsets : np.ndarray
            Row offsets for neighbour lookups.
        anchor_vid_adjacency : dict[int, set[int]]
            Anchor-to-anchor adjacency (anchors are vertex ids).
        
        Returns
        -------
        np.ndarray
            polyrail_id array indexed by vertex id. 
            - If vertex is not on any polyrail → -1
            - If vertex is part of a crease chain → positive polyrail_id
            - If vertex is an anchor → negative of anchor_id for anchors_id > 1
        """
        anchored_vert_mask = anchor_ids > 0
        n_verts = len(anchored_vert_mask)
        polyrail_ids = -np.ones(n_verts, dtype=int)
        polyrail_counter = 0

        for anchor_id, neighbours_set in anchor_vid_adjacency.items():
            for other_anchor in neighbours_set:
                if other_anchor <= anchor_id:
                    # Ensure each polyrail is only traced once (avoid dupes)
                    continue
                
                # BFS to trace the path between anchor and other_anchor
                queue = [(anchor_id, [anchor_id])]
                found_path = None
                while queue and not found_path:
                    vid, path = queue.pop(0)
                    for neigh in neighbours[offsets[vid] : offsets[vid + 1]]:
                        if neigh in path:
                            continue
                        if neigh == other_anchor:
                            found_path = path + [neigh]
                            break
                        if not anchored_vert_mask[neigh]:
                            queue.append((neigh, path + [neigh]))
                
                # Mark the path with a unique polyrail id
                if found_path is not None:
                    for v in found_path:
                        if not anchored_vert_mask[v]:  # skip anchors (optional)
                            polyrail_ids[v] = polyrail_counter
                    polyrail_counter += 1
        polyrail_ids[anchor_ids > 1] = -anchor_ids[anchor_ids > 1]

        return polyrail_ids