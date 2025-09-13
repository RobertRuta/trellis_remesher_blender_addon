import bpy
from .thresholds import AutoRemesherThresholdItem, AutoRemesherLayerItem


class AutoRemesherRemesherProperties(bpy.types.PropertyGroup):
    """Remesher target selection and detection settings."""

    mesh: bpy.props.PointerProperty(
        name="Loaded Mesh",
        description="Loaded or generated mesh",
        type=bpy.types.Object
    )

    crease_angle_threshold: bpy.props.FloatProperty(
        name="Angle Threshold (°)",
        description="Mark edges whose dihedral angle is greater than or equal to this value",
        default=30.0, min=0.0, max=180.0
    )

    single_threshold_color: bpy.props.FloatVectorProperty(
        name="Crease color",
        description="color used for single-threshold visualization and as a base for generated sub-thresholds",
        subtype='COLOR', size=4, min=0.0, max=1.0,
        default=(1.0, 0.3, 0.3, 1.0)
    )

    mark_boundary_as_crease: bpy.props.BoolProperty(
        name="Treat Boundary as Crease",
        description="Mark open boundary edges as creases",
        default=True
    )

    clear_existing_creases: bpy.props.BoolProperty(
        name="Clear Existing First",
        description="Clear existing edge creases before detection",
        default=True
    )
    
    # Re-run visualisation when visualisation logic changes
    def _update_vis(self, context):
        try:
            # Rebuild per-layer attributes according to the new mode
            bpy.ops.sketch_remesher.visualise_creases()
        except Exception as e:
            print(f"Error updating visualisation: {e}")
            pass
        
    # Dynamic threshold list
    single_threshold: bpy.props.PointerProperty(type=AutoRemesherThresholdItem)
    multi_thresholds: bpy.props.CollectionProperty(type=AutoRemesherThresholdItem)
    thresholds_index: bpy.props.IntProperty(name="Active Threshold", default=0)
    num_thresholds : bpy.props.IntProperty(name="Threshold Count", default=0)
    crease_layers   : bpy.props.CollectionProperty(type=AutoRemesherLayerItem)
    crease_layers_index   : bpy.props.IntProperty(name="Active Layer", default=0)
    num_crease_layers : bpy.props.IntProperty(name="Crease Layer Count", default=0)

    # Threshold mode: single or multi
    is_single_threshold: bpy.props.BoolProperty(
        name="Use Single Threshold",
        description="Enable to use a single angle, disable to use the dynamic thresholds list",
        default=True,  # False = Multi, True = Single
    )

    # Stats
    crease_count: bpy.props.IntProperty(
        name="Crease Count",
        description="Total number of edges currently marked as creases (crease_layer > 0)",
        default=0, min=0
    )
    
    # Currently selected crease layer to display
    active_crease_layer_display: bpy.props.IntProperty(
        name="Active Crease Layer Display",
        description="Currently displayed crease layer index (-1 = All)",
        default=-1, min=-1
    )

    # Whether to accumulate lower layers when viewing a specific layer
    accumulate_lower_layers: bpy.props.BoolProperty(
        name="Accumulate Lower Layers",
        description="When viewing a layer L, also show layers < L",
        default=False,
        update=_update_vis
    )

    # Temporary: name of the face-corner color attribute to use as mask
    mask_color_attribute_name: bpy.props.StringProperty(
        name="Mask Color Attribute",
        description="Name of the CORNER color attribute used as mask for point extraction",
        default=""
    )

    # Collapse Thick Creases: stable, user-editable parameters
    collapse_deviation_eps: bpy.props.FloatProperty(
        name="Deviation Epsilon",
        description="Per-channel minimum deviation from white (1.0) in RGB to consider marked",
        default=0.25, min=0.0, max=1.0,
    )
    collapse_cluster_radius: bpy.props.FloatProperty(
        name="Cluster Radius",
        description="Spatial radius to merge nearby marked corners to a single representative",
        default=0.02, min=0.0,
    )

    # Painter mode toggle
    def _update_painter_mode(self, context):
        try:
            mesh_obj = self.mesh
        except Exception:
            return
        if mesh_obj is None:
            return
        if self.is_painter_mode:
            try:
                bpy.ops.object.mode_set(mode='VERTEX_PAINT')
            except Exception:
                pass
        else:
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass

    is_painter_mode: bpy.props.BoolProperty(
        name="Painter Mode",
        description="Enable painter mode (vertex paint) for crease/anchor brushes",
        default=False,
        update=_update_painter_mode,
    )

    # Painter visibility toggles
    crease_brushes_enabled: bpy.props.BoolProperty(
        name="Show Creases",
        description="Enable painting/visual tools for creases",
        default=True,
    )

    anchor_brushes_enabled: bpy.props.BoolProperty(
        name="Show Anchors",
        description="Enable painting/visual tools for anchors",
        default=True,
    )

    # Active painter brush metadata
    painter_active_brush: bpy.props.StringProperty(
        name="Active Brush",
        description="Currently selected painter brush",
        default=""
    )

    painter_target: bpy.props.EnumProperty(
        name="Brush Target",
        description="What the current brush will affect when applied",
        items=[
            ("crease", "Crease", "Affect creases only"),
            ("anchor", "Anchor", "Affect anchors only"),
            ("both", "Both", "Affect both creases and anchors"),
        ],
        default="both",
    )

    painter_brush_color: bpy.props.FloatVectorProperty(
        name="Brush Color",
        description="Overlay color used while painting the selection mask (RGBA)",
        subtype='COLOR', size=4, min=0.0, max=1.0,
        default=(0.1, 0.85, 1.0, 0.25),
    )

    painter_selection_rgb_eps: bpy.props.FloatProperty(
        name="Selection RGB Tolerance",
        description="Tolerance for detecting brush color mix vs initial display when deriving selection",
        default=0.08, min=0.0, max=1.0,
    )

    painter_selection_alpha_min: bpy.props.FloatProperty(
        name="Selection Alpha Min",
        description="Minimum alpha difference from init to consider as painted",
        default=0.02, min=0.0, max=1.0,
    )

    painter_brush_strength: bpy.props.FloatProperty(
        name="Brush Strength",
        description="Effective brush strength used for selection prediction",
        default=0.35, min=0.0, max=1.0,
    )

    def _toggle_painter(self, context):
        try:
            mesh_obj = self.mesh
        except Exception:
            return
        if mesh_obj is None:
            return
        if self.crease_painter_enabled:
            try:
                bpy.ops.object.mode_set(mode='VERTEX_PAINT')
            except Exception:
                pass
        else:
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass

    crease_painter_enabled: bpy.props.BoolProperty(
        name="Crease Painter",
        description="Toggle vertex paint mode to paint a mask for merge-to-edge brush",
        default=False,
        update=_toggle_painter,
    )
    
    # Crease Cleaner
    edge_crease_attr_to_merge_name: bpy.props.StringProperty(
        name="Edge Crease Attribute Name",
        description="The name of the edge crease id attribute to merge creases for.",
        default=""
    )
    
    def add_crease_layer(self, color_rgba, is_active):
        crease_layer = self.crease_layers.add()
        crease_layer.color = color_rgba
        crease_layer.is_active = is_active
        self.num_crease_layers += 1
        return crease_layer
    
    def add_crease_layer_from_threshold(self, threshold: AutoRemesherThresholdItem, is_active: bool = True, set_layer_id: bool = True):
        crease_layer = self.crease_layers.add()
        if set_layer_id:
            crease_layer.layer_id = threshold.layer_id
        crease_layer.color_attr_name = f"L{threshold.layer_id}_crease_color"
        crease_layer.color = threshold.color
        crease_layer.is_active = is_active
        self.num_crease_layers += 1
        return crease_layer

    def add_threshold(self, angle_deg: float, color_rgba):
        self.is_single_threshold = False
        threshold = self.multi_thresholds.add()
        threshold.angle_deg = angle_deg
        threshold.color = color_rgba
        self.num_thresholds += 1
        return threshold

    def sort_thresholds(self):
        """Reassign layer_id based on descending angle, without touching other values."""
        if self.is_single_threshold or len(self.multi_thresholds):
            pass
        # Sort thresholds by angle
        sorted_items = sorted(self.multi_thresholds, key=lambda t: t.angle_deg, reverse=True)
        # Update layer id
        for new_layer, t in enumerate(sorted_items):
            t.layer_id = new_layer
            
    
    is_edit_mode: bpy.props.BoolProperty(name="Edit Mode Enabled", default=False)
    edit_layer_id: bpy.props.IntProperty(name="Edit Layer Id", default=-1)