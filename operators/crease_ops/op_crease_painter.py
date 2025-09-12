import bpy
import numpy as np

from ...utils import props_accessor as p
from ...utils.bl_mesh_attribute import BlenderMeshAttribute
from ...utils import mesh_attr_utils as attr_util



class SKETCH_REMESHER_OT_Init_Crease_Painter(bpy.types.Operator):
    bl_idname = "sketch_remesher.init_crease_painter"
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
            if not hasattr(rprops, "painter_show_creases"):
                # Safety for older saved files
                setattr(rprops, "painter_show_creases", True)
            if not hasattr(rprops, "painter_show_anchors"):
                setattr(rprops, "painter_show_anchors", True)

            # Toggle painter mode
            rprops.is_painter_mode = not bool(rprops.is_painter_mode)

            # The mode switch is handled by the property's update callback
            state = "ON" if rprops.is_painter_mode else "OFF"
            self.report({'INFO'}, f"Painter mode {state}")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Failed to toggle painter: {e}")
            return {'CANCELLED'}



class SKETCH_REMESHER_OT_Painter_Brush(bpy.types.Operator):
    bl_idname = "sketch_remesher.painter_brush"
    bl_label = "Painter Brush"
    bl_description = "Example painter brush operator (not implemented)"

    brush: bpy.props.StringProperty(name="Brush", default="example")


    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = rprops.mesh
            if mesh_obj is None or getattr(mesh_obj, "type", None) != 'MESH':
                self.report({'WARNING'}, "No mesh loaded.")
                return {'CANCELLED'}

            # Ensure DISPLAY exists and snapshot to PAINT_INIT (no overlay painting here)
            display_attr = BlenderMeshAttribute(mesh_obj, attr_group="DISPLAY", create=True)
            init_attr = BlenderMeshAttribute(mesh_obj, attr_group="PAINT_INIT", create=True)
            display_buf = display_attr.get_data().astype(np.float32, copy=True)
            init_attr.set_data(display_buf)

            # Set active brush metadata
            rprops.painter_active_brush = self.brush
            # Tag brush target by brush name (delete: both)
            if self.brush == "delete":
                rprops.painter_target = 'both'
            elif self.brush in ("connect", "merge"):
                rprops.painter_target = 'crease'
            else:
                rprops.painter_target = 'both'

            # Ensure the DISPLAY attribute is the active color layer for painting
            try:
                display_attr.try_display()
            except Exception:
                pass

            # Apply brush preset to the actual Vertex Paint brush
            try:
                # Ensure we are in Vertex Paint mode
                try:
                    if mesh_obj.mode != 'VERTEX_PAINT':
                        bpy.ops.object.mode_set(mode='VERTEX_PAINT')
                except Exception:
                    pass

                # Resolve brush color/strength from preset
                preset = np.array(getattr(rprops, "painter_brush_color", (0.1, 0.85, 1.0, 0.25)), dtype=np.float32)
                rgb = tuple(np.clip(preset[:3], 0.0, 1.0).tolist())
                strength = float(np.clip(preset[3] if preset.shape[0] >= 4 else getattr(rprops, "painter_brush_strength", 0.35), 0.01, 1.0))
                try:
                    rprops.painter_brush_strength = strength
                except Exception:
                    pass

                ts = context.tool_settings
                paint = getattr(ts, "vertex_paint", None)
                brush = getattr(paint, "brush", None) if paint is not None else None
                if brush is None:
                    # Best-effort: try to pick a default brush
                    brush = bpy.data.brushes.get("Draw") or (bpy.data.brushes[0] if len(bpy.data.brushes) else None)
                    if paint is not None and brush is not None:
                        paint.brush = brush

                if brush is not None:
                    try:
                        brush.color = rgb
                    except Exception:
                        pass
                    try:
                        brush.strength = strength
                    except Exception:
                        pass
                    try:
                        if hasattr(brush, "blend"):
                            brush.blend = 'MIX'
                    except Exception:
                        pass

                # Unified settings fallback (in case brush color is unified)
                ups = getattr(ts, "unified_paint_settings", None)
                if ups is not None:
                    try:
                        if hasattr(ups, "use_unified_color") and ups.use_unified_color and hasattr(ups, "color"):
                            ups.color = rgb
                        if hasattr(ups, "strength"):
                            ups.strength = strength
                    except Exception:
                        pass
            except Exception:
                pass

            self.report({'INFO'}, f"Brush '{self.brush}' active. Snapshot saved and preset applied.")
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to init brush: {e}")
            return {'CANCELLED'}



class SKETCH_REMESHER_OT_Painter_Apply(bpy.types.Operator):
    bl_idname = "sketch_remesher.painter_apply"
    bl_label = "Apply Brush"
    bl_description = "Apply current brush effect to masked creases/anchors and restore display"


    def _compute_mask_from_display(self, mesh_obj, rprops) -> np.ndarray:
        # Predict expected color after painting MIX with known brush over known layer color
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

        # Base layer color from rprops (edit color if in edit mode)
        try:
            layer = rprops.crease_layers[layer_id]
            base_rgba = np.array(layer.edit_color if getattr(rprops, "is_edit_mode", False) else layer.color, dtype=np.float32)
        except Exception:
            base_rgba = np.array((1.0, 1.0, 1.0, 1.0), dtype=np.float32)
        base_rgb = base_rgba[:3]

        # Brush preset
        brush_rgba = np.array(getattr(rprops, "painter_brush_color", (0.1, 0.85, 1.0, 0.25)), dtype=np.float32)
        brush_rgb = brush_rgba[:3]
        strength = float(getattr(rprops, "painter_brush_strength", brush_rgba[3] if brush_rgba.shape[0] >= 4 else 0.35))
        strength = float(np.clip(strength, 0.0, 1.0))

        # Expected MIX: C' = (1-s)*C + s*B
        expected_rgb = (1.0 - strength) * base_rgb[None, :] + strength * brush_rgb[None, :]

        # Compare only the corners in this layer
        cur_rgb = cur[:, :3]
        diff = np.abs(cur_rgb - expected_rgb)
        eps = float(getattr(rprops, "painter_selection_rgb_eps", 0.08))
        within = np.all(diff <= eps, axis=1)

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


    def execute(self, context):
        try:
            rprops = p.get_rprops(context)
            mesh_obj = rprops.mesh
            if mesh_obj is None or getattr(mesh_obj, "type", None) != 'MESH':
                self.report({'WARNING'}, "No mesh loaded.")
                return {'CANCELLED'}

            # Compute mask from painted DISPLAY vs white baseline
            corner_mask = self._compute_mask_from_display(mesh_obj, rprops)

            # Apply effect based on brush and target
            brush = getattr(rprops, "painter_active_brush", "")
            target = getattr(rprops, "painter_target", "both")

            if brush == "delete":
                if target in ("crease", "both"):
                    self._delete_masked_creases(mesh_obj, corner_mask, rprops)
                if target in ("anchor", "both"):
                    self._delete_masked_anchors(mesh_obj, corner_mask)
            else:
                # Future brushes
                pass

            # Restore DISPLAY from PAINT_INIT and apply changes
            try:
                init_attr = BlenderMeshAttribute(mesh_obj, attr_group="PAINT_INIT", create=False)
                display_attr = BlenderMeshAttribute(mesh_obj, attr_group="DISPLAY", create=True)
                display_attr.set_data(init_attr.get_data())
                display_attr.try_display()
            except Exception:
                pass

            self.report({'INFO'}, "Brush applied.")
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to apply brush: {e}")
            return {'CANCELLED'}

