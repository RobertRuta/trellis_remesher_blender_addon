import bpy
import numpy as np

from ...utils import props_accessor as p
from ...utils.bl_mesh_attribute import BlenderMeshAttribute
from ...utils import mesh_attr_utils as attr_util
from ..utils import build_vertex_neighbours, get_neighbours



def _build_adjacency_and_lookup(mesh):
    nE = len(mesh.edges)
    edge_verts = np.empty(nE * 2, dtype=np.int32)
    mesh.edges.foreach_get('vertices', edge_verts)
    edge_verts = edge_verts.reshape(-1, 2)

    from collections import defaultdict
    adj = defaultdict(list)
    edge_lookup = {}
    for eid, (v0, v1) in enumerate(edge_verts):
        v0 = int(v0); v1 = int(v1)
        adj[v0].append(v1)
        adj[v1].append(v0)
        edge_lookup[frozenset((v0, v1))] = int(eid)
    return adj, edge_lookup, edge_verts


def _walk_straight_line(adj, edge_lookup, verts_xyz, allowed_vert_mask, e_crease_ids, layer_id,
                        start_v, initial_dir, cos_threshold=0.9, target_v=None, stop_at_existing=True):
    visited = {int(start_v)}
    current = int(start_v)
    prev_dir = np.asarray(initial_dir, dtype=np.float32)
    if np.linalg.norm(prev_dir) == 0.0:
        return False, []
    prev_dir = prev_dir / np.linalg.norm(prev_dir)
    path_eids = []
    # Guard against runaway
    max_steps = 100000
    steps = 0
    while steps < max_steps:
        steps += 1
        candidates = [nb for nb in adj[current] if allowed_vert_mask[int(nb)] and int(nb) not in visited]
        if not candidates:
            break
        cand_ids = np.asarray(candidates, dtype=np.int32)
        vecs = verts_xyz[cand_ids] - verts_xyz[current]
        norms = np.linalg.norm(vecs, axis=1)
        valid = norms > 1e-9
        if not np.any(valid):
            break
        vecs = vecs[valid] / norms[valid, None]
        cand_ids = cand_ids[valid]
        cos = vecs @ prev_dir
        k = int(np.argmax(cos))
        if float(cos[k]) < float(cos_threshold):
            break
        nxt = int(cand_ids[k])
        eid = edge_lookup.get(frozenset((current, nxt)))
        if eid is None:
            break
        if stop_at_existing and e_crease_ids[eid] >= 0 and e_crease_ids[eid] <= layer_id:
            # Intersected with existing crease
            break
        path_eids.append(int(eid))
        visited.add(nxt)
        if target_v is not None and int(nxt) == int(target_v):
            return True, path_eids
        prev_dir = vecs[k]
        current = nxt
    # If no explicit target, consider success if we drew anything
    return (target_v is None and len(path_eids) > 0), path_eids


class SKETCH_REMESHER_OT_Init_Crease_Painter(bpy.types.Operator):
    bl_idname = "crease_painter.init"
    bl_label = "Toggle Painter"
    bl_description = "Toggle vertex paint mode and initialise painter settings"


    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = rprops.mesh
            if mesh_obj is None or getattr(mesh_obj, "type", None) != 'MESH':
                self.report({'WARNING'}, "No mesh loaded.")
                return {'CANCELLED'}

            # Ensure the mesh object is active
            try:
                if context.view_layer.objects.active is not mesh_obj:
                    context.view_layer.objects.active = mesh_obj
            except Exception:
                pass

            # Initialise painter visibility toggles if needed
            if not hasattr(rprops, "crease_brushes_enabled"):
                setattr(rprops, "crease_brushes_enabled", True)
            if not hasattr(rprops, "anchor_brushes_enabled"):
                setattr(rprops, "anchor_brushes_enabled", True)

            # Toggle painter mode
            rprops.is_painter_mode = not bool(rprops.is_painter_mode)

            # The mode switch is handled by the property's update callback
            state = "ON" if rprops.is_painter_mode else "OFF"
            self.report({'INFO'}, f"Painter mode {state}")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Failed to toggle painter: {e}")
            return {'CANCELLED'}



