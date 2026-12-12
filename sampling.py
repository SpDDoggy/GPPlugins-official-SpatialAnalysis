"""Sampling and density-connected clustering of feature centroids."""
from collections import deque
import math

import numpy as np
import shapely as s

from overlay import add_fields, tick


def cluster(source, radius, minimum, job):
    if minimum < 1:
        raise ValueError("最少要素数应为正数")
    centers = s.centroid(source.geoms)
    tree = s.STRtree(centers)
    labels = np.zeros(len(centers), dtype=int)
    cluster_id = 0

    def near(index):
        return sorted(tree.query(centers[index], predicate="dwithin", distance=radius))

    for i in range(len(centers)):
        tick(job,len(centers),i)
        if labels[i] != 0:
            continue
        neighbors = near(i)
        if len(neighbors) < minimum:
            labels[i] = -1
            continue
        cluster_id += 1
        labels[i] = cluster_id
        queue = deque(neighbors)
        scheduled = set(neighbors)
        while queue:
            j = queue.popleft()
            if labels[j] == -1:
                labels[j] = cluster_id
            elif not labels[j]:
                labels[j] = cluster_id
                extra = near(j)
                if len(extra) >= minimum:
                    for k in extra:
                        if k not in scheduled:
                            queue.append(k)
                            scheduled.add(k)
    column = add_fields(source.rows, ["cluster_id"])["cluster_id"]
    return [(geom, row | {column:int(label)}) for geom,row,label in zip(source.geoms,source.rows,labels)]


def sample(source, mode, values, job):
    count = int(values.get("count",100))
    side = values.get("distance", 0)
    if mode == "cluster":
        return cluster(source, side, count, job)
    x0,y0,x1,y1 = s.total_bounds(source.geoms)
    if mode == "random_points":
        if count <= 0 or count > 2_000_000:
            raise ValueError("点数量应为 1 到 2000000")
        if not np.all(s.get_dimensions(source.geoms)==2):
            raise ValueError("随机点需要面图层")
        rng = np.random.default_rng(int(values["seed"]))
        area = s.union_all(source.geoms)
        triangles = s.get_parts(s.constrained_delaunay_triangles(area))
        weights = s.area(triangles)
        vertices = s.get_coordinates(triangles).reshape((-1,4,2))[:, :3]
        dest = []
        for i in range(0,count,8192):
            job.progress(.25+.54*i/count)
            n = min(8192,count-i)
            selected = rng.choice(len(weights), size=n,p=weights/weights.sum())
            points = np.einsum("ik,ikj->ij",rng.dirichlet([1.,1.,1.],size=n),vertices[selected])
            dest.extend((pt,{"sample_id":i+j+1}) for j,pt in enumerate(s.points(points)))
        return dest

    dx,dy = (side,side) if mode == "fishnet" else (side*1.5, side*math.sqrt(3))
    nx = max(1,math.ceil((x1-x0)/dx))
    ny = max(1,math.ceil((y1-y0)/dy))
    if nx*ny > 2_000_000:
        raise ValueError("格网数量过多，请增大边长")
    result = []
    for i in range(nx+(mode=="hexagons")):
        tick(job,nx+1,i)
        for j in range(ny+(mode=="hexagons")):
            x,y = x0+i*dx, y0+j*dy
            if mode == "fishnet":
                shape = s.box(x,y,x+dx,y+dy)
            else:
                y += dy/2 if i%2 else 0
                shape = s.Polygon([(x+side*math.cos(k*math.pi/3), y+side*math.sin(k*math.pi/3)) for k in range(6)])
                if not shape.intersects(s.box(x0,y0,x1,y1)):
                    continue
            result.append((shape,{"grid_col":i, "grid_row":j}))
    return result

