# 真正的群黑名单（含群白名单）

版本 v1.1.1 · 维护者 fujiwaerio · MIT License

按群拦截 AstrBot 入站事件和出站消息，支持黑名单和白名单两种模式。出站规则覆盖定时任务、主动推送，以及通过 AstrBot 的 OneBot 客户端直接发送的文字、图片、合并转发与群文件。

## 安装与配置

1. 在 AstrBot WebUI 的插件管理页面通过仓库链接安装，或通过本地 ZIP 上传安装。仓库链接：`https://github.com/fujiwaerio/astrbot_plugin_true_group_blacklist`。
2. 打开插件配置，保持启用。
3. 要实现“仅这个群不拦截，其他群全部拦截”，把“群拦截模式”设为 `whitelist`。
4. 在“群白名单”填入需要放行的群号；仅放行一个群时只填一项。
5. 保存并重载插件，在白名单群、其他群和普通私聊中做对照测试。

```json
{
  "enabled": true,
  "mode": "whitelist",
  "allowed_groups": ["123456789"],
  "blocked_groups": []
}
```

请将示例群号替换成实际群号。

## 配置项

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `enabled` | `true` | 是否启用群事件和群消息拦截 |
| `mode` | `blacklist` | `blacklist` 仅拦截黑名单；`whitelist` 仅放行白名单群 |
| `allowed_groups` | `[]` | 白名单模式中放行的群；为空时拦截所有可识别群 |
| `blocked_groups` | `[]` | 黑名单模式中拦截的群 |

- 群 ID 按字符串精确匹配。不要填写群名、用户 QQ 号或带用户后缀的会话 ID。
- 群号如 `123456789` 会匹配所有连接上同号的群；`平台实例ID|群ID` 仅匹配指定连接。平台实例 ID 不是适配器类型 `aiocqhttp`。
- 白名单模式中黑名单不参与拦截判断；同一群在两个名单中时仍放行。
- 普通私聊与无群 ID 的心跳放行。正文提及群号不会影响判断。
- 发送者权限不构成例外；管理员的群消息也受当前模式约束。
- 默认仍使用黑名单模式，升级保留已有黑名单。切换模式后保存并重载。
- 配置使用 `_conf_schema.json` 和 `AstrBotConfig`，由 AstrBot 保存到 `data/config`。

## 拦截范围与兼容性

入站检查位于共享队列入口和 OneBot SDK 事件总线。出站检查覆盖 `Context.send_message`、平台会话发送 `send_by_session` 和 AstrBot 当前 OneBot 客户端的群消息发送操作。命中规则时，`Context.send_message` 返回 `False`，OneBot SDK 不会发起请求，也不会返回消息 ID。

覆盖范围以 AstrBot 管理的发送路径为限。插件自行建立的 HTTP/WebSocket 连接、其他平台独立客户端、发送前已提交到协议端的消息均在覆盖范围之外。无法识别群信息的事件可能放行。

插件在当前队列、适配器和 SDK 实例上安装拦截，卸载时恢复。运行时包装与 aiocqhttp 内部总线需要随核心及 SDK 更新验证。声明版本范围为 `>=4.28.1,<5`，已在 AstrBot 4.29.4 和 4.30.3 上验证。

## 开发验证

```sh
python -m unittest discover -s tests -v
python tests/smoke_astrbot.py --astrbot-source /path/to/AstrBot
```

34 项规则、队列及 aiocqhttp EventBus 回归测试和离线集成检查均已通过。集成检查使用真实 QQ 适配器和 SDK，将协议端发送替换为测试桩，检查文字、图片、群转发和文件是否到达发送边界。详见 `VALIDATION.md`。

## 仓库与许可证

[GitHub 仓库](https://github.com/fujiwaerio/astrbot_plugin_true_group_blacklist)

MIT 许可证的完整版权和许可声明见 [LICENSE](LICENSE)。

开发参考：[AstrBot 插件开发指南](https://docs.astrbot.app/dev/star/plugin-new.html)、[插件配置](https://docs.astrbot.app/dev/star/guides/plugin-config.html)。
