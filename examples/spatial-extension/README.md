# 为「空间分析」添加经纬度建点

本例将「经纬度建点」放入现有的「几何构建」分组。输入 WGS 84 十进制度坐标，即可生成一个带经纬度属性的 GeoJSON 点。无需打开输入图层，计算仅使用 Python 标准库。

## 扩展关系

- `plugin.json` 的 `dependencies` 声明依赖 `geo.spatial`。面板的 `extendsToolbox` 指向 `geo.spatial::analysis`，目标面板必须已声明 `acceptsTools`。
- `panel.json` 的 `group` 决定工具所属分组，`icon` 和 `help` 提供图标及帮助内容。两项数值参数的键与清单中 `execute.inputs` 的经纬度键一致。
- `main.py` 接收本扩展自己的 `execute` 任务。`algorithm` 是本地工具 ID `point_xy`。结果写入本次任务目录，返回文件路径和要素数。

## 安装与试用

使用支持工具箱扩展的 GeoPreviewer 5。先安装并启用空间分析 1.1.0 或更高的兼容版本。以下命令从 Windows 安装根目录运行，打包目标应为尚不存在的文件。

```powershell
$gp = (Resolve-Path .\app\GeoPreviewer.Mcp.exe).Path
$src = (Resolve-Path .\resources\plugin-sdk\examples\spatial-extension).Path
$pkg = Join-Path $env:TEMP 'example.point.gpplugin'
& $gp --plugin validate $src
& $gp --plugin pack $src $pkg
& $gp --plugin validate $pkg
& $gp --plugin install $pkg
```

扩展以当前用户权限运行。检查源码和摘要后，单独授权此扩展。

```powershell
$digest = Read-Host '已核对的 example.point 内容摘要'
& $gp --plugin enable example.point $digest --trust-python --trust-worker
```

重启桌面应用，打开「空间分析」→「几何构建」→「经纬度建点」。保留经度 116.391、纬度 39.907，勾选「添加到地图」并运行。生成的点图层包含 longitude 和 latitude 两个属性。

## MCP 调用

如需向 MCP 客户端公开此工具，在同一 PowerShell 会话中执行 `& $gp --plugin mcp-enable example.point $digest`。重新连接后调用 `gp_example_point_execute`。

```json
{"algorithm":"point_xy","longitude":116.391,"latitude":39.907,"output_name":"观测点"}
```

使用 `geopreviewer_plugin_job` 的 `result` 操作查询返回的 `job_id`。任务成功后，`result.count` 为 1。结束会话前复制需要保留的文件。

## 修改与停用

复制示例目录，更换插件 ID 和名称，再同步修改清单参数、工具目录及 Python 函数。保留目标依赖和 `extendsToolbox`，用新的文件名打包。修改后重新核对摘要并授权。

单独执行 `& $gp --plugin disable example.point` 并重启桌面应用即可移除本例的入口，空间分析原有工具仍可用。
