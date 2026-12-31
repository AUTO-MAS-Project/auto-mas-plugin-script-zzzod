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

# AUTO-MAS 绝区零一条龙专项

绝区零一条龙专项已可在配套的 AUTO-MAS 源码宿主中使用。独立配置和原生直控已分别完成一轮实机代理，新建实例及配置导入已核对落盘。当前以源码联调为主，公开发行和市场安装验收待完成。

## 已实现

- 托管和账号配置接管，支持共享配置、独立配置及原生直控。
- 自动代理支持单实例和多实例调度。同一设备可成组运行，不同设备依次执行。保留普通代理结果汇总和账号统计。
- 支持启动器选择、任务目录、原生配置与只看会话，以及原生实例管理、槽位管理、备份和恢复。
- 声明插件自己的托管与账号编辑块、图标和问题包规则，并提供专项 HTTP API 和 MCP 工具。
- 通过 LogFlow 按实际账号发布运行中及最终的应用节点。每个托管汇总一次，各账号沿用自己的通知详情模式。
- 支持在拥有管理员权限的桌面分身中运行自动代理。

## 源码联调

将待验证的插件源码放在配套 AUTO-MAS 源码工作区的 `plugins/zzzod_adapter`，在插件中心启用。建议使用独立测试配置。接管存量配置前备份 `config/` 和 `data/data.db`。

宿主切换已合入 [AUTO-MAS #2177](https://github.com/AUTO-MAS-Project/AUTO-MAS/pull/2177)。需要回退到内置专项版本时，先停止 MAS，再恢复同一时点的备份配置和数据库。

1.0.0b1 需要 `auto-mas-core==5.10.0b2.dev6`。源码联调使用提供统一配置入口和 LogFlow 节点接口的宿主。[LogFlow #2072](https://github.com/AUTO-MAS-Project/AUTO-MAS/pull/2072)

## 上线验收

用户可见的改动请在 [changelog.d](changelog.d/README.md) 新增一条碎片，不直接改根更新日志。发版 PR 提升版本后运行 `python scripts/changelog.py collect`；合并后仍由维护者按原办法推送版本标签发布。

- **节点查看** · 运行中和运行结束后均可用宿主的调度查询接口选择账号读取 LogFlow 节点。公版节点页面由宿主后续接入。
- **公开发行** · 使用同批候选宿主和 wheel 检查市场安装、重启、存量接管及 Runtime 远端升级。

## 本地构建

在本仓库根目录构建并检查 wheel 和源码包。

```powershell
uv build
uvx twine check --strict dist/*.whl dist/*.tar.gz
```
