"""Indexed binary spatial operations. All coordinates are already in the same CRS."""
from collections import defaultdict
import numpy as np
import shapely as s
from shapely.ops import split

from vector_io import Layer, unique

RELATIONS = {"相交":"intersects", "包含":"contains", "位于":"within", "接触":"touches", "重叠":"overlaps",
             "穿越":"crosses", "覆盖":"covers", "相等":"equals", "相离":"disjoint"}


def pieces(g):
    if g.geom_type.startswith("Multi") or g.geom_type == "GeometryCollection":
        for part in g.geoms:
            yield from pieces(part)
    elif not g.is_empty:
        yield g


def grouped(rows, field=None):
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        groups[row[field] if field else None].append(i)
    return groups.items()


def add_fields(rows, keys, prefix="sa_"):
    taken = {k.casefold() for r in rows for k in r}
    mapping = {}
    for key in keys:
        other = unique(prefix + key if key.casefold() in taken else key, taken)
        taken.add(other.casefold())
        mapping[key] = other
    return mapping


def select(tree, geom, relation="相交"):
    predicate = RELATIONS[relation]
    if predicate == "equals":
        return [i for i in sorted(tree.query(geom)) if geom.equals(tree.geometries[i])]
    if predicate == "disjoint":
        hit = set(tree.query(geom, predicate="intersects"))
        return [i for i in range(len(tree.geometries)) if i not in hit]
    return sorted(tree.query(geom, predicate=predicate))


def renamed(attrs, mapping):
    return {mapping[k]:v for k, v in attrs.items()}


