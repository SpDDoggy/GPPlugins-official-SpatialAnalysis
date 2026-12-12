"""Spatial statistics and grid analysis for GeoPreviewer Python Worker."""
from pathlib import Path
import math
import heapq
import re

import numpy as np
import shapely as s
from pyproj import CRS
from vector_io import read, write

# Bound allocations for whole-array operations. No partial preview pixels.
MAX_CELLS = 8_000_000

def positive(x):
    if not math.isfinite(x) or x <= 0:
        raise ValueError("需要正数")
    return x

def output(job,v,data,transform,crs):
    import rasterio as rio
    valid=np.isfinite(data)
    if not valid.any():
        raise ValueError("输出没有有效像元")
    if np.isinf(data).any():
        raise ValueError("计算结果溢出")
    name=str(v.get("output_name") or v["algorithm"]).strip()
    if not name or re.search(r'[<>:"/\\|?*\x00-\x1f]',name) or name.endswith("."):
        raise ValueError("请填写有效的输出名称")
    path=job.output_path(name if name.lower().endswith((".tif",".tiff")) else name+".tif")
    with rio.open(path,"w",driver="GTiff",dtype="float64",nodata=np.nan,count=1,
                  width=data.shape[1],height=data.shape[0],transform=transform,crs=crs,
                  compress="deflate",predictor=3) as ds:
        ds.write(data.astype("float64"),1)
    return dict(path=str(path),count=int(valid.sum()),minimum=float(np.nanmin(data)),maximum=float(np.nanmax(data)))

def projected(crs):
    if not crs or not CRS.from_user_input(crs).is_projected:
        raise ValueError("需要投影坐标系，先将数据投影到适用的平面坐标系")

def numeric(layer,field):
    x=np.array([row[field] for row in layer.rows],dtype=float)
    if not np.isfinite(x).all():
        raise ValueError("字段包含空值或非有限值")
    return x

def statistics(job,v):
    from scipy.spatial import cKDTree
    a=v["algorithm"]
    layer=read(v["input"])
    projected(layer.crs)
    xy=s.get_coordinates(s.centroid(layer.geoms))
    n=len(xy)
    if len(layer.rows)!=n or n<2:
        raise ValueError("至少需要两个有效要素")
    if a=="kmeans":
        from scipy.cluster.vq import kmeans2
        k=v.get("classes",3)
        if not 1<=k<=len(np.unique(xy,axis=0)):
            raise ValueError("聚类数超过可用坐标数量")
        _,labels=kmeans2(xy,k,iter=50,minit="++",missing="raise",seed=0)
        attrs=[dict(cluster_id=int(x)+1) for x in labels]
    else:
        k=v.get("neighbors",5)
        if not 0<k<n or k*n>5_000_000:
            raise ValueError("邻居数应小于要素数，邻接关系总数最多 500 万")
        x=numeric(layer,v["field"])
        if x.std()==0: raise ValueError("字段方差为零")
        z=(x-x.mean())/x.std()
        # Row-standardized, directed k-nearest centroid weights, excluding self.
        nb=cKDTree(xy).query(xy,k=k+1)[1]
        nb=np.array([row[row!=i][:k] for i,row in enumerate(nb)])
        local=z*z[nb].mean(axis=1)
        if a=="moran":
            attrs=[dict(moran_i=float(local.mean()),expected_i=-1/(n-1)) for _ in x]
        elif a=="local_moran":
            attrs=[dict(local_i=float(y)) for y in local]
        else:
            if k+1>=n: raise ValueError("热点分析邻居数需小于要素数减一")
            gi=(z[nb].sum(axis=1)+z)/math.sqrt((k+1)*(n-k-1)/(n-1))
            attrs=[dict(gi_z=float(y),p_two=math.erfc(abs(y)/math.sqrt(2))) for y in gi]
    return write(job,v,layer.geoms,[dict(row,**attr) for row,attr in zip(layer.rows,attrs)],layer.crs)

