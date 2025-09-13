"""
This module is designed to use the crease mask attached to edge attributes, 
and build a mesh of anchors represented as an adjacency list.
"""

import bpy
import numpy as np

from ...utils.bl_mesh_attribute import BlenderMeshAttribute
from ...utils import props_accessor as p
from ...utils.mesh_attr_utils import get_corner_vals_from_vertex_vals
from trellis_remesher_blender_addon.utils.bl_attributes_manager import get_manager



def _build_vertex_neighbours(crease_edges, verts_xyz, num_vertices):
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


        
def _get_neighbours(vert_id: int, nbrs, offsets) -> np.ndarray:
    i0, i1 = offsets[vert_id], offsets[vert_id+1]
    return nbrs[i0:i1]



def _degree(vert_id: int, offsets) -> int:
    return offsets[vert_id+1] - offsets[vert_id]



class SKETCH_REMESHER_OT_Build_Anchor_Network(bpy.types.Operator):
    """ Builds and visualises anchors from creased edges """
    bl_idname = "sketch_remesher.build_anchor_network"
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
            rprops = p.get_rprops(context)
            mesh_obj = p.get_mesh(context)
            was_edit = mesh_obj.mode == "EDIT"
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')
            
            mesh = mesh_obj.data
            
            # Crease attribute data gathering
            edge_crease_attr = BlenderMeshAttribute(mesh_obj, attr_group='CREASE_ID', create=False)
            edge_crease_ids = edge_crease_attr.get_data()
            # TODO: Introduce a toggle for accumulating lower layers
            creased_edge_mask = (-1 < edge_crease_ids) & (edge_crease_ids <= rprops.crease_layers_index)
            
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
            if creased_vert_pairs.size == 0:
                self.report({'WARNING'}, "No creased edges detected. Run crease detection first.")
                return {'FINISHED'}
            
            # Build vertex adjacency structure
            neighbours, offsets, degrees = _build_vertex_neighbours(creased_vert_pairs, verts_xyz, nV)
            
            # Find crease anchors from vertex adjacency structure
            anchor_ids = self._find_and_build_anchors(neighbours, offsets, degrees, verts_xyz, self.anchor_angle_threshold, 0)
            
            anchor_ids, deg_anchor_mask = self._find_and_build_anchors(
                neighbours,
                offsets,
                degrees,
                verts_xyz,
                self.anchor_angle_threshold,
                0,
            )

            # Save anchor data to mesh attribute
            anchor_ids_attr = BlenderMeshAttribute(
                mesh_obj, attr_group="ANCHOR_ID", layer_index=0, create=True
            )
            anchor_ids_attr.set_data(anchor_ids)

            # Now paint anchors
            anchored_vert_mask = anchor_ids > 0
            corner_anchor_ids = get_corner_vals_from_vertex_vals(mesh, anchor_ids)
            anchor_color_attr = BlenderMeshAttribute(mesh_obj, attr_group="COLOR_ANCHOR")

            # Build a color map dynamically based on max degree
            max_degree = anchor_ids.max() if anchor_ids.size else -1

            # 0 → white
            anchor_id_color_map = [(1, 1, 1, 1)]
            
            # Degree 1 → red
            if max_degree >= 1:
                anchor_id_color_map.append((1, 0, 0, 1))
            # Degree 2 → organe
            if max_degree >= 2:
                anchor_id_color_map += [(1, 0.5, 0, 1)]
            # Degree 3 → green
            if max_degree >= 3:
                anchor_id_color_map += [(0, 1, 0, 1)]
            # Degree 4+ → black
            anchor_id_color_map += [(0, 0, 0, 1)] * (max_degree - 3)

            anchor_id_color_map = np.array(anchor_id_color_map, dtype=np.float32)

            # Map corner anchor IDs to colors
            color_data = anchor_id_color_map[corner_anchor_ids]

            # Mask: only show non-white anchors
            color_mask = color_data.sum(axis=1) < 4

            anchor_color_attr.set_data(color_data)
            anchor_color_attr.try_display(color_mask)

            return {"FINISHED"}

        except Exception as e:
            self.report({'ERROR'}, f"Failed to build anchor mesh from creases: {e}")
            return {'CANCELLED'}
    

    def _find_and_build_anchors(self,
                    neighbours: np.ndarray,
                    offsets: np.ndarray,
                    degrees: np.ndarray,
                    verts_xyz: np.ndarray,
                    anchor_angle_threshold: float = 20.0,
                    seg_len_min: float = 0.0) -> np.ndarray:
        """
        Anchor if:
        * degree == 1  (endpoint), OR
        * degree >= 2 and there is at least one pair of incident edges that is within `th`
        degrees of 180° (i.e., no pair with dot >= -cos(th)).

        Returns:
            anchor_ids: np.ndarray of shape (V,)
                -1 = not an anchor
                n = anchor with n connected crease edges
            deg_anchor_mask: list of np.ndarray[bool]
                deg_anchor_mask[d] = boolean mask of anchors with degree d
        """
        V = int(degrees.shape[0])
        if verts_xyz.ndim == 1:
            verts_xyz = verts_xyz.reshape(-1, 3)
        verts_xyz = np.asarray(verts_xyz, dtype=np.float32, order="C")

        th = float(anchor_angle_threshold)
        cos_threshold = -np.cos(np.deg2rad(th))
        eps = 1e-6

        # Build half-edges (v -> nbr), keep grouped by source
        degrees = offsets[1:] - offsets[:-1]
        src = np.repeat(np.arange(V, dtype=np.int32), degrees)
        if src.size == 0:
            return np.zeros(V, dtype=np.int8), []

        nbr = neighbours.astype(np.int32, copy=False)
        d = verts_xyz[nbr] - verts_xyz[src]
        seg_len = np.linalg.norm(d, axis=1)
        valid = seg_len > float(seg_len_min)
        if not np.any(valid):
            return np.full(V, -1, dtype=np.int8), []

        src = src[valid]
        u = (d[valid] / seg_len[valid, None]).astype(np.float32, copy=False)

        # Rebuild compact CSR on filtered half-edges
        counts = np.bincount(src, minlength=V)
        off = np.empty(V + 1, dtype=np.int64)
        off[0] = 0
        np.cumsum(counts, out=off[1:])

        # Initialize outputs
        anchor_ids = np.zeros(V, dtype=np.int8)
        max_degree = counts.max() if counts.size else 0
        deg_anchor_mask = np.zeros((max_degree+1, V), dtype=bool) # TODO: This should probably be converted to a dictionary

        # Degree == 1 anchors (endpoints)
        deg1_anchor_mask = (degrees == 1)
        anchor_ids[deg1_anchor_mask] = 1
        deg_anchor_mask[1, :] = deg1_anchor_mask

        # Process only verts that still have >=2 valid incident edges
        cand = np.flatnonzero((degrees >= 2) & (counts >= 2))
        if cand.size == 0:
            return anchor_ids, deg_anchor_mask

        # Degree == 2 anchors
        cand2 = cand[counts[cand] == 2]
        if cand2.size:
            s = off[cand2]
            dots2 = (u[s] * u[s + 1]).sum(axis=1)
            mask2 = dots2 > cos_threshold + eps
            anchor_ids[cand2[mask2]] = 2
            deg_anchor_mask[2, cand2[mask2]] = True

        # Degree >= 3 anchors
        candk = cand[counts[cand] >= 3]
        for v in candk:
            a, b = off[v], off[v + 1]
            U = u[a:b]
            G = U @ U.T
            max_dot = G[~np.eye(G.shape[0], dtype=bool)].max()
            if max_dot > cos_threshold + eps:
                k = counts[v]
                anchor_ids[v] = k
                deg_anchor_mask[k, v] = True
                
        return anchor_ids, deg_anchor_mask