def tick(job, n, i, start=.25, stop=.79):
    if i % max(1, n//50) == 0:
        job.progress(start + (stop-start)*i/max(1, n))


def _dimension(geom, dim):
    parts = [part for part in pieces(geom) if s.get_dimensions(part) == dim]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else (s.multipoints, s.multilinestrings, s.multipolygons)[dim](parts)


def overlay_pair(source, other, mode, job, dim, start=.25, stop=.79):
    geoms, rows = [], []
    tree = s.STRtree(other.geoms)
    extra = add_fields(source.rows, dict.fromkeys(k for row in other.rows for k in row), "join_")

    def save(geom, row, dimension):
        out = _dimension(geom, dimension)
        if out is not None:
            geoms.append(out)
            rows.append(row)

    for i, (a, props) in enumerate(zip(source.geoms, source.rows)):
        tick(job, len(source.rows), i, start, stop)
        ids = select(tree, a)
        if mode in ("identity", "intersect", "union"):
            for j in ids:
                b = other.geoms[j]
                if mode == "intersect" and dim < min(s.get_dimensions(a), s.get_dimensions(b)):
                    # Explicit lower dimension reports boundary crossings or shared edges.
                    left = a.boundary if s.get_dimensions(a) == 2 else a
                    right = b.boundary if s.get_dimensions(b) == 2 else b
                    result = left.intersection(right)
                else:
                    result = a.intersection(b)
                save(result, props | renamed(other.rows[j], extra), dim)
        if mode != "intersect":
            mask = s.union_all(other.geoms[ids]) if ids else None
            if mode == "clip":
                if ids:
                    save(a.intersection(mask), props, dim)
            else:
                save(a if mask is None else a.difference(mask), props, dim)
    if mode in ("union", "symmetric_difference", "update"):
        tree = s.STRtree(source.geoms)
        for j, (b, props) in enumerate(zip(other.geoms, other.rows)):
            ids = select(tree, b) if mode != "update" else []
            save(b.difference(s.union_all(source.geoms[ids])) if ids else b, renamed(props, extra), dim)
    return Layer(np.asarray(geoms, dtype=object), rows, source.crs)


def overlay(layers, mode, values, job):
    first = layers[0]
    if mode == "merge":
        return [(geom, row) for data in layers for geom, row in zip(data.geoms, data.rows)]
    if mode == "intersect":
        target = {"点":0, "线":1, "面":2}.get(values.get("dimension"))
        dim = int(np.min(s.get_dimensions(first.geoms)))
        for pos, layer in enumerate(layers[1:], 1):
            dim = min(dim, int(np.min(s.get_dimensions(layer.geoms))))
            current = target if pos == len(layers)-1 and target is not None else dim
            if current > dim:
                raise ValueError("输出维度不能超过输入维度")
            if not first.rows:
                return []
            first = overlay_pair(first, layer, mode, job, current,
                                 .25 + .54*(pos-1)/(len(layers)-1), .25 + .54*pos/(len(layers)-1))
        return list(zip(first.geoms, first.rows if values.get("attributes", True) else [{} for _ in first.rows]))
    other = layers[1]
    dim = int(s.get_dimensions(first.geoms[0]))
    if mode in ("union","symmetric_difference","update","identity") and not all(
            np.all(s.get_dimensions(layer.geoms) == 2) for layer in layers):
        raise ValueError("此叠加操作需要两个面图层")
    if mode == "clip" and not np.all(s.get_dimensions(other.geoms) == 2):
        raise ValueError("裁剪要素必须为面图层")
    if mode == "split":
        if not np.all(s.get_dimensions(other.geoms) == 1) or dim == 0:
            raise ValueError("分割需要线或面输入和分割线")
        result = []
        cutter = s.union_all(other.geoms)
        for i, geom in enumerate(first.geoms):
            tick(job, len(first.rows), i)
            result.extend((part, first.rows[i]) for part in split(geom, cutter).geoms)
        return result
    result = overlay_pair(first, other, mode, job, dim)
    return list(zip(result.geoms, result.rows))


def spatial_join(source, other, mode, values, job):
    tree = s.STRtree(other.geoms)
    out = []
    extra = add_fields(source.rows, dict.fromkeys(k for r in other.rows for k in r), "join_")
    names = add_fields(source.rows + [dict.fromkeys(extra.values())], ["match_n", "sum_val", "mean_val", "min_val", "max_val"])
    field = values.get("sum_field")
    for i, (geom, props) in enumerate(zip(source.geoms, source.rows)):
        tick(job, len(source.rows), i)
        ids = select(tree, geom, values.get("relation", "相交"))
        if mode == "extract_location":
            if ids:
                out.append((geom, props))
            continue
        if not ids and not values.get("keep_all", True):
            continue
        stats = {"match_n": len(ids)}
        if field:
            numbers = [float(other.rows[j][field]) for j in ids if other.rows[j][field] is not None]
            stats.update(sum_val=sum(numbers) if numbers else None,
                         min_val=min(numbers, default=None), max_val=max(numbers, default=None),
                         mean_val=sum(numbers)/len(numbers) if numbers else None)
        attrs = props | renamed(stats, names)
        if mode == "spatial_summary" or not ids:
            out.append((geom, attrs))
        else:
            # Stable first match for a 1:1 join, with aggregate fields over all matches.
            for j in ids if values.get("join") == "一对多" else ids[:1]:
                out.append((geom, attrs | renamed(other.rows[j], extra)))
    return out


def proximity(source, other, mode, values, job):
    target = other.geoms
    maximum = len(target) if mode == "distance_matrix" else min(len(target), int(values.get("count", 5))) if mode == "near_table" else 1
    if maximum < 1:
        raise ValueError("邻近数量必须为正数")
    if len(source.geoms) * maximum > 2000000:
        raise ValueError("预计输出超过 200 万项，请分批计算")
    tree = s.STRtree(target)
    rows = []
    extra = add_fields(source.rows, dict.fromkeys(k for r in other.rows for k in r), "join_")
    cols = add_fields(source.rows + [dict.fromkeys(extra.values())], ["near_rank", "near_m"])
    for i, (geom, props) in enumerate(zip(source.geoms, source.rows)):
        tick(job, len(source.rows), i)
        if maximum == 1:
            ids = [min(tree.query_nearest(geom, all_matches=True))]
        else:
            ids = np.argsort(s.distance(geom, target), kind="stable")[:maximum]
        for rank, j in enumerate(ids, 1):
            attrs = props | renamed(other.rows[j], extra) | renamed(
                {"near_rank": rank, "near_m":geom.distance(target[j])}, cols)
            if mode == "nearest":
                segment = s.shortest_line(geom, target[j])
                out = segment if segment.length else s.Point(segment.coords[0])
            else:
                out = geom
            rows.append((out, attrs))
    return rows

