# 右侧分析工具箱

Python Worker 可以用一个工具目录同时驱动桌面表单和 [MCP 任务](../README.md#mcp-调用)。宿主负责右侧按钮、搜索、收藏、返回、参数草稿、选择集、任务队列和结果图层。算法与计算依赖留在插件包内。

## 清单

按 [Python Worker](../examples/spatial-extension/README.md) 声明入口和完整文件列表。工具箱无需 script。权限需要 layers.read、selection.read、toolbox.results、script.run、worker.run 和 mcp.tools。启用插件时核对摘要并信任 Python 和 Worker。向 MCP 客户端公开工具另行授权。

在 contributes.panels 中加入以下对象。面板只在地图模式出现。

```json
{"id":"analysis","title":"空间分析","position":"right","modes":["map"],"icon":"SpatialAnalysis","view":"panel.json"}
```

## panel.json

```json
{
  "children": [],
  "toolbox": [{
    "id": "buffer", "group": "邻近分析", "title": "缓冲区",
    "keywords": "buffer 缓冲带", "command": "execute",
    "parameters": [
      {"key":"input","label":"输入要素","type":"layer","required":true},
      {"key":"distance","label":"距离","type":"distance","required":true,
       "value":"500","options":["米","千米"]}
    ]
  }]
}
```

每个面板接受 1 至 512 个工具，id 唯一，按目录顺序分组。command 默认为 execute，对应 mcpTools 中的本地名称。命令 inputs 必须声明 algorithm 和 output_name 两个字符串，以及各参数的键。宿主填入工具 id 和输出名。上例还需声明 input 对象、distance 数值和 unit 字符串。

| type | Worker 收到的值 |
| --- | --- |
| layer、raster | 数据源对象，含 path、layer、table_id，可带 ids。选择集可能已经导出到本次任务的临时 GeoPackage |
| layers | 数据源对象数组 |
| field | 字段名，source 指向同一工具的 layer 参数，默认 input |
| number、integer、bool、text | 数值、整数、布尔值或文本 |
| choice | options 中的一个字符串 |
| distance | 数值和独立的 unit 字符串，options 提供单位 |

value 用字符串声明初值，advanced 为 true 时放入高级参数。Worker 需要独立校验算法参数、坐标系和数据类型。多图层数据源要使用实际图层名读取。

## 返回结果

读取请求的 values，将完整数据集写入 output_directory 根目录，关闭文件后返回含绝对 path 的对象。支持 .gpkg、.geojson、.tif、.tiff。可附整数 count 表示要素数，零条时仍可保存，跳过自动加载。禁止引用输入文件作为输出。进度与错误格式见 [Python Worker SDK](../geopreviewer.py)。

桌面与 MCP 各自维护会话。桌面表单提交时保留图层和选择标识，插件应在任务内完成读取。不要跨任务持有临时输入路径。切换侧栏保留任务，退出应用前保存需要长期保留的结果。

## 图标、收藏与帮助

每个工具可提供 icon 和 help。icon 使用宿主 MDL2 资源名，未指定或无法识别时使用 Shapes。help 为纯文本，最长 8192 个字符。列表与参数页的问号打开独立帮助对话框，宿主根据参数定义补充类型、选项与默认值。星形按钮切换收藏。

## 向现有工具箱添加工具

宿主插件在目标面板声明 `"acceptsTools": true`。空间分析从 1.1.0 起开放的目标为 `geo.spatial::analysis`。扩展插件在清单顶层声明 `"dependencies": ["geo.spatial"]`，在自己的面板声明中引用目标。

```json
{"id":"point","title":"经纬度建点","position":"right","modes":["map"],
 "view":"panel.json","extendsToolbox":"geo.spatial::analysis"}
```

扩展面板只向目标贡献工具，不占用右侧栏按钮。同名分组合并，新分组追加。扩展面板不能同时接收工具或声明菜单。目标必须已经启用并且明确开放接入。更改安装状态后重启桌面应用。

每个扩展自行声明 mcpTools、Worker 和权限，独立安装和授权。桌面使用扩展自己的计算入口、参数校验、设置和缓存。各插件串行使用面板任务队列。调用时 algorithm 仍为扩展内的原始工具 ID。MCP 的工具名与授权仍属于扩展插件，空间分析 catalog 只列自身工具。

[经纬度建点示例](../examples/spatial-extension/README.md) 包含可打包的清单、Python Worker 与表单。扩展可独立停用，停用宿主插件前应先停用依赖它的扩展。

## 用户自定义

在当前设置文件所在目录的 `plugins/<宿主插件 ID>/<面板 ID>.tools.json` 中设置显示覆盖。空间分析使用 `plugins/geo.spatial/analysis.tools.json`。无需修改已授权的安装包。重启生效。

```json
{
  "buffer": {"title":"道路缓冲区","group":"常用分析","keywords":"道路 影响范围","icon":"CircleRing"},
  "example.point::point::point_xy": {"group":"常用分析","help":"按 WGS 84 经度和纬度生成点。"},
  "distance_matrix": {"hidden":true}
}
```

内置工具用原始 ID，扩展用 插件ID::面板ID::工具ID。可修改 title、group、keywords、icon、help、hidden。隐藏只影响桌面列表，原始名称仍可搜索已改名的工具。无法用配置替换执行命令、参数或权限。配置格式错误时本次使用原目录并写入诊断日志。移除相应条目即可恢复。

## 支持的图标名称

AddTo、AnalyticsView、AreaChart、ArrangeBringToFront、Back、BarChartVertical、Blur、BorderDash、BorderDot、BranchFork、BucketColor、BullseyeTarget、Calculator、CalculatorNotEqualTo、ChartYAngle、ChromeClose、CircleRing、CircleShape、ColumnOptions、Combine、CompassNW、Crop、Cut、Dataflows、DuplicateRow、Ellipse、EraseTool、FavoriteStar、FavoriteStarFill、Filter、FitWidth、FlameSolid、FocalPoint、FullCircleMask、Gather、Globe、GridViewSmall、GroupObject、Hexagon、History、ImageCrosshair、ImagePixel、Line、LineChart、LineStyle、LocationDot、MapLayers、MapPin、Merge、MergeDuplicate、Nav2DMapView、Octagon、Pentagon、RectangleShape、RectangularClipping、Relationship、Repair、RightTriangle、ScatterChart、Search、SearchNearby、Shapes、ShowGrid、SnapToGrid、Sort、SquareShape、Stack、StackedLineChart、Sunny、Table、TableComputed、TableGroup、TableLink、TableTotalRow、Tag、TimelineMatrixView、TriangleShape、UngroupObject、Unknown、VennDiagram、Warning、WindDirection。
