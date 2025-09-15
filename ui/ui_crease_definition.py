import bpy
from ..utils import props_accessor as p
from ..utils import center_label


class VIEW3D_PT_Sketch_Remesher_Main(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Sketch Remesher"
    bl_label = "Remesher"

    def draw(self, context):
        layout = self.layout
        props = context.scene.sketch_remesher
        rprops = props.remesher
        
        thresholds = [rprops.single_threshold] if rprops.is_single_threshold else rprops.multi_thresholds
        crease_count = rprops.crease_count

        ######################## Creasing Box ########################
        
        # crease_definiton_box = layout.box()
        # crease_title_row = crease_definiton_box.row()
        # crease_title_row.alignment = 'CENTER'
        # crease_title_row.label(text="Creasing", icon='MOD_BEVEL')
        crease_definition_box = layout
        
        crease_definition_box.separator()
        
        ############ Auto Crease Detection Box ############
        self.draw_crease_thresholds(rprops, thresholds, crease_count, crease_definition_box)
        
        crease_definition_box.separator()
        
        ############ Crease Visualisation Box ############
        self.draw_crease_editor(props, thresholds, crease_count, crease_definition_box)
    

    def draw_crease_thresholds(self, rprops, thresholds, crease_count, crease_definiton_box):
        auto_detect_section = crease_definiton_box.box()
        auto_detect_title_row = auto_detect_section.row()
        auto_detect_title_row.alignment = 'CENTER'
        auto_detect_title_row.label(text="Crease Thresholds", icon='PRESET')
        
        if not rprops.mesh or getattr(rprops.mesh, "type", None) != 'MESH':
            auto_detect_section.label(text="No mesh loaded yet.", icon='INFO')
            auto_detect_section.enabled = False
            return
        
        ###### Auto Crease Detection Info Box ######
        info = auto_detect_section.box()

        info.label(text="Info", icon="INFO_LARGE")
        center_label(info, f"Target Mesh: {rprops.mesh.name}")
        center_label(info, f"Crease Count: {crease_count}")
        center_label(info, f"Crease Layers: {len(thresholds)}")

        settings_section = auto_detect_section.box()
        settings_section.label(text="Thresholds", icon="SETTINGS")
        
        ###### Single / Multi-Threshold Selector ######
        layers_col = settings_section.column(align=True)
        mode_row = layers_col.row(align=True)
        mode_row.alignment = 'EXPAND'
        # "Single" button
        mode_row.operator("sketch_remesher.set_threshold_mode", text="Single", depress=rprops.is_single_threshold).use_single = True
        # "Multi" button
        mode_row.operator("sketch_remesher.set_threshold_mode", text="Multi", depress=not rprops.is_single_threshold).use_single = False
        # thresholds_section = settings_section.box()
        layers_col.separator()
        ### Single Threshold Config ###
        if rprops.is_single_threshold:
            single_box = layers_col.box()
            single_box.prop(rprops, "crease_angle_threshold")
            single_box.prop(rprops, "single_threshold_color")
            gen_row = single_box.row()
            gen_row.operator("sketch_remesher.generate_finer_detail", text="Show Finer Detail", icon='DECORATE_OVERRIDE')
        ### Multi-Thresholds Config ###
        else:
            # layers_col.label(text="Thresholds:")
            list_row = layers_col.row()
            list_row.template_list("SKETCH_REMESHER_UL_thresholds", "", rprops, "multi_thresholds", rprops, "thresholds_index", rows=3)
            list_ops = list_row.column(align=True)
            list_ops.operator("sketch_remesher.threshold_add", icon='ADD', text="")
            list_ops.operator("sketch_remesher.threshold_remove", icon='REMOVE', text="")
        
        settings_section.prop(rprops, "mark_boundary_as_crease")

        ### Run / Clear Crease Detction Buttons ###
        run_detect_box = auto_detect_section.box()
        run_detect_box.label(text="Run", icon="PLAY")
        run_auto_detect_row = run_detect_box.row()
        run_label_txt = "Recalculate" if crease_count > 0 else "Detect Creases"            
        run_auto_detect_row.operator("sketch_remesher.detect_creases", text=run_label_txt, icon='MEMORY')
        if crease_count > 0:
            run_auto_detect_row.operator("sketch_remesher.clear_creases", text="Clear", icon='X')
            
            
    def draw_crease_editor(self, props, thresholds, crease_count, ui_parent):
        rprops = props.remesher
        ###### Vertex Paint Visualisation Box ######
        crease_vis_section = ui_parent.box()
        center_label(crease_vis_section, text="Crease Editor", icon="VPAINT_HLT")

        ### Crease Visualisation Info Box ###
        info_vis_box = crease_vis_section.box()
        info_vis_box.label(text="Info", icon="INFO_LARGE")
        center_label(info_vis_box, f"Crease layers: {len(thresholds)}")
        center_label(info_vis_box, f"Selected layers: {rprops.active_crease_layer_display + 1 if rprops.active_crease_layer_display >= 0 else 'All'}")
        drawn_layer_count = 0
        
        selected_layer = rprops.active_crease_layer_display
        if selected_layer == -1:
            drawn_layer_count = len(thresholds)
        elif rprops.accumulate_lower_layers:
            drawn_layer_count = selected_layer + 1
        else:
            drawn_layer_count = 1
        center_label(info_vis_box, f"Layers drawn: {drawn_layer_count}")
        
        ### Crease Layers ###
        layer_selector_box = crease_vis_section.box()
        layer_selector_box.label(text="Crease Layers", icon="SEQ_STRIP_DUPLICATE")
        
        # Layers arranged in a column
        layers_col = layer_selector_box.column(align=True)
        # layers_col.label(text="Layers:")
        list_row = layers_col.row()
        
        draw_layer_rows(layers_col, rprops.crease_layers, rprops.is_edit_mode)
        layer_selector_box.prop(rprops, "accumulate_lower_layers")
        
        # Alternate editor when in edit mode
        if rprops.is_edit_mode:            
            edit_box = crease_vis_section.box()
            edit_box.label(text="Edit Mode", icon='GREASEPENCIL')

            # Build/Clear anchors row
            row = edit_box.row(align=True)
            row.operator("sketch_remesher.build_anchor_network", text="Build Anchors", icon='MOD_BUILD')
            # Show clear if anchors already exist (best-effort detection via attribute presence)
            show_clear = False
            try:
                mesh_obj = rprops.mesh
                if mesh_obj and mesh_obj.type == 'MESH':
                    if mesh_obj.data.attributes.get("ar_anchor_id") is not None:
                        show_clear = True
            except Exception:
                show_clear = False
            if show_clear:
                row.operator("sketch_remesher.clear_anchors", text="Clear", icon='X')

            # Auto-clear section
            auto_clean = edit_box.box()
            auto_clean.label(text="Auto Cleanup", icon='BRUSH_DATA')
            auto_clean_col = auto_clean.column()
            auto_clean_col.operator("sketch_remesher.project_creased_from_anchor_endpoints", text="Project", icon='TRACKING_FORWARDS')
            auto_clean_col.operator("sketch_remesher.clean_checkered_patches", text="Checkered", icon='MOD_SIMPLIFY')
            auto_clean_col.operator("sketch_remesher.clean_striped_patches", text="Striped", icon='MOD_SKIN')

            # Painter init button
            paint_row = edit_box.row(align=True)
            _painter_on = getattr(rprops, "is_painter_mode", False)
            _painter_text = "Exit Painter" if _painter_on else "Painter"
            _painter_icon = 'CANCEL' if _painter_on else 'BRUSH_DATA'
            paint_row.operator("crease_painter.init", text=_painter_text, icon=_painter_icon)
            
            # Painter UI
            if getattr(rprops, "is_painter_mode", False):
                painter_box = edit_box.box()
                painter_box.label(text="Painter", icon='BRUSH_DATA')

                # Top toggles: Creases / Anchors (both independent)
                toggles_row = painter_box.row(align=True)
                toggles_row.alignment = 'EXPAND'
                # Creases toggle
                op_creases = toggles_row.operator("wm.context_toggle", text="Creases", depress=getattr(rprops, "crease_brushes_enabled", True))
                op_creases.data_path = "scene.sketch_remesher.remesher.crease_brushes_enabled"
                # Anchors toggle
                op_anchors = toggles_row.operator("wm.context_toggle", text="Anchors", depress=getattr(rprops, "anchor_brushes_enabled", True))
                op_anchors.data_path = "scene.sketch_remesher.remesher.anchor_brushes_enabled"

                # Brush grid controlled by a single EnumProperty painter.active_brush
                brushes = [
                    ("DELETE",  "Delete",  'MESH_CIRCLE'),
                    ("CONNECT", "Connect", 'DRIVER_DISTANCE'),
                    ("MERGE",   "Merge",   'META_DATA'),
                    ("EXTEND",  "Extend",  'TRACKING_FORWARDS'),
                    ("MOVE",    "Move",    'TRIA_RIGHT'),
                ]
                grid = painter_box.grid_flow(
                    row_major=True,
                    columns=3,
                    even_columns=True,
                    even_rows=True,
                    align=False,
                )
                for enum_value, label, icon in brushes:
                    # Styled like a toggle using depress based on active_brush
                    is_on = getattr(props.painter, "active_brush", 'NONE') == enum_value
                    btn = grid.operator("wm.context_set_enum", text=label, icon=icon, depress=is_on)
                    btn.data_path = "scene.sketch_remesher.painter.active_brush"
                    btn.value = enum_value

                # Apply/Clear controls shown only if a brush is active
                if getattr(props.painter, "active_brush", 'NONE') != 'NONE':
                    painter_box.separator()
                    row_ac = painter_box.row(align=True)
                    row_ac.alignment = 'CENTER'
                    row_ac.operator("crease_painter.apply", text="Apply", icon='CHECKMARK')
                    row_ac.operator("crease_painter.clear_selection", text="Clear", icon='X')
            
            edit_box.operator("sketch_remesher.exit_edit_mode", text="Exit", icon='CANCEL')
        
        ### Crease Visualisation Run Box ###
        run_vis_box = crease_vis_section.box()
        run_vis_box.label(text="Run", icon="PLAY")
        run_visualisation_row = run_vis_box.row()
        run_visualisation_row.operator("sketch_remesher.visualise_creases", text="Visualise", icon='PLAY')
        run_visualisation_row.operator("sketch_remesher.clear_vp_vis", text="Clear", icon='X')
        


def draw_layer_rows(layout, layers, is_edit_mode):
    for i, layer in enumerate(layers):
        is_being_edited = getattr(layer, "is_being_edited", False)
        
        row = layout.row(align=True)

        layer_id = row.row(align=True)
        layer_id.ui_units_x = 0.15
        layer_id.label(text=f"L{layer.layer_id}")
        layer_id.enabled = not (is_edit_mode and not is_being_edited)

        row.prop(layer, "is_visible", text="", emboss=True,
                 icon=('HIDE_OFF' if layer.is_visible else 'HIDE_ON'))

        color_box = row.row(align=False)
        color_box.ui_units_x = 0.85
        color_type = "edit_color" if is_edit_mode else "color"
        color_box.prop(layer, color_type, text="")
        
        edit_button = row.row()
        edit_button.enabled = (is_being_edited and is_edit_mode) or not is_edit_mode
        
        if is_being_edited:
            edit_icon = 'CHECKBOX_HLT'
            operator_id = "sketch_remesher.apply_layer_edits"
            edit_button.operator(operator_id, text="", icon=edit_icon, emboss=True)
            continue
        
        edit_icon = 'GREASEPENCIL'
        operator_id = "sketch_remesher.edit_layer"
        op = edit_button.operator(operator_id, text="", icon=edit_icon, emboss=True)
        op.layer_id = i