class SKETCH_REMESHER_OT_Build_Topology_From_Anchors(bpy.types.Operator):
    bl_idname = "sketch_remesher.build_topology_from_anchors"
    bl_label = "Build Anchor Topology"
    
    
    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = p.get_mesh(context)
            was_edit = mesh_obj.mode == "EDIT"
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')
            
            mesh = mesh_obj.data
            
            # Get anchor data
            anchor_attr = BlenderMeshAttribute(mesh_obj, attr_group="ANCHOR_ID")
            vert_anchor_ids = anchor_attr.get_data().astype(np.int32)
            anchored_vert_mask = vert_anchor_ids > 0
            
            if not np.any(anchored_vert_mask):
                self.report({'WARNING'}, "No anchors found. Build anchors first.")
                return {'FINISHED'}
            
            # Get creased edge data
            edge_crease_attr = BlenderMeshAttribute(mesh_obj, attr_group='CREASE_ID', create=False)
            edge_crease_ids = edge_crease_attr.get_data()
            creased_edge_mask = (edge_crease_ids > -1) & (edge_crease_ids <= rprops.crease_layers_index)
            
            # Mesh data gathering
            nE = len(mesh.edges)
            nV = len(mesh.vertices)
            
            # Get vertex coordinates
            verts_xyz = np.empty(nV * 3, dtype=np.float32)
            mesh.vertices.foreach_get('co', verts_xyz)
            verts_xyz = verts_xyz.reshape(-1, 3)
            
            # Get edge vertex pairs
            edge_vert_ids = np.empty(nE * 2, dtype=np.int32)
            mesh.edges.foreach_get('vertices', edge_vert_ids)
            edge_vert_ids = edge_vert_ids.reshape(-1, 2)
            
            creased_vert_pairs = edge_vert_ids[creased_edge_mask]
            num_creased_edges = creased_vert_pairs.shape[0]
            
            if num_creased_edges == 0:
                self.report({'WARNING'}, "No creased edges detected. Run crease detection first.")
                return {'FINISHED'}
            
            # Build vertex adjacency structure for creased edges
            neighbours, offsets, degrees = _build_vertex_neighbours(creased_vert_pairs, None, nV)
            
            # Build topology mesh data directly
            new_verts, new_edges, new_faces = self._build_anchor_topology(
                anchored_vert_mask, neighbours, offsets, verts_xyz
            )
            
            # Create mesh object
            self._create_topology_mesh(context, mesh_obj, new_verts, new_edges, new_faces)
            
            # Report results
            num_anchors = len(new_verts)
            self.report({'INFO'}, f"Created topology mesh with {num_anchors} anchors, {len(new_edges)} edges, {len(new_faces)} faces")
            
            return {'FINISHED'}
            
        except Exception as e:
            self.report({'ERROR'}, f"Failed to build anchor topology: {e}")
            return {'CANCELLED'}


    # Note: A vid is a vertex id, as defined by Blender's mesh api
    def _build_anchor_topology(self, anchored_vert_mask, neighbours, offsets, verts_xyz):
        """ Build clean topology shell from anchors and vertex adjacency information. """
        # Get anchor indices and create mapping
        anchored_vert_ids = np.where(anchored_vert_mask)[0]
        vid_to_anchor_idx = {vid: new_idx for new_idx, vid in enumerate(anchored_vert_ids)}
        
        # Create vertices (anchor positions only)
        new_verts = [verts_xyz[vid].tolist() for vid in anchored_vert_ids]
        
        # Build anchor adjacency efficiently
        anchor_vid_adjacency = {vid: set() for vid in anchored_vert_ids}
        
        # For each anchor, traverse crease network to find connected anchors
        for start_anchor_vid in anchored_vert_ids:
            visited = set([start_anchor_vid])
            queue = [start_anchor_vid]
            
            while queue:
                current_vid = queue.pop(0)
                neighbour_vids = _get_neighbours(current_vid, neighbours, offsets)
                
                for neighbour_vid in neighbour_vids:
                    if neighbour_vid in visited:
                        continue
                    visited.add(neighbour_vid)
                    # Vids are vert ids which index the vert mask
                    if anchored_vert_mask[neighbour_vid]:
                        # Found connected anchor
                        anchor_vid_adjacency[start_anchor_vid].add(neighbour_vid)
                    else:
                        # Continue traversing through non-anchor vertex
                        queue.append(neighbour_vid)
        
        # Build edges from adjacency
        new_edges = []
        processed_edges = set()
        
        for vid, neighbour_vids in anchor_vid_adjacency.items():
            start_idx = vid_to_anchor_idx[vid]
            for neighbour_vid in neighbour_vids:
                end_idx = vid_to_anchor_idx[neighbour_vid]
                edge_pair = tuple(sorted([start_idx, end_idx]))
                if edge_pair not in processed_edges:
                    new_edges.append([start_idx, end_idx])
                    processed_edges.add(edge_pair)
        
        # Build faces by finding minimal cycles
        new_faces = []
        processed_faces = set()
        
        # Convert adjacency to use new indices for face finding
        anchor_idx_adjacency = {}
        for vid, neighbour_vids in anchor_vid_adjacency.items():
            anchor_idx = vid_to_anchor_idx[vid]
            anchor_idx_adjacency[anchor_idx] = {vid_to_anchor_idx[vid] for vid in neighbour_vids}
        
        # Find triangular and quadrilateral faces
        for v0 in anchor_idx_adjacency:
            for v1 in anchor_idx_adjacency[v0]:
                if v1 <= v0: continue # Do not duplicate faces
                
                for v2 in anchor_idx_adjacency[v1]:
                    if v2 == v0: continue # Do not return to root vertex
                    
                    # Handle triangle face
                    if v0 in anchor_idx_adjacency[v2]:
                        triangle_face = (v0, v1, v2)
                        face_key = tuple(sorted(triangle_face))
                        if face_key not in processed_faces:
                            new_faces.append(list(triangle_face))
                            processed_faces.add(triangle_face)
                        break
                        
                    for v3 in anchor_idx_adjacency[v2]:
                        if v3 == v0: continue # Is triangle face, and already exists
                        if v3 == v1: continue # Do not back track, since looking for quad
                        
                        # Handle quad case
                        if v0 in anchor_idx_adjacency[v3]:
                            quad_face = (v0, v1, v2, v3)
                            face_key = tuple(sorted(quad_face))
                            if face_key not in processed_faces:
                                new_faces.append(list(quad_face))
                                processed_faces.add(face_key)

        return new_verts, new_edges, new_faces
    
    
    def _create_topology_mesh(self, context, mesh_obj, new_verts, new_edges, new_faces):
        """
        Create the topology mesh object from the provided mesh data.
        """
        # Create the new mesh
        topo_name = f"{mesh_obj.name}_AnchorTopology"
        new_me = bpy.data.meshes.new(topo_name)
        new_me.from_pydata(new_verts, new_edges, new_faces)
        new_me.update()
        
        new_obj = bpy.data.objects.new(topo_name, new_me)
        new_obj.matrix_world = mesh_obj.matrix_world.copy()
        context.collection.objects.link(new_obj)
        
        # Set display properties
        new_obj.display_type = 'SOLID'
        new_obj.show_in_front = False
        
        

