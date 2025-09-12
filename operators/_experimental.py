import bpy
import bmesh
import numpy as np

from ..utils.bl_mesh_attribute import BlenderMeshAttribute
from ..utils.bl_attributes_manager import get_manager

from ..utils import mesh_attr_utils as attr_utils, props_accessor as p


class SKETCH_REMESHER_OT_paint_selected_vertices_red(bpy.types.Operator):
    bl_idname = "sketch_remesher.paint_selected_vertices_red"
    bl_label = "Paint Selected Verts Red (Corner Color)"
    bl_description = (
        "Creates/updates a CORNER domain color attribute and paints red on all face corners "
        "that reference currently selected vertices"
    )
    bl_options = {'REGISTER', 'UNDO'}

    attr_name: bpy.props.StringProperty(
        name="Attribute Name",
        default="_selected_verts_red",
        description="Face corner color attribute to create/update"
    )

    def execute(self, context):
        mesh_obj = p.get_mesh(context)
        mesh = mesh_obj.data

        # 1) Collect selected vertex indices (handle Edit vs Object mode reliably)
        if mesh_obj.mode == 'EDIT':
            bm = bmesh.from_edit_mesh(mesh)
            sel_verts = {v.index for v in bm.verts if v.select}
            # bmesh.update_edit_mesh(mesh, loop_triangles=False)
            bpy.ops.object.mode_set(mode='OBJECT')
        else:
            sel_verts = {v.index for v in mesh.vertices if v.select}

        if not sel_verts:
            self.report({'INFO'}, "No selected vertices found; painting nothing")
            # continue anyway to ensure attribute exists/clears

        # 2) Ensure we have a CORNER domain color attribute (FLOAT_COLOR = RGBA)
        attr = BlenderMeshAttribute(mesh_obj, self.attr_name, "CORNER", "BYTE_COLOR")
        loop_count = len(mesh.loops)
        colors = np.ones((loop_count, 4), np.float32)
        if sel_verts:
            for li, loop in enumerate(mesh.loops):
                if loop.vertex_index in sel_verts:
                    colors[li,] = np.array((1,0,0,1), np.float32)
        attr.set_data(colors)
        mesh.update()

        self.report({'INFO'}, f"Painted red on {len(sel_verts)} selected vertex corners into '{self.attr_name}'")
        return {'FINISHED'}


import bpy
import bmesh
import numpy as np
import math
from mathutils import Vector

class SKETCH_REMESHER_OT_build_crease_anchors_from_color(bpy.types.Operator):
    bl_idname = "sketch_remesher.build_crease_anchors_from_color"
    bl_label  = "Build Crease Anchors (Duplicate & Paint Green)"
    bl_options = {'REGISTER','UNDO'}

    source_attr: bpy.props.StringProperty(default="temp_color")
    dest_attr:   bpy.props.StringProperty(default="temp_anchors")
    red_thresh:  bpy.props.FloatProperty(default=0.5, min=0.0, max=1.0)
    angle_thresh_deg: bpy.props.FloatProperty(default=45.0, min=0.0, max=180.0)
    include_endpoints: bpy.props.BoolProperty(default=True)

    def execute(self, context):
        mesh_obj = context.object
        if not mesh_obj or mesh_obj.type != 'MESH':
            self.report({'ERROR'}, "Active object must be a Mesh")
            return {'CANCELLED'}

        mesh = mesh_obj.data
        if mesh_obj.mode == 'EDIT':
            bm = bmesh.from_edit_mesh(mesh)
        else:
            bm = bmesh.new()
            bm.from_mesh(mesh)

        src = BlenderMeshAttribute(mesh_obj, self.source_attr)
        src_rgba = src.get_data()

        # 2) Decide which corners count as "on crease" (here: red >= threshold)
        corner_is_crease = src_rgba.sum(axis=1) < 4

        # 3) Map loops -> vertex indices
        L = len(mesh.loops)
        corner_vert_ids = np.empty(L, dtype=np.int32)
        mesh.loops.foreach_get("vertex_index", corner_vert_ids)  # loop i -> vertex loop_vert[i]

        # 4) Reduce to per-vertex mask: any corner on that vertex makes the vertex a crease vert
        n_verts = len(bm.verts)
        crease_verts = np.zeros(n_verts, dtype=bool)
        if corner_is_crease.any():
            crease_vert_indices = np.unique(corner_vert_ids[corner_is_crease])
            crease_verts[crease_vert_indices] = True

        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()

        anchors = set()
        for v in bm.verts:
            if not crease_verts[v.index]:
                continue

            # Grab the actual neighbor BMVert objects instead of indices
            linked_verts = [e.other_vert(v) for e in v.link_edges
                            if crease_verts[e.other_vert(v).index]]
            deg = len(linked_verts)

            if deg != 2:
                if self.include_endpoints and deg > 0:
                    anchors.add(v.index)
                continue

            # angle between two linked edges (no indexing back into bm.verts)
            p = v.co
            u = (linked_verts[0].co - p)
            w = (linked_verts[1].co - p)
            if u.length == 0.0 or w.length == 0.0:
                continue
            u.normalize(); w.normalize()
            angle = math.degrees(math.acos(max(-1.0, min(1.0, u.dot(w)))))
            if  self.angle_thresh_deg < angle < (180 - self.angle_thresh_deg):
                anchors.add(v.index)

        # --- duplicate attr to dest ---
        dst = src.clone("anchored_color")
        dst_rgba = dst.get_data()

        for li, loop in enumerate(mesh.loops):
            if loop.vertex_index in anchors:
                dst_rgba[li] = (0.0, 1.0, 0.0, 1.0)  # green

        dst.set_data(dst_rgba)
        
        dst.try_display()
        mesh.update()

        # clean up temporary bm if we created it
        if mesh_obj.mode != 'EDIT':
            bm.free()

        self.report({'INFO'}, f"Painted {len(anchors)} anchors green into '{self.dest_attr}'")
        return {'FINISHED'}
    
    
import bpy
import numpy as np
from mathutils import kdtree

