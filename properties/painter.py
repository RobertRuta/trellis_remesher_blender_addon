import bpy



class SketchRemesherPainterProperties(bpy.types.PropertyGroup):
    
    current_state: bpy.props.EnumProperty(
        name="Crease Painter State",
        description="Current painter state",
        items=[
            ("UNINITALISED", "Uninitialised", "Uninitialised"), 
            ("PAINTING", "Painting", "Painting"),
        ],
        default='UNINITALISED'
    )

    def _on_active_brush_changed(self, context):
        try:
            v = getattr(self, "active_brush", "NONE")
            if v == 'NONE':
                bpy.ops.crease_painter.clear_selection()
                return
            if v == 'DELETE':
                bpy.ops.crease_painter.delete_brush()
                return
            if v == 'CONNECT':
                bpy.ops.crease_painter.connect_brush()
                return
            if v == 'MERGE':
                bpy.ops.crease_painter.merge_brush()
                return
            if v == 'EXTEND':
                bpy.ops.crease_painter.extend_brush()
                return
            if v == 'MOVE':
                bpy.ops.crease_painter.move_brush()
                return
        except Exception:
            pass

    active_brush: bpy.props.EnumProperty(
        name="Active Brush",
        description="Currently selected painter brush",
        items=[
            ('NONE',    'None',    'No brush active'),
            ('DELETE',  'Delete',  'Delete brush'),
            ('CONNECT', 'Connect', 'Connect brush'),
            ('MERGE',   'Merge',   'Merge brush'),
            ('EXTEND',  'Extend',  'Extend crease in straight line within selection'),
            ('MOVE',    'Move',    'Move selected creases from active layer to next layer'),
        ],
        default='NONE',
        update=_on_active_brush_changed,
    )