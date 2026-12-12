"""Run under the worker's interpreter with the plugin directory and vendor on sys.path."""
from pathlib import Path
import json
import tempfile
import numpy as np
import shapely as s
from pyproj import CRS
import rasterio as rio
from rasterio.transform import from_origin
from vector_io import write, read
from raster import register
from main import TOOLS, vector_params

class Probe:
    def __init__(self,d): self.directory=Path(d)
    def output_path(self,name):return self.directory/name
    def progress(self,f):assert 0<=f<=1

def test_grids():
    with tempfile.TemporaryDirectory() as tmp:
        job=Probe(tmp)
        raster=job.output_path("test.tif")
        crs=CRS.from_epsg(3857)
        grid=np.tile(np.arange(11,dtype=float)*10,(11,1))
        grid[0,0]=-9999
        with rio.open(raster,"w",driver="GTiff",count=1,dtype="float64",transform=from_origin(-5,105,10,10),
                      width=11,height=11,nodata=-9999,crs=crs) as ds:
            ds.write(grid,1)
        def dataset(name,geoms):
            return write(job,{"output_name":name},geoms,[{"value":i+1} for i in range(len(geoms))],crs)
        points=dataset("points",[s.Point(x,y) for y in (0,50,100) for x in (0,50,100)])
        lines=dataset("roads",[s.LineString([(0,0),(100,100)])])
        zones=dataset("zones",[s.box(-5,-5,105,105)])
        summaries={}
        for key,fn in register.items():
            tool=TOOLS[key]
            src={"path":str(raster)} if tool["parameters"][0]["type"]=="raster" else lines if key=="line_density" else points
            job.values=dict(input=src,field="value",overlay=zones,cell=10,radius=25,threshold=3,
                            breaks="25,50",other=src,interval=10,operation="加",algorithm=key)
            output=fn(job,vector_params(job,tool))
            assert output["count"]>0,(key,output)
            if output["path"].endswith(".tif"):
                with rio.open(output["path"]) as ds:
                    z=ds.read(1)
                    assert ds.crs.to_epsg()==3857 and np.isfinite(z).any(),key
                    if key=="natural":
                        row,col=np.indices(z.shape)
                        assert np.allclose(z,7+col/5-3*row/5),z
                    if key=="slope": assert abs(z[5,5]-45)<1e-6
                    if key=="aspect":assert z[5,5]==270
                    if key=="fill":assert np.array_equal(grid[1:],z[1:])
                    if key=="direction":assert z[5,5]==16
                    if key=="accumulation":assert z[5,0]==11
                    if key=="raster_math":assert z[5,5]==100 and np.isnan(z[0,0])
                    if key in ("idw","natural","kriging"):assert abs(z[5,5]-5)<1e-5
            else:
                layer=read(output)
                if key=="zonal":
                    assert layer.rows[0]["px_count"]==120 and layer.rows[0]["px_mean"]==grid[grid!=-9999].mean()
            summaries[key]=output["count"]
        print(json.dumps(summaries))

if __name__=="__main__":test_grids()