class SketchRemesherPainterBrushBase(bpy.types.Operator):
    """Base class for painter brush operators"""
    bl_idname = "crease_painter.brush_base"
    bl_label = "Override me"
    bl_description = "Override me"
    
    brush: str = "base" # To be overridden by subclasses
    target = "base"
    color = (0.0, 0.0, 0.0, 1.0)
    strength = 1


    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = rprops.mesh

            # Get brush-specific configuration
            config = {
                'target': self.target,
                'color': self.color,
                'strength': self.strength
                }

            # Ensure DISPLAY exists and prefill it from COLOR_FINAL if available
            display_attr = BlenderMeshAttribute(mesh_obj, attr_group="DISPLAY", create=True)
            try:
                final_attr = BlenderMeshAttribute(mesh_obj, attr_group="COLOR_FINAL", create=False)
                display_attr.set_data(final_attr.get_data())
            except Exception:
                pass
            # Ensure PAINT_INIT exists and snapshot current DISPLAY as baseline
            init_attr = BlenderMeshAttribute(mesh_obj, attr_group="PAINT_INIT", create=True)
            display_buf = display_attr.get_data().astype(np.float32, copy=True)
            init_attr.set_data(display_buf)
            # Ensure we paint on the DISPLAY attribute
            try:
                display_attr.try_display()
            except Exception:
                pass

            # Set active brush metadata
            rprops.painter_active_brush = self.brush
            rprops.painter_target = config['target']
            # Persist preset so mask prediction matches actual paint
            try:
                rprops.painter_brush_color = tuple(config['color'])
            except Exception:
                pass
            try:
                rprops.painter_brush_strength = float(config['strength'])
            except Exception:
                pass

            # Apply brush preset to the actual Vertex Paint brush
            self._apply_brush_preset(context, config)

            self.report({'INFO'}, f"Brush '{self.brush}' active. Snapshot saved and preset applied.")
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to init brush: {e}")
            return {'CANCELLED'}


    def _apply_brush_preset(self, context, config):
        """Apply brush settings to Blender's vertex paint brush"""
        try:
            # Ensure we are in Vertex Paint mode
            mesh_obj = context.active_object
            if mesh_obj and mesh_obj.mode != 'VERTEX_PAINT':
                bpy.ops.object.mode_set(mode='VERTEX_PAINT')

            # Resolve brush color/strength from config
            brush_color = np.array(config['color'], dtype=np.float32)
            rgb = tuple(np.clip(brush_color[:3], 0.0, 1.0).tolist())
            strength = float(np.clip(config['strength'], 0.01, 1.0))

            # Apply to brush
            ts = context.tool_settings
            paint = getattr(ts, "vertex_paint", None)
            brush = getattr(paint, "brush", None) if paint is not None else None
            
            if brush is None:
                brush = bpy.data.brushes.get("Draw") or (bpy.data.brushes[0] if len(bpy.data.brushes) else None)
                if paint is not None and brush is not None:
                    paint.brush = brush

            if brush is not None:
                brush.color = rgb
                brush.strength = strength
                if hasattr(brush, "blend"):
                    brush.blend = 'MIX'

            # Unified settings fallback
            ups = getattr(ts, "unified_paint_settings", None)
            if ups is not None:
                if hasattr(ups, "use_unified_color") and ups.use_unified_color and hasattr(ups, "color"):
                    ups.color = rgb
                if hasattr(ups, "strength"):
                    ups.strength = strength
        except Exception as e:
            raise RuntimeError(f"Failed to apply brush preset: {e}")



class SKETCH_REMESHER_OT_Painter_Delete_Brush(SketchRemesherPainterBrushBase):
    bl_idname = "crease_painter.delete_brush"
    bl_label = "Delete Brush"
    brush = "delete"
    target = "both"
    color = (1.0, 0.2, 0.2, 0.4)
    strength = 0.5



class SKETCH_REMESHER_OT_Painter_Merge_Brush(SketchRemesherPainterBrushBase):
    bl_idname = "crease_painter.merge_brush"
    bl_label = "Merge Brush"
    brush = "merge"
    target = "both"
    color = (1.0, 0.2, 1.0, 0.4)
    strength = 0.5



class SKETCH_REMESHER_OT_Painter_Connect_Brush(SketchRemesherPainterBrushBase):
    bl_idname = "crease_painter.connect_brush"
    bl_label = "Connect Brush"
    brush = "connect"
    target = "both"
    color = (0.0, 0.0, 0.0, 0.4)
    strength = 0.5



