from dataclasses import dataclass
from typing import Optional



@dataclass(frozen=True)
class _SketchRemesherAttrGroup:
    base_name: str
    domain: str
    data_type: str
    is_layered: bool
    description: str



@dataclass(frozen=True)
class SketchRemesherAttrGroups:
    CREASE_ID       = _SketchRemesherAttrGroup('crease_id',     'EDGE',   'INT8',       False, "")
    CREASE_FIELD    = _SketchRemesherAttrGroup('crease',        'EDGE',   'INT8',       False, "")
    COLOR_LAYER     = _SketchRemesherAttrGroup('layer_color',   'CORNER', 'BYTE_COLOR', True, "")
    COLOR_FINAL     = _SketchRemesherAttrGroup('final_color',   'CORNER', 'BYTE_COLOR', False, "")
    DISPLAY         = _SketchRemesherAttrGroup('display_color', 'CORNER', 'BYTE_COLOR', False, "")
    PAINT_INIT      = _SketchRemesherAttrGroup('init_painter_color', 'CORNER', 'BYTE_COLOR', False, "")
    ANCHOR_ID       = _SketchRemesherAttrGroup('anchor_id',     'POINT',  'INT8',       False, "")
    COLOR_ANCHOR    = _SketchRemesherAttrGroup('anchor_color',  'CORNER', 'BYTE_COLOR', False, "")
    POLYRAIL_ID     = _SketchRemesherAttrGroup('polyrail_id',   'POINT',  'INT',        False, "")
    POLYRAIL_SEQ_ID = _SketchRemesherAttrGroup('polyrail_seq',  'EDGE',   'INT',        False, "")

    @classmethod
    def match_spec(cls, domain: str, typ: str) -> Optional[_SketchRemesherAttrGroup]:
        """Return the spec matching (domain, type), or None if no match."""
        for spec in vars(cls).values():
            if isinstance(spec, _SketchRemesherAttrGroup):
                if spec.domain == domain and spec.data_type == typ:
                    return spec
        return None