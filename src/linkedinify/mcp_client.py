"""Serial MCP client for linkedin-mcp-server. Never parallelize browser calls."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from linkedinify.config import AppConfig
from linkedinify.parsers import connect_status, parse_person_profile, parse_search_people, parse_sidebar_profiles

log = logging.getLogger(__name__)

_PROCESS_LOCK = threading.Lock()


class McpError(RuntimeError):
    pass


class LinkedInMcp:
    """Thin wrapper: one tool call at a time against uvx mcp-server-linkedin."""

    def __init__(
        self,
        cfg: AppConfig,
        *,
        dry_run: bool = False,
        tool_timeout_seconds: float | None = None,
        lock_wait_seconds: float | None = None,
    ) -> None:
        self.cfg = cfg
        self.dry_run = dry_run
        mcp = cfg.section("mcp")
        command = str(mcp.get("command") or "uvx")
        command_path = Path(command).expanduser()
        if not command_path.is_absolute():
            command_path = cfg.root / command_path
        self.command = str(command_path if command_path.exists() else command)
        default_args = ["mcp-server-linkedin@latest"]
        if command.endswith("mcp-linkedin.sh"):
            default_args = []
        self.args = list(mcp.get("args") if mcp.get("args") is not None else default_args)
        self.env = {**os.environ, **{k: str(v) for k, v in (mcp.get("env") or {}).items()}}
        self.env.setdefault("AUTO_IMPORT_FROM_BROWSER", "false")
        self.env.setdefault("UV_NO_PROGRESS", "1")
        self.env.setdefault("FASTMCP_SHOW_SERVER_BANNER", "false")
        lock_wait = lock_wait_seconds if lock_wait_seconds is not None else mcp.get("lock_wait_seconds")
        if lock_wait is not None:
            self.env["MCP_LOCK_WAIT_SECONDS"] = str(int(lock_wait))
        self.tool_timeout_seconds = float(
            tool_timeout_seconds
            if tool_timeout_seconds is not None
            else mcp.get("tool_timeout_seconds", 180)
        )
        self._lock = threading.Lock()

    def call(self, tool: str, arguments: dict[str, Any] | None = None) -> Any:
        if self.dry_run:
            return self._dry_run_payload(tool, arguments or {})
        with self._lock, _PROCESS_LOCK:
            return asyncio.run(self._call_async(tool, arguments or {}))

    async def _call_async(self, tool: str, arguments: dict[str, Any]) -> Any:
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError as exc:  # pragma: no cover
            raise McpError("The mcp package is required for live LinkedIn calls.") from exc

        params = StdioServerParameters(command=self.command, args=self.args, env=self.env)
        timeout = self.tool_timeout_seconds

        async def _invoke() -> Any:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await session.call_tool(tool, arguments)

        try:
            result = await asyncio.wait_for(_invoke(), timeout=timeout)
        except TimeoutError:
            raise McpError(f"{tool} timed out after {timeout:g}s") from None
        except Exception as exc:
            raise McpError(f"{tool} failed: {exc}") from exc
        return _unwrap_tool_result(result)

    def search_people(
        self,
        keywords: str,
        *,
        location: str | None = None,
        network: list[str] | None = None,
        current_company: str | None = None,
    ) -> list[dict[str, Any]]:
        args: dict[str, Any] = {"keywords": keywords}
        if location:
            args["location"] = location
        if network:
            args["network"] = network
        if current_company:
            args["current_company"] = current_company
        payload = self.call("search_people", args)
        return parse_search_people(payload, source="search", source_detail=keywords)

    def get_my_profile(self) -> dict[str, Any]:
        payload = self.call("get_my_profile", {})
        from linkedinify.parsers import parse_person_profile

        return parse_person_profile(payload)

    def get_person_profile(self, username: str, sections: str | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {"linkedin_username": username}
        if sections:
            args["sections"] = sections
        payload = self.call("get_person_profile", args)
        return parse_person_profile(payload, username=username)

    def get_sidebar_profiles(self, username: str) -> list[str]:
        payload = self.call("get_sidebar_profiles", {"linkedin_username": username})
        return parse_sidebar_profiles(payload)

    def connect_with_person(self, username: str, note: str | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {"linkedin_username": username}
        if note:
            args["note"] = note
        payload = self.call("connect_with_person", args)
        return connect_status(payload)

    def _dry_run_payload(self, tool: str, arguments: dict[str, Any]) -> Any:
        log.info("dry-run MCP %s %s", tool, arguments)
        if tool == "search_people":
            keywords = arguments.get("keywords") or "recruiter"
            return {
                "url": "https://www.linkedin.com/search/results/people/",
                "sections": {
                    "results": (
                        "Alex Rivera\nTechnical Recruiter at Motion Recruitment\nAtlanta, GA\n2nd\n"
                        "https://www.linkedin.com/in/alex-rivera-demo/\n\n"
                        "Sam Patel\nTalent Partner at Optomi\nAtlanta, Georgia\n2nd\n"
                        "https://www.linkedin.com/in/sam-patel-demo/"
                    )
                },
                "references": {
                    "people": [
                        "https://www.linkedin.com/in/alex-rivera-demo/",
                        "https://www.linkedin.com/in/sam-patel-demo/",
                    ]
                },
                "dry_run_query": keywords,
            }
        if tool == "get_person_profile":
            user = arguments.get("linkedin_username") or "demo"
            return {
                "url": f"https://www.linkedin.com/in/{user}/",
                "sections": {
                    "main": (
                        f"{user.replace('-', ' ').title()}\n"
                        "Technical Recruiter at Motion Recruitment\n"
                        "Atlanta, Georgia, United States\n"
                        "Hiring React TypeScript PWA and AWS fullstack engineers"
                    ),
                    "skills": "React, TypeScript, talent acquisition",
                    "experience": "Technical Recruiter at Motion Recruitment",
                },
            }
        if tool == "get_sidebar_profiles":
            return {
                "sidebar_profiles": {
                    "more_profiles_for_you": [
                        "/in/jamie-chen-demo/",
                        "/in/morgan-lee-demo/",
                    ]
                }
            }
        if tool == "connect_with_person":
            return {
                "status": "dry_run",
                "message": "Would send connection request",
                "note_sent": bool(arguments.get("note")),
            }
        return {"dry_run": True, "tool": tool, "arguments": arguments}


def _unwrap_tool_result(result: Any) -> Any:
    if result is None:
        return {}
    structured = getattr(result, "structuredContent", None)
    if structured:
        return structured
    content = getattr(result, "content", None)
    if content:
        texts: list[str] = []
        for item in content:
            text = getattr(item, "text", None)
            if text:
                texts.append(text)
        if len(texts) == 1:
            try:
                return json.loads(texts[0])
            except json.JSONDecodeError:
                return texts[0]
        if texts:
            return "\n".join(texts)
    if isinstance(result, dict):
        return result
    return {"raw": str(result)}
