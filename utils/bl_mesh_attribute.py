import bpy
import numpy as np
from dataclasses import dataclass
from typing import Optional

from .validators import ensure_obj_valid_mesh
from .bl_attribute_groups import AutoRemesherAttrGroups



@dataclass(frozen=True)
class _AttrType:
    name: str
    value_name: str   # foreach component name: "value" | "vector" | "color"
    np_dtype: type
    shape: int



class _AttrTypeMetadata:
    FLOAT        = _AttrType("FLOAT",        "value",  np.float32, 1)
    INT          = _AttrType("INT",          "value",  np.int32,   1)
    INT8         = _AttrType("INT8",         "value",  np.int8,    1)
    BOOLEAN      = _AttrType("BOOLEAN",      "value",  np.bool_,   1)
    FLOAT_VECTOR = _AttrType("FLOAT_VECTOR", "vector", np.float32, 3)
    FLOAT_COLOR  = _AttrType("FLOAT_COLOR",  "color",  np.float32, 4)
    BYTE_COLOR   = _AttrType("BYTE_COLOR",   "color",  np.float16, 4)


    _BY_NAME = {
        t.name: t for t in (
            FLOAT, INT, INT8, BOOLEAN, FLOAT_VECTOR, FLOAT_COLOR, BYTE_COLOR
        )
    }


    @classmethod
    def get(cls, type_name: str) -> _AttrType:
        try:
            return cls._BY_NAME[type_name]
        except KeyError as e:
            raise ValueError(f"Unknown Blender attribute type: {type_name!r}") from e


    @classmethod
    def has(cls, type_name: str) -> bool:
        return type_name in cls._BY_NAME    
    
    
        
_VALID_DOMAINS = {'POINT', 'EDGE', 'FACE', 'CORNER', 'CURVE', 'INSTANCE'}



def _valid_domain(d):
    return d in _VALID_DOMAINS



def _valid_type(t):
    return _AttrTypeMetadata.has(t)



