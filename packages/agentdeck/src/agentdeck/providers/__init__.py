"""One module per AI tool. Add a tool by adding a module and listing it here."""

from .agy import AgyProvider
from .base import Provider
from .claude import ClaudeProvider
from .codex import CodexProvider
from .copilot import CopilotProvider
from .cursor import CursorProvider
from .device import DeviceProvider
from .kimi import KimiProvider
from .opencode import OpencodeProvider
from .peer import PeerProvider, peer_provider

_agy = AgyProvider()
_claude = ClaudeProvider()
_copilot = CopilotProvider()
_codex = CodexProvider()
_cursor = CursorProvider()
_device = DeviceProvider()
_kimi = KimiProvider()
_opencode = OpencodeProvider()

__all__ = [
    "AgyProvider",
    "CANONICAL_PROVIDERS",
    "ClaudeProvider",
    "CodexProvider",
    "CopilotProvider",
    "CursorProvider",
    "DeviceProvider",
    "KimiProvider",
    "OpencodeProvider",
    "PROVIDERS",
    "PROVIDER_ALIASES",
    "PeerProvider",
    "Provider",
    "peer_provider",
    "resolve_provider",
]

PROVIDER_ALIASES: dict[str, str] = {
    "antigravity": "agy",
}


def resolve_provider(name: str) -> str:
    """Resolve aliases like 'antigravity' to canonical provider ID 'agy'."""
    return PROVIDER_ALIASES.get(name.lower(), name.lower())


CANONICAL_PROVIDERS: tuple[str, ...] = ("claude", "copilot", "codex", "cursor", "agy", "opencode", "kimi", "device")

PROVIDERS: dict[str, Provider] = {
    "claude": _claude,
    "copilot": _copilot,
    "codex": _codex,
    "cursor": _cursor,
    "agy": _agy,
    "antigravity": _agy,
    "opencode": _opencode,
    "kimi": _kimi,
    "device": _device,
}
