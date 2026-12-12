"""Real GDB integration test. Arguments: project GDB, new persistent output folder."""
from pathlib import Path
import math
import json
import sqlite3
import sys
import time

import numpy as np
import shapely as s

from test_vector import run
from vector_io import read


def pipeline(path, folder):
    folder.mkdir(parents=True, exist_ok=False)
    log = []

    def source(layer):
        return dict(path=str(path), layer=layer)

    def invoke(name, algorithm, **params):
        t = time.monotonic()
        result = run(folder, dict(algorithm=algorithm,output_name=name, **params))
        log.append(dict(algorithm=algorithm, name=name, count=result["count"], seconds=round(time.monotonic()-t,3)))
        print(log[-1], flush=True)
        return result

    roads = source("中心城区道路中心线")
    towns = source("乡级行政区")
    parcels = source("中心城区规划用地用海")
    invalid = invoke("用地几何检查", "invalid", input=parcels)
    valid = invoke("修复后用地", "repair", input=parcels)
    fixed_check = invoke("修复后检查", "invalid", input=valid)
    assert fixed_check["count"] == 0
    with sqlite3.connect(Path(fixed_check["path"]).as_uri()+"?mode=ro", uri=True) as con:
        assert con.execute('SELECT count(*) FROM "修复后检查"').fetchone()[0] == 0
    homes = invoke("城镇住宅", "extract_attribute", input=valid, field="YDYHFLMC", operator="等于", value="城镇住宅用地")
    main = invoke("道路分类", "extract_attribute", input=roads, field="DLLX", operator="等于", value="120701")
    buffer = invoke("道路500米", "buffer", input=main, distance=500, unit="米")
    merged = invoke("道路500米融合", "dissolve", input=buffer)
    intersections = invoke("住宅按乡镇相交", "intersect", inputs=[towns,homes,merged])
    areas = invoke("住宅面积", "measure", input=intersections)
    stats = invoke("各乡镇住宅", "dissolve", input=areas, field="XZQMC", sum_field="area_m2")
    # Check the SQL aggregate against a separate geometric clipping sequence in the source CRS.
    sql = 'SELECT XZQMC, SUM(area_m2), COUNT(*) FROM "住宅面积" GROUP BY XZQMC ORDER BY XZQMC'
    with sqlite3.connect(Path(areas["path"]).as_uri()+"?mode=ro", uri=True) as con:
        aggregate = con.execute(sql).fetchall()
    with sqlite3.connect(Path(stats["path"]).as_uri()+"?mode=ro", uri=True) as con:
        summary = con.execute('SELECT XZQMC, sum_val, n_feat FROM "各乡镇住宅" ORDER BY XZQMC').fetchall()
    assert len(summary) == len(aggregate) > 0
    source_towns = read(towns)
    assert source_towns.crs.to_epsg() == 4522
    direct = {}
    source_roads = read(main)
    source_homes = read(homes)
    corridor = s.union_all(s.buffer(source_roads.geoms, 500, quad_segs=16))
    cut_homes = s.intersection(source_homes.geoms,corridor)
    for geom,row in zip(source_towns.geoms, source_towns.rows):
        area = float(s.area(s.intersection(cut_homes, geom)).sum())
        if area > 0:
            direct[row["XZQMC"]] = direct.get(row["XZQMC"],0.)+area
    assert set(direct) == {x[0] for x in summary}
    for (name,total,n),(other,other_total,other_n) in zip(aggregate,summary):
        assert (name,n) == (other,other_n)
        np.testing.assert_allclose([total,total], [other_total,direct[name]], rtol=1e-9, atol=1e-4)
    report = dict(crs="EPSG:4522", invalid=invalid["count"], steps=log, sql=sql, rows=summary,
                  total_m2=math.fsum(row[1] for row in summary), reference_m2=math.fsum(direct.values()))
    (folder/"verification.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print(summary,report["total_m2"],report["reference_m2"])


if __name__ == "__main__":
    pipeline(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())

