"""Minimal asyncio client for the NUT network protocol (upsd, port 3493).

Standard library only, so it can be tested without Home Assistant. Every
operation opens its own connection: upsd is local and polled rarely.
"""

from __future__ import annotations

import asyncio

DEFAULT_TIMEOUT = 10.0


class NutError(Exception):
    """Any failure talking to upsd."""


class NutConnectionError(NutError):
    """upsd could not be reached or closed the connection."""


class NutCommandError(NutError):
    """upsd answered ERR."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def quote(value: str) -> str:
    """Quote an argument the way the NUT protocol expects it."""
    if "\n" in value or "\r" in value:
        raise NutError("Line breaks are not allowed in NUT arguments")
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def unquote(value: str) -> str:
    """Reverse quote() for a value returned by upsd."""
    if len(value) < 2 or value[0] != '"' or value[-1] != '"':
        return value
    result: list[str] = []
    escaped = False
    for char in value[1:-1]:
        if char == "\\" and not escaped:
            escaped = True
            continue
        result.append(char)
        escaped = False
    return "".join(result)


class NutClient:
    """Talk to one upsd server."""

    def __init__(
        self,
        host: str,
        port: int = 3493,
        username: str | None = None,
        password: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.host = host
        self.port = port
        self._username = username
        self._password = password
        self._timeout = timeout
        self._lock = asyncio.Lock()

    async def list_ups(self) -> list[str]:
        """Return the names of the UPSes served."""
        rows = await self._list("UPS")
        return [row.split(" ", 1)[0] for row in rows]

    async def list_vars(self, ups: str) -> dict[str, str]:
        """Return every variable of a UPS."""
        return self._pairs(await self._list(f"VAR {ups}"))

    async def list_writable(self, ups: str) -> dict[str, str]:
        """Return the variables upsrw can change."""
        return self._pairs(await self._list(f"RW {ups}"))

    async def list_commands(self, ups: str) -> list[str]:
        """Return the instant commands of a UPS."""
        return sorted(await self._list(f"CMD {ups}"))

    async def run_command(self, ups: str, command: str) -> None:
        """Run an instant command (needs a user with instcmds)."""
        await self._authenticated(f"INSTCMD {ups} {command}")

    async def set_var(self, ups: str, name: str, value: str) -> None:
        """Change a writable variable (needs a user with actions = set)."""
        await self._authenticated(f"SET VAR {ups} {name} {quote(value)}")

    @staticmethod
    def _pairs(rows: list[str]) -> dict[str, str]:
        result: dict[str, str] = {}
        for row in rows:
            name, _, value = row.partition(" ")
            result[name] = unquote(value)
        return result

    async def _list(self, what: str) -> list[str]:
        """Run LIST <what> and return each row without its repeated prefix."""

        async def operation(reader, writer) -> list[str]:
            first = await self._exchange(reader, writer, f"LIST {what}")
            if first != f"BEGIN LIST {what}":
                raise NutError(f"Unexpected answer to LIST {what}")
            rows: list[str] = []
            while (line := await self._readline(reader)) != f"END LIST {what}":
                rows.append(line.removeprefix(f"{what} "))
            return rows

        return await self._connected(operation, authenticate=False)

    async def _authenticated(self, line: str) -> None:
        async def operation(reader, writer) -> None:
            answer = await self._exchange(reader, writer, line)
            if not answer.startswith("OK"):
                raise NutError(f"Unexpected answer: {answer}")

        await self._connected(operation, authenticate=True)

    async def _connected(self, operation, *, authenticate: bool):
        async with self._lock:
            writer = None
            try:
                async with asyncio.timeout(self._timeout):
                    reader, writer = await asyncio.open_connection(self.host, self.port)
                    if authenticate:
                        if self._username:
                            await self._exchange(
                                reader, writer, f"USERNAME {quote(self._username)}"
                            )
                        if self._password:
                            await self._exchange(
                                reader, writer, f"PASSWORD {quote(self._password)}"
                            )
                    return await operation(reader, writer)
            except (OSError, TimeoutError, UnicodeError) as err:
                # Never include the line sent: it may hold the password.
                raise NutConnectionError(
                    f"Cannot talk to upsd at {self.host}:{self.port}: {type(err).__name__}"
                ) from err
            finally:
                if writer is not None:
                    writer.close()

    async def _exchange(self, reader, writer, line: str) -> str:
        writer.write(f"{line}\n".encode())
        await writer.drain()
        answer = await self._readline(reader)
        if answer.startswith("ERR"):
            raise NutCommandError(answer.removeprefix("ERR").strip())
        return answer

    @staticmethod
    async def _readline(reader) -> str:
        raw = await reader.readline()
        if not raw:
            raise NutConnectionError("upsd closed the connection")
        return raw.decode().rstrip("\r\n")
