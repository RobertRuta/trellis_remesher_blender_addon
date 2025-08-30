"""
This module is designed to use the crease mask attached to edge attributes, 
and build a mesh of anchors represented as an adjacency list.
"""

import bpy
import numpy as np

from ..utils.bl_mesh_attribute import BlenderMeshAttribute
from ..utils import props_accessor as p
from ..utils.mesh_attr_utils import get_corner_mask_from_vertex_mask



class AUTO_REMESHER_OT_Build_Anchor_Network(bpy.types.Operator):
    """ Builds and visualises anchors from creased edges """
    bl_idname = "auto_remesher.build_anchor_network"
    bl_label = "Build Anchors"
    
    
    def execute(self, context):
        try:
            mesh_obj = p.get_mesh()
            was_edit = mesh_obj.mode == "EDIT"
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')
            
            mesh = mesh_obj.data
            
            # Crease attribute data gathering
            edge_crease_attr = BlenderMeshAttribute(mesh_obj, attr_group='CREASE_ID', create=False)
            edge_crease_ids = edge_crease_attr.get_data()
            creased_edge_mask = edge_crease_ids == 0 # TODO: This is a temporary solution. Implement a CREASE_FINAL attr_group
            creased_edge_ids = np.nonzero(creased_edge_mask)
            
            # Mesh data gathering
            nE = len(mesh.edges)
            nV = len(mesh.vertices)
            nL = len(mesh.loops)
            
            # Finding creased vertices
            edge_vert_ids = np.empty(nE * 2, dtype=np.int32)
            mesh.edges.foreach_get('vertices', edge_vert_ids)
            edge_vert_ids = edge_vert_ids.reshape(-1, 2)

            # Vertex 3D coordinates
            verts_xyz = np.empty(nV * 3, dtype=np.float32)
            mesh.vertices.foreach_get('co', verts_xyz)
            
            creased_vert_pairs = edge_vert_ids[creased_edge_mask]
            num_creased_edges = creased_vert_pairs.shape[0]
            if num_creased_edges == 0:
                self.report({'WARNING'}, "No creased edges detected. Run crease detection first.")
                return {'FINISHED'}
            
            # Build vertex adjacency structure
            neighbours, offsets, degrees = self._build_vertex_neighbours(creased_edge_mask, verts_xyz, nV)
            
            anchored_vert_mask = self._find_anchors(neighbours, offsets, degrees, verts_xyz, self.anchor_angle_threshold, 0)
            anchor_ids = np.full(nV, -1, dtype=np.int32)
            anchor_ids = np.where(anchored_vert_mask, 0, anchor_ids)
            anchor_ids_attr = BlenderMeshAttribute(mesh_obj, attr_group='ANCHOR_ID', layer_index=0, create=True)
            anchor_ids_attr.set_data(anchor_ids)
            
            # Now paint anchors
            corner_mask = get_corner_mask_from_vertex_mask(mesh, anchored_vert_mask)
            anchor_color_attr = BlenderMeshAttribute(mesh_obj, attr_group='ANCHOR_COLOR')
            white = np.ones(nL * 4, dtype=np.float16).reshape(-1, 4)
            color_data = np.where(corner_mask, self.anchor_color, white)
            anchor_color_attr.set_data(color_data)
            anchor_color_attr.try_display(corner_mask)

        except Exception as e:
            self.report({'ERROR'}, f"Failed to build anchor mesh from creases: {e}")
            return {'CANCELLED'}
                

    def _build_vertex_neighbours(self, crease_edges, verts_xyz, num_vertices):
        # Make undirected arcs
        a = crease_edges[:, 0].astype(np.int32, copy=False)
        b = crease_edges[:, 1].astype(np.int32, copy=False)
        origins    = np.concatenate([a, b], axis=0)
        neighbours = np.concatenate([b, a], axis=0)

        # Sort arcs by source to get CSR slices
        order = np.argsort(origins, kind='stable')
        origins    = origins[order]
        neighbours = neighbours[order]

        # Degrees and offsets
        degrees = np.bincount(origins, minlength=num_vertices).astype(np.int32, copy=False)
        offsets = np.zeros(num_vertices + 1, dtype=np.int32)
        np.cumsum(degrees, out=offsets[1:])
        
        return neighbours, offsets, degrees
            
            
    def _get_neighbours(self, vert_id: int, nbrs, offsets) -> np.ndarray:
        i0, i1 = offsets[vert_id], offsets[vert_id+1]
        return nbrs[i0:i1]


    def _degree(self, vert_id: int, offsets) -> int:
        return offsets[vert_id+1] - offsets[vert_id]


    def _find_anchors(self, neighbours: np.ndarray, offsets: np.ndarray, degrees: np.ndarray,
                    verts_xyz: np.ndarray,
                    anchor_angle_threshold: float = 20.0, seg_len_min: float = 0.0) -> np.ndarray:
        """
        Finds anchors and returns a boolean mask over vertex ids.

        An anchor is a creased vertex on the mesh satisfying one of the following:
        * Vertex has only one connected crease edge (degree == 1)
        * Vertex has at least two connected creased edges whose direction vectors
            are misaligned by at least `anchor_angle_threshold` degrees
        """
        # Precompute cosine threshold for a "sharp enough" turn
        cos_thr = float(np.cos(np.deg2rad(anchor_angle_threshold)))

        # Initialise: degree-1 vertices are anchors by definition
        anchor_mask = (degrees == 1)

        # Candidates needing angle checks: degree >= 2
        cand = np.where(degrees >= 2)[0]
        if cand.size == 0:
            return anchor_mask

        # Reshape vert coords array to an array of 3D vectors
        if verts_xyz.ndim == 1:
            verts_xyz = verts_xyz.reshape(-1, 3)

        # For each candidate vertex, compute the maximum pairwise misalignment
        for v in cand:
            nbrs = self._get_neighbours(v, neighbours, offsets)
            if nbrs.size < 2:
                continue

            # Gather unit direction vectors of incident edges at v
            pos = verts_xyz[v]
            directions = []
            for nbr in nbrs:
                nbr_pos = verts_xyz[nbr]
                direction = nbr_pos - pos
                d = float(np.linalg.norm(direction))
                if d <= seg_len_min:
                    continue
                directions.append(direction / d)

            # If we filtered all neighbors out due to seg_len_min, skip
            if len(directions) < 2:
                continue

            # Compute maximum misalignment: min(dot) across all pairs
            # (since smaller dot => larger angle). If any pair’s dot <= cos_thr → anchor.
            # For small degrees this is cheap; typical crease nodes have low valence.
            is_anchor_here = False
            k = len(directions)
            for i in range(k - 1):
                di = directions[i]
                # micro-optim: vectorised against the remaining dirs
                dots = np.clip(np.dot(directions[i+1:], di), -1.0, 1.0)
                if np.any(dots <= cos_thr):
                    is_anchor_here = True
                    break

            if is_anchor_here:
                anchor_mask[v] = True

        return anchor_mask