class SKETCH_REMESHER_OT_Project_Creases_From_Anchor_Endpoints(bpy.types.Operator):
    bl_idname = "sketch_remesher.project_creased_from_anchor_endpoints"
    bl_label = "Project Creases"


    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = p.get_mesh(context)
            mesh = mesh_obj.data
            crease_ids_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID")
            e_crease_ids = crease_ids_attr.get_data()
            # TODO: Introduce a toggle that decides whether to accummulate lower layers
            creased_edge_mask = (-1 < e_crease_ids) & (e_crease_ids <= rprops.crease_layers_index)
            creased_e_ids = np.flatnonzero(creased_edge_mask)

            e_v_pair_ids = np.empty(len(mesh.edges) * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", e_v_pair_ids)
            e_v_pair_ids = e_v_pair_ids.reshape(-1, 2)
            creased_v_pair_ids = e_v_pair_ids[creased_e_ids]
            
            v_pair_edge_map = {frozenset(pair): e_id for e_id, pair in enumerate(e_v_pair_ids)}
            creased_v_pair_edge_map = {frozenset(pair): edge_id for pair, edge_id in zip(creased_v_pair_ids, creased_e_ids)}
            creased_v_pair_crease_id_map = {frozenset(pair): e_crease_ids[edge_id] for pair, edge_id in zip(creased_v_pair_ids, creased_e_ids)}

            num_verts = len(mesh.vertices)
            vert_crease_ids = np.full(num_verts, -1, dtype=np.int32)

            # Repeat crease_ids for both vertices of each edge
            edge_creases_repeated = np.repeat(e_crease_ids[creased_e_ids], 2)
            all_verts = e_v_pair_ids[creased_e_ids].ravel()

            # Set crease ID for vertices connected to selected crease layer
            vert_crease_ids[all_verts] = edge_creases_repeated         

            verts_xyz = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", verts_xyz)
            verts_xyz = verts_xyz.reshape(-1, 3)

            anchor_ids_attr = BlenderMeshAttribute(mesh_obj, attr_group="ANCHOR_ID")
            anchor_ids = anchor_ids_attr.get_data()

            endpoint_anchor_mask = anchor_ids == 1
            endpoint_anchor_ids = np.where(endpoint_anchor_mask)[0]

            neighbours, offsets, degrees = _build_vertex_neighbours(e_v_pair_ids, verts_xyz, len(mesh.vertices))

            paths = [self._trace_to_crease(v_id, vert_crease_ids, creased_v_pair_crease_id_map, neighbours, offsets, degrees, verts_xyz, rprops.crease_layers_index) for v_id in endpoint_anchor_ids]
            
            new_creased_edge_ids, new_anchored_vert_ids = self._parse_paths_into_attribute_data(paths, v_pair_edge_map)
            
            updated_anchor_ids = anchor_ids.copy()
            updated_anchor_ids[new_anchored_vert_ids] = 3 # TODO: Will not always be 3, can sometimes be 2 so needs a fix.
            anchor_ids_attr.set_data(updated_anchor_ids)
            
            updated_crease_ids = e_crease_ids.copy()
            updated_crease_ids[new_creased_edge_ids] = rprops.crease_layers_index
            crease_ids_attr.set_data(updated_crease_ids)
            
            try:
                bpy.ops.sketch_remesher.visualise_creases()
            except Exception as e:
                self.report({'WARNING'}, "Failed to visualise creases.")
                
            return {"FINISHED"}

        except Exception as e:
            self.report({"ERROR"}, f"Failed to project creases: {e}")
            return {"CANCELLED"}
    
        
    def _trace_to_crease(self, start_v_id, vert_crease_ids, creased_v_pair_crease_id_map, neighbours, offsets, degrees, verts_xyz, crease_id):
        """
        Trace from an endpoint anchor vertex along the edge most aligned with
        the creased edge until a crease is hit.

        Returns:
            path (list[int]): vertex ids visited
            hit_vert (int or None): vertex id of crease hit, or None if not found
        """
        start_nbrs = _get_neighbours(start_v_id, neighbours, offsets)
        
        # Mask: which neighbours are creased
        creased_nbr_mask = (vert_crease_ids[start_nbrs] <= crease_id) & (vert_crease_ids[start_nbrs] >= 0)
        nbr_crease_count = np.count_nonzero(creased_nbr_mask)
        if nbr_crease_count == 0:
            raise RuntimeError(f"{nbr_crease_count} creased vertices found. Endpoint anchors must have exactly 1 connected creased edge.")
        
        creased_nbr_v_ids = np.asarray(start_nbrs[creased_nbr_mask], dtype=np.int32)
        connected_crease_candidates = [frozenset([start_v_id, v_id]) for v_id in creased_nbr_v_ids]
        
        candidate_layer_ids = np.array([creased_v_pair_crease_id_map.get(v_pair, -1) for v_pair in connected_crease_candidates], dtype=np.int8)
        # TODO: Accummulation should be optional. Add a switch.
        valid_idx = np.flatnonzero((candidate_layer_ids >= 0) & (candidate_layer_ids <= crease_id))
        if valid_idx.size == 0:
            raise RuntimeError("No valid connected creases found. Something is wrong. Endpoint anchors have exactly 1 connected creased edge by definition.")
        
        # Prefer the active layer if available; otherwise the highest layer <= active
        equal_idx = valid_idx[candidate_layer_ids[valid_idx] == crease_id]
        if equal_idx.size > 0:
            connected_crease_choice_idx = int(equal_idx[0])
        else:
            connected_crease_choice_idx = int(valid_idx[np.argmax(candidate_layer_ids[valid_idx])])
        connected_crease_v_id = creased_nbr_v_ids[connected_crease_choice_idx]
        
        # Boolean mask marking the chosen connected crease among candidates
        connected_crease_mask = np.zeros(creased_nbr_v_ids.shape[0], dtype=bool)
        connected_crease_mask[connected_crease_choice_idx] = True
        
        start_xyz = verts_xyz[start_v_id]
        connected_creased_v_xyz = verts_xyz[connected_crease_v_id]
        connected_crease_direction = start_xyz - connected_creased_v_xyz
        connected_crease_direction /= np.linalg.norm(connected_crease_direction)
        
        # Initialise path
        path = [connected_crease_v_id, start_v_id]
        # TODO: Improve this.
        # Handle disconnected creases adjacent to endpoint anchor
        if nbr_crease_count > 1:
            disconnected_creased_v_ids = creased_nbr_v_ids[~connected_crease_mask]
            if len(disconnected_creased_v_ids) == 0:
                raise RuntimeError("`disconencted_creased_v_ids` are not expected to be 0. Something is wrong.")
            if len(disconnected_creased_v_ids) == 1:
                path.append(disconnected_creased_v_ids[0])
                return path
            # When there is more than one disconnected creased vert adjacent to anchor,
            # pick the one that continues the straightest crease line
            directions = verts_xyz[disconnected_creased_v_ids] - verts_xyz[start_v_id]
            directions /= np.linalg.norm(directions, axis=1, keepdims=True) # Normalise to unit
            cos = connected_crease_direction @ directions.T
            
            idx = np.argmax(cos)
            path.append(disconnected_creased_v_ids[idx])
            return path

        # Otherwise, get the single creased neighbour        
        current_vert_id  = start_v_id
        current_vert_xyz = start_xyz
        prev_dir         = connected_crease_direction
        
        itt = 0        
        while vert_crease_ids[current_vert_id] == -1 or itt == 0:
            itt += 1
            neighbour_ids  = _get_neighbours(current_vert_id, neighbours, offsets)
            neighbours_xyz = verts_xyz[neighbour_ids]
            neighbour_dirs = neighbours_xyz - current_vert_xyz
            neighbour_dirs = neighbour_dirs / np.linalg.norm(neighbour_dirs, axis=1, keepdims=True) # Normalise to unit vector directions
            
            cos = neighbour_dirs @ prev_dir
            if np.max(cos) < 0.99: # Threshold
                return None
            
            neighbour_choice_idx = np.argmax(cos)
            neighbour_id = neighbour_ids[neighbour_choice_idx]
            
            if neighbour_id in path:
                raise RuntimeError("Something is wrong.")
            
            path.append(neighbour_id)
            
            prev_dir = neighbour_dirs[neighbour_choice_idx]
            current_vert_id = neighbour_id
            current_vert_xyz = neighbours_xyz[neighbour_choice_idx]
    
        return path


    def _parse_paths_into_attribute_data(self, paths: list, v_pair_edge_map):
        new_creased_edge_ids = []
        new_anchor_ids = []

        for path in paths:
            if path is None:
                continue

            # Anchor ID is the last vertex in the path
            anchor_id = path[-1]
            new_anchor_ids.append(anchor_id)

            # Convert consecutive vertex pairs into edge IDs
            for v0, v1 in zip(path[:-1], path[1:]):
                edge_id = v_pair_edge_map.get(frozenset((v0, v1)))
                if edge_id is None:
                    raise RuntimeError(f"Edge not found for pair ({v0}, {v1})")
                new_creased_edge_ids.append(edge_id)

        return np.array(new_creased_edge_ids, dtype=np.int32), np.array(new_anchor_ids, dtype=np.int32)



class SKETCH_REMESHER_OT_Clear_Anchors(bpy.types.Operator):
    bl_idname = "sketch_remesher.clear_anchors"
    bl_label = "Clear Anchors"
    bl_description = "Remove anchor attributes and colors from the mesh"

    def execute(self, context):
        try:
            mesh_obj = p.get_mesh(context)
            manager = get_manager(mesh_obj)
            removed = manager.delete_custom_attributes(["ANCHOR_ID", "COLOR_ANCHOR"])
            if removed == 0:
                self.report({'INFO'}, "No anchor attributes to clear.")
            else:
                self.report({'INFO'}, f"Cleared {removed} anchor-related attributes.")
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to clear anchors: {e}")
            return {'CANCELLED'}