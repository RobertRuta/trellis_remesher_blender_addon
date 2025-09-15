import bpy
import numpy as np
from typing import Dict, Optional, Union

from .bl_mesh_attribute import BlenderMeshAttribute
from .validators import ensure_obj_valid_mesh
from .bl_attribute_groups import SketchRemesherAttrGroups, _SketchRemesherAttrGroup



class SketchRemesherAttributeManager:
    """
    Singleton that:
      - Enforces naming conventions per logical group
      - Validates (domain, type)
      - Tracks created attributes per mesh datablock
    """

    _prefix = "ar_"

    def __init__(self, mesh_obj:bpy.types.Object, auto_sync: bool = True):
        self.mesh_obj = ensure_obj_valid_mesh(mesh_obj)
        self.mesh = self.mesh_obj.data
        self.registry: Dict[str, Dict] = {}
        if auto_sync:
            self.sync()

    def sync(self):
        """Scan mesh attributes and rebuild registry from scratch."""
        self.registry.clear()

        for raw_attr in self.mesh.attributes:
            # 1. Try match spec
            spec = SketchRemesherAttrGroups.match_spec(raw_attr.domain, raw_attr.data_type)

            # 2. If it’s one of ours, parse possible layer index
            if spec:
                layer_index = None
                if spec.is_layered:
                    layer_index = self._parse_layer_index(raw_attr.name, spec.base_name)

                try:
                    wrapped = BlenderMeshAttribute(
                        self.mesh_obj,
                        name=raw_attr.name,
                        domain=raw_attr.domain,
                        type=raw_attr.data_type,
                        layer_index=layer_index,
                        create=False,
                    )
                except Exception:
                    wrapped = raw_attr
                self.register(wrapped)
            else:
                # Foreign attribute, leave as raw
                self.register(raw_attr)
                
    
    def _parse_layer_index(self, name: str, base_name: str) -> Optional[int]:
        """
        Extract layer index from our naming convention: 'ar_L{index}_{base_name}'
        Returns int or None.
        """
        prefix = f"{self._prefix}L"
        if name.startswith(prefix):
            try:
                rest = name[len(prefix):]
                idx_str, rest = rest.split("_", 1)
                if rest.startswith(base_name):
                    return int(idx_str)
            except Exception:
                return None
        return None

    
    def register(self, attr: Union[BlenderMeshAttribute, bpy.types.Attribute]):
        """Add an attribute (wrapped or raw) to the registry."""

        if isinstance(attr, BlenderMeshAttribute):
            if attr.mesh != self.mesh:
                raise ValueError("BlenderMeshAttribute belongs to a different mesh.")
            raw_attr = attr.get_attribute()
            obj = attr
        elif isinstance(attr, bpy.types.Attribute):
            if attr.id_data != self.mesh:
                raise ValueError("Attribute belongs to a different mesh.")
            raw_attr = attr
            obj = attr
        else:
            raise TypeError(f"Unsupported attribute type: {type(attr)}")

        # Early exit if already in registry
        if raw_attr.name in self.registry:
            return self.registry[raw_attr.name]

        spec = SketchRemesherAttrGroups.match_spec(raw_attr.domain, raw_attr.data_type)

        self.registry[raw_attr.name] = {
            "name": raw_attr.name,
            "group": None if spec is None else spec.base_name.upper(),
            "group_meta": spec,
            "domain": raw_attr.domain,
            "data_type": raw_attr.data_type,
        }

        return obj

        
        
    def get(self, group: _SketchRemesherAttrGroup, layer_index: Optional[int] = None) -> Optional[bpy.types.Attribute]:
        """
        Return the bpy.types.Attribute (or BlenderMeshAttribute if wrapped) corresponding
        to the given SketchRemesherAttrGroup and optional layer_index.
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

        return self.registry[expected_name]
        
        
    def delete_custom_attributes(
        self,
        attr_group: Optional[
            Union[_SketchRemesherAttrGroup, str, list, tuple, set]
        ] = None,
    ):
        """
        Remove SketchRemesher-managed attributes from the mesh.

        Args:
            attr_group:
                - None → remove all custom attributes
                - str → name of an SketchRemesherAttrGroups constant (e.g. "COLOR_LAYER")
                - _SketchRemesherAttrGroup → remove only that spec
                - list/tuple/set of the above → remove multiple
        """
        # Normalize into a set of target specs
        target_specs = set()

        def _resolve_one(group):
            if isinstance(group, _SketchRemesherAttrGroup):
                return group
            elif isinstance(group, str):
                if hasattr(SketchRemesherAttrGroups, group):
                    return getattr(SketchRemesherAttrGroups, group)
                raise ValueError(f"Unknown SketchRemesher group string: {group}")
            else:
                raise TypeError("Each attr_group must be str or _SketchRemesherAttrGroup")

        if attr_group is None:
            target_specs = None  # special case: remove all
        elif isinstance(attr_group, (list, tuple, set)):
            for g in attr_group:
                target_specs.add(_resolve_one(g))
        else:
            target_specs.add(_resolve_one(attr_group))

        # Iterate over registry and remove
        removed_count = 0
        for name, entry in list(self.registry.items()):
            if entry["group_meta"] is None:
                continue

            if target_specs is None or entry["group_meta"] in target_specs:
                try:
                    self.mesh.attributes.remove(self.mesh.attributes[name])
                    removed_count += 1
                except Exception as e:
                    print(f"Warning: failed to remove attribute {name}: {e}")

        # Refresh registry
        self.sync()
        
        return removed_count

        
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
        
        
    def _name_for(self, group: _SketchRemesherAttrGroup, layer_index: Optional[int] = None) -> str:
        if group.is_layered:
            if layer_index is None:
                raise ValueError(f"Group {group.base_name} is layered; layer_index is required.")
            if group is SketchRemesherAttrGroups.COLOR_LAYER:
                return f"{self._prefix}L{layer_index}_{group.base_name}"
            return f"{self._prefix}L{layer_index}_{group.base_name}"
        return f"{self._prefix}{group.base_name}"
    


_MANAGER_MESH_CACHE: Dict[int, SketchRemesherAttributeManager] = {}



def get_manager(mesh_obj: bpy.types.Object) -> SketchRemesherAttributeManager:
    mesh_obj = ensure_obj_valid_mesh(mesh_obj)
    mid = mesh_obj.as_pointer()
    # if mid not in _MANAGER_MESH_CACHE:
    #     _MANAGER_MESH_CACHE[mid] = SketchRemesherAttributeManager(mesh_obj)
    # return _MANAGER_MESH_CACHE[mid]
    return SketchRemesherAttributeManager(mesh_obj)