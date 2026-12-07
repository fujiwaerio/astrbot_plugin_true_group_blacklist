"""Apply the group rules before an adapter or SDK sends a message."""

from __future__ import annotations

from collections.abc import Mapping

from .guard import GroupRules, normalize_id


def onebot_group_id(value):
    group = normalize_id(value)
    # QQ group IDs are numeric. The adapter converts the session ID to int.
    if group.isascii() and group.isdecimal():
        return group.lstrip("0") or "0"
    return group


def session_group_id(session, platform_type):
    if getattr(getattr(session, "message_type", None), "value", None) != "GroupMessage":
        return ""
    group = normalize_id(getattr(session, "session_id", None))
    # Match the destination selected by the adapter for per-user group sessions.
    if platform_type in {"aiocqhttp", "qq_official", "qq_official_webhook"}:
        group = group.rsplit("_", 1)[-1]
    elif platform_type == "discord" and "_" in group:
        group = group.split("_", 2)[1]
    return onebot_group_id(group) if platform_type == "aiocqhttp" else group


def onebot_send_group(action, params):
    # Some OneBot implementations also accept the asynchronous action suffix.
    action = action.removesuffix("_async") if isinstance(action, str) else ""
    if action in {
        "send_group_msg",
        "send_group_forward_msg",
        "send_forward_msg",
        "upload_group_file",
    }:
        return onebot_group_id(params.get("group_id"))
    if action == "send_msg" and params.get("message_type") in (None, "", "group"):
        return onebot_group_id(params.get("group_id"))
    if action == ".handle_quick_operation":
        context, operation = params.get("context"), params.get("operation")
        if (
            isinstance(context, Mapping)
            and isinstance(operation, Mapping)
            and operation.get("reply") is not None
            and context.get("message_type") in (None, "", "group")
        ):
            return onebot_group_id(context.get("group_id"))
    return ""


def session_destination(meta, /, session, message_chain):
    return session_group_id(session, meta.name), meta.id


def onebot_destination(platform_id, /, action, **params):
    return onebot_send_group(action, params), platform_id


class OutboundGuard:
    """Guard one async method on one instance and restore it on unload."""

    def __init__(
        self, target, method, rules: GroupRules, destination, blocked_result=None
    ):
        self.target = target
        self.method = method
        self.active = False
        original = getattr(target, method)
        self._had_instance_method = method in vars(target)
        self._instance_method = vars(target).get(method)

        async def guarded(*args, **kwargs):
            if self.active and rules.enabled:
                group, platform = destination(*args, **kwargs)
                if rules.blocks_group(group, platform):
                    return blocked_result
            return await original(*args, **kwargs)

        self._guarded = guarded

    def install(self):
        setattr(self.target, self.method, self._guarded)
        self.active = True

    def uninstall(self):
        self.active = False
        # Leave any wrapper installed after ours in place. Saved references to
        # our wrapper become transparent once inactive.
        if getattr(self.target, self.method, None) is self._guarded:
            if self._had_instance_method:
                setattr(self.target, self.method, self._instance_method)
            else:
                delattr(self.target, self.method)
