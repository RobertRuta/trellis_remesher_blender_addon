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
    
    anchor_color: bpy.props.FloatVectorProperty(
        name="color",
        subtype='COLOR',
        size=4,
        min=0.0,
        max=1.0,
        default=(0.0, 1.0, 0.0, 1.0)
    )
    anchor_angle_threshold: bpy.props.FloatProperty(
        name="Angle (°)", default=10.0, min=0.0, max=90.0
    )

    def execute(self, context):
        try:
            mesh_obj = p.get_mesh(context)
            was_edit = mesh_obj.mode == "EDIT"
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')
            
            mesh = mesh_obj.data
            
            # Crease attribute data gathering
            edge_crease_attr = BlenderMeshAttribute(mesh_obj, attr_group='CREASE_ID', create=False)
            edge_crease_ids = edge_crease_attr.get_data()
            creased_edge_mask = edge_crease_ids == 0 # TODO: This is a temporary solution. Implement a CREASE_FINAL attr_group
            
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
            neighbours, offsets, degrees = self._build_vertex_neighbours(creased_vert_pairs, verts_xyz, nV)
            
            # Find crease anchors from vertex adjacency structure
            anchored_vert_mask = self._find_anchors(neighbours, offsets, degrees, verts_xyz, self.anchor_angle_threshold, 0)
            
            # Save anchor data to mesh
            anchor_ids = np.full(nV, -1, dtype=np.int32)
            anchor_ids = np.where(anchored_vert_mask, 0, anchor_ids)
            anchor_ids_attr = BlenderMeshAttribute(mesh_obj, attr_group='ANCHOR_ID', layer_index=0, create=True)
            anchor_ids_attr.set_data(anchor_ids)
            
            # Now paint anchors
            corner_mask = get_corner_mask_from_vertex_mask(mesh, anchored_vert_mask)  # (nL,)
            anchor_color_attr = BlenderMeshAttribute(mesh_obj, attr_group='COLOR_ANCHOR')

            color_data = np.ones((nL, 4), dtype=np.float32)
            color_data[corner_mask] = np.asarray(self.anchor_color)

            anchor_color_attr.set_data(color_data)
            anchor_color_attr.try_display(corner_mask)
            
            return {'FINISHED'}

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
    

    def _find_anchors(self,
                    neighbours: np.ndarray,
                    offsets: np.ndarray,
                    degrees: np.ndarray,
                    verts_xyz: np.ndarray,
                    anchor_angle_threshold: float = 20.0,
                    seg_len_min: float = 0.0) -> np.ndarray:
        """
        Anchor if:
        * degree == 1  (endpoint), OR
        * degree >= 2 and there is NO pair of incident edges that is within `th`
            degrees of 180° (i.e., no pair with dot <= -cos(th)).
        """
        V = int(degrees.shape[0])
        if verts_xyz.ndim == 1:
            verts_xyz = verts_xyz.reshape(-1, 3)
        verts_xyz = np.asarray(verts_xyz, dtype=np.float32, order='C')

        th = float(anchor_angle_threshold)
        # Within th degrees of 180 degrees cos threshold
        cos_threshold = -np.cos(np.deg2rad(th))
        eps = 1e-6

        # Handle easy degree 1 case
        anchor_mask = (degrees == 1).copy()

        # Build half-edges (v -> nbr), keep grouped by source
        degrees = offsets[1:] - offsets[:-1]
        src = np.repeat(np.arange(V, dtype=np.int32), degrees)
        if src.size == 0:
            return anchor_mask

        nbr = neighbours.astype(np.int32, copy=False)
        d = verts_xyz[nbr] - verts_xyz[src]
        seg_len = np.linalg.norm(d, axis=1)
        valid = seg_len > float(seg_len_min)
        if not np.any(valid):
            return anchor_mask

        src = src[valid]
        u = (d[valid] / seg_len[valid, None]).astype(np.float32, copy=False)

        # Rebuild compact CSR on filtered half-edges
        counts = np.bincount(src, minlength=V)
        off = np.empty(V + 1, dtype=np.int64)
        off[0] = 0
        np.cumsum(counts, out=off[1:])

        # Process only verts that still have >=2 valid incident edges
        cand = np.flatnonzero((degrees >= 2) & (counts >= 2))
        if cand.size == 0:
            return anchor_mask

        # Degree == 2: one dot test per vertex
        cand2 = cand[counts[cand] == 2]
        if cand2.size:
            s = off[cand2]
            dots2 = (u[s] * u[s + 1]).sum(axis=1)
            # Anchor iff NOT straight-ish
            anchor_mask[cand2] |= (dots2 > cos_threshold + eps)

        # Degree >= 3: check the most opposite pair (min dot)
        candk = cand[counts[cand] >= 3]
        for v in candk:
            a, b = off[v], off[v + 1]
            U = u[a:b]
            # Vectorised dot product
            G = U @ U.T
            # Exclude diagonal from the min by setting to +1
            np.fill_diagonal(G, 1.0)
            min_dot = G.min()
            # Anchor iff the most opposite pair is NOT straight-ish
            if min_dot > cos_threshold + eps:
                anchor_mask[v] = True

        return anchor_mask