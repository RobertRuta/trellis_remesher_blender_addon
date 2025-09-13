import bpy
import numpy as np

from ...utils import props_accessor as p
from ...utils.bl_mesh_attribute import BlenderMeshAttribute
from ...utils import mesh_attr_utils as attr_util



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
    color = (0.2, 1.0, 0.2, 0.4)
    strength = 0.5



class SKETCH_REMESHER_OT_Painter_Merge_Brush(SketchRemesherPainterBrushBase):
    bl_idname = "crease_painter.merge_brush"
    bl_label = "Merge Brush"
    brush = "merge"
    target = "both"
    color = (0.2, 0.2, 1.0, 0.4)
    strength = 0.5



class SKETCH_REMESHER_OT_Painter_Connect_Brush(SketchRemesherPainterBrushBase):
    bl_idname = "crease_painter.connect_brush"
    bl_label = "Connect Brush"
    brush = "connect"
    target = "both"
    color = (0.2, 0.2, 1.0, 0.4)
    strength = 0.5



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


    def _compute_mask_from_display(self, mesh_obj, rprops) -> np.ndarray:
        # Predict expected color after painting MIX with known brush over the PAINT_INIT snapshot
        display_attr = BlenderMeshAttribute(mesh_obj, attr_group="DISPLAY", create=False)
        cur = display_attr.get_data().astype(np.float32, copy=False)

        layer_id = int(getattr(rprops, "edit_layer_id", -1))
        if layer_id < 0:
            # Fallback: nothing selected by this method
            return np.zeros(cur.shape[0], dtype=bool)

        # Which corners belong to the target layer?
        corner_layer_ids = attr_util.extract_corner_layer_ids(mesh_obj)
        corners_in_layer = (corner_layer_ids == np.int32(layer_id))
        if not np.any(corners_in_layer):
            return np.zeros(cur.shape[0], dtype=bool)

        # Use the PAINT_INIT snapshot as the base color for exact prediction
        try:
            init_attr = BlenderMeshAttribute(mesh_obj, attr_group="PAINT_INIT", create=False)
            init = init_attr.get_data().astype(np.float32, copy=False)
        except Exception:
            # Fallback to current display if no snapshot, which may degrade selection
            init = cur
        init_rgb = init[:, :3]
        cur_rgb = cur[:, :3]

        # Brush preset
        brush_rgba = np.array(getattr(rprops, "painter_brush_color", (0.1, 0.85, 1.0, 0.25)), dtype=np.float32)
        brush_rgb = brush_rgba[:3]
        strength = float(getattr(rprops, "painter_brush_strength", brush_rgba[3] if brush_rgba.shape[0] >= 4 else 0.35))
        strength = float(np.clip(strength, 0.0, 1.0))

        # Expected MIX: C' = (1-s)*C_init + s*B
        expected_rgb = (1.0 - strength) * init_rgb + strength * brush_rgb[None, :]
        # Robust fallback: consider any significant deviation from init as painted
        delta_from_init = np.abs(cur_rgb - init_rgb)
        delta_max = np.max(delta_from_init, axis=1)

        # Compare only the corners in this layer
        diff = np.abs(cur_rgb - expected_rgb)
        eps = float(getattr(rprops, "painter_selection_rgb_eps", 0.08))
        predicted_match = np.all(diff <= eps, axis=1)
        # Mark as selected if predicted_match or large deviation from init
        dev_thresh = max(eps * 1.5, 0.05)
        within = predicted_match | (delta_max >= dev_thresh)

        mask = np.zeros(cur.shape[0], dtype=bool)
        mask[corners_in_layer] = within[corners_in_layer]
        return mask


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


    def apply(self, context, mesh_obj, rprops, corner_mask: np.ndarray):
        raise NotImplementedError("Derived painter apply operator must implement 'apply'.")


    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = rprops.mesh
            if mesh_obj is None or getattr(mesh_obj, "type", None) != 'MESH':
                self.report({'WARNING'}, "No mesh loaded.")
                return {'CANCELLED'}

            # Compute mask from painted DISPLAY vs baseline
            corner_mask = self._compute_mask_from_display(mesh_obj, rprops)

            # Delegate to derived operator implementation (ensure safe mode for writes)
            prev_mode = getattr(mesh_obj, "mode", 'OBJECT')
            if prev_mode != 'OBJECT':
                try:
                    bpy.ops.object.mode_set(mode='OBJECT')
                except Exception:
                    pass
            try:
                self.apply(context, mesh_obj, rprops, corner_mask)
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


    def apply(self, context, mesh_obj, rprops, corner_mask: np.ndarray):
        target = getattr(rprops, "painter_target", "both")
        if target in ("crease", "both"):
            self._delete_masked_creases(mesh_obj, corner_mask, rprops)
        if target in ("anchor", "both"):
            self._delete_masked_anchors(mesh_obj, corner_mask)



class SKETCH_REMESHER_OT_Painter_Apply_Merge(SKETCH_REMESHER_OT_Painter_Apply):
    bl_idname = "crease_painter.apply_merge"
    bl_label = "Apply Merge Brush"
    bl_description = "Apply Merge brush effect (not implemented)"


    def apply(self, context, mesh_obj, rprops, corner_mask: np.ndarray):
        raise NotImplementedError("Merge apply not implemented yet.")



class SKETCH_REMESHER_OT_Painter_Apply_Connect(SKETCH_REMESHER_OT_Painter_Apply):
    bl_idname = "crease_painter.apply_connect"
    bl_label = "Apply Connect Brush"
    bl_description = "Apply Connect brush effect (not implemented)"


    def apply(self, context, mesh_obj, rprops, corner_mask: np.ndarray):
        raise NotImplementedError("Connect apply not implemented yet.")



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
                }.get(legacy, 'NONE')

            mapping = {
                'DELETE': bpy.ops.crease_painter.apply_delete,
                'MERGE': bpy.ops.crease_painter.apply_merge,
                'CONNECT': bpy.ops.crease_painter.apply_connect,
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