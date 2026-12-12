"""Executable worker contract tests. Supply the project GDB as the first argument."""
import json
from pathlib import Path
import sys
import tempfile

import numpy as np
import pyogrio
import shapely as s
from pyproj import CRS

from main import execute, TOOLS
from vector_io import write, read


class Job:
    command = "execute"
    def __init__(self, folder, values, results=None):
        self.folder = folder
        self.values = values
        self.last = 0
        self.results = results or {}

    def progress(self,value):
        assert self.last <= value <= 1, (self.last,value)
        self.last = value

    def output_path(self,filename):
        path = self.folder / filename
        assert not path.exists()
        return path

    def read_result(self,ref):
        return self.results[ref]


def run(folder, values, results=None):
    job = Job(folder,values,results)
    result = execute(job)
    assert job.last == 1 and result["count"] >= 0 and Path(result["path"]).exists()
    return result


def synthetic(folder):
    def data(name,geoms):
        return write(Job(folder,{}),{"output_name":name}, geoms,
                     [{"A":i,"B":"中文" if i%2 else None,"category":i%2} for i in range(len(geoms))],
                     CRS.from_epsg(3857))

    parcels = data("地块",[s.box(0,0,10,10),s.box(9,9,20,20),s.box(0,0,10,10)])
    mask = data("边界",[s.box(-5,-5,5,5),s.box(60,60,80,80)])
    points = data("点",[s.Point(i,j) for i,j in [(0,0),(3,0),(3,4),(15,19),(90,90)]])
    lines = data("线",[s.LineString([(0,0),(3,4)]),s.LineString([(0,10),(3,18)])])
    splitters = data("划分",[s.LineString([(-1,3),(99,3)])])
    rings = data("闭合线",[s.box(0,0,8,8).boundary])
    issues = data("无效",[s.Polygon([(0,0),(10,10),(10,0),(0,10),(0,0)])])
    shared = dict(input=parcels,overlay=mask)
    signatures = {}
    for key, tool in TOOLS.items():
        if tool.get("command") == "raster":
            continue
        opts = dict(algorithm=key)
        for spec in tool["parameters"]:
            name = spec["key"]
            if name in shared:
                opts[name]=shared[name]
            elif name == "inputs":
                opts[name]=[parcels,mask]
            elif spec["type"] == "field":
                opts[name] = "A" if spec["required"] else ""
            elif name == "distance":
                opts[name]=2
            elif name == "target_crs":
                opts[name]="EPSG:4326"
            elif name == "extent":
                opts[name]="0,0,4,4"
            elif name == "value":
                opts[name]="1"
        if key in ("points_to_line","standard_ellipse","standard_distance","voronoi","delaunay",
                   "cluster","nearest","nearest_join","near_table","distance_matrix"):
            opts["input"]=points
        if key in ("bearing","points_along_lines"):
            opts["input"]=lines
        if key == "lines_to_polygons":
            opts["input"]=rings
        if key == "split":
            opts["overlay"]=splitters
        if key in ("invalid","repair"):
            opts["input"]=issues
        try:
            result = run(folder,opts)
            signatures[key] = result["count"]
        except Exception:
            print("FAILED",key,opts)
            raise
    print("Coverage",len(signatures),signatures)
    def output(key):
        return read(dict(path=str(folder / (key+".gpkg"))))
    assert signatures["duplicates"] == 2 and signatures["deduplicate"] == 2
    assert signatures["invalid"] == 1 and output("repair").geoms[0].is_valid
    assert signatures["extract_location"] == 2 and signatures["extract_attribute"] == 1
    assert signatures["random_points"] == 100 and signatures["lines_to_polygons"] == 1
    assert signatures["append"] == signatures["merge"] == 5
    assert output("measure").rows[0]["area_m2"] == 100
    assert output("length").rows[1]["length_m"] == 44
    assert output("dissolve").geoms[0].area == 220
    assert output("intersect").geoms[0].area == 25 and output("clip").geoms[0].area == 25
    assert output("spatial_join").rows[0]["match_n"] == 1
    assert output("spatial_summary").rows[1]["match_n"] == 0
    assert output("reproject").crs.to_epsg() == 4326
    assert output("singlepart").rows[1]["B"] == "中文" and output("singlepart").rows[0]["B"] is None
    assert output("buffer").geoms[0].area > 100
    assert output("distance_matrix").rows[-1]["near_m"] > 0

    snap = dict(crs="EPSG:3857", features=[{"type":"Polygon","id":11,
        "parts":[{"coordinates":[dict(x=x,y=y) for x,y in g.exterior.coords]} for g in
                 [s.box(0,0,10,10),s.box(1,1,2,2)]]}])
    out = run(folder, dict(algorithm="measure",input_result="snapshot", output_name="面积"), {"snapshot":snap})
    assert read(out).rows[0]["area_m2"] == 99
    a=run(folder,dict(algorithm="intersect",input_result="first",overlay=mask,output_name="结果"),{"first":out})
    assert read(a).geoms[0].area == 24
    point = write(Job(folder,{}), {"output_name":"经纬度"}, [s.Point(114,40)], [{}], CRS.from_epsg(4326))
    ring = run(folder,dict(algorithm="buffer",input=point,distance=0.1,unit="千米",output_name="百米"))
    area = read(run(folder, dict(algorithm="measure",input=ring,output_name="百米面积")))
    assert area.crs.to_epsg()==4326 and abs(area.rows[0]["area_m2"]-np.pi*10000)<60
    crossing=run(folder, dict(algorithm="intersect", inputs=[parcels,mask],dimension="点",output_name="交点"))
    assert s.get_num_geometries(read(crossing).geoms[0]) == 2
    print("PASS synthetic geometry, attributes, snapshot holes, chained inputs, metric conversion and boundary intersections")


def real(folder,path):
    source=dict(path=str(path),layer="B_文物保护单位保护控制线",ids=[1,2])
    bounds=dict(path=str(path),layer="B_历史城区范围")
    points=dict(path=str(path),layer="Z_文物保护单位_点")
    answers={}
    for mode, params in (
        ("buffer",dict(input=source,distance=50,unit="米")),
        ("dissolve",dict(input_result="buffer")),
        ("clip",dict(input_result="dissolve",overlay=bounds)),
        ("intersect",dict(input_result="buffer",overlay=bounds)),
        ("spatial_join",dict(input_result="intersect",overlay=points)),
        ("measure",dict(input_result="spatial_join"))):
        answers[mode]=run(folder,dict(algorithm=mode,**params),answers)
    print("GDB pipeline", {k:v["count"] for k,v in answers.items()})
    assert answers["buffer"]["count"] == 2
    assert answers["dissolve"]["count"] == 1
    assert answers["measure"]["count"] > 0
    final=read(answers["measure"])
    assert final.crs.to_epsg()==4522
    assert all(abs(g.area-r["area_m2"]) < 1e-6 for g,r in zip(final.geoms,final.rows))
    print("PASS GDB → buffer → dissolve/clip/intersect → spatial_join → measure",final.crs.to_epsg())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        synthetic(Path(tmp))
    if len(sys.argv)>1:
        with tempfile.TemporaryDirectory() as tmp:
            real(Path(tmp), Path(sys.argv[1]).resolve())

