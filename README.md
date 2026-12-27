<!-- auto-mas:i18n
{
  "display_name_i18n": {
    "de_DE": "Zenless Zone Zero OneDragon",
    "sv_SE": "Zenless Zone Zero OneDragon",
    "zh_TW": "絕區零一條龍專項",
    "zh_CN": "绝区零一条龙专项",
    "en": "Zenless Zone Zero OneDragon",
    "ja": "ゼンレスゾーンゼロ OneDragon"
  },
  "description_i18n": {
    "de_DE": "Zenless Zone Zero OneDragon-Adapter für verwaltete Skripte, Kontokonfiguration, automatische Ausführungen und Wiederherstellung aus Sicherungen.",
    "sv_SE": "Zenless Zone Zero OneDragon-adapter för hanterade skript, kontoinställningar, automatiska körningar och återställning från säkerhetskopior.",
    "zh_TW": "絕區零一條龍專項介面卡，支援託管、帳號配置、自動代理和備份恢復。",
    "zh_CN": "绝区零一条龙专项适配器，支持托管、账号配置、自动代理和备份恢复。",
    "en": "Zenless Zone Zero OneDragon adapter for managed scripts, account configuration, automated runs, and backup recovery.",
    "ja": "ゼンレスゾーンゼロ OneDragon の管理、アカウント設定、自動実行、バックアップ復元に対応するアダプターです。"
  },
  "tags_i18n": {
    "de_DE": ["Skriptadapter","Zenless Zone Zero"],
    "sv_SE": ["Skriptadapter","Zenless Zone Zero"],
    "zh_TW": ["專項適配","絕區零"],
    "zh_CN": ["专项适配", "绝区零"],
    "en": ["Script adapter", "Zenless Zone Zero"],
    "ja": ["専用アダプター", "ゼンレスゾーンゼロ"]
  }
}
-->

<h1 align="center">AUTO-MAS · 绝区零一条龙专项</h1>

<p align="center">为《绝区零》一条龙管理多个账号和实例。</p>

<p align="center">
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/AUTO-MAS-Project/auto-mas-plugin-script-zzzod?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/forks"><img alt="Forks" src="https://img.shields.io/github/forks/AUTO-MAS-Project/auto-mas-plugin-script-zzzod?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/commits/main"><img alt="最近提交" src="https://img.shields.io/github/last-commit/AUTO-MAS-Project/auto-mas-plugin-script-zzzod?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/graphs/contributors"><img alt="贡献人数" src="https://img.shields.io/github/contributors/AUTO-MAS-Project/auto-mas-plugin-script-zzzod?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/ci.yml?style=flat-square"></a>
  <a href="https://pypi.org/project/auto-mas-zzzod-adapter/"><img alt="PyPI" src="https://img.shields.io/pypi/v/auto-mas-zzzod-adapter?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/blob/main/LICENSE"><img alt="许可证" src="https://img.shields.io/github/license/AUTO-MAS-Project/auto-mas-plugin-script-zzzod?style=flat-square"></a>
</p>

<!-- maintainers:start -->
**主要负责人**　待组织确认
<!-- maintainers:end -->

## 功能介绍

可以按账号选用共享配置、独立配置或原生直控，并管理启动器、任务目录和实例槽位。同一设备上的实例可成组执行，不同设备依次运行。完成后可以查看托管汇总及每个账号的任务报告。

## 首次使用

1. 更新已有托管前，先备份 `config/` 和 `data/data.db`。在插件中心启用绝区零一条龙专项。
2. 新建托管，选择启动器和任务目录，核对要使用的实例。
3. 为账号选择配置来源，先运行一个实例并核对结果，再安排多实例调度。

## 问题反馈

遇到问题或有功能建议，请前往 [AUTO-MAS 主仓 Issues](https://github.com/AUTO-MAS-Project/AUTO-MAS/issues) 反馈。

## 参与贡献

先阅读[插件开发与调试](https://doc.auto-mas.top/developer/plugins/fundamentals/develop.html)。插件源码位于 [src](https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/tree/main/src)，SDK 和第三方依赖见 [pyproject.toml](https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/blob/main/pyproject.toml)。历次更新见[更新日志](https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/blob/main/CHANGELOG.md)。

<details>
<summary>开发、测试与发布说明</summary>

### 专项能力

- 托管和账号配置接管，支持共享配置、独立配置及原生直控。
- 自动代理支持单实例和多实例调度。同一设备可成组运行，不同设备依次执行。保留普通代理结果汇总和账号统计。
- 支持启动器选择、任务目录、原生配置与只看会话，以及原生实例管理、槽位管理、备份和恢复。
- 声明插件自己的托管与账号编辑块、图标和问题包规则，并提供专项 HTTP API 和 MCP 工具。
- 通过 LogFlow 按实际账号发布运行中及最终的应用节点。每个托管汇总一次，各账号沿用自己的通知详情模式。
- 支持在拥有管理员权限的桌面分身中运行自动代理。

### 源码联调

将待验证的插件源码放在配套 AUTO-MAS 源码工作区的 `plugins/zzzod_adapter`，在插件中心启用。建议使用独立测试配置。接管存量配置前备份 `config/` 和 `data/data.db`。

宿主切换已合入 [AUTO-MAS #2177](https://github.com/AUTO-MAS-Project/AUTO-MAS/pull/2177)。需要回退到内置专项版本时，先停止 MAS，再恢复同一时点的备份配置和数据库。

源码联调使用提供统一配置入口和 LogFlow 节点接口的宿主。[LogFlow #2072](https://github.com/AUTO-MAS-Project/AUTO-MAS/pull/2072)

### 上线验收

- **节点查看** · 运行中和运行结束后均可用宿主的调度查询接口选择账号读取 LogFlow 节点。公版节点页面由宿主后续接入。
- **公开发行** · 使用同批候选宿主和 wheel 检查市场安装、重启、存量接管及 Runtime 远端升级。

### 本地构建

在本仓库根目录构建并检查 wheel 和源码包。

```powershell
uv build
uvx twine check --strict dist/*.whl dist/*.tar.gz
```

</details>

## 关于

### 特别鸣谢

- 感谢 绝区零一条龙开发者提供任务编排和多实例管理工具。

### 贡献者

感谢以下贡献者对本项目做出的贡献

<a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-zzzod/graphs/contributors">

  <img src="https://contrib.rocks/image?repo=AUTO-MAS-Project/auto-mas-plugin-script-zzzod" />

</a>

### Star History

[![仓库 Star 趋势](https://api.star-history.com/chart?repos=AUTO-MAS-Project/auto-mas-plugin-script-zzzod&type=date)](https://www.star-history.com/?repos=AUTO-MAS-Project/auto-mas-plugin-script-zzzod&type=date)

### 官方社区

欢迎加入 AUTO-MAS 项目组官方社群！

- QQ 交流群：[957750551](https://qm.qq.com/q/bd9fISNoME)
- QQ 开发者交流群：[1094208135](https://qm.qq.com/q/MJYbfjwScM)
- Telegram：[@AUTO_MAS_top](https://t.me/AUTO_MAS_top)
