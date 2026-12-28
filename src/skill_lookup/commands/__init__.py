"""Command names used by dispatch and by reusable compact lookup paths."""

MEMORY_COMMANDS = frozenset({"remember", "recall"})
MANAGE_COMMANDS = frozenset(
    {
        "install",
        "update",
        "remove",
        "list",
        "verify",
        "pin",
        "search",
        "migrate",
        "load",
        "unload",
        "active",
        "audit",
        "bootstrap",
        "profile",
    }
)