class SKETCH_REMESHER_OT_Painter_Extend_Brush(SketchRemesherPainterBrushBase):
    bl_idname = "crease_painter.extend_brush"
    bl_label = "Extend Brush"
    brush = "extend"
    target = "crease"
    color = (1.0, 0.6, 0.0, 0.5)
    strength = 0.6



class SKETCH_REMESHER_OT_Painter_Move_Brush(SketchRemesherPainterBrushBase):
    bl_idname = "crease_painter.move_brush"
    bl_label = "Move Brush"
    brush = "move"
    target = "crease"
    color = (0.2, 1.0, 0.2, 0.5)
    strength = 0.6



class SKETCH_REMESHER_OT_Painter_Clear_Selection(bpy.types.Operator):
    bl_idname = "crease_painter.clear_selection"
    bl_label = "Clear Painter Selection"
    bl_description = "Restore DISPLAY from PAINT_INIT and clear active brush state"


    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = rprops.mesh
            if mesh_obj is None or getattr(mesh_obj, "type", None) != 'MESH':
                return {'CANCELLED'}

            # Restore DISPLAY from PAINT_INIT if present
            try:
                init_attr = BlenderMeshAttribute(mesh_obj, attr_group="PAINT_INIT", create=False)
                display_attr = BlenderMeshAttribute(mesh_obj, attr_group="DISPLAY", create=True)
                display_attr.set_data(init_attr.get_data())
                display_attr.try_display()
            except Exception:
                pass
            
            self.report({'INFO'}, "Selection cleared.")
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to clear selection: {e}")
            return {'CANCELLED'}