def surface(job,v):
    from scipy.spatial import cKDTree
    from scipy.spatial.distance import cdist
    from rasterio.transform import from_origin
    a=v["algorithm"]
    layer=read(v["input"])
    projected(layer.crs)
    cell=positive(v["cell"])
    density=a in ("line_density","point_density","kernel")
    radius=positive(v["radius"]) if density else 0
    left,bottom,right,top=s.total_bounds(layer.geoms)
    left-=radius; top+=radius
    w=math.ceil((right+radius-left)/cell)+1
    h=math.ceil((top-bottom+radius)/cell)+1
    if w*h>MAX_CELLS: raise ValueError("输出超过 800 万像元，请增大像元大小")
    xs=left+np.arange(w)*cell
    ys=top-np.arange(h)*cell
    out=np.full((h,w),np.nan)
    if a=="line_density":
        if not np.isin(s.get_type_id(layer.geoms),[1,5]).all(): raise ValueError("需要线图层")
        index=s.STRtree(layer.geoms)
    else:
        if not (s.get_type_id(layer.geoms)==0).all(): raise ValueError("需要单点图层")
        xy=s.get_coordinates(layer.geoms)
        tree=cKDTree(xy)
        if not density:
            data=numeric(layer,v["field"])
            if len(np.unique(xy,axis=0))!=len(data):raise ValueError("输入点坐标重复，请先聚合")
            if a=="natural":
                if len(xy)<3 or w*h>50000 or len(xy)>3000:
                    raise ValueError("自然邻域支持 3–3000 个点、最多 5 万个输出像元")
                hull=s.convex_hull(s.MultiPoint(xy))
                if hull.area<=0:raise ValueError("采样点不能共线")
                sites=s.MultiPoint(xy)
                # Retain collinear observations along the convex hull.
                boundary=s.dwithin(s.points(xy),hull.boundary,0)
                offsets=s.line_locate_point(hull.boundary,s.points(xy[boundary]))
                span=max(np.ptp(xy,axis=0))
                bounds=s.box(*(np.min(xy,axis=0)-span),*(np.max(xy,axis=0)+span))
                cells=s.get_parts(s.voronoi_polygons(sites,ordered=True,extend_to=bounds))
                index=s.STRtree(cells)
            if a=="kriging":
                if len(xy)>512: raise ValueError("全局普通克里金最多 512 个点")
                scale=positive(v["range"])
                cov=np.exp(-cdist(xy,xy)/scale)
                mat=np.pad(cov,1,mode="constant")[1:,1:]
                mat[-1,:-1]=1;mat[:-1,-1]=1
                weights=np.linalg.solve(mat,np.r_[data,0])
    for i,y in enumerate(ys):
        if i%max(1,h//50)==0: job.progress(.1+.8*i/h)
        q=np.column_stack((xs,np.full(w,y)))
        if a=="point_density":
            out[i]=tree.query_ball_point(q,radius,return_length=True)/(math.pi*radius**2)
        elif a=="kernel":
            for j,ids in enumerate(tree.query_ball_point(q,radius)):
                u2=np.sum(((xy[ids]-q[j])/radius)**2,axis=1)
                out[i,j]=3*np.sum((1-u2)**2)/(math.pi*radius**2)
        elif a=="line_density":
            for j,circle in enumerate(s.buffer(s.points(q),radius,quad_segs=32)):
                out[i,j]=s.length(s.intersection(layer.geoms[index.query(circle)],circle)).sum()/circle.area
        elif a=="idw":
            for j in range(0,w,2048):
                dist,ids=tree.query(q[j:j+2048], k=list(range(1,min(len(xy),12)+1)))
                nearest=dist[:,0]
                weight=(np.maximum(nearest[:,None],1e-100)/np.maximum(dist,1e-100))**positive(v.get("power",2))
                out[i,j:j+len(ids)]=(weight*data[ids]).sum(axis=1)/weight.sum(axis=1)
                out[i,j:j+len(ids)][nearest==0]=data[ids[nearest==0,0]]
        elif a=="kriging":
            for j in range(0,w,2048):
                d=cdist(q[j:j+2048],xy)
                out[i,j:j+len(d)]=np.exp(-d/scale)@weights[:-1]+weights[-1]
        else:
            for j,point in enumerate(s.points(q)):
                d,k=tree.query(q[j])
                if d==0:out[i,j]=data[k]
                elif hull.contains(point):
                    # Sibson weights are areas stolen from existing Voronoi cells.
                    inserted=s.MultiPoint(np.vstack((xy,q[j])))
                    cell_q=s.get_parts(s.voronoi_polygons(inserted,ordered=True,extend_to=bounds))[-1]
                    # Near hull edges the new cell can extend far beyond GEOS's default envelope.
                    for _ in range(16):
                        if s.contains_properly(bounds,cell_q):break
                        span*=4
                        bounds=s.box(*(np.min(xy,axis=0)-span),*(np.max(xy,axis=0)+span))
                        cells=s.get_parts(s.voronoi_polygons(sites,ordered=True,extend_to=bounds))
                        index=s.STRtree(cells)
                        cell_q=s.get_parts(s.voronoi_polygons(inserted,ordered=True,extend_to=bounds))[-1]
                    else:raise ValueError("自然邻域边界精度不足，请调整像元大小")
                    ids=index.query(cell_q)
                    areas=s.area(s.intersection(cells[ids],cell_q))
                    if areas.sum()>0:out[i,j]=areas@data[ids]/areas.sum()
                elif hull.covers(point):
                    out[i,j]=np.interp(hull.boundary.project(point),offsets,data[boundary],period=hull.length)
    return output(job,v,out,from_origin(left-cell/2,top+cell/2,cell,cell),layer.crs)
# D8 codes east, southeast, south, southwest, west, northwest, north, northeast.
STEPS=[(0,1),(1,1),(1,0),(1,-1),(0,-1),(-1,-1),(-1,0),(-1,1)]

def hydrology(z,dx,dy,a,job):
    from scipy.ndimage import binary_erosion
    if z.size>2_000_000:raise ValueError("水文分析上限 200 万像元，请使用完整的小流域 DEM")
    h,w=z.shape
    valid=np.isfinite(z)
    seen=valid & ~binary_erosion(valid,structure=np.ones((3,3)))
    heap=[(z[y,x],int(y*w+x)) for y,x in zip(*np.where(seen))]
    heapq.heapify(heap)
    fill=z.copy()
    order=[]
    parent=np.full(z.size,-1,dtype=int)
    while heap:
        level,i=heapq.heappop(heap)
        order.append(i)
        y,x=divmod(i,w)
        for r,c in STEPS:
            yy,xx=y+r,x+c
            if 0<=yy<h and 0<=xx<w and valid[yy,xx] and not seen[yy,xx]:
                seen[yy,xx]=True
                fill[yy,xx]=max(z[yy,xx],level)
                j=yy*w+xx
                parent[j]=i
                heapq.heappush(heap,(fill[yy,xx],j))
    if a=="fill":return fill
    job.progress(.42)
    # Use the priority flood parent on flats. Every edge leads to an earlier cell.
    codes=np.full(z.size,np.nan)
    basins=np.full(z.size,np.nan)
    sinks=0
    steps=[(r,c,math.hypot(dx*c,dy*r)) for r,c in STEPS]
    for i in order:
        y,x=divmod(i,w)
        steep=0.
        code=0
        for k,(r,c,length) in enumerate(steps):
            yy,xx=y+r,x+c
            if 0<=yy<h and 0<=xx<w and valid[yy,xx]:
                slope=(fill[y,x]-fill[yy,xx])/length
                if slope>steep or (steep==0 and parent[i]==yy*w+xx):
                    steep=slope
                    parent[i]=yy*w+xx
                    code=1<<k
        codes[i]=code
        if parent[i]<0:
            sinks+=1
            basins[i]=sinks
        else:basins[i]=basins[parent[i]]
    if a=="direction":return codes.reshape(z.shape)
    if a=="basins":return basins.reshape(z.shape)
    job.progress(.75)
    total=np.where(valid,1.,np.nan).ravel()
    for i in reversed(order):
        if parent[i]>=0:total[parent[i]]+=total[i]
    return total.reshape(z.shape)

def grid(job,v):
    import rasterio as rio
    from rasterio.features import geometry_mask
    from rasterio.windows import Window
    from rasterio.enums import Resampling
    from scipy.ndimage import minimum_filter,maximum_filter
    a=v["algorithm"]
    band=v.get("band",1)
    path=Path(v["input"]["path"])
    if not path.is_absolute() or not path.is_file():raise ValueError("需要本地栅格文件")
    with rio.open(path) as ds:
        t=ds.transform
        crs=ds.crs
        dx,dy=t.a,-t.e
        if t.b!=0 or t.d!=0 or min(dx,dy)<=0:raise ValueError("需要北向上的无旋转栅格")
        if a=="resample":
            cell=positive(v["cell"])
            w=math.ceil(ds.width*dx/cell); h=math.ceil(ds.height*dy/cell)
            if h*w>MAX_CELLS:raise ValueError("目标超过 800 万像元")
            method={"双线性":Resampling.bilinear,"最近邻":Resampling.nearest,"双三次":Resampling.cubic}[v["method"]]
            data=ds.read(band,out_shape=(h,w),masked=True,out_dtype="float64",resampling=method).filled(np.nan)
            return output(job,v,data,t*t.scale(ds.width/w,ds.height/h),crs)
        if ds.width*ds.height>MAX_CELLS:raise ValueError("栅格超过 800 万像元，请先裁剪")
        z=ds.read(band,masked=True,out_dtype="float64").filled(np.nan)
    z[~np.isfinite(z)]=np.nan
    valid=np.isfinite(z)
    if not valid.any():raise ValueError("没有有效数据")
    job.progress(.12)
    if a=="raster_math":
        other=Path(v["other"]["path"])
        if not other.is_absolute() or not other.is_file():raise ValueError("需要本地第二栅格")
        with rio.open(other) as ds:
            if ds.shape!=z.shape or ds.crs!=crs or ds.transform!=t:
                raise ValueError("栅格范围、像元网格或坐标系不一致")
            b=ds.read(band,masked=True,out_dtype="float64").filled(np.nan)
        ratio=lambda x,y:np.divide(x,y,out=np.full_like(x,np.nan),where=y!=0)
        out={"加":np.add,"减":np.subtract,"乘":np.multiply,"除":ratio,
             "归一化差值":lambda x,y:ratio(x-y,x+y)}[v["operation"]](z,b)
    elif a=="reclass":
        cuts=[float(x) for x in v["breaks"].replace("，",",").split(",")]
        if not np.isfinite(cuts).all() or sorted(set(cuts))!=cuts:raise ValueError("分级断点应严格递增")
        out=np.where(valid,np.digitize(z,cuts)+1.,np.nan)
    elif a in ("mask","zonal"):
        zones=read(v["overlay"]).project(crs)
        if not np.isin(s.get_type_id(zones.geoms),[3,6]).all():raise ValueError("需要面要素")
        if a=="mask":
            inside=geometry_mask(zones.geoms,z.shape,t,invert=True)
            out=np.where(inside,z,np.nan)
        else:
            rows=[]
            for i,(geom,row) in enumerate(zip(zones.geoms,zones.rows)):
                if i%max(1,len(zones.rows)//40)==0:job.progress(.15+.7*i/len(zones.rows))
                x0,y0,x1,y1=geom.bounds
                r0,c0=rio.transform.rowcol(t,x0,y1)
                r1,c1=rio.transform.rowcol(t,x1,y0)
                data=z[max(0,r0):max(0,r1+1),max(0,c0):max(0,c1+1)]
                if data.size:
                    sub=t*t.translation(max(0,c0),max(0,r0))
                    data=data[geometry_mask([geom],data.shape,sub,invert=True)]
                    data=data[np.isfinite(data)]
                rows.append(dict(row,px_count=int(data.size),px_mean=float(data.mean()) if data.size else None,
                                 px_min=float(data.min()) if data.size else None,px_max=float(data.max()) if data.size else None,
                                 px_sum=float(data.sum()) if data.size else None))
            return write(job,v,zones.geoms,rows,zones.crs)
    elif a in ("slope","aspect","hillshade"):
        projected(crs)
        if min(z.shape)<2:raise ValueError("至少需要 2×2 像元")
        south,east=np.gradient(z,dy,dx)
        mag=np.hypot(east,south)
        if a=="slope":out=np.degrees(np.arctan(mag))
        elif a=="aspect":out=np.where(mag==0,-1,np.degrees(np.arctan2(-east,south))%360)
        else:
            if not 0<=v["altitude"]<=90:raise ValueError("高度角应在 0 到 90 度间")
            az,alt=map(math.radians,(v["azimuth"],v["altitude"]))
            dot=math.sin(alt)+math.cos(alt)*(south*math.cos(az)-east*math.sin(az))
            out=255*np.clip(dot/np.sqrt(1+mag**2),0,1)
        out[~valid]=np.nan
    elif a=="relief":
        size=v["size"]
        if not 1<=size<=4095 or size%2==0:raise ValueError("窗口边长需为 1–4095 之间的奇数")
        out=maximum_filter(np.where(valid,z,-np.inf),size)-minimum_filter(np.where(valid,z,np.inf),size)
        out[~valid]=np.nan
    elif a=="contours":
        import contourpy
        interval=positive(v["interval"])
        first=math.ceil(np.nanmin(z)/interval)
        last=math.floor(np.nanmax(z)/interval)
        if last-first>4095:raise ValueError("超过 4096 级，请增大等高距")
        gen=contourpy.contour_generator(x=t.c+dx*(.5+np.arange(z.shape[1])),y=t.f-dy*(.5+np.arange(z.shape[0])),z=z)
        lines=[];rows=[]
        for k in range(first,last+1):
            for coords in gen.lines(k*interval):
                line=s.LineString(coords)
                if line.length>0:
                    lines.append(line); rows.append(dict(elevation=k*interval))
        if not rows:raise ValueError("没有等高线，请检查等高距")
        return write(job,v,lines,rows,crs)
    else:
        projected(crs)
        out=hydrology(z,dx,dy,a,job)
        if a=="streams":out=np.where(out>=positive(v["threshold"]),1.,np.nan)
    return output(job,v,out,t,crs)

register={**dict.fromkeys(("moran","local_moran","hotspots","kmeans"),statistics),
          **dict.fromkeys(("kernel","point_density","line_density","idw","natural","kriging"),surface),
          **dict.fromkeys(("raster_math","reclass","mask","zonal","resample","slope","aspect","relief",
                           "hillshade","contours","fill","direction","accumulation","basins","streams"),grid)}
