"""Read local vector features and worker snapshots. Write single-layer GeoPackage results."""
from dataclasses import dataclass
import math
from pathlib import Path
import re
import warnings

import numpy as np
import pyogrio
from pyproj import CRS, Transformer
import shapely as s


@dataclass
class Layer:
    geoms: np.ndarray
    rows: list[dict]
    crs: CRS | None

    def project(self, target):
        if self.crs is None or target is None:
            raise ValueError("跨图层计算需要两个图层均有坐标系")
        target = CRS.from_user_input(target).to_2d()
        if self.crs.equals(target, ignore_axis_order=True):
            return self
        convert = Transformer.from_crs(self.crs, target, always_xy=True, allow_ballpark=False)
        geoms = s.transform(self.geoms, convert.transform, interleaved=False)
        _check_coords(geoms)
        return Layer(geoms, self.rows, target)


def _check_coords(geoms):
    if not np.isfinite(s.get_coordinates(geoms)).all():
        raise ValueError("几何中存在非有限坐标，检查坐标系和数据范围")


def _crs(text):
    return CRS.from_user_input(text).to_2d() if text else None


def _snapshot(feature):
    kind = str(feature["type"]).lower()
    parts = [[(v["x"], v["y"]) for v in p["coordinates"]] for p in feature["parts"]]
    if not parts or not all(parts):
        raise ValueError(f"缺失几何，源 ID {feature['id']}")
    if "point" in kind:
        points = [pt for part in parts for pt in part]
        return s.Point(points[0]) if len(points) == 1 else s.MultiPoint(points)
    if "line" in kind:
        return s.LineString(parts[0]) if len(parts) == 1 else s.MultiLineString(parts)
    if "polygon" in kind:
        rings = [s.LinearRing(p) for p in parts]
        if not all(s.is_ring(rings)):
            raise ValueError(f"快照包含无效面环，源 ID {feature['id']}")
        area = s.build_area(s.MultiLineString(rings))
        if area.is_empty or not area.is_valid or not math.isclose(area.length, sum(s.length(rings)), rel_tol=1e-8):
            raise ValueError(f"无法完整重建快照面，源 ID {feature['id']}")
        return area
    raise ValueError(f"不支持的几何类型 {kind}")


def _scalar(v):
    v = v.item() if isinstance(v, np.generic) else v
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, bytes):
        raise ValueError("输入含二进制字段，无法无损写入")
    return v


def unique(name, names):
    if name.casefold() not in names:
        return name
    i = 2
    while f"{name}_{i}".casefold() in names:
        i += 1
    return f"{name}_{i}"


def read(spec):
    if not isinstance(spec, dict):
        raise ValueError("输入需要图层对象")
    if isinstance(spec.get("features"), list):
        features = spec["features"]
        if not features:
            raise ValueError("快照没有要素")
        geoms = np.asarray([_snapshot(f) for f in features], dtype=object)
        _check_coords(geoms)
        return Layer(geoms, [{"sa_src": f["id"]} for f in features], _crs(spec.get("crs")))

    path = Path(spec["path"])
    if not path.is_absolute() or not path.exists():
        raise ValueError(f"找不到本地数据源 {path}")
    if path.suffix.lower() not in (".gdb", ".gpkg", ".shp", ".geojson", ".json", ".fgb"):
        raise ValueError("支持 GDB、GeoPackage、SHP、GeoJSON 和 FlatGeobuf；其他格式请先创建源几何快照")
    layer = spec.get("layer")
    if path.suffix.lower() in (".gdb", ".gpkg"):
        # GeoPreviewer table_id is not the OGR layer offset.
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Measured .*")
            candidates = [name for name, geom_type in pyogrio.list_layers(path) if geom_type]
        if not layer and len(candidates) == 1:
            layer = candidates[0]
        if layer not in candidates:
            raise ValueError(f"请指定数据源中准确的图层名：{', '.join(candidates[:10])}")
    else:
        layer = None

    ids = spec.get("ids")
    if ids is not None:
        if not ids or any(type(fid) is not int for fid in ids):
            raise ValueError("选择集为空或要素编号无效")
        ids = sorted(set(ids))
    meta, fids, wkb, fields = pyogrio.raw.read(path, layer=layer, fids=ids,
                                               return_fids=True, force_2d=True, datetime_as_string=True)
    if wkb is None or not len(wkb):
        raise ValueError("没有可用的源要素")
    if ids is not None and sorted(fids.tolist()) != ids:
        raise ValueError("未能完整读取选择集，请重新选择")
    geoms = s.from_wkb(wkb)
    _check_coords(geoms)
    if np.any(s.is_missing(geoms) | s.is_empty(geoms)):
        raise ValueError("输入含空几何，请先检查源数据")
    names = meta["fields"].tolist()
    fid_name = unique("sa_src", {k.casefold() for k in names})
    rows = [{fid_name: int(fid), **{name: _scalar(arr[i]) for name, arr in zip(names, fields, strict=True)}}
            for i, fid in enumerate(fids)]
    return Layer(geoms, rows, _crs(meta.get("crs")))


