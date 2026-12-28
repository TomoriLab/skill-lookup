"""Shared Typer settings and adapters for synchronous and asynchronous commands."""

from collections.abc import Awaitable, Callable
from functools import wraps
lazy import asyncio

import typer

lazy from skill_lookup.api import InvalidRequest
lazy from skill_lookup.application.manager import SkillManager
lazy from skill_lookup.infrastructure import skill_store


def application() -> typer.Typer:
    return typer.Typer(
        add_completion=False,
        pretty_exceptions_enable=False,
        rich_markup_mode=None,
        context_settings={"help_option_names": ["-h", "--help"]},
    )


def manager() -> SkillManager:
    return SkillManager(skill_store())


def as_command[**P](operation: Callable[P, Awaitable[None]]) -> Callable[P, None]:
    """Connect Typer callbacks to the async API without changing their signatures."""

    @wraps(operation)
    def run(*args: P.args, **kwargs: P.kwargs) -> None:
        try:
            asyncio.run(operation(*args, **kwargs))
        except InvalidRequest as error:
            raise typer.BadParameter(str(error)) from error

    return run
