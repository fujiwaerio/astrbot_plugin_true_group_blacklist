"""Filter incoming events and outgoing messages by group."""

from functools import partial

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import filter
from astrbot.api.star import Context, Star
from astrbot.core.platform.message_session import MessageSession

from .guard import GroupRules, OneBotGuard, QueueGuard
from .outbound import (
    OutboundGuard,
    onebot_destination,
    session_destination,
    session_group_id,
)


class TrueGroupBlacklistPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig) -> None:
        super().__init__(context)
        self.config = config
        self._guard: QueueGuard | None = None
        self._onebot_guards: list[OneBotGuard] = []
        self._outbound_guards: dict[tuple[int, str], OutboundGuard] = {}

    async def initialize(self) -> None:
        if self._guard is not None:
            return
        rules = GroupRules(
            self.config.get("blocked_groups", []),
            self.config.get("enabled", True),
            mode=self.config.get("mode", "blacklist"),
            allowed_groups=self.config.get("allowed_groups", []),
        )
        # Runtime wrapping is intentional: ordinary message handlers run too late.
        # Use the public accessor; fail visibly rather than silently downgrade.
        guard = QueueGuard(self.context.get_event_queue(), rules, logger)
        guard.install()
        self._guard = guard
        try:
            self._protect_send(
                self.context, "send_message", self._context_destination, False
            )
            self._attach_platform_guards()
        except Exception:
            await self.terminate()
            raise
        logger.info(
            "True Group Blacklist: inbound and outbound guards ready "
            "(enabled=%s, mode=%s, blocked=%d, allowed=%d).",
            rules.enabled,
            rules.mode,
            len(rules.global_ids) + len(rules.scoped_ids),
            len(rules.allowed_ids) + len(rules.allowed_scoped_ids),
        )

    def _context_destination(self, session, message_chain):
        if isinstance(session, str):
            try:
                session = MessageSession.from_str(session)
            except ValueError:
                # Leave the framework's invalid-session error intact.
                return "", ""
        if (
            getattr(getattr(session, "message_type", None), "value", None)
            != "GroupMessage"
        ):
            return "", ""
        platform_id = session.platform_name
        platform = self.context.get_platform_inst(platform_id)
        if platform is None:
            return "", ""
        return session_group_id(session, platform.meta().name), platform_id

    def _protect_send(self, target, method, destination, blocked_result=None) -> None:
        key = (id(target), method)
        if key in self._outbound_guards or self._guard is None:
            return
        guard = OutboundGuard(
            target, method, self._guard.rules, destination, blocked_result
        )
        guard.install()
        self._outbound_guards[key] = guard

    def _attach_platform_guards(self) -> None:
        if self._guard is None:
            return
        manager = getattr(self.context, "platform_manager", None)
        if manager is None:
            return
        for platform in manager.get_insts():
            meta = platform.meta()
            self._protect_send(
                platform,
                "send_by_session",
                partial(session_destination, meta),
            )
            if meta.name != "aiocqhttp":
                continue
            client = getattr(platform, "bot", None)
            # bot.call_action, bot.send, bot.api and bot.sync converge here.
            api = getattr(client, "api", None)
            if not callable(getattr(api, "call_action", None)):
                logger.warning("True Group Blacklist: OneBot send API unavailable.")
            else:
                self._protect_send(
                    api,
                    "call_action",
                    partial(onebot_destination, meta.id),
                )
            bus = getattr(client, "_bus", None)
            if any(g.bus is bus for g in self._onebot_guards):
                continue
            gate = OneBotGuard(bus, meta.id, self._guard.rules, logger)
            gate.install()
            self._onebot_guards.append(gate)
            logger.info("True Group Blacklist: OneBot guards attached on %s.", meta.id)

    @filter.on_platform_loaded()
    async def on_platform_loaded(self):
        # Called for startup and newly loaded/replaced adapters; no polling gap.
        self._attach_platform_guards()

    @filter.on_astrbot_loaded()
    async def on_astrbot_loaded(self):
        self._attach_platform_guards()

    async def terminate(self) -> None:
        for guard in reversed(self._outbound_guards.values()):
            guard.uninstall()
        self._outbound_guards.clear()
        for guard in reversed(self._onebot_guards):
            guard.uninstall()
        self._onebot_guards.clear()
        if self._guard is not None:
            self._guard.uninstall()
            self._guard = None
