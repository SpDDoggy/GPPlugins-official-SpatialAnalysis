"""Vector pipeline. Input, working and output coordinate systems are kept separate."""
import math

import numpy as np
from pyproj import CRS, Transformer
import shapely as s

from geometry import geometry
from overlay import overlay, proximity, spatial_join
from sampling import sample
from vector_io import Layer, read, write

METRIC = {"nearest", "near_table", "distance_matrix", "nearest_join", "measure", "area", "length",
          "standard_distance", "standard_ellipse", "points_along_lines", "bearing"}
TOPOLOGY = {"invalid", "repair", "duplicates", "deduplicate"}


def metric_crs(source):
    crs = source.crs
    if crs is None:
        raise ValueError("输入缺少坐标系，无法按米计算")
    if crs.is_projected and math.isclose(crs.axis_info[0].unit_conversion_factor, 1):
        return crs
    x0,y0,x1,y1 = s.total_bounds(source.geoms)
    to_lonlat = Transformer.from_crs(crs, "EPSG:4326",always_xy=True)
    west,south,east,north = to_lonlat.transform_bounds(x0,y0,x1,y1,errcheck=True)
    if not 0 <= east-west <= 6 or not 0 <= north-south <= 6:
        raise ValueError("数据跨越范围较大，请先投影至合适的米制坐标系")
    return CRS.from_proj4(f"+proj=aeqd +lat_0={(south+north)/2} +lon_0={(east+west)/2} +datum=WGS84 +units=m +type=crs")


def input_layers(values, mode):
    if mode in ("merge","intersect","append"):
        specs = values.get("inputs") or [values.get("input"),values.get("overlay")]
        if len(specs) < 2 or not all(specs):
            raise ValueError("请至少选择两个输入图层")
    else:
        specs = [values["input"]]
        if values.get("overlay"):
            specs.append(values["overlay"])
    return [read(spec) for spec in specs]


def execute(job, values, tool):
    mode = values["algorithm"]
    job.progress(.05)
    layers = input_layers(values, mode)
    source = layers[0]
    original = source.crs
    job.progress(.16)
    for spec in tool["parameters"]:
        if spec["type"] != "field" or not values.get(spec["key"]):
            continue
        layer = layers[1 if spec["source"] == "overlay" else 0]
        if any(values[spec["key"]] not in row for row in layer.rows):
            raise ValueError(f"字段不存在：{values[spec['key']]}")

    if mode in ("merge","append","intersect","union","clip","erase","identity","update","symmetric_difference","split"):
        if any(len(np.unique(s.get_dimensions(layer.geoms))) > 1 for layer in layers):
            raise ValueError("请将混合几何图层拆分为点、线和面后再计算")
        if mode in ("merge","append") and len({s.get_dimensions(layer.geoms[0]) for layer in layers}) > 1:
            raise ValueError("合并和追加要求所有输入具有相同的几何维度")
    if mode not in TOPOLOGY:
        for layer in layers:
            invalid = np.flatnonzero(~s.is_valid(layer.geoms))
            if len(invalid):
                i = invalid[0]
                raise ValueError(f"发现 {len(invalid)} 个无效几何，首个源 ID {layer.rows[i]['sa_src']}，请先修复")
    unit = values.get("unit","米")
    distance = values.get("distance")
    if distance is not None:
        if unit not in ("米","千米","图层单位") or not math.isfinite(distance) or distance<=0:
            raise ValueError("距离必须为正数并使用米、千米或图层单位")
        if unit == "千米":
            values["distance"] *= 1000

    metric = mode in METRIC or (distance is not None and unit != "图层单位")
    working = metric_crs(source) if metric else original
    if distance is not None and unit == "图层单位" and metric:
        if source.crs != working:
            raise ValueError("该工具在当前坐标系下需要米制距离")
    if mode == "reproject":
        working = CRS.from_user_input(values["target_crs"]).to_2d()
    if working is not None:
        layers = [layer.project(working) for layer in layers]
    elif len(layers) > 1:
        raise ValueError("输入图层缺少坐标系，无法对齐多个数据源")
    source = layers[0]
    job.progress(.24)
    if mode == "append":
        keys = source.rows[0].keys()
        output = [(g,{k:r.get(k) for k in keys}) for data in layers for g,r in zip(data.geoms,data.rows)]
    elif mode in ("intersect","union","clip","erase","identity","update","symmetric_difference","merge","split"):
        output = overlay(layers, mode, values, job)
    elif mode in ("spatial_join","spatial_summary","extract_location"):
        output = spatial_join(source, layers[1], mode, values, job)
    elif mode in ("nearest","near_table","distance_matrix","nearest_join"):
        output = proximity(source, layers[1], mode, values, job)
    elif mode in ("random_points","fishnet","hexagons","cluster"):
        output = sample(source,mode,values,job)
    elif mode == "snap":
        reference = s.union_all(layers[1].geoms)
        output = zip(s.snap(source.geoms,reference,values["distance"]), source.rows)
    elif mode == "reproject":
        output = zip(source.geoms,source.rows)
    else:
        output = geometry(source, mode, values, job)

    job.progress(.82)
    geoms, rows = [], []
    for shape, props in output:
        geoms.append(shape)
        rows.append(props)
    result = Layer(np.asarray(geoms,dtype=object), rows, working)
    if mode not in TOPOLOGY and not np.all(s.is_valid(result.geoms)):
        raise ValueError("结果存在无效几何，请检查输入或调整参数")
    if mode != "reproject" and working != original:
        result = result.project(original)
    job.progress(.89)
    response = write(job, values, result.geoms, result.rows, result.crs)
    response.update(algorithm=mode, inputs=[len(layer.rows) for layer in layers],
                    analysis_crs=working.to_string() if working else None)
    return response

