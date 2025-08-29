import bpy
import numpy as np
from typing import Dict, Optional, Union
from dataclasses import dataclass
from .bl_mesh_attribute import BlenderMeshAttribute
from .validators import ensure_obj_valid_mesh



@dataclass(frozen=True)
class AutoRemesherAttrGroup:
    base_name: str
    domain: str
    type: str
    is_layered: bool
    description: str



@dataclass(frozen=True)
class AutoRemesherAttrGroups:
    CREASE_ID       = AutoRemesherAttrGroup('crease_id',     'EDGE',   'INT8',       False, "")
    CREASE_FIELD    = AutoRemesherAttrGroup('crease',        'EDGE',   'INT8',       False, "")
    COLOR_LAYER     = AutoRemesherAttrGroup('crease_color',  'CORNER', 'BYTE_COLOR', True, "")
    CREASE_DEGREE   = AutoRemesherAttrGroup('crease_degree', 'CORNER', 'INT8',       True, "")
    POLYRAIL_ID     = AutoRemesherAttrGroup('polyrail_id',   'EDGE',   'INT',        False, "")
    POLYRAIL_SEQ_ID = AutoRemesherAttrGroup('polyrail_seq',  'EDGE',   'INT',        False, "")

    @classmethod
    def match_spec(cls, domain: str, typ: str) -> Optional[AutoRemesherAttrGroup]:
        """Return the spec matching (domain, type), or None if no match."""
        for spec in vars(cls).values():
            if isinstance(spec, AutoRemesherAttrGroup):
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
        wrap it in a BlenderMeshAttribute and store group/meta.
        Otherwise, register it as a native attribute.
        """
        if isinstance(attr, BlenderMeshAttribute):
            if attr.mesh != self.mesh:
                raise ValueError("BlenderMeshAttribute belongs to a different mesh.")
            raw_attr = attr.get_attribute()
            obj = attr  # already wrapped
        elif isinstance(attr, bpy.types.Attribute):
            if attr.id_data != self.mesh:
                raise ValueError("Attribute belongs to a different mesh.")
            raw_attr = attr
            obj = attr  # may get wrapped below
        else:
            raise TypeError(f"Unsupported attribute type: {type(attr)}")

        # Match against known specs
        spec = AutoRemesherAttrGroups.match_spec(raw_attr.domain, raw_attr.data_type)

        if spec is not None:
            # wrap raw attribute if needed
            if isinstance(obj, bpy.types.Attribute):
                obj = BlenderMeshAttribute(self.mesh, raw_attr.name)
            # naming enforcement
            layer_id = getattr(obj, "layer_index", None)
            expected_name = self._name_for(spec, layer_id)
            if not raw_attr.name.startswith(expected_name):
                raise ValueError(
                    f"Attribute {raw_attr.name!r} does not follow naming convention "
                    f"for group {spec.base_name!r}, expected prefix {expected_name!r}."
                )

        self.registry[raw_attr.name] = {
            "attr": obj,                        # BlenderMeshAttribute (if custom) or raw bpy.types.Attribute
            "raw_attr": raw_attr,
            "group": None if spec is None else spec.base_name.upper(),
            "group_meta": spec,
            "domain": raw_attr.domain,
            "type": raw_attr.data_type,
        }
        
        
    def get(self, group: AutoRemesherAttrGroup, layer_index: Optional[int] = None) -> Optional[bpy.types.Attribute]:
        """
        Return the bpy.types.Attribute (or BlenderMeshAttribute if wrapped) corresponding
        to the given AutoRemesherAttrGroup and optional layer_index.
        If not found, return None.
        """
        expected_name = self._name_for(group, layer_index)
        # Direct lookup by name
        attr = self.mesh.attributes.get(expected_name)
        if attr is None:
            return None

        # Ensure registry is up to date
        if expected_name not in self.registry:
            self.register(attr)

        return self.registry[expected_name]["attr"]
        
        
    def delete_custom_attributes(self, attr_group: Optional[Union[AutoRemesherAttrGroup, str]] = None):
        """
        Remove AutoRemesher-managed attributes from the mesh.

        Args:
            attr_group: If None, remove all custom attributes.
                        If str, interpreted as the name of an AutoRemesherAttrGroups constant
                            (e.g. "COLOR_LAYER").
                        If _AutoRemesherAttrGroup, remove only attributes matching that spec.
        """
        # Resolve target spec
        target_spec = None
        if isinstance(attr_group, AutoRemesherAttrGroup):
            target_spec = attr_group
        elif isinstance(attr_group, str):
            if hasattr(AutoRemesherAttrGroups, attr_group):
                target_spec = getattr(AutoRemesherAttrGroups, attr_group)
            else:
                raise ValueError(f"Unknown AutoRemesher group string: {attr_group}")
        elif attr_group is not None:
            raise TypeError("`attr_group` must be None, str, or _AutoRemesherAttrGroup")

        # Iterate over registry and remove
        for name, entry in list(self.registry.items()):
            if entry["group_meta"] is None:
                continue

            if target_spec is None or entry["group_meta"] == target_spec:
                try:
                    self.mesh.attributes.remove(self.mesh.attributes[name])
                except Exception as e:
                    print(f"Warning: failed to remove attribute {name}: {e}")

        # Refresh registry
        self.sync()

        
    def delete_all_registered_attributes(self):
        """ Remove all attributes currently in the registry from the mesh, then update the registry. """
        for name, entry in list(self.registry.items()):
            try:
                if name in self.mesh.attributes:
                    self.mesh.attributes.remove(self.mesh.attributes[name])
            except Exception as e:
                print(f"Warning: failed to remove attribute {name}: {e}")

        # Update registry
        self.sync()
        
        
    def _name_for(self, group: AutoRemesherAttrGroup, layer_index: Optional[int] = None) -> str:
        if group.is_layered:
            if layer_index is None:
                raise ValueError(f"Group {group.base_name} is layered; layer_index is required.")
            if group is AutoRemesherAttrGroups.COLOR_LAYER:
                return f"{self._prefix}L{layer_index}_{group.base_name}"
            return f"{self._prefix}L{layer_index}_{group.base_name}"
        return f"{self._prefix}{group.base_name}"
    


_MANAGER_MESH_CACHE: Dict[int, AutoRemesherAttributeManager] = {}



def get_manager(mesh: bpy.types.Mesh) -> AutoRemesherAttributeManager:
    mid = mesh.as_pointer()
    if mid not in _MANAGER_MESH_CACHE:
        _MANAGER_MESH_CACHE[mid] = AutoRemesherAttributeManager(mesh)
    return _MANAGER_MESH_CACHE[mid]