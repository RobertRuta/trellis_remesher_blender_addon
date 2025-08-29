import bpy
import numpy as np
from typing import Dict, Optional, Union
from dataclasses import dataclass
from .bl_mesh_attribute import BlenderMeshAttribute
from .validators import ensure_obj_valid_mesh



@dataclass(frozen=True)
class _AutoRemesherAttrGroupMetadata:
    base_name: str
    domain: str
    type: str
    is_layered: bool
    description: str



@dataclass(frozen=True)
class AutoRemesherAttrGroups:
    CREASE_ID       = _AutoRemesherAttrGroupMetadata('crease_id',     'EDGE',   'INT8',       False, "")
    CREASE_FIELD    = _AutoRemesherAttrGroupMetadata('crease',        'EDGE',   'INT8',       False, "")
    COLOR_LAYER     = _AutoRemesherAttrGroupMetadata('crease_color',  'CORNER', 'BYTE_COLOR', True, "")
    CREASE_DEGREE   = _AutoRemesherAttrGroupMetadata('crease_degree', 'CORNER', 'INT8',       True, "")
    POLYRAIL_ID     = _AutoRemesherAttrGroupMetadata('polyrail_id',   'EDGE',   'INT',        False, "")
    POLYRAIL_SEQ_ID = _AutoRemesherAttrGroupMetadata('polyrail_seq',  'EDGE',   'INT',        False, "")

    @classmethod
    def match_spec(cls, domain: str, typ: str) -> Optional[_AutoRemesherAttrGroupMetadata]:
        """Return the spec matching (domain, type), or None if no match."""
        for spec in vars(cls).values():
            if isinstance(spec, _AutoRemesherAttrGroupMetadata):
                if spec.domain == domain and spec.type == typ:
                    return spec
        return None



class AutoRemesherAttributeManager:
    """
    Singleton that:
      - Enforces naming conventions per logical group
      - Validates (domain, type)
      - Tracks created attributes per mesh datablock
    """

    _prefix = "ar_"

    def __init__(self, mesh: Union[bpy.types.Object, bpy.types.Mesh], auto_sync: bool = True):
        self.mesh = ensure_obj_valid_mesh(mesh)
        self.registry: Dict[str, Dict] = {}
        if auto_sync:
            self.sync()


    def sync(self):
        """Scan mesh attributes and rebuild registry."""
        self.registry.clear()
        for attr in self.mesh.attributes:
            self.register(attr)

    
    def register(self, attr: Union[BlenderMeshAttribute, bpy.types.Attribute]):
        """
        Add a BlenderMeshAttribute or raw bpy.types.Attribute to the registry.

        If it matches an AutoRemesher group (via domain/type),
        keep/construct a BlenderMeshAttribute and store group/meta.
        Otherwise, register it as a native attribute.
        """
        if isinstance(attr, BlenderMeshAttribute):
            if attr.mesh != self.mesh:
                raise ValueError("BlenderMeshAttribute belongs to a different mesh.")
            raw_attr = attr.get_attribute()
        elif isinstance(attr, bpy.types.Attribute):
            if attr.id_data != self.mesh:
                raise ValueError("Attribute belongs to a different mesh.")
            raw_attr = attr
        else:
            raise TypeError(f"Unsupported attribute type: {type(attr)}")

        # Match against known specs
        spec = AutoRemesherAttrGroups.match_spec(raw_attr.domain, raw_attr.data_type)
        is_custom = spec is not None

        # If it’s a raw attribute but matches a custom group → wrap it
        if is_custom and isinstance(obj, bpy.types.Attribute):
            obj = BlenderMeshAttribute(self.mesh, raw_attr.name)

        self.registry[raw_attr.name] = {
            "attr": attr,
            "raw_attr": raw_attr,
            "group": None if spec is None else spec.base_name.upper(),
            "group_meta": spec,
            "domain": raw_attr.domain,
            "type": raw_attr.data_type,
        }
        
        
    def delete_custom_attributes(self):
        """
        Remove all custom AutoRemesher-managed attributes from the mesh and update the registry.
        """
        to_remove = [
            name for name, entry in self.registry.items()
            if entry["group_meta"] is not None  # Means it's one of our attributes
        ]

        for name in to_remove:
            try:
                self.mesh.attributes.remove(self.mesh.attributes[name])
            except Exception as e:
                print(f"Warning: failed to remove attribute {name}: {e}")

        # Update registry
        self.sync()
        
        
    def delete_all_registed_attributes(self):
        """
        Remove all custom AutoRemesher-managed attributes from the mesh and update the registry.
        """
        for registered_attr in self.register:
            name = registered_attr["attr"].name
            try:
                self.mesh.attributes.remove(self.mesh.attributes[name])
            except Exception as e:
                print(f"Warning: failed to remove attribute {name}: {e}")
                
        # Update registry
        self.sync()
