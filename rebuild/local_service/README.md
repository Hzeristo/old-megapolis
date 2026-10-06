# Megapolis local service

这是接入 archived Megapolis APK 的第一版本地权威服务。它不依赖旧账号、远程服务或第三方库；APK 兼容适配器仍在接入阶段。

## 开发期自检（不是验收依据）

在本目录执行：

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

这些测试只用于开发期定位回归。功能验收以真实客户端运行日志和可用时的 Computer Use 界面/状态观察为准；HTTP 健康检查和开发期回归检查不能单独标记功能完成。

## 启动服务

```powershell
$env:PYTHONPATH = "src"
python -m megapolis_local_service.server
```

默认监听 `127.0.0.1:8765`，数据写入 `data/`。服务提供：

- `GET /health`
- `GET /v1/profiles`
- `GET /v1/profiles/{profile_id}/city`
- `POST /v1/command`

## 启动 APK 兼容网关

原始 APK 不调用 JSON API，使用 XML/旧命令端点。接入 APK 时启动网关：

```powershell
$env:PYTHONPATH = "src"
python -m megapolis_local_service.gateway
```

网关和本地权威服务共用 SQLite 状态，并把原始请求写入 `data/legacy-requests.jsonl`。当前端点响应是接入夹具，真实 APK 日志会决定后续字段和命令实现。

## 模拟器连接

优先使用 ADB 端口反向转发，让模拟器中的客户端访问 `127.0.0.1:8765`：

```powershell
adb reverse tcp:8765 tcp:8765
```

Android Studio AVD 也可以让服务绑定 `0.0.0.0`，APK 访问宿主机别名 `10.0.2.2:8765`。端口转发只解决网络路由；原始 APK 仍需要端点和协议适配，不能直接假设它能调用 JSON API。

APK 兼容适配器的首批旧端点是 `/authorize_login`、`/country`、`/process`、`/sync_friends`、`/find_user_id` 和 `/get_user_id`。所有原始请求必须保存到本地日志，未知请求先返回结构化错误。

## 配置 D 盘 Android SDK 和 AVD

手动打开一次 Android Studio，安装位置使用 `D:\Android\Android Studio`，SDK 位置使用 `D:\Android\Sdk`。然后在本目录执行：

```powershell
.\tools\setup_android.ps1
```

脚本会安装 Platform 28、emulator、platform-tools 和 API 28 x86_64 Google APIs 镜像，并创建 `megapolis_api28` AVD。需要直接启动模拟器时加 `-Start`。

## 重打包 4.07 APK 的目标地址

配置补丁工具会改写 APK 内 `assets/def_apps_ios.yml` 的游戏/静态服务器列表，并移除旧签名。输出 APK 还必须用 Android SDK 的 `apksigner` 重新签名，才能安装：

```powershell
python tools/repack_apk.py `
  ..\..\apks\Megapolis_4.07_22480.apk `
  data\Megapolis_4.07_local.apk `
  --endpoint 10.0.2.2:8765/city_server_local
```

这一步只解决目标地址和包签名；旧 XML/命令协议仍以模拟器日志为准逐条补齐。

`content/catalog.json` 是开发期首测夹具，不代表已恢复的正式客户端内容；正式内容必须有 APK 实机证据或明确的本地替代层规格作为来源。