def _column(values):
    present = [v for v in values if v is not None]
    if present and all(isinstance(v, (int, bool)) for v in present):
        return np.array([0 if v is None else v for v in values], dtype="int64")
    if present and all(isinstance(v, (int, float, bool)) for v in present):
        arr = np.array(values, dtype="float64")
        if np.isinf(arr).any():
            raise ValueError("无法输出无穷值字段")
        return arr
    return np.array([None if v is None else str(v) for v in values], dtype=object)


def write(job, values, geoms, rows, crs):
    geoms = np.asarray(geoms, dtype=object)
    if len(geoms) != len(rows):
        raise ValueError("输出几何和属性数量不一致")
    if np.any(s.is_missing(geoms) | s.is_empty(geoms)):
        raise ValueError("运算产生空几何，无法完整输出")
    _check_coords(geoms)
    name = str(values.get("output_name") or values.get("algorithm") or "result").strip()
    if name.lower().endswith(".gpkg"):
        name = name[:-5]
    if not name or len(name) > 112 or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith((".", " ")):
        raise ValueError("请填写有效的输出图层名称")
    output = job.output_path(name + ".gpkg")
    if not isinstance(output, Path):
        output = Path(output)
    if output.exists():
        raise ValueError("结果已存在")
    names = list(dict.fromkeys(k for row in rows for k in row))
    cols, masks = [], []
    used = set()
    for k in names:
        if k.casefold() in used:
            raise ValueError(f"字段大小写冲突：{k}")
        used.add(k.casefold())
        data = [_scalar(row.get(k)) for row in rows]
        cols.append(_column(data))
        masks.append(np.array([v is None for v in data], dtype=bool))
    layer = name if not name.casefold().startswith(("sqlite_", "gpkg_")) else "result"
    geometry_types = {g.geom_type for g in geoms}
    shape_type = next(iter(geometry_types)) if len(geometry_types) == 1 else "Unknown"
    if geometry_types in ({"Polygon", "MultiPolygon"}, {"LineString", "MultiLineString"}, {"Point", "MultiPoint"}):
        geoms = np.array([s.multipoints([g]) if g.geom_type == "Point" else
                          s.multilinestrings([g]) if g.geom_type == "LineString" else
                          s.multipolygons([g]) if g.geom_type == "Polygon" else g for g in geoms])
        shape_type = geoms[0].geom_type
    pyogrio.raw.write(output, s.to_wkb(geoms), cols, names, field_mask=masks,
                      layer=layer, driver="GPKG", geometry_type=shape_type,
                      layer_options={"FID": unique("fid", used), "GEOMETRY_NAME": unique("geom", used)},
                      crs=crs.to_wkt() if crs else None)
    info = pyogrio.read_info(output, layer=layer)
    if info["features"] != len(geoms) or info["fields"].tolist() != names:
        raise ValueError("输出数据校验失败")
    return {"path": str(output.resolve()), "layer": layer, "count": len(geoms),
            "geometry_type": shape_type, "crs": crs.to_string() if crs else None,
            "field_count": len(names), "dimensions": 2}