class SKETCH_REMESHER_OT_Painter_Apply(bpy.types.Operator):
    bl_idname = "crease_painter.apply_base"
    bl_label = "Apply Brush (Base)"
    bl_description = "Base class for painter apply operators. Do not call directly."


    def _compute_selection_masks(self, mesh_obj, rprops) -> tuple:
        """Return (selected_corner_mask, selected_creased_corner_mask).
        selected_corner_mask marks all corners painted by the user (no crease filter).
        selected_creased_corner_mask further restricts to corners belonging to a crease (active layer if set).
        """
        # Read display and baseline
        try:
            display_attr = BlenderMeshAttribute(mesh_obj, attr_group="DISPLAY", create=False)
            cur = display_attr.get_data().astype(np.float32, copy=False)
        except Exception:
            return np.zeros(len(mesh_obj.data.loops), dtype=bool), np.zeros(len(mesh_obj.data.loops), dtype=bool)
        try:
            init_attr = BlenderMeshAttribute(mesh_obj, attr_group="PAINT_INIT", create=False)
            init = init_attr.get_data().astype(np.float32, copy=False)
        except Exception:
            init = cur

        cur_rgb = cur[:, :3]
        init_rgb = init[:, :3]
        delta = np.abs(cur_rgb - init_rgb)
        delta_max = np.max(delta, axis=1)
        eps = float(getattr(rprops, "painter_selection_rgb_eps", 0.08))
        selected_corner_mask = delta_max > eps

        # Crease-filtered selection
        corner_layer_ids = attr_util.extract_corner_layer_ids(mesh_obj)
        layer_id = int(getattr(rprops, "edit_layer_id", -1))
        # if layer_id >= 0:
        #     corners_in_layer = (corner_layer_ids == np.int32(layer_id))
        # else:
        #     corners_in_layer = (corner_layer_ids >= np.int32(0))
        corners_in_layer = (corner_layer_ids > -1) & (corner_layer_ids <= layer_id)
        selected_creased_corner_mask = selected_corner_mask & corners_in_layer
        return selected_corner_mask, selected_creased_corner_mask


    def _delete_masked_creases(self, mesh_obj, corner_mask: np.ndarray, rprops):
        # corner -> edge mask: consider an edge selected if any of its two endpoint corners were painted
        mesh = mesh_obj.data
        nL = len(mesh.loops)
        # Build edge->loop incidence; map corner_mask to edges via loops
        loop_edge_ids = np.empty(nL, dtype=np.int32)
        mesh.loops.foreach_get("edge_index", loop_edge_ids)
        nedges = len(mesh.edges)
        edge_sel = np.zeros(nedges, dtype=bool)
        np.maximum.at(edge_sel, loop_edge_ids, corner_mask)

        edge_crease_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID", create=False)
        edge_ids = edge_crease_attr.get_data().astype(np.int8, copy=True)
        # Restrict to current edit layer if specified
        layer_id = int(getattr(rprops, "edit_layer_id", -1))
        if layer_id >= 0:
            layer_mask = (edge_ids == np.int8(layer_id))
        else:
            layer_mask = np.ones_like(edge_ids, dtype=bool)
        combined_mask = edge_sel & layer_mask
        # Delete creases by setting to -1 on selected edges of the active layer
        edge_ids[combined_mask] = np.int8(-1)
        edge_crease_attr.set_data(edge_ids)


    def _delete_masked_anchors(self, mesh_obj, corner_mask: np.ndarray):
        # corners -> vertices mapping
        mesh = mesh_obj.data
        nL = len(mesh.loops)
        loop_vert_ids = np.empty(nL, dtype=np.int32)
        mesh.loops.foreach_get("vertex_index", loop_vert_ids)
        nV = len(mesh.vertices)
        vert_sel = np.zeros(nV, dtype=bool)
        np.maximum.at(vert_sel, loop_vert_ids, corner_mask)

        try:
            anchor_attr = BlenderMeshAttribute(mesh_obj, attr_group="ANCHOR_ID", create=False)
        except Exception:
            return
        anchor_ids = anchor_attr.get_data().astype(np.int8, copy=True)
        anchor_ids[vert_sel] = np.int8(0)  # 0 = not anchored
        anchor_attr.set_data(anchor_ids)


    def apply(self, context, mesh_obj, rprops, selected_corner_mask: np.ndarray, selected_creased_corner_mask: np.ndarray):
        raise NotImplementedError("Derived painter apply operator must implement 'apply'.")


    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = rprops.mesh
            if mesh_obj is None or getattr(mesh_obj, "type", None) != 'MESH':
                self.report({'WARNING'}, "No mesh loaded.")
                return {'CANCELLED'}

            # Compute selection masks from DISPLAY vs baseline
            selected_corner_mask, selected_creased_corner_mask = self._compute_selection_masks(mesh_obj, rprops)

            # Delegate to derived operator implementation (ensure safe mode for writes)
            prev_mode = getattr(mesh_obj, "mode", 'OBJECT')
            if prev_mode != 'OBJECT':
                try:
                    bpy.ops.object.mode_set(mode='OBJECT')
                except Exception:
                    pass
            try:
                self.apply(context, mesh_obj, rprops, selected_corner_mask, selected_creased_corner_mask)
            finally:
                # Restore previous mode for user workflow
                if prev_mode != 'OBJECT':
                    try:
                        bpy.ops.object.mode_set(mode=prev_mode)
                    except Exception:
                        pass

            # Clear painted selection (restores DISPLAY from PAINT_INIT)
            try:
                bpy.ops.crease_painter.clear_selection()
            except Exception:
                pass

            # Refresh crease visualization to reflect changes
            try:
                    bpy.ops.sketch_remesher.visualise_creases()
            except Exception:
                pass

            # Resnapshot baseline so next stroke compares against current display (prevents runaway masks)
            try:
                display_attr = BlenderMeshAttribute(mesh_obj, attr_group="DISPLAY", create=False)
                init_attr = BlenderMeshAttribute(mesh_obj, attr_group="PAINT_INIT", create=True)
                init_attr.set_data(display_attr.get_data())
            except Exception:
                pass

            self.report({'INFO'}, "Brush applied.")
            return {'FINISHED'}
        except NotImplementedError as nie:
            self.report({'ERROR'}, str(nie))
            return {'CANCELLED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to apply brush: {e}")
            return {'CANCELLED'}



class SKETCH_REMESHER_OT_Painter_Apply_Delete(SKETCH_REMESHER_OT_Painter_Apply):
    bl_idname = "crease_painter.apply_delete"
    bl_label = "Apply Delete Brush"
    bl_description = "Apply Delete brush effect to masked creases/anchors and restore display"


    def apply(self, context, mesh_obj, rprops, selected_corner_mask: np.ndarray, selected_creased_corner_mask: np.ndarray):
        target = getattr(rprops, "painter_target", "both")
        if target in ("crease", "both"):
            self._delete_masked_creases(mesh_obj, selected_creased_corner_mask, rprops)
        if target in ("anchor", "both"):
            self._delete_masked_anchors(mesh_obj, selected_corner_mask)



class SKETCH_REMESHER_OT_Painter_Apply_Merge(SKETCH_REMESHER_OT_Painter_Apply):
    bl_idname = "crease_painter.apply_merge"
    bl_label = "Apply Merge Brush"
    bl_description = "Merge creases in the painted region into the single longest crease on the active layer"


    def apply(self, context, mesh_obj, rprops, selected_corner_mask: np.ndarray, selected_creased_corner_mask: np.ndarray):
        mesh = mesh_obj.data
        layer_id = int(getattr(rprops, "edit_layer_id", -1))
        if layer_id < 0:
            raise RuntimeError("Select a crease layer to edit.")

        # Build vertex-based painted region + loop-based edge selection (robust union)
        nL = len(mesh.loops)
        loop_vert_ids = np.empty(nL, dtype=np.int32)
        mesh.loops.foreach_get("vertex_index", loop_vert_ids)
        nV = len(mesh.vertices)
        v_selected_mask = np.zeros(nV, dtype=bool)
        v_selected_crease_mask = np.zeros(nV, dtype=bool)
        np.maximum.at(v_selected_mask, loop_vert_ids, selected_corner_mask)
        np.maximum.at(v_selected_crease_mask, loop_vert_ids, selected_creased_corner_mask)
        
        # Consider only edges that are creased on the active layer
        crease_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID", create=False)        
        crease_ids = crease_attr.get_data()
        
        nE = len(mesh.edges)
        e_vert_pairs = np.empty(nE * 2, dtype=np.int32)
        mesh.edges.foreach_get('vertices', e_vert_pairs)
        e_vert_pairs = e_vert_pairs.reshape(-1, 2)
        e_selected_crease_mask = np.logical_or(
            v_selected_crease_mask[e_vert_pairs[:, 0]],
            v_selected_crease_mask[e_vert_pairs[:, 1]],
        )
        selected_creased_vert_pairs = e_vert_pairs[e_selected_crease_mask]
        
        # Iterate over connected vertices in the selected region
        neighhbour, offsets, _ = build_vertex_neighbours(selected_creased_vert_pairs, nV)
        
        v_polyrail_ids = BlenderMeshAttribute(mesh_obj, attr_group="POLYRAIL_ID", create=False).get_data()        
        
        # First find target polyrail ID to merge into
        selected_polyrail_ids = v_polyrail_ids[v_selected_crease_mask]
        most_common_polyrail = np.bincount(selected_polyrail_ids[selected_polyrail_ids >= 0]).argmax()
        if most_common_polyrail < 0:
            self.report({'ERROR'}, "Something went wrong. Most common polyrail ID is invalid.")
            return {'CANCELLED'}
        
        # Find all vertices within merge distance from the target polyrail
        v_merge_mask = self.get_vertices_within_merge_distance(most_common_polyrail, v_polyrail_ids, neighhbour, offsets, merge_distance=4)
        
        # Set all creased marked for merging to -1 (uncreased)
        e_merge_mask = np.logical_or(
            v_merge_mask[e_vert_pairs[:, 0]],
            v_merge_mask[e_vert_pairs[:, 1]],
        )
        
        crease_ids[e_merge_mask] = -1
        crease_attr.set_data(crease_ids)
        
    
    def get_vertices_within_merge_distance(
        self,
        target_polyrail_id: int,
        v_polyrail_ids: np.ndarray,
        neighbours,
        offsets,
        merge_distance: int,
    ):
        """
        Return mask of vertices within merge_distance (in edge hops)
        from the target polyrail.
        """
        nV = len(v_polyrail_ids)
        visited = -np.ones(nV, dtype=int)

        merge_targets = np.flatnonzero(v_polyrail_ids == target_polyrail_id)
        visited[merge_targets] = 0

        queue = list(merge_targets)

        while queue:
            v = queue.pop(0)
            d = visited[v]
            if d >= merge_distance:
                continue
            for neigh in neighbours[offsets[v] : offsets[v + 1]]:
                if visited[neigh] == -1:
                    visited[neigh] = d + 1
                    queue.append(neigh)

        return visited > 0



class SKETCH_REMESHER_OT_Painter_Apply_Connect(SKETCH_REMESHER_OT_Painter_Apply):
    bl_idname = "crease_painter.apply_connect"
    bl_label = "Apply Connect Brush"
    bl_description = "Connect two selected anchors with a straight crease within the painted selection"


    def apply(self, context, mesh_obj, rprops, selected_corner_mask: np.ndarray, selected_creased_corner_mask: np.ndarray):
        mesh = mesh_obj.data
        layer_id = int(getattr(rprops, "edit_layer_id", -1))
        if layer_id < 0:
            raise RuntimeError("Select a crease layer to edit.")

        # Convert corner mask to vertex mask (all painted corners)
        nL = len(mesh.loops)
        loop_vert_ids = np.empty(nL, dtype=np.int32)
        mesh.loops.foreach_get("vertex_index", loop_vert_ids)
        nV = len(mesh.vertices)
        vert_mask = np.zeros(nV, dtype=bool)
        np.maximum.at(vert_mask, loop_vert_ids, selected_corner_mask)

        # Attributes
        try:
            anchor_attr = BlenderMeshAttribute(mesh_obj, attr_group="ANCHOR_ID", create=False)
        except Exception:
            raise RuntimeError("Build anchors first (ANCHOR_ID missing).")
        anchor_ids = anchor_attr.get_data()

        crease_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID", create=False)
        crease_ids = crease_attr.get_data().copy()

        endpoints = np.where((anchor_ids > 0) & vert_mask)[0]
        if endpoints.size != 2: 
            raise RuntimeError( "Select exactly two endpoint anchors inside the painted region.")
        a, b = map(int, endpoints)

        # Geometry + adjacency
        verts_xyz = np.empty(nV * 3, dtype=np.float32)
        mesh.vertices.foreach_get('co', verts_xyz)
        verts_xyz = verts_xyz.reshape(-1, 3)
        adj, edge_lookup, _ = _build_adjacency_and_lookup(mesh)

        # Initial direction guess: from A to B
        initial_dir = verts_xyz[b] - verts_xyz[a]

        # Walk A->B
        ok, path_eids = _walk_straight_line(
            adj, edge_lookup, verts_xyz, vert_mask, crease_ids, layer_id,
            start_v=a, initial_dir=initial_dir, cos_threshold=0.9, target_v=b, stop_at_existing=True,
        )
        if not ok:
            raise RuntimeError("Failed to connect anchors with a straight path inside selection.")
        if path_eids:
            crease_ids[np.array(path_eids, dtype=np.int32)] = np.int8(layer_id)
            crease_attr.set_data(crease_ids)



class SKETCH_REMESHER_OT_Painter_Apply_Extend(SKETCH_REMESHER_OT_Painter_Apply):
    bl_idname = "crease_painter.apply_extend"
    bl_label = "Apply Extend Brush"
    bl_description = "Extend a selected endpoint crease straight within the painted selection"


    def apply(self, context, mesh_obj, rprops, selected_corner_mask: np.ndarray, selected_creased_corner_mask: np.ndarray):
        mesh = mesh_obj.data
        layer_id = int(getattr(rprops, "edit_layer_id", -1))
        if layer_id < 0:
            raise RuntimeError("Select a crease layer to edit.")

        # Get degree-1 anchor vertices in masked region
        try:
            anchor_attr = BlenderMeshAttribute(mesh_obj, attr_group="ANCHOR_ID", create=False)
        except Exception:
            raise RuntimeError("Build anchors first.")
        anchor_ids = anchor_attr.get_data()
        
        # Convert selected corner mask to vertex mask (all painted corners)
        nL = len(mesh.loops)
        loop_vert_ids = np.empty(nL, dtype=np.int32)
        mesh.loops.foreach_get("vertex_index", loop_vert_ids)
        nV = len(mesh.vertices)
        vert_mask = np.zeros(nV, dtype=bool)
        np.maximum.at(vert_mask, loop_vert_ids, selected_corner_mask)

        # Find degree-1 anchors in masked region
        endpoint_verts = np.where((anchor_ids == 1) & vert_mask)[0]
        if endpoint_verts.size == 0:
            return

        verts_xyz = np.empty(nV * 3, dtype=np.float32)
        mesh.vertices.foreach_get('co', verts_xyz)
        verts_xyz = verts_xyz.reshape(-1, 3)

        # Build adjacency and lookup
        adj, edge_lookup, _ = _build_adjacency_and_lookup(mesh)

        # Get crease data
        crease_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID", create=False)
        crease_ids = crease_attr.get_data().copy()

        cos_threshold = 0.9  # Angle tolerance

        for endpoint in endpoint_verts:
            # Find connected crease to get incoming direction
            creased_neighbor = None
            for neighbor in adj[endpoint]:
                eid = edge_lookup.get(frozenset((endpoint, neighbor)))
                if eid is not None and crease_ids[eid] >= 0:
                    creased_neighbor = neighbor
                    break
            if creased_neighbor is None:
                continue

            # Get incoming direction
            incoming_dir = verts_xyz[endpoint] - verts_xyz[creased_neighbor]
            incoming_dir = incoming_dir / np.linalg.norm(incoming_dir)

            # Walk straight using helper
            ok, path_eids = _walk_straight_line(
                adj, edge_lookup, verts_xyz, vert_mask, crease_ids, layer_id,
                start_v=int(endpoint), initial_dir=incoming_dir, cos_threshold=cos_threshold,
                target_v=None, stop_at_existing=True,
            )
            if ok and path_eids:
                crease_ids[np.array(path_eids, dtype=np.int32)] = np.int8(layer_id)

        crease_attr.set_data(crease_ids)

            
            
class SKETCH_REMESHER_OT_Painter_Apply_Move(SKETCH_REMESHER_OT_Painter_Apply):
    bl_idname = "crease_painter.apply_move"
    bl_label = "Apply Move Brush"
    bl_description = "Move selected creases from the active layer to the next layer"


    def apply(self, context, mesh_obj, rprops, selected_corner_mask: np.ndarray, selected_creased_corner_mask: np.ndarray):
        mesh = mesh_obj.data
        layer_id = int(getattr(rprops, "edit_layer_id", -1))
        if layer_id < 0:
            raise RuntimeError("Select a crease layer to edit.")

        # Map selected corners to edges
        nL = len(mesh.loops)
        loop_edge_ids = np.empty(nL, dtype=np.int32)
        mesh.loops.foreach_get("edge_index", loop_edge_ids)
        nedges = len(mesh.edges)
        edge_sel = np.zeros(nedges, dtype=bool)
        np.maximum.at(edge_sel, loop_edge_ids, selected_creased_corner_mask)

        # Move only edges belonging to the active layer
        crease_attr = BlenderMeshAttribute(mesh_obj, attr_group="CREASE_ID", create=False)
        edge_ids = crease_attr.get_data().astype(np.int8, copy=True)
        layer_mask = (edge_ids == np.int8(layer_id))
        combined_mask = edge_sel & layer_mask

        if not np.any(combined_mask):
            return

        # Move to the next layer (layer_id + 1)
        next_layer = np.int8(layer_id - 1)
        edge_ids[combined_mask] = next_layer
        crease_attr.set_data(edge_ids)



class SKETCH_REMESHER_OT_Painter_Apply_Dispatch(bpy.types.Operator):
    bl_idname = "crease_painter.apply"
    bl_label = "Apply Brush"
    bl_description = "Apply current brush effect to masked creases/anchors and restore display"


    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            props = p.get_props(context)
            active_enum = getattr(getattr(props, "painter", None), "active_brush", 'NONE')
            # Fall back to legacy string if enum not set
            if active_enum == 'NONE':
                legacy = getattr(rprops, "painter_active_brush", "")
                active_enum = {
                    "delete": 'DELETE',
                    "merge": 'MERGE',
                    "connect": 'CONNECT',
                    "extend": 'EXTEND',
                    "move": 'MOVE',
                }.get(legacy, 'NONE')

            mapping = {
                'DELETE': bpy.ops.crease_painter.apply_delete,
                'MERGE': bpy.ops.crease_painter.apply_merge,
                'CONNECT': bpy.ops.crease_painter.apply_connect,
                'EXTEND': bpy.ops.crease_painter.apply_extend,
                'MOVE': bpy.ops.crease_painter.apply_move,
            }
            op = mapping.get(active_enum)
            if op is None:
                self.report({'WARNING'}, f"No apply operator for brush '{active_enum}'.")
                return {'CANCELLED'}
            result = op()
            # bpy.ops returns a set-like result; forward FINISHED/CANCELLED
            return result if isinstance(result, set) else {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to apply brush: {e}")
            return {'CANCELLED'}