class BlenderMeshAttribute:
    """
    Thin utility around Blender 4.x Mesh Attribute API.

    Construction semantics:
      - BlenderMeshAttribute(mesh_obj, name[, domain, type], create=True/False)
          * If an attribute with `name` exists and matches optional filters,
            returns a bound instance.
          * If not found and create=True and (name, domain, type) are all given,
            the attribute is created; else a LookupError is raised.

      - BlenderMeshAttribute(mesh_obj, name=None, domain=?, type=?, create=False)
          * If `name` is omitted, tries to find a UNIQUE attribute matching the
            domain/type filters. If exactly one match, binds to it; otherwise
            raises LookupError (not found or ambiguous).
          * Creation requires name+domain+type; otherwise a LookupError is raised.

      - With attr_group:
          * Try fetch attribute from manager
    """

    def __init__(
        self,
        blender_mesh: bpy.types.Object,
        name: Optional[str] = None,
        domain: Optional[str] = None,
        data_type: Optional[str] = None,
        *,
        create: bool = True,
        attr_group: Optional[str] = None,
        layer_index: Optional[int] = None,
    ):
        from .bl_attributes_manager import get_manager
        # --- Ensure valid mesh ---
        mesh_obj = ensure_obj_valid_mesh(blender_mesh)
        mesh = mesh_obj.data if isinstance(mesh_obj, bpy.types.Object) else mesh_obj

        if attr_group is None and name is None:
            raise ValueError(
                "Must provide either `attr_group` or `name` when constructing BlenderMeshAttribute."
            )

        final_name: Optional[str] = None
        final_domain: Optional[str] = None
        final_type: Optional[str] = None

        # Case 1: Construct from attribute group name via manager
        if attr_group is not None:           
            if not hasattr(AutoRemesherAttrGroups, attr_group):
                raise ValueError(f"Unknown attribute group {attr_group!r}. ")
            
            group_spec = getattr(AutoRemesherAttrGroups, attr_group)
            
            # Try retrieve from manager
            manager = get_manager(mesh_obj)
            attr_info = manager.get(group_spec, layer_index)
            
            if attr_info is None:
                if not create:
                    raise LookupError(f"Attribute group {attr_group!r} not found on mesh {mesh.name!r}.")
                # Create the attribute
                try:
                    final_name = manager._name_for(group_spec, layer_index)
                    mesh.attributes.new(name=final_name, type=group_spec.data_type, domain=group_spec.domain)
                    attr_info = manager.get(group_spec, layer_index=layer_index)
                except Exception as e:
                    raise RuntimeError(
                        f"Failed to create attribute for group {attr_group!r} "
                        f"(domain={group_spec.domain}, type={group_spec.data_type})."
                    ) from e

            final_name, final_domain, final_type = attr_info["name"], attr_info["domain"], attr_info["data_type"]
            
        # Case 2: Construct from attribute name
        elif name:
            attr_info = mesh.attributes.get(name)
            if attr_info is None:
                if create and domain and data_type and _valid_domain(domain) and _valid_type(data_type):
                    try:
                        mesh.attributes.new(name=name, type=data_type, domain=domain)
                    except Exception as e:
                        raise RuntimeError(
                            f"Failed to create attribute {name!r} (domain={domain}, type={data_type})."
                        ) from e
                    final_name, final_domain, final_type = name, domain, data_type
                else:
                    raise LookupError(
                        f"Attribute {name!r} not found on mesh {mesh.name!r} "
                        f"and insufficient info to create (or create=False)."
                    )
            else:
                if (domain and attr_info.domain != domain) or (data_type and attr_info.data_type != data_type):
                    raise ValueError(
                        f"Attribute {name!r} exists but criteria mismatch: "
                        f"found (domain={attr_info.domain}, type={attr_info.data_type}) "
                        f"!= requested (domain={domain}, type={data_type})."
                    )
                final_name, final_domain, final_type = name, attr_info.domain, attr_info.data_type

        # Finalise
        self.mesh_obj = mesh_obj if isinstance(mesh_obj, bpy.types.Object) else None
        self.mesh = mesh
        self.name = final_name
        self.domain = final_domain
        self.data_type = final_type

        type_details = _AttrTypeMetadata.get(self.data_type)
        self.value_name = type_details.value_name
        self.np_dtype = type_details.np_dtype
        self.shape = type_details.shape

        # Register with manager
        try:
            attr_manager = get_manager(self.mesh_obj)
            attr_manager.register(self)
        except:
            pass


    def get_attribute(self):
        attr = self.mesh.attributes.get(self.name)
        if attr is None:
            raise ValueError(f"No attribute found on mesh {self.mesh.name!r} with name {self.name!r}.")
        return attr


    def __len__(self) -> int:
        attr = self.get_attribute()
        return len(attr.data)


    def get_data(self, out: Optional[np.ndarray] = None) -> np.ndarray:
        was_edit = self.mesh_obj.mode == 'EDIT'
        if was_edit:
            bpy.ops.object.mode_set(mode='OBJECT')
        try:
            attr = self.get_attribute()
            n = len(attr.data)
            if out is not None:
                out_arr = np.asarray(out)
                if self.shape == 1:
                    if out_arr.shape != (n,):
                        raise ValueError(f"Expected out shape {(n,)}, got {out_arr.shape}.")
                    target = out_arr
                else:
                    if out_arr.shape != (n, self.shape):
                        raise ValueError(f"Expected out shape {(n, self.shape)}, got {out_arr.shape}.")
                    target = out_arr.reshape(-1)
            else:
                flat_shape = n * self.shape
                target = np.empty(flat_shape, dtype=self.np_dtype)
            try:
                attr.data.foreach_get(self.value_name, target)
            except Exception as e:
                raise RuntimeError(
                    f"Failed to read data for attribute {self.name!r} (component {self.value_name!r})."
                ) from e
            if out is not None:
                return out
            if self.shape == 1:
                return target
            return target.reshape(n, self.shape)
        finally:
            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')


    def set_data(self, values: np.ndarray):
        attr = self.get_attribute()
        n = len(attr.data)
        values = np.asarray(values)
        if self.shape == 1:
            if values.shape != (n,):
                raise ValueError(f"Expected values shape {(n,)}, got {values.shape}.")
            flat = values.astype(self.np_dtype, copy=False)
        else:
            if values.shape != (n, self.shape):
                raise ValueError(f"Expected values shape {(n, self.shape)}, got {values.shape}.")
            flat = values.astype(self.np_dtype, copy=False).reshape(-1)
        try:
            attr.data.foreach_set(self.value_name, flat)
        except Exception as e:
            raise RuntimeError(
                f"Failed to write data for attribute {self.name!r} (component {self.value_name!r})."
            ) from e


    def clone(self, new_name: Optional[str] = None, overwrite: bool = False) -> "BlenderMeshAttribute":
        if new_name is None:
            new_name = f"clone_{self.name}"
        base = new_name
        if not overwrite:
            suffix = 1
            while self.mesh.attributes.get(new_name) is not None:
                new_name = f"{base}_{suffix}"
                suffix += 1
        existing = self.mesh.attributes.get(new_name)
        if existing is not None:
            if existing.domain != self.domain or existing.data_type != self.data_type:
                raise RuntimeError(
                    f"Cannot overwrite: attribute {new_name!r} exists with "
                    f"(domain={existing.domain}, type={existing.data_type}) != "
                    f"({self.domain}, {self.data_type})"
                )
            self.mesh.attributes.remove(existing)
        dest = BlenderMeshAttribute(self.mesh, name=new_name, domain=self.domain, data_type=self.data_type)
        src_vals = self.get_data()
        dest.set_data(src_vals)
        return dest


    def try_display(self) -> bool:        
        if self.domain != 'CORNER' or self.data_type not in {'FLOAT_COLOR', 'BYTE_COLOR'}:
            return False
        
        mesh = self.mesh
        display_attr = BlenderMeshAttribute(self.mesh_obj, attr_group="DISPLAY")
        
        src_values = self.get_data()
        if src_values.ndim != 2:
            return False
        if src_values.shape[1] == 3:
            alpha = np.ones((src_values.shape[0], 1), dtype=np.float32)
            color_buffer = np.concatenate([src_values.astype(np.float32, copy=False), alpha], axis=1)
        elif src_values.shape[1] == 4:
            color_buffer = src_values.astype(np.float32, copy=False)
        else:
            return False
        
        # Try set display attribute colour data
        try:
            display_attr.set_data(color_buffer)
        except Exception:
            return False
        
        # Set display attribute as active
        col_attrs = getattr(mesh, "color_attributes", None)
        if col_attrs is None:
            return True
        ok = False
        idx = -1
        color_attr_obj = None
        try:
            for i, a in enumerate(col_attrs):
                if getattr(a, "name", None) == display_attr.name:
                    idx = i
                    color_attr_obj = a
                    break
        except Exception:
            try:
                color_attr_obj = col_attrs.get(display_attr.name)
            except Exception:
                color_attr_obj = None
        if idx >= 0:
            if hasattr(col_attrs, "active_color_index"):
                try:
                    col_attrs.active_color_index = idx
                    ok = True
                except Exception:
                    pass
            if hasattr(col_attrs, "render_color_index"):
                try:
                    col_attrs.render_color_index = idx
                    ok = True
                except Exception:
                    pass
        if color_attr_obj is not None:
            if hasattr(col_attrs, "active_color"):
                try:
                    col_attrs.active_color = color_attr_obj
                    ok = True
                except Exception:
                    pass
            if hasattr(col_attrs, "render_color"):
                try:
                    col_attrs.render_color = color_attr_obj
                    ok = True
                except Exception:
                    pass
        return ok