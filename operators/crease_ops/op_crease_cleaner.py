from mathutils import kdtree as _kdtree
import numpy as np
import bpy

from ...utils import props_accessor as p
from ...utils.bl_mesh_attribute import BlenderMeshAttribute


class SKETCH_REMESHER_OT_Merge_Neighbour_Parallel_Creases(bpy.types.Operator):
    """ (Assumes relatively uniform edge lengths on mesh.) """
    bl_idname = "sketch_remesher.merge_neighbour_parallel_creases"
    bl_label = "Merge Creases"
    
    merge_distance: bpy.props.FloatProperty(
        name="Merge Distance",
        description="The maximum perpendicular distance from a neighbour edge to be marked for merging.",
        default=0.1
    )
    perpendicular_tolerance: bpy.props.FloatProperty(
        name="Crease Misalignment Tolerance",
        description="Defines how perpendicular two creases have to be before they are no longer considered \"parallel\".",
        default=0.1
    )
    edge_crease_attr_name: bpy.props.StringProperty(
        name="Edge Crease Attribute Name",
        description="Name of mesh attribute on EDGE domain identifying creases with crease id."
    )
    
    def execute(self, context):
        self.edge_crease_attr_name = p.get_rprops(context).edge_crease_attr_to_merge_name
        mesh_obj = p.get_mesh(context)
        was_edit = mesh_obj.mode == "EDIT"
        if was_edit:
            bpy.ops.object.mode_set(mode="OBJECT")
        mesh = mesh_obj.data
        
        edge_crease_ids_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID")
        edge_crease_ids = edge_crease_ids_attr.get_data()        
        creased_edges_mask = edge_crease_ids > -1 # TODO: revisit this
        
        # Get vertex indices of creased edges
        nE = len(mesh.edges)
        edge_verts = np.zeros(nE * 2, np.int32)
        mesh.edges.foreach_get("vertices", edge_verts)
        edge_vert_id_pairs = edge_verts.reshape((-1, 2))

        creased_vert_id_pairs = edge_vert_id_pairs[creased_edges_mask]
        
        if creased_vert_id_pairs.size == 0:
            if was_edit: bpy.ops.object.mode_set(mode='EDIT')
            return {'CANCELLED'}
        
        # Get vertex coordinates
        nV = len(mesh.vertices)
        vert_coords = np.zeros(nV * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", vert_coords)
        vert_coords = vert_coords.reshape((-1, 3))
        

        # Iterate over creased_vert_id_pairs
            # Get position vectors of verts
            # Calculate the edge direction
            # Calculate edge midpoint
            # Filter edge neighbours by midpoint proximity
            # Filter edge neighbours by angle similarity
            # Merge neighbour into root edge --> for now just delete neighbour leaving only root edge
        creased_edge_ids = np.flatnonzero(creased_edges_mask)
        v0_all = vert_coords[creased_vert_id_pairs[:, 0]]
        v1_all = vert_coords[creased_vert_id_pairs[:, 1]]
        dirs = v1_all - v0_all
        norms = np.linalg.norm(dirs, axis=1, keepdims=True)
        norms[norms == 0.0] = 1.0
        dirs = dirs / norms
        midpoints = (v0_all + v1_all) * 0.5
        kd = _kdtree.KDTree(len(midpoints))
        for i, m in enumerate(midpoints):
            kd.insert(m, i)
        kd.balance()
        edge_crease_delete_mask = np.zeros(nE, dtype=bool)
        cos_thresh = 1.0 - float(self.perpendicular_tolerance)
        for i in range(len(creased_edge_ids)):
            dir_vec = dirs[i]
            midpoint = midpoints[i]
            hits = kd.find_range(midpoint, float(self.merge_distance))
            if not hits:
                continue
            # collect neighbor indices once
            neighbour_ids = np.fromiter((j for _, j, _ in hits if j > i), dtype=np.int64, count=-1)
            if neighbour_ids.size == 0:
                continue
            dots = (dirs[neighbour_ids] @ dir_vec)
            keep = np.abs(dots) >= cos_thresh
            edge_crease_delete_mask[creased_edge_ids[neighbour_ids[keep]]] = True
        
        to_delete = np.flatnonzero(edge_crease_delete_mask)
        
        if len(to_delete) == 0:
            self.report({'WARNING'}, "No creases filtered, and none removed.")
            if was_edit: bpy.ops.object.mode_set(mode='EDIT')
            return {'FINISHED'}

        # Write new crease data to new attribute
        new_edge_crease_ids = np.array(edge_crease_ids, copy=True)
        idx = np.fromiter(to_delete, dtype=np.int32)
        idx = idx[idx < new_edge_crease_ids.shape[0]]
        new_edge_crease_ids[idx] = -1 
        
        new_edge_crease_id_attr_name = f"merged_{self.edge_crease_attr_name}"
        new_edge_crease_id_attr = BlenderMeshAttribute(mesh_obj, name=new_edge_crease_id_attr_name, 
                                                       domain='EDGE', data_type='INT8', create=True)
        new_edge_crease_id_attr.set_data(new_edge_crease_ids)
        if new_edge_crease_id_attr is None:
            self.report({'ERROR'}, "Failed to create new edge crease id attribute.")
            if was_edit: bpy.ops.object.mode_set(mode='EDIT')
            return {'CANCELLED'}
        
        # Finalise
        self.report({'INFO'}, "Successfully merged neighbouring creases.")
        self.report({'INFO'}, f"Merged {len(to_delete)}.")
        if was_edit: bpy.ops.object.mode_set(mode='EDIT')    
        return {'FINISHED'}
        