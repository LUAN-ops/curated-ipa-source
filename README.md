# 精选 IPA 源（AltStore / SideStore）

每天精选各分类一个高星开源应用 IPA，自动校验后分类收录的
AltStore / SideStore 软件源，由 GitHub Actions 定时自动维护。
覆盖侧载工具、音乐、视频娱乐、阅读、社交、摄影、开发工具、游戏等分类；
已收录应用每天自动检查新版，手机上刷新源即可看到新应用和更新提示。

## 订阅地址

在 AltStore / SideStore 中添加源，填入：

```
https://raw.githubusercontent.com/LUAN-ops/yingxia-altstore-source/main/source.json
```

## 收录规则

- 每天每个分类最多新增 1 个应用，避免同一类型刷屏；
  视频分类的第一位为官方直链自动更新的视频应用。
- 开源应用来源为 GitHub 上高星（★200+）、近期仍在维护、
  且在 GitHub Releases 中提供现成 `.ipa` 的开源项目。
- 每个候选加入前自动校验：下载资产可达、读取 IPA 内 `Info.plist`
  核实真实 bundleIdentifier / 版本号 / 最低 iOS 版本、与已有应用
  不重复。校验不通过的跳过并记录在 `data/registry.json`，不凑数。
- 已收录应用每天自动检查新版，有新版插入其 `versions` 数组最前面
  （AltStore 按数组顺序判断更新，不看日期字段）；
  app 对象的扁平兼容字段同步更新，兼容 AltStore Classic 客户端。
- 本仓库不托管、不转存 IPA，`downloadURL` 直连各项目官方发布资产；
  源只负责发现和下载，签名由你自己的侧载工具处理，无需在源里填写
  Apple ID、证书或签名信息。侧载前请自行确认来源可信。

## 手动触发

仓库页面 → **Actions** → **Update AltStore source** → **Run workflow**。
没有新版本且没有新应用通过校验时，脚本不产生提交，这是正常行为。

工作流需要写权限：仓库 **Settings → Actions → General → Workflow permissions**
选 **Read and write permissions**（YAML 中也已显式声明 `permissions: contents: write`）。
