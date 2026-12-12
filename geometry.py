"""Geometry construction, conversion, measurement and topology checks."""
import math
import operator
import numpy as np
import shapely as s
from overlay import grouped, pieces, tick, add_fields, renamed, select

OPS = {"等于": operator.eq, "不等于": operator.ne, "大于":operator.gt, "小于":operator.lt,
       "大于等于":operator.ge, "小于等于":operator.le, "包含文本":lambda value, query: str(query) in str(value)}
CALCULATIONS = {"加":operator.add, "减":operator.sub, "乘":operator.mul, "除":operator.truediv}


def numeric_equal_or_filter(v, expression, op):
    if v is None:
        return False
    return OPS[op](v, float(expression) if isinstance(v, (int,float)) and op != "包含文本" else expression)


def smooth(geom, steps):
    # Chaikin corner cutting with fixed endpoints and closed rings.
    def curve(coords, closed):
        points = np.asarray(coords)
        if len(points)*(2**steps) > 2000000:
            raise ValueError("平滑后顶点过多，请减少迭代次数")
        for _ in range(steps):
            a, b = points[:-1], points[1:]
            mid = np.stack((.75*a+.25*b, .25*a+.75*b), axis=1).reshape(-1, 2)
            points = np.vstack((mid, mid[0])) if closed else np.vstack((points[0], mid, points[-1]))
        return points
    if geom.geom_type == "LineString":
        return s.LineString(curve(geom.coords, geom.is_closed))
    if geom.geom_type == "Polygon":
        return s.Polygon(curve(geom.exterior.coords,True),
                         [curve(hole.coords,True) for hole in geom.interiors])
    if geom.geom_type in ("MultiLineString","MultiPolygon"):
        return type(geom)([smooth(g,steps) for g in geom.geoms])
    raise ValueError("仅支持线和面要素平滑")


