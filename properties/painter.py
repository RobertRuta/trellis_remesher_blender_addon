import bpy



class AutoRemesherPainterProperties(bpy.types.PropertyGroup):
    
    current_state: bpy.props.EnumProperty(
        name="Crease Painter State",
        description="Current painter state",
        items=[
            ("UNINITALISED", "Uninitialised", "Uninitialised"), 
            ("PAINTING", "Painting", "Painting"),
        ],
        default='UNINITALISED'
    )