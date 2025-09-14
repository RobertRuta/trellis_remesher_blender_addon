from dataclasses import dataclass
from typing import Optional



@dataclass(frozen=True)
class _AutoRemesherAttrGroup:
    base_name: str
    domain: str
    data_type: str
    is_layered: bool
    description: str



@dataclass(frozen=True)
class AutoRemesherAttrGroups:
    CREASE_ID       = _AutoRemesherAttrGroup('crease_id',     'EDGE',   'INT8',       False, "")
    CREASE_FIELD    = _AutoRemesherAttrGroup('crease',        'EDGE',   'INT8',       False, "")
    COLOR_LAYER     = _AutoRemesherAttrGroup('layer_color',   'CORNER', 'BYTE_COLOR', True, "")
    COLOR_FINAL     = _AutoRemesherAttrGroup('final_color',   'CORNER', 'BYTE_COLOR', False, "")
    DISPLAY         = _AutoRemesherAttrGroup('display_color', 'CORNER', 'BYTE_COLOR', False, "")
    PAINT_INIT      = _AutoRemesherAttrGroup('init_painter_color', 'CORNER', 'BYTE_COLOR', False, "")
    ANCHOR_ID       = _AutoRemesherAttrGroup('anchor_id',     'POINT',  'INT8',       False, "")
    COLOR_ANCHOR    = _AutoRemesherAttrGroup('anchor_color',  'CORNER', 'BYTE_COLOR', False, "")
    POLYRAIL_ID     = _AutoRemesherAttrGroup('polyrail_id',   'POINT',  'INT',        False, "")
    POLYRAIL_SEQ_ID = _AutoRemesherAttrGroup('polyrail_seq',  'EDGE',   'INT',        False, "")

    @classmethod
    def match_spec(cls, domain: str, typ: str) -> Optional[_AutoRemesherAttrGroup]:
        """Return the spec matching (domain, type), or None if no match."""
        for spec in vars(cls).values():
            if isinstance(spec, _AutoRemesherAttrGroup):
                if spec.domain == domain and spec.data_type == typ:
                    return spec
        return None