import bpy


def ensure_obj_valid_mesh(obj) -> bpy.types.Object:
    """
    Ensure provided object is a Blender Object of type 'MESH'.

    Parameters
    ----------
    obj : Any
        Object expected to be a Blender Object of type 'MESH'.

    Returns
    -------
    bpy.types.Object
        The same object, validated.

    Raises
    ------
    TypeError
        If `obj` is not a Blender Object.
    ValueError
        If `obj` is not of type 'MESH'.
    """
    if not isinstance(obj, bpy.types.Object):
        raise TypeError(f"Expected bpy.types.Object, got {type(obj)}.")

    if obj.type != 'MESH':
        raise ValueError(f"Expected Object of type 'MESH', got {obj.type!r}.")
    
    if not hasattr(obj, "data"):
        raise AttributeError("Missing `data` attribute.")

    return obj