def geometry(source, mode, values, job):
    geoms, rows = source.geoms, source.rows
    dist = values.get("distance", 0)
    group = values.get("field")
    count = int(values.get("count",1))
    out = []
    if mode in ("buffer", "multi_ring_buffer"):
        segments = int(values.get("segments", 16))
        if segments < 1 or segments > 256 or count < 1 or count > 1000:
            raise ValueError("每象限线段数范围为 1–256，环数范围为 1–1000")
        if values.get("dissolve"):
            geoms, rows = [s.union_all(geoms)], [{}]
        names = add_fields(rows, ["from_dist","to_dist"])
        if len(rows)*count > 2_000_000:
            raise ValueError("缓冲区输出超过 200 万项，请分批计算")
        for i, (geom, attrs) in enumerate(zip(geoms, rows)):
            tick(job,len(rows),i)
            previous = None
            for n in range(1, count + 1):
                shape = geom.buffer(n*dist,quad_segs=segments)
                result = shape.difference(previous) if previous is not None else shape
                previous = shape
                out.append((result, attrs | renamed({"from_dist":(n-1)*dist,"to_dist":n*dist}, names)))
        return out

    if mode == "lines_to_polygons":
        if not np.all(s.get_dimensions(geoms)==1):
            raise ValueError("线转面需要线图层")
        return [(poly,{}) for poly in s.polygonize(s.get_parts(s.node(s.union_all(geoms)))).geoms]
    if mode in ("voronoi", "delaunay"):
        coords = np.unique(s.get_coordinates(geoms),axis=0)
        if len(coords) < (2 if mode == "voronoi" else 3):
            raise ValueError("不重复的顶点数量不足")
        points = s.MultiPoint(coords)
        shapes = s.voronoi_polygons(points,ordered=True) if mode == "voronoi" else s.delaunay_triangles(points)
        return [(g, {"site_x":coords[i,0],"site_y":coords[i,1]} if mode == "voronoi" else {})
                for i,g in enumerate(shapes.geoms)]
    if mode == "sort":
        order = sorted(range(len(rows)), key=lambda i: (rows[i][group] is None, rows[i][group]),
                       reverse=values.get("descending",False))
        return [(geoms[i],rows[i]) for i in order]
    if mode == "extract_extent":
        e = [float(v) for v in values["extent"].replace("，",",").split(",")]
        if len(e) != 4 or not all(map(math.isfinite,e)) or e[0] >= e[2] or e[1] >= e[3]:
            raise ValueError("无效的矩形范围")
        box = s.box(*e)
        return [(geom, row) for geom,row in zip(geoms,rows) if geom.intersects(box)]

    if mode in ("dissolve", "convex_hull", "concave_hull", "minimum_rectangle", "minimum_circle", "points_to_line",
                "mean_center", "standard_distance", "standard_ellipse"):
        groups = list(grouped(rows,group))
        for n,(key,indices) in enumerate(groups):
            tick(job,len(groups),n)
            subset = geoms[indices]
            attrs = {group:key} if group else {}
            labels = add_fields([attrs], ["n_feat","sum_val","radius_m","major_m","minor_m","angle_deg"])
            attrs[labels["n_feat"]] = len(indices)
            if mode == "dissolve":
                g = s.union_all(subset)
                field = values.get("sum_field")
                if field:
                    nums = [float(rows[i][field]) for i in indices if rows[i][field] is not None]
                    attrs[labels["sum_val"]] = sum(nums) if nums else None
            elif mode == "points_to_line":
                if not np.all(s.get_dimensions(subset)==0):
                    raise ValueError("点转线需要点图层")
                sort = values.get("sort_field")
                if sort:
                    indices.sort(key=lambda i:(rows[i][sort] is None, rows[i][sort]))
                g = s.LineString(s.get_coordinates(geoms[indices]))
            elif mode in ("mean_center", "standard_distance","standard_ellipse"):
                pts = s.get_coordinates(s.centroid(subset))
                center = pts.mean(axis=0)
                xy = pts - center
                if mode == "mean_center":
                    g = s.Point(center)
                elif mode == "standard_distance":
                    radius = np.sqrt(np.mean(np.sum(xy*xy, axis=1)))
                    if radius <= 0:
                        raise ValueError("分布半径为零")
                    g = s.Point(center).buffer(radius,quad_segs=32)
                    attrs[labels["radius_m"]] = radius
                else:
                    eig, axes = np.linalg.eigh((xy.T @ xy)/len(pts))
                    if eig[0] <= 1e-12:
                        raise ValueError("标准差椭圆需要至少三个不共线的要素")
                    minor, major = np.sqrt(2*eig)
                    angles = np.arange(128) * (2*math.pi/128)
                    coords = np.column_stack((minor*np.cos(angles),major*np.sin(angles))) @ axes.T + center
                    g = s.Polygon(coords)
                    attrs |= renamed({"major_m":major,"minor_m":minor,
                                      "angle_deg":math.degrees(math.atan2(*axes[:,1]))%180}, labels)
            else:
                collection = s.GeometryCollection(subset.tolist())
                if mode == "convex_hull":
                    g = collection.convex_hull
                elif mode == "concave_hull":
                    ratio = values["ratio"]
                    if not 0 <= ratio <= 1:
                        raise ValueError("凹包比例应为 0 到 1")
                    g = s.concave_hull(collection, ratio=ratio)
                elif mode == "minimum_rectangle":
                    g = collection.minimum_rotated_rectangle
                else:
                    g = s.minimum_bounding_circle(collection)
            out.append((g,attrs))
        return out

    if mode in ("overlaps","gaps"):
        if not np.all(s.get_dimensions(geoms)==2):
            raise ValueError("面拓扑检查只支持面图层")
        if mode == "gaps":
            return [(s.Polygon(hole).difference(area),{}) for area in [s.union_all(geoms)]
                    for part in pieces(area) for hole in part.interiors]
        tree = s.STRtree(geoms)
        for i, geom in enumerate(geoms):
            tick(job,len(rows),i)
            for j in select(tree, geom):
                if j > i:
                    overlap = geom.intersection(geoms[j])
                    out.extend((part,{"left_id": rows[i]["sa_src"], "right_id":rows[j]["sa_src"]})
                               for part in pieces(overlap) if part.area>0)
        return out

    if mode in ("duplicates","deduplicate"):
        tree = s.STRtree(geoms)
        seen = set()
        for i, geom in enumerate(geoms):
            tick(job,len(rows),i)
            if i not in seen:
                matches = select(tree,geom,"相等")
                seen.update(matches)
                if mode == "deduplicate":
                    out.append((geom, rows[i]))
                elif len(matches)>1:
                    out.extend((geoms[j],rows[j]) for j in matches)
        return out

    names = add_fields(rows, ["area_m2","length_m","coord_x","coord_y","bearing","vertex","part","reason",
                              "along_m", values.get("column") or "computed"])
    for i,(g,row) in enumerate(zip(geoms,rows)):
        tick(job,len(rows),i)
        attrs = {}
        if mode == "simplify":
            g = g.simplify(dist,preserve_topology=values.get("preserve",True))
        elif mode == "smooth":
            if not 1 <= count <= 6:
                raise ValueError("平滑次数范围为 1–6")
            g = smooth(g,count)
        elif mode == "densify":
            if g.length/dist > 2_000_000:
                raise ValueError("加密后坐标过多，请增大最大段长")
            g = s.segmentize(g,dist)
        elif mode == "singlepart":
            out.extend((part,row | {names["part"]:j}) for j,part in enumerate(pieces(g),1))
            continue
        elif mode == "polygons_to_lines":
            if s.get_dimensions(g)!=2:
                raise ValueError("面转线需要面图层")
            g = g.boundary
        elif mode == "feature_to_point":
            g = g.representative_point() if values.get("inside",True) else g.centroid
        elif mode == "vertices":
            out.extend((s.Point(pt), row | {names["vertex"]:j}) for j,pt in enumerate(s.get_coordinates(g),1))
            continue
        elif mode == "centroid":
            g = g.centroid
        elif mode == "coordinates":
            attrs = {"coord_x":g.centroid.x,"coord_y":g.centroid.y}
        elif mode in ("measure","area","length"):
            if mode == "area" and s.get_dimensions(g)!=2:
                raise ValueError("面积计算需要面图层")
            if mode != "length":
                attrs["area_m2"] = g.area
            if mode != "area":
                attrs["length_m"] = g.length
        elif mode == "bearing":
            if s.get_dimensions(g)!=1:
                raise ValueError("方位角需要线图层")
            pts=s.get_coordinates(g)
            delta = pts[-1]-pts[0]
            if not delta.any():
                raise ValueError("起终点重合，无法计算方位角")
            attrs["bearing"] = math.degrees(math.atan2(*delta)) % 360
        elif mode == "extract_attribute":
            if not numeric_equal_or_filter(row[group],values["value"],values["operator"]):
                continue
        elif mode == "calculate":
            x = row[group]
            attrs[values["column"]] = CALCULATIONS[values["operator"]](float(x),float(values["operand"])) if x is not None else None
        elif mode == "points_along_lines":
            if s.get_dimensions(g)!=1:
                raise ValueError("沿线采样需要线图层")
            if g.length / dist > 2000000:
                raise ValueError("采样点过多，请增大间距")
            for j in range(int(g.length/dist)+1):
                out.append((g.interpolate(j*dist),row | {names["along_m"]:j*dist}))
            continue
        elif mode == "invalid":
            if g.is_valid:
                continue
            attrs["reason"] = s.is_valid_reason(g)
        elif mode == "repair":
            g = s.make_valid(g)
        else:
            raise ValueError("未知几何运算")
        out.append((g,row | renamed(attrs,names)))
    return out

