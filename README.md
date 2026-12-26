# 精选 IPA · 自动源（AltStore / SideStore）

映匣（Yingxia）+ 精选开源 IPA 应用的 AltStore / SideStore 软件源，
由 GitHub Actions 定时自动维护。映匣发布新版本后源会自动更新；
同时每天自动发现高星开源 iOS 项目，校验通过后分类加入源中，
手机上刷新源即可看到新应用和更新提示。

## 订阅地址

在 AltStore / SideStore 中添加源，填入：

```
https://raw.githubusercontent.com/LUAN-ops/yingxia-altstore-source/main/source.json
```

## 收录规则

- **映匣**始终排在第一位，数据来自官方版本元数据
  <https://yingxia.getmegaportal.com/releases.json>，IPA 直连官方服务器。
- **开源应用**每天最多新增 5 个，来源为 GitHub 上高星（★200+）、
  近期仍在维护、且在 GitHub Releases 中提供现成 `.ipa` 的开源项目，
  覆盖侧载工具、音乐、视频娱乐、阅读、实用工具、社交、摄影、
  开发工具等分类（搜索主题按天轮换）。
- 每个候选加入前自动校验：下载资产可达、读取 IPA 内 `Info.plist`
  核实真实 bundleIdentifier / 版本号 / 最低 iOS 版本、与已有应用
  不重复。校验不通过的跳过并记录在 `data/registry.json`，不凑数。
- 已收录的开源应用每天自动检查新版，有新版插入其 `versions`
  数组最前面（AltStore 按数组顺序判断更新，不看日期字段）；
  app 对象的扁平兼容字段同步更新，兼容 AltStore Classic 客户端。
- 本仓库不托管、不转存 IPA，`downloadURL` 直连各项目官方发布资产；
  源只负责发现和下载，签名由你自己的侧载工具处理，无需在源里填写
  Apple ID、证书或签名信息。侧载前请自行确认来源可信。

## 手动触发

仓库页面 → **Actions** → **Update AltStore source** → **Run workflow**。
版本未变化且没有新应用通过校验时，脚本不产生提交，这是正常行为。

工作流需要写权限：仓库 **Settings → Actions → General → Workflow permissions**
选 **Read and write permissions**（YAML 中也已显式声明 `permissions: contents: write`）。

## 应用信息（已核实）

- 映匣 bundleIdentifier：`com.jo32.yingxia.ios`，最低 iOS 17.0
  （2026-12-25 从官方 IPA 的 `Info.plist` 核实）。
- 开源应用的 bundleIdentifier / 版本 / 最低 iOS 版本均在收录时
  从其 IPA 的 `Info.plist` 读取，图标从 IPA 内提取存入 `icons/`。
