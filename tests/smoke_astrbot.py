"""Offline lifecycle check using real AstrBot APIs and simulated adapters.

Run with AstrBot's Python environment, optionally supplying --astrbot-source.
This never starts a platform connection, database, model or application server.
"""

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


async def check(root: Path) -> None:
    import astrbot
    from aiocqhttp.bus import EventBus
    from astrbot.api import AstrBotConfig
    from astrbot.api.event import AstrMessageEvent, MessageChain
    from astrbot.api.message_components import Image
    from astrbot.api.star import Context
    from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
    from astrbot.core.platform.message_session import MessageSession
    from astrbot.core.platform.message_type import MessageType
    from astrbot.core.platform.platform import Metric
    from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_platform_adapter import (
        AiocqhttpAdapter,
    )
    from astrbot_plugin_true_group_blacklist.main import TrueGroupBlacklistPlugin

    schema = json.loads((root / "_conf_schema.json").read_text(encoding="utf-8"))
    queue = asyncio.Queue()
    adapter_config = {"ws_reverse_host": "127.0.0.1", "ws_reverse_port": 0, "id": "qq1"}
    adapter = AiocqhttpAdapter(adapter_config, {}, queue)
    meta = adapter.meta()
    bot = adapter.bot
    bot._bus = bus = EventBus()
    transport = AsyncMock(return_value={"message_id": 77})
    bot.api._wsr_api = SimpleNamespace(call_action=transport)
    cached_send = bot.send_group_msg
    notices = []

    @bus.on("notice.group_increase")
    async def welcome(event):
        notices.append(event["group_id"])

    # Only the context queue and adapter discovery are used by this plugin.
    context = Context.__new__(Context)
    context._event_queue = queue
    adapters = [adapter]
    context.platform_manager = SimpleNamespace(
        platform_insts=adapters, get_insts=lambda: adapters
    )
    context.astrbot_config_mgr = SimpleNamespace(
        get_conf=lambda _: {
            "provider_ltm_settings": {"group_message_history_enable": True}
        }
    )
    history = AsyncMock()
    context.message_history_manager = SimpleNamespace(insert_message_chain=history)
    group_type = MessageType.GROUP_MESSAGE
    text = MessageChain().message("offline text")
    image = MessageChain([Image.fromBase64("AA==")])

    def event(group):
        message = AstrBotMessage()
        message.group_id = group
        message.type = (
            MessageType.GROUP_MESSAGE if group else MessageType.FRIEND_MESSAGE
        )
        message.sender = MessageMember("42", "offline")
        message.message = []
        message.raw_message = {"group_id": group} if group else {"user_id": "42"}
        return AstrMessageEvent("/help", message, meta, group or "42")

    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "data" / "config" / "blacklist_config.json"
        path.parent.mkdir(parents=True)
        # Emulate an upgrade: the old configuration has no mode/whitelist keys.
        path.write_text(
            json.dumps({"enabled": True, "blocked_groups": ["123"]}),
            encoding="utf-8",
        )
        config = AstrBotConfig(str(path), schema=schema)
        assert config["mode"] == "blacklist" and config["allowed_groups"] == []
        plugin = TrueGroupBlacklistPlugin(context, config)
        await plugin.initialize()
        try:
            await queue.put(event("123"))
            assert queue.empty(), "Upgrade must preserve the old blacklist"
            with patch.object(Metric, "upload", new_callable=AsyncMock):
                assert not await context.send_message("qq1:GroupMessage:555_123", image)
                await adapter.send_by_session(
                    MessageSession("qq1", group_type, "123"), text
                )
                await cached_send(group_id=123, message="offline text")
                await bot.api.send_group_msg(
                    group_id="000123",
                    message=[{"type": "image", "data": {"file": "fake"}}],
                )
                await bot.call_action(
                    "send_group_forward_msg", group_id=123, messages=[]
                )
                await bot.send_msg(group_id=123, message="offline text")
                await bot.call_action("upload_group_file", group_id=123, file="fake")
                await bot.call_action(
                    ".handle_quick_operation_async",
                    context={"group_id": 123, "message_type": "group"},
                    operation={"reply": "offline"},
                )
                transport.assert_not_awaited()
                history.assert_not_awaited()
        finally:
            await plugin.terminate()

        config.update(mode="whitelist", allowed_groups=["qq1|123"])
        config.save_config()
        config = AstrBotConfig(str(path), schema=schema)
        plugin = TrueGroupBlacklistPlugin(context, config)
        await plugin.initialize()
        try:
            await plugin.initialize()
            await plugin.on_platform_loaded()
            await plugin.on_astrbot_loaded()
            assert len(plugin._onebot_guards) == 1, (
                "Lifecycle hooks must not wrap twice"
            )
            allowed, private = event("123"), event("")
            await queue.put(allowed)
            await queue.put(event("456"))
            queue.put_nowait(private)
            assert queue.qsize() == 2
            assert await queue.get() is allowed
            queue.task_done()
            assert await queue.get() is private
            queue.task_done()
            await asyncio.wait_for(queue.join(), 1)
            for group in (123, 456):
                await bus.emit("notice.group_increase", {"group_id": group})
            assert notices == [123]
            with patch.object(Metric, "upload", new_callable=AsyncMock):
                assert not await context.send_message("qq1:GroupMessage:456", text)
                assert await context.send_message("qq1:GroupMessage:555_123", text)
                transport.assert_awaited_once()
                assert transport.await_args.kwargs["group_id"] == 123
                history.assert_awaited_once()
                await bot.send_msg(
                    message_type="private", user_id=456, message="offline"
                )
                await bot.get_group_info(group_id=456)
                assert transport.await_count == 3

                replacement = AiocqhttpAdapter(adapter_config, {}, queue)
                replacement_transport = AsyncMock(return_value={"message_id": 88})
                replacement.bot.api._wsr_api = SimpleNamespace(
                    call_action=replacement_transport
                )
                adapters[:] = [replacement]
                await plugin.on_platform_loaded()
                await replacement.bot.send_group_msg(group_id=456, message="offline")
                replacement_transport.assert_not_awaited()
                await replacement.bot.send_group_msg(group_id=123, message="offline")
                replacement_transport.assert_awaited_once()
        finally:
            await plugin.terminate()
        await plugin.terminate()
        assert "put" not in vars(queue) and "put_nowait" not in vars(queue)
        assert "emit" not in vars(bus)
        assert "send_message" not in vars(context)
        assert "send_by_session" not in vars(adapter)
        assert "call_action" not in vars(bot.api)
        assert await cached_send(group_id=456, message="offline") == {"message_id": 77}
        queue.put_nowait(event("456"))
        assert queue.qsize() == 1
    print(
        f"AstrBot {astrbot.__version__}: config upgrade, persistence, real events, "
        "whitelist, proactive sends, OneBot sends and lifecycle checks passed."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--astrbot-source", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root.parent))
    if args.astrbot_source:
        sys.path.insert(0, str(args.astrbot_source.resolve()))
    asyncio.run(check(root))


if __name__ == "__main__":
    main()
