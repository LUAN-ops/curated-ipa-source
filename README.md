# 映匣 · 自动源（AltStore / SideStore）

映匣（Yingxia）iOS 版的 AltStore / SideStore 软件源，由 GitHub Actions 定时自动维护。
映匣发布新版本后，源会自动发现并更新，手机上刷新源即可看到更新提示。

## 订阅地址

在 AltStore / SideStore 中添加源，填入：

```
https://raw.githubusercontent.com/LUAN-ops/yingxia-altstore-source/main/source.json
```

## 工作原理

- 数据源：官方版本元数据 <https://yingxia.getmegaportal.com/releases.json>
  （`releases` 数组按最新在前排序，含 `version` / `build` / `date`）。
- `links.ios` 是官网锚点链接而非直链，IPA 下载地址由版本号拼接：
  `https://download.getmegaportal.com/yingxia/{version}/Yingxia-{version}-ios.ipa`
- GitHub Actions 每天 UTC 03:17（北京时间 11:17）运行
  [`scripts/update_source.py`](scripts/update_source.py)：
  取最新版本、HEAD 校验 IPA 可达并读取大小、与现有 `source.json` 对比，
  有新版本才把条目插入 `apps[0].versions` 数组最前面并提交回仓库。
- `versions[0]` 始终是最新版（AltStore 按数组顺序判断更新，不看日期字段）；
  app 对象的扁平兼容字段（`version` / `versionDate` / `downloadURL` / `size`）
  同步更新，兼容 AltStore Classic 客户端。
- 本仓库不托管、不转存 IPA，`downloadURL` 直连官方服务器下载；
  源只负责发现和下载，签名由你自己的侧载工具处理，无需在源里填写
  Apple ID、证书或签名信息。

## 手动触发

仓库页面 → **Actions** → **Update AltStore source** → **Run workflow**。
首次运行后 `source.json` 位于仓库根目录；若版本未变化，脚本会报告
already up to date 且不产生提交，这是正常行为。

工作流需要写权限：仓库 **Settings → Actions → General → Workflow permissions**
选 **Read and write permissions**（YAML 中也已显式声明 `permissions: contents: write`）。

## 应用信息（已核实）

以下字段于 2026-12-25 从官方 IPA（Yingxia 1.8.65 build 104）的
`Payload/TVBox-iOS.app/Info.plist` 核实，非占位符：

- `bundleIdentifier`：`com.jo32.yingxia.ios`
- `CFBundleShortVersionString` / `CFBundleVersion`：与 `releases.json` 的
  `version` / `build` 一致
- `minOSVersion`：`17.0`