class SKETCH_REMESHER_OT_generate_topology_from_attribute_anchored(bpy.types.Operator):
    bl_idname = "sketch_remesher.generate_topology_from_attribute_anchored"
    bl_label = "Generate Topology From VC Attribute (Anchored)"
    bl_description = "Build a thin edge graph from a face-corner color attribute, forcing verts at anchors and tracing creases"
    bl_options = {'REGISTER', 'UNDO'}

    # Crease mask (CORNER color)
    mask_color_attr_name: bpy.props.StringProperty(
        name="Mask Color Attribute",
        description="Face-corner color attribute used as the crease mask",
        default="",
    )
    deviation_eps: bpy.props.FloatProperty(
        name="Deviation Epsilon",
        description="Per-channel minimum deviation from white (1.0) in RGB to consider marked",
        default=0.25, min=0.0, max=1.0,
    )

    # Anchors (CORNER color; can be same layer as mask)
    anchor_color_attr_name: bpy.props.StringProperty(
        name="Anchor Color Attribute",
        description="Face-corner color attribute containing anchors (green-dominant)",
        default="",  # if empty, use mask layer
    )
    anchor_green_thresh: bpy.props.FloatProperty(
        name="Anchor Green ≥",
        default=0.5, min=0.0, max=1.0,
        description="Minimum green (normalized 0..1) to treat as anchor"
    )
    anchor_dominance: bpy.props.FloatProperty(
        name="Anchor G Dominance",
        default=0.15, min=0.0, max=1.0,
        description="G - max(R,B) must be ≥ this for a corner to count as a green anchor"
    )
    anchor_mode: bpy.props.EnumProperty(
        name="Anchor Handling",
        items=[
            ('ALL', "Show All Anchors", "Do not cluster; every anchor makes its own node"),
            ('CLUSTER', "Merge Nearby Anchors", "Cluster neighboring anchors into one node"),
        ],
        default='CLUSTER'
    )
    anchor_cluster_radius: bpy.props.FloatProperty(
        name="Anchor Cluster Radius",
        default=0.02, min=0.0,
        description="When Anchor Handling=Merge, anchors within this radius become one node"
    )

    # Tracing / sampling
    step_length: bpy.props.FloatProperty(
        name="Resample Step",
        default=0.05, min=0.0,
        description="If >0, insert intermediate verts every this distance along traced lines"
    )

    output_object_name: bpy.props.StringProperty(
        name="Output Object Name",
        default="AnchoredCreases",
    )

    # ---------------------------- utilities ----------------------------

    def _corner_mask_from_deviation(self, colors, eps):
        """Corners that are sufficiently 'non-white'."""
        rgb = colors[:, :3]
        dev = 1.0 - rgb
        per_channel = (dev > float(eps))
        return (per_channel.sum(axis=1) >= 2) | (dev.sum(axis=1) >= 0.8)

    def _corner_mask_green_anchors(self, colors, gmin, dom):
        """Green-dominant anchor corners."""
        R, G, B = colors[:,0], colors[:,1], colors[:,2]
        return (G >= gmin) & ((G - np.maximum(R, B)) >= dom)

    def _sample_along_polyline(self, pts, targets):
        if len(pts) < 2: return pts
        seg = pts[1:] - pts[:-1]
        seglen = np.linalg.norm(seg, axis=1)
        pref = np.concatenate([[0.0], np.cumsum(seglen)])
        total = float(pref[-1])
        if total <= 0.0: return pts[:1].copy()
        out = []
        i = 0
        for t in targets:
            if t <= 0.0: out.append(pts[0]); continue
            if t >= total: out.append(pts[-1]); continue
            while i+1 < len(pref) and pref[i+1] < t:
                i += 1
            seglen_i = seglen[i]
            if seglen_i <= 0.0:
                out.append(pts[i+1]); continue
            alpha = (t - pref[i]) / seglen_i
            out.append(pts[i] * (1.0 - alpha) + pts[i+1] * alpha)
        return np.asarray(out, dtype=np.float32)

    def _resample_polyline_equal_edges(self, pts, step, mode="round"):
        if len(pts) < 2: return pts
        seg = pts[1:] - pts[:-1]
        seglen = np.linalg.norm(seg, axis=1)
        T = float(seglen.sum())
        if T <= 0.0 or step <= 0.0:
            return np.vstack([pts[0], pts[-1]])
        r = T / float(step)
        if mode == "ceil":   N = max(1, int(np.ceil(r)))
        elif mode == "floor":N = max(1, int(np.floor(r)))
        else:                N = max(1, int(np.round(r)))
        targets = np.linspace(0.0, T, num=(N + 1), endpoint=True, dtype=np.float32)
        return self._sample_along_polyline(pts, targets)

    def _resample_closed_equal_edges(self, pts, step, mode="round"):
        if len(pts) < 3: return pts
        ring = pts if np.allclose(pts[0], pts[-1]) else np.vstack([pts, pts[0]])
        seg = ring[1:] - ring[:-1]
        seglen = np.linalg.norm(seg, axis=1)
        T = float(seglen.sum())
        if T <= 0.0 or step <= 0.0:
            return pts[:-1] if np.allclose(pts[0], pts[-1]) else pts
        r = T / float(step)
        if mode == "ceil":   N = max(3, int(np.ceil(r)))
        elif mode == "floor":N = max(3, int(np.floor(r)))
        else:                N = max(3, int(np.round(r)))
        targets = np.linspace(0.0, T, num=N, endpoint=False, dtype=np.float32)
        return self._sample_along_polyline(ring, targets)

    # ---------------------------- execute ----------------------------

    def execute(self, context):
        try:
            mesh_obj = context.object
            if not mesh_obj or mesh_obj.type != 'MESH':
                self.report({'ERROR'}, "Active object must be a Mesh")
                return {'CANCELLED'}
            mesh = mesh_obj.data

            was_edit = (mesh_obj.mode == 'EDIT')
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')

            if not self.mask_color_attr_name.strip():
                self.report({'ERROR'}, "Provide a mask color attribute name.")
                if was_edit: bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # --- Read CORNER colors for mask/anchors ---
            base_color_attr = BlenderMeshAttribute(mesh_obj, self.mask_color_attr_name)
            if base_color_attr is None:
                self.report({'ERROR'}, f"Attribute '{self.mask_color_attr_name}' not found or not CORNER.")
                if was_edit: bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            anchor_attr_name = self.anchor_color_attr_name.strip() or self.mask_color_attr_name
            anchor_color_attr = BlenderMeshAttribute(mesh_obj, anchor_attr_name)
            if anchor_color_attr is None:
                self.report({'ERROR'}, f"Anchor attribute '{anchor_attr_name}' not found or not CORNER.")
                if was_edit: bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # --- Corner masks ---
            base_fcorn_mask   = sum(base_color_attr.get_data()) < 4
            anchor_fcorn_mask = sum(anchor_color_attr.get_data()) < 4
            
            fcorn_vert_ids = np.empty(len(mesh.loops), dtype=np.int32)
            mesh.loops.foreach_get("vertex_index", fcorn_vert_ids)

            crease_vert_ids = np.unique(fcorn_vert_ids[base_fcorn_mask])
            anchor_vert_ids = np.unique(fcorn_vert_ids[anchor_fcorn_mask])
            
            num_verts = len(mesh.vertices)
            is_vert_crease = np.zeros(num_verts, dtype=bool)
            is_vert_anchor = np.zeros(num_verts, dtype=bool)
            is_vert_crease[crease_vert_ids] = True
            is_vert_anchor[anchor_vert_ids] = True
            
            # is_vert_crease[fcorn_vert_ids[base_fcorn_mask]] = True

            # is_vert_anchor = np.zeros(num_verts, dtype=bool)
            # if anchor_fcorn_mask.any():
            #     is_vert_anchor[fcorn_vert_ids[anchor_fcorn_mask]] = True

            # marked_vertex_indices = np.flatnonzero(is_vert_crease)
            # if marked_vertex_indices.size == 0:
            #     self.report({'WARNING'}, "No marked crease vertices found.")
            #     if was_edit: bpy.ops.object.mode_set(mode='EDIT')
            #     return {'CANCELLED'}

            # --- geometry arrays ---
            vert_coords = np.empty(num_verts * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", vert_coords)
            vert_coords = vert_coords.reshape(num_verts, 3)

            # --- Build crease-only edge list (raw) ---
            nE = len(mesh.edges)
            ebuf = np.empty(nE * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", ebuf)
            edge_vert_pairs = ebuf.reshape(nE, 2)
            crease_edge_mask = is_vert_crease[edge_vert_pairs[:,0]] & is_vert_crease[edge_vert_pairs[:,1]]
            crease_vert_pairs = edge_vert_pairs[crease_edge_mask]
            if crease_vert_pairs.size == 0:
                self.report({'WARNING'}, "No edges fully inside the crease mask.")
                if was_edit: bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # ---------------- Canonical nodes (ALL vs CLUSTER) ----------------
            super_of = np.arange(num_verts, dtype=np.int32)  # default: identity
            node_coords = {}                          # node_id -> 3D coord
            is_anchor_node = {}                       # node_id -> bool
            next_node_id = num_verts                  # supernodes start after vertices
            num_anchors = len(anchor_vert_ids)
            if num_anchors:
                # KD over anchor coords (object-space)
                kd = kdtree.KDTree(num_anchors)
                for i, v in enumerate(anchor_vert_ids):
                    kd.insert(vert_coords[v], i)
                kd.balance()

                # union-find over anchor indices (0..M-1)
                parent = np.arange(num_anchors, dtype=np.int32)
                rank   = np.zeros(num_anchors, dtype=np.int8)

                def _find(x):
                    # path compression
                    while parent[x] != x:
                        parent[x] = parent[parent[x]]
                        x = parent[x]
                    return x

                def _union(a, b):
                    ra, rb = _find(a), _find(b)
                    if ra == rb: return
                    if rank[ra] < rank[rb]:
                        parent[ra] = rb
                    elif rank[ra] > rank[rb]:
                        parent[rb] = ra
                    else:
                        parent[rb] = ra
                        rank[ra] += 1

                # connect all anchor pairs that are within radius (using KD range queries)
                radius = float(self.anchor_cluster_radius)
                for i in range(num_anchors):
                    anchor_vert_coord = vert_coords[anchor_vert_ids[i]]
                    for (_co, j, _dist) in kd.find_range(anchor_vert_coord, radius):
                        if j != i:
                            _union(i, j)

                # build components: root -> list of member anchor_ids
                from collections import defaultdict
                comps = defaultdict(list)
                for i in range(num_anchors):
                    r = _find(i)
                    comps[r].append(anchor_vert_ids[i])

                # assign supernodes
                for members in comps.values():
                    if len(members) == 1:
                        v = members[0]
                        nid = int(super_of[v])             # identity
                        is_anchor_node[nid] = True
                        node_coords[nid] = vert_coords[v]
                    else:
                        nid = next_node_id; next_node_id += 1
                        centroid = vert_coords[members].mean(axis=0)
                        node_coords[nid] = centroid
                        is_anchor_node[nid] = True
                        for v in members:
                            super_of[int(v)] = nid


            # ensure coords for every crease vertex node
            for v in np.flatnonzero(is_vert_crease):
                nid = int(super_of[v])
                if nid not in node_coords:
                    node_coords[nid] = vert_coords[v]
                    is_anchor_node.setdefault(nid, False)

            # ---------------- Build collapsed adjacency on node ids ----------------
            adj = {}
            edge_set = set()
            def add_edge(a, b):
                if a == b: return
                key = (a, b) if a < b else (b, a)
                if key in edge_set: return
                edge_set.add(key)
                adj.setdefault(a, []).append(b)
                adj.setdefault(b, []).append(a)

            for v0, v1 in crease_vert_pairs:
                a = int(super_of[int(v0)])
                b = int(super_of[int(v1)])
                add_edge(a, b)

            if not adj:
                self.report({'WARNING'}, "Collapsed graph is empty after anchoring.")
                if was_edit: bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            degree = {nid: len(nbrs) for nid, nbrs in adj.items()}
            is_special_node = {nid: (is_anchor_node.get(nid, False) or degree.get(nid,0) != 2) for nid in adj.keys()}
            specials = [nid for nid, flag in is_special_node.items() if flag]

            # ---------------- Emit polylines ----------------
            def ek(a,b): return (a,b) if a<b else (b,a)
            visited = set()

            out_vertices = []     # coords
            out_edges = []        # index pairs
            out_edge_set = set()
            node_index = {}       # node_id -> out index

            def get_or_make_node(nid):
                if nid in node_index:
                    return node_index[nid]
                idx = len(out_vertices)
                out_vertices.append(node_coords[nid])
                node_index[nid] = idx
                return idx

            def connect_indices(a_idx, b_idx):
                if a_idx == b_idx: return
                key = (a_idx, b_idx) if a_idx < b_idx else (b_idx, a_idx)
                if key in out_edge_set: return
                out_edge_set.add(key)
                out_edges.append((a_idx, b_idx))

            def resample_open_idseq(id_seq, step):
                pts = np.vstack([node_coords[nid] for nid in id_seq])
                if step <= 0.0 or len(id_seq) < 2:
                    # just connect endpoints directly
                    a_idx = get_or_make_node(id_seq[0])
                    b_idx = get_or_make_node(id_seq[-1])
                    connect_indices(a_idx, b_idx)
                    return
                sampled = self._resample_polyline_equal_edges(pts, step, mode="round")
                start_id = id_seq[0]; end_id = id_seq[-1]
                start_idx = get_or_make_node(start_id)
                end_idx   = get_or_make_node(end_id)
                # interior fresh verts
                last_idx = start_idx
                for p in sampled[1:-1]:
                    curr_idx = len(out_vertices); out_vertices.append(p)
                    connect_indices(last_idx, curr_idx)
                    last_idx = curr_idx
                connect_indices(last_idx, end_idx)

            def resample_closed_idseq(id_seq, step):
                pts = np.vstack([node_coords[nid] for nid in id_seq])
                if step <= 0.0 or len(id_seq) < 3:
                    # reuse first node id as anchor; emit ring through fresh verts
                    start_idx = get_or_make_node(id_seq[0])
                    last_idx = start_idx
                    for nid in id_seq[1:]:
                        curr_idx = len(out_vertices); out_vertices.append(node_coords[nid])
                        connect_indices(last_idx, curr_idx)
                        last_idx = curr_idx
                    connect_indices(last_idx, start_idx)
                    return
                sampled = self._resample_closed_equal_edges(pts, step, mode="round")
                start_idx = get_or_make_node(id_seq[0])
                last_idx = start_idx
                for p in sampled[1:]:
                    curr_idx = len(out_vertices); out_vertices.append(p)
                    connect_indices(last_idx, curr_idx)
                    last_idx = curr_idx
                connect_indices(last_idx, start_idx)

            # 1) chains between specials
            for s in specials:
                for n in adj[s]:
                    ekey = ek(s, n)
                    if ekey in visited:
                        continue
                    seq = [s, n]
                    visited.add(ek(s, n))
                    prev, cur = s, n
                    while True:
                        if is_special_node.get(cur, False) and cur != s:
                            break
                        nbrs = adj.get(cur, [])
                        nxt = nbrs[0] if nbrs and nbrs[0] != prev else (nbrs[1] if len(nbrs) > 1 else None)
                        if nxt is None:
                            break
                        visited.add(ek(cur, nxt))
                        seq.append(nxt)
                        prev, cur = cur, nxt
                    # resample/emit
                    if len(seq) >= 2:
                        resample_open_idseq(seq, self.step_length)

            # 2) pure loops (all deg==2, non-anchors)
            for v in list(adj.keys()):
                if is_special_node.get(v, False):
                    continue
                # find an unum_vertsisited neighbor
                unum_vertsis = [u for u in adj[v] if ek(v, u) not in visited]
                if not unum_vertsis:
                    continue
                seq = [v, unum_vertsis[0]]
                visited.add(ek(v, unum_vertsis[0]))
                prev, cur = v, unum_vertsis[0]
                while True:
                    nbrs = adj.get(cur, [])
                    nxt = nbrs[0] if nbrs and nbrs[0] != prev else (nbrs[1] if len(nbrs) > 1 else None)
                    if nxt is None:
                        break
                    ekey = ek(cur, nxt)
                    if ekey in visited:
                        if nxt == v:
                            seq.append(nxt)
                        break
                    visited.add(ek(cur, nxt))
                    seq.append(nxt)
                    prev, cur = cur, nxt
                # closed ring?
                if len(seq) >= 3 and seq[0] == seq[-1]:
                    seq = seq[:-1]  # drop duplicate end for sampling
                    resample_closed_idseq(seq, self.step_length)

            # --- build output object ---
            if not out_vertices or not out_edges:
                self.report({'WARNING'}, "No topology produced (check thresholds).")
                if was_edit: bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            new_mesh = bpy.data.meshes.new(self.output_object_name)
            new_mesh.from_pydata([tuple(p) for p in out_vertices], out_edges, [])
            new_mesh.update()
            new_obj = bpy.data.objects.new(self.output_object_name, new_mesh)
            try:
                new_obj.matrix_world = mesh_obj.matrix_world.copy()
            except Exception:
                pass
            context.collection.objects.link(new_obj)

            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')

            self.report({'INFO'}, f"Created '{new_obj.name}' with {len(out_vertices)} verts and {len(out_edges)} edges.")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Anchored generation failed: {e}")
            return {'CANCELLED'}


import bpy
import bmesh
import numpy as np

_FOREACH_COMPONENT = {
    'FLOAT_COLOR': 'color',
    'BYTE_COLOR':  'color',
}

def _get_mesh_in_object_mode(context):
    obj = context.object
    if not obj or obj.type != 'MESH':
        raise RuntimeError("Active object must be a Mesh.")
    return obj.data, obj

def _ensure_edit_mode(obj):
    if obj.mode != 'EDIT':
        bpy.ops.object.mode_set(mode='EDIT')

def _restore_mode(obj, prev_mode):
    if obj.mode != prev_mode:
        bpy.ops.object.mode_set(mode=prev_mode)

def _attr_or_none(mesh, name):
    return mesh.attributes.get(name)

def _color_to_mask(flat_colors, test_mode, threshold):
    """
    flat_colors: np array shape (N*4,) from foreach_get('color', ...)
    returns boolean mask length N
    """
    col = flat_colors.reshape(-1, 4)
    if test_mode == 'ANY':
        vals = np.max(col[:, :4], axis=1)
    elif test_mode == 'ALL':
        vals = np.min(col[:, :4], axis=1)
    elif test_mode == 'R':
        vals = col[:, 0]
    elif test_mode == 'G':
        vals = col[:, 1]
    elif test_mode == 'B':
        vals = col[:, 2]
    else:  # 'A'
        vals = col[:, 3]
    return vals > float(threshold)

import bpy
import bmesh
import numpy as np

_FOREACH_COMPONENT = {
    'FLOAT_COLOR': 'color',
    'BYTE_COLOR':  'color',
}

def _active_mesh(context):
    obj = context.object
    if not obj or obj.type != 'MESH':
        return None, None
    return obj.data, obj

def _color_attr_items(self, context):
    mesh, _ = _active_mesh(context)
    items = []
    if mesh:
        for a in mesh.attributes:
            if a.data_type in ('FLOAT_COLOR', 'BYTE_COLOR') and a.domain in ('POINT', 'CORNER'):
                label = f"{a.name}  [{a.domain}/{a.data_type}]"
                items.append((a.name, label, label))
    # Fallback item so the enum never explodes if none exist
    if not items:
        items = [("","<no color attributes found>","Create a POINT or CORNER color attribute first")]
    return items

def _color_to_mask(flat_colors, test_mode, threshold):
    c = flat_colors.reshape(-1, 4)
    if test_mode == 'ANY':
        return c.sum(axis=1) < threshold * 4


class SKETCH_REMESHER_OT_select_verts_from_color(bpy.types.Operator):
    """Select vertices influenced by a color attribute (POINT or CORNER)."""
    bl_idname = "sketch_remesher.select_verts_from_color_attr"
    bl_label = "Select Verts from Color Attribute"
    bl_options = {'REGISTER', 'UNDO'}

    # Dropdown populated from the active mesh
    attr_name: bpy.props.EnumProperty(
        name="Attribute",
        description="Color attribute (POINT/CORNER)",
        items=_color_attr_items
    )

    domain_hint: bpy.props.EnumProperty(
        name="Domain Hint",
        description="Use AUTO unless you know the exact domain",
        items=[
            ('AUTO',   "Auto",   "Detect from attribute"),
            ('POINT',  "Point",  "Vertex/Point domain"),
            ('CORNER', "Corner", "Face-Corner domain"),
        ],
        default='AUTO'
    )
    test_mode: bpy.props.EnumProperty(
        name="Color Test",
        items=[
            ('ANY', "Any channel > T", ""),
            ('ALL', "All channels > T", ""),
            ('R', "Red > T", ""),
            ('G', "Green > T", ""),
            ('B', "Blue > T", ""),
            ('A', "Alpha > T", ""),
        ],
        default='ANY'
    )
    threshold: bpy.props.FloatProperty(name="Threshold", default=1.0, min=0.0, max=1.0)
    inum_vertsert: bpy.props.BoolProperty(name="Inum_vertsert", default=False)
    add_to_selection: bpy.props.BoolProperty(name="Add to Selection", default=False)

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj and obj.type == 'MESH'

    def draw(self, context):
        col = self.layout.column(align=True)
        col.prop(self, "attr_name")
        col.prop(self, "domain_hint")
        col.separator()
        col.prop(self, "test_mode")
        col.prop(self, "threshold")
        row = col.row(align=True)
        row.prop(self, "inum_vertsert")
        row.prop(self, "add_to_selection")

    def inum_vertsoke(self, context, event):
        # If there are items, ensure one is selected so execute() never sees empty
        items = _color_attr_items(self, context)
        if items and items[0][0] and not self.attr_name:
            self.attr_name = items[0][0]
        return context.window_manager.inum_vertsoke_props_dialog(self, width=380)

    def execute(self, context):
        mesh_obj = p.get_mesh(context)
        mesh = mesh_obj.data

        if not self.attr_name:
            self.report({'ERROR'}, "No color attributes found   . Create a POINT or CORNER color attribute first.")
            return {'CANCELLED'}

        color_attr = BlenderMeshAttribute(mesh_obj, self.attr_name, data_type="BYTE_COLOR")
        buf = color_attr.get_data()
        mask = _color_to_mask(buf, self.test_mode, self.threshold)
        if self.inum_vertsert:
            mask = np.logical_not(mask)

        n_loops = len(mesh.loops)
        count = n_loops
        loop_vert_idx = np.empty(n_loops, dtype=np.int32)
        mesh.loops.foreach_get('vertex_index', loop_vert_idx)
        select_set = np.unique(loop_vert_idx[mask])

        # Apply selection in Edit Mode
        prev = mesh_obj.mode
        if mesh_obj.mode != 'EDIT':
            bpy.ops.object.mode_set(mode='EDIT')
        bm = bmesh.from_edit_mesh(mesh)
        bm.verts.ensure_lookup_table()
        if not self.add_to_selection:
            for v in bm.verts:
                v.select = False
        max_idx = len(bm.verts) - 1
        safe = select_set[(select_set >= 0) & (select_set <= max_idx)]
        for i in safe:
            bm.verts[int(i)].select = True
        bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        if mesh_obj.mode != prev:
            bpy.ops.object.mode_set(mode=prev)

        self.report({'INFO'}, f"Selected {len(safe)} vertices from '{self.attr_name}'.")
        return {'FINISHED'}



import bpy
import numpy as np

import bpy
import numpy as np

class SKETCH_REMESHER_OT_corner_color_majority_fill(bpy.types.Operator):
    bl_idname = "sketch_remesher.corner_color_majority_fill"
    bl_label = "Corner Color Majority Fill"
    bl_description = ("For each vertex, if any of its face-corner colors are not white, "
                      "fill all corners with that vertex's most prevalent non-white color.")
    bl_options = {'REGISTER', 'UNDO'}

    color_attr_name: bpy.props.StringProperty(
        name="Corner Color Attribute",
        description="CORNER color attribute to process",
        default="all_crease_color",
    )
    tol: bpy.props.FloatProperty(
        name="White Tolerance",
        description="Corners within this L-infinity distance of pure white are treated as white",
        default=1e-6, min=0.0, max=1.0,
    )

    def execute(self, context):
        try:
            # Resolve mesh & ensure object mode
            mesh_obj = context.object
            if mesh_obj is None or mesh_obj.type != 'MESH':
                self.report({'ERROR'}, "Active object is not a mesh.")
                return {'CANCELLED'}
            mesh = mesh_obj.data

            was_edit = (mesh_obj.mode == 'EDIT')
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')

            # --- Get CORNER color attribute to edit ---
            attr = BlenderMeshAttribute(
                mesh_obj,
                name=self.color_attr_name,
                domain="CORNER",
                data_type="BYTE_COLOR",
                create=False
            )
            if attr is None:
                self.report({'ERROR'}, f"Corner color attribute '{self.color_attr_name}' not found.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            colors = attr.get_data()  # shape: (nL, 4) float32 in [0,1]
            if colors.ndim != 2 or colors.shape[1] != 4:
                self.report({'ERROR'}, "Expected a CORNER color attribute with 4 channels (RGBA).")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            nL = len(mesh.loops)
            if nL == 0:
                self.report({'INFO'}, "Mesh has no face corners.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # --- Derive creased VERTEX IDs from CREASE_ID (EDGE-domain) ---
            edge_crease_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID", create=False)
            if edge_crease_attr is None:
                self.report({'ERROR'}, "CREASE_ID attribute not found.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            edge_crease_ids = edge_crease_attr.get_data()  # shape: (nE,)
            nE = len(mesh.edges)
            if edge_crease_ids is None or len(edge_crease_ids) != nE:
                self.report({'ERROR'}, "Invalid CREASE_ID data (expected EDGE-domain scalar per edge).")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            edge_vert_ids = np.empty(nE * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", edge_vert_ids)
            edge_vert_ids = edge_vert_ids.reshape(-1, 2)

            creased_edge_mask = (edge_crease_ids > -1)
            if not np.any(cresed_edge_mask := creased_edge_mask):
                # nothing to do
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                self.report({'INFO'}, "No creased edges found; nothing to majority-fill.")
                return {'CANCELLED'}

            creased_vert_ids = np.unique(edge_vert_ids[cresed_edge_mask].ravel())
            if creased_vert_ids.size == 0:
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                self.report({'INFO'}, "No creased vertices found.")
                return {'CANCELLED'}

            # --- Build loops→verts and a fast index for loops at each vertex ---
            loop_vert_ids = np.empty(nL, dtype=np.int32)
            mesh.loops.foreach_get("vertex_index", loop_vert_ids)

            order = np.argsort(loop_vert_ids)
            sorted_v = loop_vert_ids[order]

            # boundaries where vertex id changes
            boundaries = np.nonzero(np.concatenate(([True], sorted_v[1:] != sorted_v[:-1], [True])))[0]

            nV = len(mesh.vertices)
            first = np.full(nV, -1, dtype=np.int32)
            last  = np.full(nV, -1, dtype=np.int32)
            for i in range(len(boundaries) - 1):
                s = boundaries[i]
                e = boundaries[i + 1]
                v = int(sorted_v[s])
                first[v] = s
                last[v]  = e

            # --- Majority fill only the creased vertices ---
            verts_changed = 0
            loops_changed = 0

            tol = float(self.tol)
            for v in creased_vert_ids:
                s = first[int(v)]
                if s == -1:
                    continue  # vertex has no corners (isolated)
                e = last[int(v)]
                loop_block = order[s:e]  # loop indices for this vertex

                block_colors = colors[loop_block]  # float32 [0,1], shape (k,4)

                # Identify non-white corners by tolerance (L-inf from white)
                nonwhite_mask = np.max(np.abs(block_colors - 1.0), axis=1) > tol
                if not np.any(nonwhite_mask):
                    continue  # all-white: leave as-is

                # Majority vote among non-white colors (quantize to u8 for stable counting)
                block_colors_u8 = np.clip(np.rint(block_colors[nonwhite_mask] * 255.0), 0, 255).astype(np.uint8)
                uniq, counts = np.unique(block_colors_u8, axis=0, return_counts=True)
                winner_idx = int(np.argmax(counts))
                winner_color = (uniq[winner_idx].astype(np.float32) / 255.0)

                # Assign winner to ALL corners at this vertex
                colors[loop_block] = winner_color
                verts_changed += 1
                loops_changed += len(loop_block)

            # Write back
            attr.set_data(colors)

            mesh.update()
            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')

            self.report({'INFO'}, f"Majority-filled {verts_changed} creased verts ({loops_changed} corners).")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Corner color majority fill failed: {e}")
            # Best-effort restore
            try:
                if mesh_obj and was_edit and mesh_obj.mode != 'EDIT':
                    bpy.ops.object.mode_set(mode='EDIT')
            except Exception:
                pass
            return {'CANCELLED'}




class SKETCH_REMESHER_OT_extract_marked_corners_to_points(bpy.types.Operator):
    bl_idname = "sketch_remesher.extract_marked_corners"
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
                        attr = attr_utils.get_corner_color_layer(mesh, layer_id, create=False)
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
        
        
        
        
        
class SKETCH_REMESHER_OT_build_polyrails_from_edges(bpy.types.Operator):
    bl_idname = "sketch_remesher.build_polyrails_from_edges"
    bl_label = "Build Polyrails"
    bl_description = "Builds a collection of edge rails (polyrails) given a collection of edges."
    
    selected_layer_id: bpy.props.IntProperty(name="Selected Layer", default=-1)

    def execute(self, context):
        try:
            mesh_obj = p.get_mesh(context)
            mesh = mesh_obj.data
            layer_id = int(self.selected_layer_id)

            # 3) Edge-layer ID to isolate the crease subgraph on edges
            edge_crease_id_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID")

            nverts = len(mesh.vertices)
            nedges = len(mesh.edges)
            nloops = len(mesh.loops)

            # Connectivity arrays
            edge_verts_flat = np.empty(nedges * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", edge_verts_flat)
            crease_vert_ids = edge_verts_flat.reshape(-1, 2)  # (E, 2)

            face_corner_ids = np.empty(nloops, dtype=np.int32)
            mesh.loops.foreach_get("vertex_index", face_corner_ids)

            face_corner_edge_ids = np.empty(nloops, dtype=np.int32)
            mesh.loops.foreach_get("edge_index", face_corner_edge_ids)

            # Attribute arrays
            edge_ids = edge_crease_id_attr.get_data()

            # 4) Masks restricting to the selected layer
            edge_ids_layer_mask = (edge_ids == np.int8(layer_id))
            if not np.any(edge_ids_layer_mask):
                # No rails: write -1s and finish
                polyrail_id_attr  = BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_ID", create=True)
                polyrail_seq_attr = BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_SEQ_ID", create=True)
                polyrail_id_attr.set_data(np.full(nedges, -1, dtype=np.int32))
                polyrail_seq_attr.set_data(np.full(nedges, -1, dtype=np.int32))
                self.report({'INFO'}, "No crease edges in this layer.")
                return {'FINISHED'}

            masked_crease_vert_ids_idx = np.nonzero(edge_ids_layer_mask)[0]
            masked_crease_vert_ids     = crease_vert_ids[edge_ids_layer_mask]

            # Degrees per vertex within the crease subgraph
            deg_per_vert = np.bincount(masked_crease_vert_ids.ravel(), minlength=nverts).astype(np.int32)

            # 5) Build vertex adjacency for the subgraph (dict of lists)
            # adj = {}
            # for (a, b), ei in zip(masked_crease_vert_ids, masked_crease_vert_ids_idx):
            #     adj.setdefault(a, []).append((b, ei))
            #     adj.setdefault(b, []).append((a, ei))
            adj = {}
            e2v = {}
            for (a, b), ei in zip(masked_crease_vert_ids, masked_crease_vert_ids_idx):
                adj.setdefault(a, []).append((b, ei))
                adj.setdefault(b, []).append((a, ei))
                e2v[ei] = (a, b)

            # 6) Find connected components over the subgraph (by vertices present in adj)
            visited_v = set()
            components = []
            for v in list(adj.keys()):
                if v in visited_v:
                    continue
                stack = [v]
                comp_v = set()
                comp_e = set()
                visited_v.add(v)
                while stack:
                    u = stack.pop()
                    comp_v.add(u)
                    for w, ei in adj[u]:
                        comp_e.add(ei)
                        if w not in visited_v:
                            visited_v.add(w)
                            stack.append(w)
                components.append((comp_v, comp_e))

            # 7) Prepare outputs
            polyrail_id_arr  = np.full(nedges, -1, dtype=np.int32)
            polyrail_seq_arr = np.full(nedges, -1, dtype=np.int32)

            # Helper: write a whole rail’s sequence into EDGE domain
            def write_edge_sequence_to_edges(edge_order, rail_id):
                for i, e in enumerate(edge_order):
                    polyrail_id_arr[e]  = rail_id
                    polyrail_seq_arr[e] = i

            # 8) Traverse each component to produce an ordered rail (edge sequence)
            next_rail_id = 0
            for comp_v, comp_e in components:
                if not comp_e:
                    continue

                visited_e = np.zeros(nedges, dtype=bool)

                starters = [v for v in comp_v if deg_per_vert[v] != 2]
                for s in starters:
                    for nb, ei in adj[s]:
                        if visited_e[ei]:
                            continue
                        edge_order = []
                        prev = s
                        curr = nb
                        visited_e[ei] = True
                        edge_order.append(ei)
                        while True:
                            if deg_per_vert[curr] != 2:
                                break
                            nbrs = adj[curr]
                            if len(nbrs) == 1:
                                break
                            nb0, e0 = nbrs[0]
                            if len(nbrs) > 1:
                                nb1, e1 = nbrs[1]
                            else:
                                nb1, e1 = -1, -1
                            if nb0 != prev and not visited_e[e0]:
                                nxt_v, nxt_e = nb0, e0
                            elif nb1 != prev and not visited_e[e1]:
                                nxt_v, nxt_e = nb1, e1
                            else:
                                break
                            visited_e[nxt_e] = True
                            edge_order.append(nxt_e)
                            prev, curr = curr, nxt_v
                        write_edge_sequence_to_edges(edge_order, next_rail_id)
                        next_rail_id += 1

                remaining = [ei for ei in comp_e if not visited_e[ei]]
                for seed_e in remaining:
                    if visited_e[seed_e]:
                        continue
                    a, b = e2v[seed_e]
                    for start_v, next_v in ((a, b), (b, a)):
                        if visited_e[seed_e]:
                            break
                        edge_order = []
                        prev = start_v
                        curr = next_v
                        visited_e[seed_e] = True
                        edge_order.append(seed_e)
                        while True:
                            if deg_per_vert[curr] != 2:
                                break
                            nbrs = adj[curr]
                            if len(nbrs) == 1:
                                break
                            nb0, e0 = nbrs[0]
                            if len(nbrs) > 1:
                                nb1, e1 = nbrs[1]
                            else:
                                nb1, e1 = -1, -1
                            if nb0 != prev and not visited_e[e0]:
                                nxt_v, nxt_e = nb0, e0
                            elif nb1 != prev and not visited_e[e1]:
                                nxt_v, nxt_e = nb1, e1
                            else:
                                break
                            visited_e[nxt_e] = True
                            edge_order.append(nxt_e)
                            prev, curr = curr, nxt_v
                        write_edge_sequence_to_edges(edge_order, next_rail_id)
                        next_rail_id += 1

            # 9) Store outputs
            polyrail_id_attr  = BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_ID",  create=True)
            polyrail_seq_attr = BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_SEQ_ID", create=True)
            polyrail_id_attr.set_data(polyrail_id_arr)
            polyrail_seq_attr.set_data(polyrail_seq_arr)

            # (Optional) quick stats
            rails_found = int(np.max(polyrail_id_arr)) + 1 if np.any(polyrail_id_arr >= 0) else 0
            self.report({'INFO'}, f"Polyrails: {rails_found}")

            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Polyrail build failed: {e}")
            return {'CANCELLED'}


import math
import bpy
import bmesh
import numpy as np
from mathutils.kdtree import KDTree

from ..utils.bl_mesh_attribute import BlenderMeshAttribute
from ..utils import props_accessor as p


class SKETCH_REMESHER_OT_merge_parallel_polyrails(bpy.types.Operator):
    bl_idname = "sketch_remesher.merge_parallel_polyrails"
    bl_label = "Merge Parallel Polyrails"
    bl_description = ("Merge sufficiently parallel & nearby polyrails into singular polylines "
                      "(attribute-only; per selected crease layer).")

    selected_layer_id: bpy.props.IntProperty(
        name="Selected Layer", default=-1
    )
    # Heuristics
    angle_thresh_deg: bpy.props.FloatProperty(
        name="Max Angle (deg)",
        description="Rails with smaller angle are considered parallel",
        default=12.0, min=0.0, max=90.0,
    )
    distance_mode: bpy.props.EnumProperty(
        name="Distance Mode",
        items=[
            ('REL', "Relative", "Threshold = distance_rel × median rail edge length"),
            ('ABS', "Absolute", "Threshold = distance_abs (Blender units)"),
        ],
        default='REL'
    )
    distance_rel: bpy.props.FloatProperty(
        name="Max Distance × Median Edge",
        description="Relative max distance between rails (tube heuristic), in multiples of median edge length",
        default=0.75, min=0.0
    )
    distance_abs: bpy.props.FloatProperty(
        name="Max Distance (abs)",
        description="Absolute max distance (Blender units) used when Distance Mode is Absolute",
        default=0.01, min=0.0
    )
    projected_overlap_frac: bpy.props.FloatProperty(
        name="Min Projected Overlap (frac)",
        description="Require at least this fraction of the shorter rail to overlap in projection",
        default=0.10, min=0.0, max=1.0
    )
    require_single_component: bpy.props.BoolProperty(
        name="Require Single Connected Component",
        description=("Only merge rail pairs whose union of edges forms a single vertex-connected component. "
                     "This is slower; disable for speed."),
        default=False
    )
    keep_longer_as_canonical: bpy.props.BoolProperty(
        name="Keep Longer Rail as Canonical",
        description="If merging A+B, assign all edges to the longer rail's ID; otherwise use the smaller numeric ID",
        default=True
    )

    def execute(self, context):
        try:
            mesh_obj = p.get_mesh(context)
            mesh     = mesh_obj.data
            layer_id = int(self.selected_layer_id)

            # --- Isolate layer edges ---
            edge_layer_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID")
            edge_layer_ids  = edge_layer_attr.get_data().astype(np.int8, copy=False)
            edges_mask      = (edge_layer_ids == np.int8(layer_id))

            nedges = len(mesh.edges)
            if not np.any(edges_mask):
                self.report({'INFO'}, "No crease edges in this layer; nothing to merge.")
                return {'FINISHED'}

            polyrail_id_attr  = BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_ID",  create=True)
            polyrail_seq_attr = BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_SEQ_ID", create=True)
            rail_ids  = polyrail_id_attr.get_data().astype(np.int32, copy=True)
            rail_seq  = polyrail_seq_attr.get_data().astype(np.int32, copy=True)

            # --- Topology + geometry arrays ---
            nverts = len(mesh.vertices)
            edge_verts = np.empty(nedges * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", edge_verts)
            edge_verts = edge_verts.reshape(-1, 2)

            co = np.empty(nverts * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)

            # --- Per-rail summaries (FAST) ---
            masked_eids = np.where(edges_mask & (rail_ids >= 0))[0]
            if masked_eids.size == 0:
                self.report({'INFO'}, "No polyrails in this layer; nothing to merge.")
                return {'FINISHED'}

            rid_sorted_idx = np.argsort(rail_ids[masked_eids], kind='stable')
            masked_eids_sorted = masked_eids[rid_sorted_idx]
            rid_sorted = rail_ids[masked_eids_sorted]
            rid_unique, rid_starts = np.unique(rid_sorted, return_index=True)
            rid_ends = np.r_[rid_starts[1:], rid_sorted.size]

            # Preload edge endpoints and vectors for masked edges (sorted)
            ev = edge_verts[masked_eids_sorted]        # (M, 2)
            va = ev[:, 0]; vb = ev[:, 1]
            A = co[va]
            B = co[vb]
            E = B - A
            L = np.linalg.norm(E, axis=1) + 1e-12
            M = (A + B) * 0.5

            R = len(rid_unique)
            if R < 2:
                self.report({'INFO'}, "Fewer than two rails — nothing to merge.")
                return {'FINISHED'}

            # Arrays for per-rail attributes (vectorizable)
            dirs      = np.zeros((R, 3), dtype=np.float32)
            centroids = np.zeros((R, 3), dtype=np.float32)
            lengths   = np.zeros((R,),   dtype=np.float32)
            medlens   = np.zeros((R,),   dtype=np.float32)
            widths    = np.zeros((R,),   dtype=np.float32)
            rid_array = rid_unique.astype(np.int32, copy=False)

            for k, (s, e) in enumerate(zip(rid_starts, rid_ends)):
                Ea = E[s:e]; La = L[s:e]; Ma = M[s:e]; Aa = A[s:e]; Ba = B[s:e]
                # direction: average of normalized edge vectors
                d = (Ea / La[:, None]).mean(axis=0)
                dn = np.linalg.norm(d)
                if dn > 0:
                    d = d / dn
                else:
                    d = np.array([1.0, 0.0, 0.0], dtype=np.float32)
                dirs[k] = d
                # centroid: length-weighted midpoints
                w = La[:, None]
                centroids[k] = (Ma * w).sum(axis=0) / w.sum(axis=0)
                # length & med edge len
                lengths[k] = float(La.sum())
                medlens[k] = float(np.median(La)) if La.size else 0.0
                # width proxy: RMS distance of endpoints to the rail line
                P = np.vstack([Aa, Ba])
                PC = P - centroids[k][None, :]
                proj = (PC @ d)[:, None] * d[None, :]
                ortho = PC - proj
                widths[k] = float(np.sqrt((ortho ** 2).sum(axis=1).mean())) if ortho.size else 0.0

            # layer-wide median edge len fallback
            layer_seg_len = np.linalg.norm(
                co[edge_verts[masked_eids][:, 0]] - co[edge_verts[masked_eids][:, 1]],
                axis=1
            )
            layer_med_len = float(np.median(layer_seg_len)) if layer_seg_len.size else 0.001

            # --- KD-tree on centroids ---
            tree = KDTree(R)
            for i in range(R):
                c = centroids[i]
                tree.insert((float(c[0]), float(c[1]), float(c[2])), i)
            tree.balance()

            # --- Union-Find ---
            parent = {int(rid_array[i]): int(rid_array[i]) for i in range(R)}
            def find(x):
                p = parent
                while p[x] != x:
                    p[x] = p[p[x]]
                    x = p[x]
                return x
            def union(a, b):
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[rb] = ra

            # Precompute numeric gates
            cos_thresh = math.cos(math.radians(self.angle_thresh_deg))
            use_rel = (self.distance_mode == 'REL')
            min_overlap_frac = float(self.projected_overlap_frac)

            # Helper inline funcs
            def point_to_line_dist_vec(p, c, d):
                v = p - c
                return float(np.linalg.norm(v - (np.dot(v, d) * d)))

            def projected_overlap_ok_idx(i, j):
                # project to mean dir
                dmean = dirs[i] + dirs[j]
                n = np.linalg.norm(dmean)
                d = dirs[i] if n < 1e-9 else (dmean / n)
                a0 = float(np.dot(centroids[i], d) - 0.5 * lengths[i])
                a1 = float(np.dot(centroids[i], d) + 0.5 * lengths[i])
                b0 = float(np.dot(centroids[j], d) - 0.5 * lengths[j])
                b1 = float(np.dot(centroids[j], d) + 0.5 * lengths[j])
                left  = max(min(a0, a1), min(b0, b1))
                right = min(max(a0, a1), max(b0, b1))
                return (right - left) > (min_overlap_frac * float(min(lengths[i], lengths[j])))

            def rail_component_check_union(eidx_union):
                # expensive; avoid unless necessary
                vs = edge_verts[eidx_union]
                if vs.size == 0:
                    return False
                adj = {}
                for a, b in vs:
                    adj.setdefault(int(a), []).append(int(b))
                    adj.setdefault(int(b), []).append(int(a))
                start = int(vs[0, 0])
                seen = {start}
                stack = [start]
                while stack:
                    u = stack.pop()
                    for w in adj.get(u, []):
                        if w not in seen:
                            seen.add(w); stack.append(w)
                union_verts = set(vs.ravel().tolist())
                return len(union_verts - seen) == 0

            # Map rail id -> its edge indices (for optional connectivity check)
            # Use slices quickly by building lookup from rid to slice indices
            rid_to_slice = {int(rid): (int(s), int(e)) for rid, s, e in zip(rid_unique, rid_starts, rid_ends)}

            # --- Radius-join via KD-tree ---
            # For each rail i:
            #   radius_i = (rel or abs threshold) + width guard
            #   neighbor indices = tree.find_range(centroid_i, radius_i)
            #   filter by angle (dot >= cos_thresh) and projected overlap, then union
            for i in range(R):
                # distance threshold per-rail
                if use_rel:
                    med_len_i = medlens[i] if medlens[i] > 1e-9 else layer_med_len
                    d_thresh_i = self.distance_rel * med_len_i
                else:
                    d_thresh_i = self.distance_abs
                radius_i = float(d_thresh_i + widths[i])  # padding by width

                ci = centroids[i]
                di = dirs[i]
                li = lengths[i]
                ri = int(rid_array[i])

                # Query neighbors within radius_i
                # Returns list of (co, j, dist)
                neighbors = tree.find_range((float(ci[0]), float(ci[1]), float(ci[2])), radius_i)

                # Iterate neighbors with j > i to avoid duplicates
                for _, j, _ in neighbors:
                    if j <= i:
                        continue

                    # Angle gate via cosine (no acos)
                    dot = float(abs(np.dot(di, dirs[j])))
                    if dot < cos_thresh:
                        continue

                    # Tube distance using centroids to lines (max both ways)
                    d12 = point_to_line_dist_vec(centroids[j], ci, di)
                    d21 = point_to_line_dist_vec(ci, centroids[j], dirs[j])
                    d_tube = max(d12, d21)

                    # Allow slack from widths
                    width_guard = 0.5 * (widths[i] + widths[j])
                    if d_tube > (d_thresh_i + width_guard):
                        continue

                    # Projected overlap check (cheap)
                    if not projected_overlap_ok_idx(i, j):
                        continue

                    # Optional connectivity check (slow)
                    if self.require_single_component:
                        # Build union of edges by concatenating their slices
                        s0, e0 = rid_to_slice[int(rid_array[i])]
                        s1, e1 = rid_to_slice[int(rid_array[j])]
                        union_edges = np.concatenate([
                            masked_eids_sorted[s0:e0],
                            masked_eids_sorted[s1:e1]
                        ]).astype(np.int32, copy=False)
                        if not rail_component_check_union(union_edges):
                            continue

                    union(ri, int(rid_array[j]))

            # --- Groups from union-find ---
            groups = {}
            for i in range(R):
                rid = int(rid_array[i])
                root = find(rid)
                groups.setdefault(root, []).append(rid)

            if all(len(m) == 1 for m in groups.values()):
                self.report({'INFO'}, "No eligible parallel rail pairs to merge under current thresholds.")
                return {'FINISHED'}

            # --- Assign canonical IDs & rewrite polyrail IDs for edges ---
            # Build per-rid total length quickly from arrays
            length_map = {int(rid_array[i]): float(lengths[i]) for i in range(R)}

            canonical_for = {}
            for root, members in groups.items():
                if len(members) == 1:
                    canonical_for[members[0]] = members[0]
                    continue
                if self.keep_longer_as_canonical:
                    rid_can = max(members, key=lambda r: length_map.get(r, 0.0))
                else:
                    rid_can = min(members)
                for m in members:
                    canonical_for[m] = rid_can

            new_rail_ids = rail_ids.copy()
            # Use the slices to reassign edges quickly
            for rid in rid_unique:
                rid_int = int(rid)
                can = canonical_for.get(rid_int, rid_int)
                if can != rid_int:
                    s, e = rid_to_slice[rid_int]
                    new_rail_ids[masked_eids_sorted[s:e]] = can

            # --- Rebuild sequences per resulting rail (in this layer) ---
            new_seq = rail_seq.copy()
            new_seq[edges_mask] = -1

            result_ids = np.unique(new_rail_ids[(new_rail_ids >= 0) & edges_mask])

            # Local helpers capturing closures for speed
            everts = edge_verts
            nverts_local = nverts

            for rid in result_ids:
                eidx = np.where((new_rail_ids == rid) & edges_mask)[0]
                if eidx.size == 0:
                    continue

                sub_vs = everts[eidx]
                deg = np.bincount(sub_vs.ravel(), minlength=nverts_local).astype(np.int32)

                adj = {}
                for ei, (a, b) in zip(eidx, sub_vs):
                    a = int(a); b = int(b); ei = int(ei)
                    adj.setdefault(a, []).append((b, ei))
                    adj.setdefault(b, []).append((a, ei))

                visited_e = set()

                def write_path(edge_order):
                    for i_seq, e in enumerate(edge_order):
                        new_seq[e] = i_seq

                # Start at endpoints first (deg != 2)
                starters = [int(v) for v in np.unique(sub_vs) if deg[int(v)] != 2]
                for s in starters:
                    for (nb, ei) in adj.get(s, []):
                        if ei in visited_e:
                            continue
                        path = [ei]; visited_e.add(ei)
                        prev, curr = s, nb
                        while True:
                            nbrs = adj.get(curr, [])
                            nxt = None
                            for (w, e2) in nbrs:
                                if w != prev and e2 not in visited_e:
                                    nxt = (w, e2); break
                            if nxt is None:
                                break
                            visited_e.add(nxt[1])
                            path.append(nxt[1])
                            prev, curr = curr, nxt[0]
                        write_path(path)

                # Cover remaining edges (cycles etc.)
                for seed in eidx:
                    if seed in visited_e:
                        continue
                    a, b = everts[seed]
                    a = int(a); b = int(b); seed = int(seed)
                    for start_v, next_v in ((a, b), (b, a)):
                        if seed in visited_e:
                            break
                        path = [seed]; visited_e.add(seed)
                        prev, curr = start_v, next_v
                        while True:
                            nbrs = adj.get(curr, [])
                            nxt = None
                            for (w, e2) in nbrs:
                                if w != prev and e2 not in visited_e:
                                    nxt = (w, e2); break
                            if nxt is None:
                                break
                            visited_e.add(nxt[1])
                            path.append(nxt[1])
                            prev, curr = curr, nxt[0]
                        write_path(path)

            # --- Write back ---
            polyrail_id_attr.set_data(new_rail_ids.astype(np.int32, copy=False))
            polyrail_seq_attr.set_data(new_seq.astype(np.int32, copy=False))

            if mesh_obj.mode == 'EDIT':
                bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
            else:
                mesh.update()

            before = len(rid_unique)
            after  = len(np.unique(new_rail_ids[(new_rail_ids >= 0) & edges_mask]))
            self.report({'INFO'}, f"Merged rails (layer {layer_id}): {before} → {after}")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Merge parallel rails failed: {e}")
            return {'CANCELLED'}
        
        
import math
import bpy
import bmesh
import numpy as np
from mathutils.kdtree import KDTree

from ..utils.bl_mesh_attribute import BlenderMeshAttribute
from ..utils import props_accessor as p


class SKETCH_REMESHER_OT_cluster_edges_to_rails(bpy.types.Operator):
    bl_idname = "sketch_remesher.cluster_edges_to_rails"
    bl_label = "Cluster Edges → Rails (No Graph)"
    bl_description = ("Cluster crease edges into rails by direction + perpendicular distance + optional along-gap. "
                      "Writes POLYRAIL_ID and POLYRAIL_SEQ_ID.")
    bl_options = {'REGISTER', 'UNDO'}

    selected_layer_id: bpy.props.IntProperty(name="Selected Layer", default=-1)

    # Direction similarity (degrees)
    angle_thresh_deg: bpy.props.FloatProperty(
        name="Max Angle (deg)",
        description="Edges with smaller angle are considered parallel",
        default=12.0, min=0.0, max=90.0,
    )

    # Perpendicular distance threshold
    distance_mode: bpy.props.EnumProperty(
        name="Distance Mode",
        items=[
            ('REL', "Relative", "perp_thresh = perp_rel × median edge length (layer)"),
            ('ABS', "Absolute", "perp_thresh = perp_abs (Blender units)"),
        ],
        default='REL'
    )
    perp_rel: bpy.props.FloatProperty(
        name="Perp × Median Edge",
        default=0.75, min=0.0
    )
    perp_abs: bpy.props.FloatProperty(
        name="Perp (abs units)",
        default=0.01, min=0.0
    )

    # Along-axis gap guard (optional)
    use_gap_guard: bpy.props.BoolProperty(
        name="Limit Along-axis Gap",
        description="Only merge edges whose projected midpoints are within this gap",
        default=True
    )
    gap_mode: bpy.props.EnumProperty(
        name="Gap Mode",
        items=[
            ('REL', "Relative", "gap = gap_rel × median edge length (layer)"),
            ('ABS', "Absolute", "gap = gap_abs (Blender units)"),
        ],
        default='REL'
    )
    gap_rel: bpy.props.FloatProperty(
        name="Gap × Median Edge",
        default=3.0, min=0.0
    )
    gap_abs: bpy.props.FloatProperty(
        name="Gap (abs units)",
        default=0.05, min=0.0
    )

    # Minimum cluster size to keep (tiny clusters can be noise)
    min_cluster_edges: bpy.props.IntProperty(
        name="Min Edges per Rail",
        default=2, min=1, max=1_000_000
    )

    def execute(self, context):
        try:
            mesh_obj = p.get_mesh(context)
            if not mesh_obj or mesh_obj.type != 'MESH':
                self.report({'ERROR'}, "No mesh selected.")
                return {'CANCELLED'}
            mesh = mesh_obj.data
            layer_id = int(self.selected_layer_id)

            was_edit = (mesh_obj.mode == 'EDIT')
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')

            # -------- Gather topology & geometry --------
            nedges = len(mesh.edges)
            nverts = len(mesh.vertices)
            if nedges == 0:
                self.report({'INFO'}, "Mesh has no edges.")
                if was_edit: bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            edge_verts = np.empty(nedges * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", edge_verts)
            edge_verts = edge_verts.reshape(-1, 2)

            co = np.empty(nverts * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)

            # -------- Mask to selected crease layer --------
            if layer_id >= 0:
                manager = get_manager(mesh_obj)
                crease_edge_attr = manager.get(mesh, "CREASE_ID", layer_index=layer_id)
                crease_ids = crease_edge_attr.get_data().astype(np.int8, copy=False)
                edges_mask = (crease_ids == np.int8(layer_id))
            else:
                raise NotImplementedError("Edge clustering not implemented for no provided layer_id.")

            sel_edges = np.where(edges_mask)[0]
            if sel_edges.size == 0:
                # Write empty attributes to clear stale data
                BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_ID", create=True).set_data(
                    np.full(nedges, -1, dtype=np.int32))
                BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_SEQ_ID", create=True).set_data(
                    np.full(nedges, -1, dtype=np.int32))
                self.report({'INFO'}, "No edges in the selected layer.")
                if was_edit: bpy.ops.object.mode_set(mode='EDIT')
                return {'FINISHED'}

            # Edge vectors, lengths, midpoints for selected edges
            va = edge_verts[sel_edges, 0]
            vb = edge_verts[sel_edges, 1]
            A = co[va]; B = co[vb]
            V = B - A
            L = np.linalg.norm(V, axis=1) + 1e-12
            D = (V / L[:, None]).astype(np.float32)      # directions
            M = ((A + B) * 0.5).astype(np.float32)       # midpoints

            # Layer median edge length (for REL thresholds)
            layer_med_edge = float(np.median(L)) if L.size else 0.001

            if self.distance_mode == 'REL':
                perp_thresh = float(self.perp_rel * layer_med_edge)
            else:
                perp_thresh = float(self.perp_abs)

            if self.gap_mode == 'REL':
                gap_thresh = float(self.gap_rel * layer_med_edge)
            else:
                gap_thresh = float(self.gap_abs)

            # KD-tree on midpoints
            N = sel_edges.size
            tree = KDTree(N)
            for i in range(N):
                c = M[i]
                tree.insert((float(c[0]), float(c[1]), float(c[2])), i)
            tree.balance()

            # Union-Find over *selected-edge indices* (0..N-1)
            parent = list(range(N))
            def find(i):
                while parent[i] != i:
                    parent[i] = parent[parent[i]]
                    i = parent[i]
                return i
            def union(i, j):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri

            cos_thresh = math.cos(math.radians(self.angle_thresh_deg))

            # Neighborhood union based on direction + perpendicular distance (+ gap)
            # Radius: use perp_thresh plus a small buffer
            query_r = max(perp_thresh, 1e-9) * 1.25

            for i in range(N):
                mi = M[i]; di = D[i]
                # neighbors returns (co, j, dist)
                for _, j, _ in tree.find_range((float(mi[0]), float(mi[1]), float(mi[2])), query_r):
                    if j <= i:  # avoid duplicates
                        continue
                    # direction gate
                    if abs(float(np.dot(di, D[j]))) < cos_thresh:
                        continue
                    # perpendicular distance of Mj to line(mi, di) and Mi to line(mj, dj)
                    v = M[j] - mi
                    d_perp_ij = np.linalg.norm(v - (float(np.dot(v, di)) * di))
                    if d_perp_ij > perp_thresh:
                        continue
                    if self.use_gap_guard:
                        # along-axis separation in *either* rail direction must be reasonable
                        t = abs(float(np.dot(v, di)))
                        if t > gap_thresh:
                            continue
                    union(i, j)

            # Build clusters: root → list of selected-edge indices
            clusters = {}
            for i in range(N):
                r = find(i)
                clusters.setdefault(r, []).append(i)

            # Prune tiny clusters (optional)
            clusters = {r: idxs for r, idxs in clusters.items() if len(idxs) >= self.min_cluster_edges}

            # Assign POLYRAIL_ID on the full EDGE domain
            polyrail_id = np.full(nedges, -1, dtype=np.int32)
            # Stable rail IDs 0..K-1 in creation order
            rail_id = 0
            rail_dir = {}  # rail_id -> mean dir (for ordering)
            rail_cent = {}
            for r, idxs in clusters.items():
                eids = sel_edges[np.array(idxs, dtype=np.int32)]
                polyrail_id[eids] = rail_id
                # cluster direction & centroid (for ordering)
                d_mean = D[idxs].mean(axis=0)
                n = np.linalg.norm(d_mean)
                if n > 0: d_mean /= n
                rail_dir[rail_id] = d_mean.astype(np.float32)
                rail_cent[rail_id] = M[idxs].mean(axis=0).astype(np.float32)
                rail_id += 1

            # Assign POLYRAIL_SEQ_ID by sorting edges along rail direction projection
            polyrail_seq = np.full(nedges, -1, dtype=np.int32)
            for rid in range(rail_id):
                eids = np.where(polyrail_id == rid)[0]
                if eids.size == 0:
                    continue
                # order by projection of edge midpoint onto rail direction
                d = rail_dir[rid]
                c = rail_cent[rid]
                mids = ((co[edge_verts[eids, 0]] + co[edge_verts[eids, 1]]) * 0.5).astype(np.float32)
                t = (mids - c).dot(d)  # (E_cluster,)
                order = np.argsort(t, kind='stable')
                polyrail_seq[eids[order]] = np.arange(eids.size, dtype=np.int32)

            # Write attributes
            BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_ID", create=True).set_data(polyrail_id)
            BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_SEQ_ID", create=True).set_data(polyrail_seq)

            if was_edit:
                bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
            else:
                mesh.update()

            self.report({'INFO'}, f"Rails: {rail_id} (from {N} edges in layer).")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Edge clustering failed: {e}")
            return {'CANCELLED'}
        
        
        
        
class SKETCH_REMESHER_OT_collapse_thick_creases(bpy.types.Operator):
    bl_idname = "sketch_remesher.collapse_thick_creases"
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


class SKETCH_REMESHER_OT_set_merge_to_edge_brush(bpy.types.Operator):
    bl_idname = "sketch_remesher.set_merge_to_edge_brush"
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



class SKETCH_REMESHER_OT_apply_merge_to_edge_paint(bpy.types.Operator):
    bl_idname = "sketch_remesher.apply_merge_to_edge_paint"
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
            op = bpy.ops.sketch_remesher.generate_topology_from_attribute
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


class SKETCH_REMESHER_OT_merge_painted_to_edge_inplace(bpy.types.Operator):
    bl_idname = "sketch_remesher.merge_painted_to_edge_inplace"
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
                layer_id = SKETCH_REMESHER_OT_collapse_thick_creases._parse_layer_id_from_attr_name(attr_name)
                attr_utils.set_corner_layer_color(mesh, layer_id, data=collapsed.ravel(), edit=False)
                attr_utils.display_chosen_layer(mesh, layer_id)
            except Exception:
                pass

            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')

            self.report({'INFO'}, "Painted region merged to single edge in-place.")
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Merge failed: {e}")
            return {'CANCELLED'}
        
        
        
# ---------- helpers ----------
def _mesh_from_context(context):
    obj = context.object
    if not obj or obj.type != 'MESH' or obj.mode != 'EDIT':
        return None, None
    # sync selection/attributes from Edit Mode into Mesh datablock
    try:
        obj.update_from_editmode()
    except Exception:
        pass
    return obj, obj.data  # return Mesh, not BMesh

def _first_selected_indices_mesh(me):
    v_idx = next((i for i,v in enumerate(me.vertices) if v.select), None)
    e_idx = next((i for i,e in enumerate(me.edges) if e.select), None)
    f_idx = next((i for i,p in enumerate(me.polygons) if p.select), None)
    return v_idx, e_idx, f_idx

def _fmt_value(data_item):
    for attr_name in ("value", "vector", "color", "byte_color", "quaternion", "float"):
        if hasattr(data_item, attr_name):
            v = getattr(data_item, attr_name)
            try:
                return "[" + ", ".join(f"{x:.6g}" for x in v) + "]"
            except TypeError:
                return f"{v:.6g}" if isinstance(v, (float, int)) else str(v)
    return str(data_item)

def _inspect_attributes(context, obj, me, selected_attr="ALL"):
    v_idx, e_idx, f_idx = _first_selected_indices_mesh(me)

    lines = []
    lines.append("Attribute Inspector (Edit Mode)")
    lines.append(f"Object: {obj.name}")
    lines.append(f"Selected: vert={v_idx}  edge={e_idx}  face={f_idx}")
    lines.append("")

    # collect all attribute names (mesh + color attributes)
    names = {a.name for a in me.attributes}
    col_attrs = getattr(me, "color_attributes", None)
    if col_attrs:
        names |= {a.name for a in col_attrs}

    if not names:
        lines.append("(no attributes on this mesh)")
        return "\n".join(lines)

    if selected_attr != "ALL" and selected_attr in names:
        names = {selected_attr}

    # Precompute a loop->polygon map so we can print face indices for corners
    n_loops = len(me.loops)
    loop_to_poly = [-1] * n_loops
    for poly in me.polygons:
        start = poly.loop_start
        end = start + poly.loop_total
        for li in range(start, end):
            loop_to_poly[li] = poly.index

    # For vertex-selected CORNER display, gather all loop indices using that vertex
    loops_for_vertex = None
    if v_idx is not None:
        loops_for_vertex = [i for i, l in enumerate(me.loops) if l.vertex_index == v_idx]

    for name in sorted(names):
        a = BlenderMeshAttribute(me, name, create=False)
        if a is None:
            continue

        try:
            # POINT (per-vertex)
            if a.domain == 'POINT' and v_idx is not None:
                vals = a.get_data()
                lines.append(f"[POINT]  {name} ({a.data_type}) v{v_idx} = {_fmt_value(vals[v_idx])}")

            # EDGE (per-edge)
            elif a.domain == 'EDGE' and e_idx is not None:
                vals = a.get_data()
                lines.append(f"[EDGE]   {name} ({a.data_type}) e{e_idx} = {_fmt_value(vals[e_idx])}")

            # FACE (per-polygon)
            elif a.domain == 'FACE' and f_idx is not None:
                vals = a.get_data()
                lines.append(f"[FACE]   {name} ({a.data_type}) f{f_idx} = {_fmt_value(vals[f_idx])}")

            # CORNER (per-loop / face-corner)
            elif a.domain == 'CORNER':
                vals = a.get_data()

                if v_idx is not None and loops_for_vertex:
                    lines.append(f"[CORNER] {name} ({a.data_type}) for vertex v{v_idx}:")
                    for li in loops_for_vertex:
                        lines.append(f"    loop {li:>6} (face {loop_to_poly[li]}): {_fmt_value(vals[li])}")

                elif f_idx is not None:
                    poly = me.polygons[f_idx]
                    lines.append(f"[CORNER] {name} ({a.data_type}) f{f_idx} loops:")
                    for corner_i, li in enumerate(range(poly.loop_start, poly.loop_start + poly.loop_total)):
                        v_of_loop = me.loops[li].vertex_index
                        lines.append(f"    loop {li:>6} (corner {corner_i} → v{v_of_loop}): {_fmt_value(vals[li])}")

                else:
                    lines.append(f"[CORNER] {name}: select a vertex or a face to view loop values.")

        except Exception as e:
            lines.append(f"[{getattr(a, 'domain', '?')}] {name} ERROR: {e}")

    return "\n".join(lines)


# ---------- Operator ----------
class SKETCH_REMESHER_OT_attr_inspector_refresh(bpy.types.Operator):
    """Refresh the Attribute Inspector output"""
    bl_idname = "sketch_remesher.attr_inspector_refresh"
    bl_label = "Refresh"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        # use your modular PG; adjust accessor if named differently
        props = getattr(context.window_manager, "inspector", None) or context.window_manager
        name_enabled = "enabled" if hasattr(props, "enabled") else "ari_enabled"
        name_report  = "report"  if hasattr(props, "report")  else "ari_report"
        name_attr    = "attr_name" if hasattr(props, "attr_name") else "ari_attr_name"

        if not getattr(props, name_enabled, True):
            setattr(props, name_report, "Inspector disabled.")
            return {'CANCELLED'}

        obj, me = _mesh_from_context(context)
        if obj is None:
            setattr(props, name_report, "Switch to Edit Mode on a Mesh.")
            return {'CANCELLED'}

        selected_attr = getattr(props, name_attr, "ALL")
        report = _inspect_attributes(context, obj, me, selected_attr)
        setattr(props, name_report, report)
        return {'FINISHED'}
    
    
    
class SKETCH_REMESHER_OT_show_polyrails(bpy.types.Operator):
    bl_idname = "sketch_remesher.show_polyrails"
    bl_label = "Show Polyrails"
    bl_description = "Paint a CORNER color attribute where each polyrail is shown in a different color"
    bl_options = {'REGISTER', 'UNDO'}

    selected_layer_id: bpy.props.IntProperty(name="Selected Layer", default=-1)
    color_seed: bpy.props.IntProperty(name="Color Seed", default=0, min=0, max=10_000)
    attr_name: bpy.props.StringProperty(name="Attribute Name", default="polyrail_color")
    debug_mode: bpy.props.BoolProperty(
        name="Debug (scalar id)", description="Paint normalized POLYRAIL_ID as greyscale", default=False
    )

    def execute(self, context):
        try:
            self.debug_mode = True
            mesh_obj = p.get_mesh(context)
            if not mesh_obj or mesh_obj.type != 'MESH':
                self.report({'ERROR'}, "No mesh selected.")
                return {'CANCELLED'}
            mesh = mesh_obj.data

            was_edit = (mesh_obj.mode == 'EDIT')
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')

            layer_id = int(self.selected_layer_id)

            # --- Read EDGE attributes ---
            rail_attr = BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_ID", create=True)
            rail_ids_edge = rail_attr.get_data().astype(np.int32, copy=False)  # (E,)

            crease_edge_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID", layer_index=max(layer_id, 0)).cast(to_domain="EDGE") \
                               if layer_id >= 0 else None
            if crease_edge_attr is not None:
                crease_edge_ids = crease_edge_attr.get_data().astype(np.int8, copy=False)
                edges_in_layer = (crease_edge_ids == np.int8(layer_id))
            else:
                # Show all rails if layer_id < 0
                edges_in_layer = (rail_ids_edge >= 0)

            nedges = len(mesh.edges)
            nloops = len(mesh.loops)
            if nedges == 0 or nloops == 0:
                self.report({'WARNING'}, "Mesh has no edges/loops.")
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
                return {'CANCELLED'}

            # Loops → EDGE mapping
            loop_edge_idx = np.empty(nloops, dtype=np.int32)
            mesh.loops.foreach_get("edge_index", loop_edge_idx)

            valid_edge_mask = edges_in_layer & (rail_ids_edge >= 0)
            num_valid_edges = int(np.count_nonzero(valid_edge_mask))

            if num_valid_edges == 0:
                out = np.ones((nloops, 4), dtype=np.float32)
                BlenderMeshAttribute(mesh_obj, name=self.attr_name, domain="CORNER",
                                     data_type="FLOAT_COLOR", create=True).set_data(out)
                self._activate_color_attr(context, mesh, self.attr_name, was_edit)
                self.report({'INFO'}, "No polyrails to show for current selection.")
                return {'FINISHED'}

            # Compress rail ids in the (layer) subset → palette indices 0..K-1
            rail_ids_layer = rail_ids_edge.copy()
            rail_ids_layer[~valid_edge_mask] = -1
            unique_rails = np.unique(rail_ids_layer[rail_ids_layer >= 0])
            K = int(unique_rails.size)

            # ——— SAFETY: if K is unexpectedly huge, warn (builder likely wrong) ———
            if K > max(1_000_000, nedges):  # pathological
                self.report({'ERROR'}, f"Unexpected rail count (K={K}). Builder IDs look wrong.")
                return {'CANCELLED'}

            # Fast mapping using searchsorted (unique_rails is sorted)
            # For all edges, compute palette or -1
            edge_to_palette = np.full(nedges, -1, dtype=np.int32)
            if K > 0:
                # Only map edges that are valid
                rid_valid = rail_ids_edge[valid_edge_mask]
                # Find positions in unique_rails
                pos = np.searchsorted(unique_rails, rid_valid)
                # Mask out non-matches (safety, though they should all match)
                matches = (pos < K) & (unique_rails[pos] == rid_valid)
                pal = np.full(rid_valid.shape, -1, dtype=np.int32)
                pal[matches] = pos[matches].astype(np.int32)
                edge_to_palette[valid_edge_mask] = pal

            # Loop palette indices via their edge
            loop_palette_idx = edge_to_palette[loop_edge_idx]

            # Sanity: check bounds
            if K > 0:
                bad = (loop_palette_idx >= K)
                if np.any(bad):
                    bad_count = int(np.count_nonzero(bad))
                    self.report({'ERROR'}, f"Palette index out of bounds for {bad_count} loops. Abort.")
                    return {'CANCELLED'}

            # Build output CORNER colors
            corner_colors = np.ones((nloops, 4), dtype=np.float32)

            if self.debug_mode:
                # Greyscale by normalized rail id (compressed palette index / K-1)
                if K > 1:
                    g = np.zeros(nloops, dtype=np.float32)
                    mask_loops = (loop_palette_idx >= 0)
                    g[mask_loops] = loop_palette_idx[mask_loops] / float(K - 1)
                    corner_colors[:, 0] = g
                    corner_colors[:, 1] = g
                    corner_colors[:, 2] = g
                else:
                    # single rail → white
                    pass
            else:
                colors = self._make_palette_rgba(K, seed=self.color_seed) if K > 0 else np.ones((0, 4), np.float32)
                mask_loops = (loop_palette_idx >= 0)
                if mask_loops.any():
                    corner_colors[mask_loops] = colors[loop_palette_idx[mask_loops]]

            # Write attribute
            BlenderMeshAttribute(mesh_obj, name=self.attr_name, domain="CORNER",
                                 data_type="FLOAT_COLOR", create=True).set_data(corner_colors)

            # Activate for display
            self._activate_color_attr(context, mesh, self.attr_name, was_edit)

            # Quick stats (useful to spot “noise” causes)
            rail_min = int(unique_rails.min()) if K > 0 else -1
            rail_max = int(unique_rails.max()) if K > 0 else -1
            self.report({'INFO'},
                        f"Rails shown: {K}, edges in layer: {num_valid_edges}, rail_id range: [{rail_min}, {rail_max}]")

            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Show Polyrails failed: {e}")
            return {'CANCELLED'}

    # ------- helpers (unchanged) -------
    @staticmethod
    def _make_palette_rgba(K: int, seed: int = 0) -> np.ndarray:
        if K <= 0:
            return np.ones((0, 4), dtype=np.float32)
        rng = np.random.default_rng(int(seed))
        phi = (1.0 + 5 ** 0.5) / 2.0
        h = (np.arange(K, dtype=np.float32) * (1.0 / phi)) % 1.0
        h = (h + (rng.random(K, dtype=np.float32) - 0.5) * 0.03) % 1.0
        s = np.full(K, 0.75, dtype=np.float32)
        v = np.full(K, 0.95, dtype=np.float32)
        rgb = SKETCH_REMESHER_OT_show_polyrails._hsv_to_rgb(h, s, v)
        rgba = np.concatenate([rgb, np.ones((K, 1), dtype=np.float32)], axis=1)
        return rgba

    @staticmethod
    def _hsv_to_rgb(h, s, v):
        h = np.asarray(h, dtype=np.float32)
        s = np.asarray(s, dtype=np.float32)
        v = np.asarray(v, dtype=np.float32)
        i = np.floor(h * 6.0).astype(np.int32)
        f = h * 6.0 - i
        p = v * (1.0 - s)
        q = v * (1.0 - f * s)
        t = v * (1.0 - (1.0 - f) * s)
        i_mod = i % 6
        out = np.empty((h.shape[0], 3), dtype=np.float32)
        idx = (i_mod == 0); out[idx] = np.stack([v[idx], t[idx], p[idx]], axis=1)
        idx = (i_mod == 1); out[idx] = np.stack([q[idx], v[idx], p[idx]], axis=1)
        idx = (i_mod == 2); out[idx] = np.stack([p[idx], v[idx], t[idx]], axis=1)
        idx = (i_mod == 3); out[idx] = np.stack([p[idx], q[idx], v[idx]], axis=1)
        idx = (i_mod == 4); out[idx] = np.stack([t[idx], p[idx], v[idx]], axis=1)
        idx = (i_mod == 5); out[idx] = np.stack([v[idx], p[idx], q[idx]], axis=1)
        return out

    @staticmethod
    def _activate_color_attr(context, mesh, name: str, was_edit: bool):
        color_attributes = getattr(mesh, "color_attributes", None)
        if color_attributes is not None:
            disp_attr = color_attributes.get(name)
            if disp_attr is not None:
                color_attributes.active_color = disp_attr
        else:
            attr = mesh.attributes.get(name)
            if attr is not None:
                mesh.attributes.active_color = attr
        try:
            area = next((a for a in bpy.context.screen.areas if a.type == 'VIEW_3D'), None)
            if area:
                for space in area.spaces:
                    if space.type == 'VIEW_3D':
                        space.shading.type = 'SOLID'
                        space.shading.color_type = 'VERTEX'
                        break
        except Exception:
            pass
        mesh.update()
        if was_edit:
            bpy.ops.object.mode_set(mode='EDIT')

