"""
multi_web_search.py

Grounded web search ("AI Overview"-style) using Claude (default), OpenAI,
DeepSeek, or a Tavily + any-LLM pipeline.

Providers
---------
  claude    – Anthropic Messages API with the web_search server tool.
  openai    – OpenAI Responses API with the hosted web_search tool.
  deepseek  – DeepSeek Chat Completions with deepseek_web_search.
  tavily    – Tavily search API + Claude (or OpenAI) as the answer model.

Default provider: claude.

Environment variables (.env)
----------------------------
  ANTHROPIC_API_KEY        # required for claude, optional for tavily
  OPENAI_API_KEY           # required for openai, fallback for tavily
  DEEPSEEK_API_KEY         # required for deepseek
  TAVILY_API_KEY           # required for tavily

  # Optional tuning
  CLAUDE_MODEL             # default: claude-sonnet-4-6
  CLAUDE_WEB_SEARCH_TOOL   # default: web_search_20250305
  OPENAI_MODEL             # default: gpt-6.2-astra
  DEEPSEEK_MODEL           # default: deepseek-flash
  TAVILY_LLM_PROVIDER      # anthropic (default) or openai
  TAVILY_LLM_MODEL         # default: claude-sonnet-4-6 / gpt-4o-mini
  INCLUDE_RAW              # set to 1 to include the full raw SDK response

Usage
-----
  python multi_web_search.py --list-providers
  python multi_web_search.py "what's the date today?"
  python multi_web_search.py --provider openai   "what's the date today?"
  python multi_web_search.py --provider deepseek "what's the date today?"
  python multi_web_search.py --provider tavily   "what's the date today?"
  python multi_web_search.py --provider claude --model claude-opus-5-5 "..."

Dependencies
------------
  pip install python-dotenv anthropic openai requests
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

load_dotenv(override=True)


# ---------------------------------------------------------------------------
# Shared result shape (same contract as the Gemini version)
# ---------------------------------------------------------------------------
def _empty_result() -> Dict[str, Any]:
    return {
        "answer": "",
        "citations": [],          # list[{"title": str, "url": str}]
        "search_queries": [],     # list[str]
        "raw": None,
    }


def _require(name: str) -> str:
    value = os.getenv(name)
    if not value:
        sys.exit(
            f"Error: {name} is not set.\n"
            f"Add it to your .env file, e.g.  {name}=your-key-here"
        )
    return value.strip()


def _dedupe_citations(citations: List[Dict[str, str]]) -> List[Dict[str, str]]:
    seen = set()
    out = []
    for c in citations:
        key = (c.get("title", ""), c.get("url", ""))
        if key in seen or not key[1]:
            continue
        seen.add(key)
        out.append(c)
    return out


def _to_jsonable(obj: Any) -> Any:
    """Best-effort convert SDK objects to JSON-serializable structures."""
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, dict):
        return {k: _to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_jsonable(v) for v in obj]
    # Pydantic v2 (Anthropic + OpenAI SDKs use this)
    if hasattr(obj, "model_dump"):
        try:
            return _to_jsonable(obj.model_dump())
        except Exception:  # noqa: BLE001
            pass
    # Pydantic v1 fallback
    if hasattr(obj, "dict"):
        try:
            return _to_jsonable(obj.dict())
        except Exception:  # noqa: BLE001
            pass
    # Last resort — never raise inside format_result
    return repr(obj)


# ---------------------------------------------------------------------------
# 1. Claude (default)
# ---------------------------------------------------------------------------
def search_claude(
    query: str,
    *,
    model: Optional[str] = None,
    max_uses: int = 5,
    tool_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Claude Messages API with the web_search server tool.

    Claude decides when to search, may search multiple times in one turn, and
    returns a final answer with inline citations.  The server_tool_use blocks
    carry the exact queries Claude sent to search.
    """
    import anthropic

    client = anthropic.Anthropic(api_key=_require("ANTHROPIC_API_KEY"))

    model = model or os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")
    tool_version = tool_version or os.getenv(
        "CLAUDE_WEB_SEARCH_TOOL", "web_search_20250305"
    )

    message = client.messages.create(
        model=model,
        max_tokens=4096,
        messages=[{"role": "user", "content": query}],
        tools=[
            {
                "type": tool_version,
                "name": "web_search",
                "max_uses": max_uses,
            }
        ],
        # Force the model to actually call the search tool before answering.
        tool_choice={"type": "tool", "name": "web_search"},
    )

    result = _empty_result()
    result["raw"] = message

    text_parts: List[str] = []
    citations: List[Dict[str, str]] = []
    queries: List[str] = []

    for block in message.content:
        btype = getattr(block, "type", None)

        if btype == "text":
            text_parts.append(getattr(block, "text", "") or "")
            for cit in getattr(block, "citations", None) or []:
                if getattr(cit, "type", None) == "web_search_result_location":
                    citations.append(
                        {
                            "title": getattr(cit, "title", "") or "",
                            "url": getattr(cit, "url", "") or "",
                        }
                    )

        elif btype == "server_tool_use":
            if getattr(block, "name", None) == "web_search":
                tool_input = getattr(block, "input", None) or {}
                q = tool_input.get("query") if isinstance(tool_input, dict) else None
                if q:
                    queries.append(q)

        elif btype == "web_search_tool_result":
            # Fallback: the raw search result blocks also carry title/url.
            for item in getattr(block, "content", None) or []:
                if getattr(item, "type", None) == "web_search_result":
                    citations.append(
                        {
                            "title": getattr(item, "title", "") or "",
                            "url": getattr(item, "url", "") or "",
                        }
                    )

    result["answer"] = "".join(text_parts).strip()
    result["citations"] = _dedupe_citations(citations)
    result["search_queries"] = list(dict.fromkeys(queries))
    return result


# ---------------------------------------------------------------------------
# 2. OpenAI
# ---------------------------------------------------------------------------
def search_openai(
    query: str,
    *,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """OpenAI Responses API with the built-in web_search tool."""
    from openai import OpenAI

    client = OpenAI(api_key=_require("OPENAI_API_KEY"))
    model = model or os.getenv("OPENAI_MODEL", "gpt-6.2-astra")

    response = client.responses.create(
        model=model,
        tools=[{"type": "web_search"}],
        input=query,
    )

    result = _empty_result()
    result["answer"] = response.output_text or ""
    result["raw"] = response

    citations: List[Dict[str, str]] = []
    queries: List[str] = []

    for item in getattr(response, "output", []):
        item_type = getattr(item, "type", None)

        if item_type == "web_search_call":
            action = getattr(item, "action", None)
            if action is not None:
                # action.query (singular) or action.queries (plural)
                q = getattr(action, "query", None)
                if q:
                    queries.append(q)
                for q in getattr(action, "queries", None) or []:
                    queries.append(q)

        elif item_type == "message":
            for content in getattr(item, "content", []) or []:
                for ann in getattr(content, "annotations", None) or []:
                    if getattr(ann, "type", None) == "url_citation":
                        citations.append(
                            {
                                "title": getattr(ann, "title", "") or "",
                                "url": getattr(ann, "url", "") or "",
                            }
                        )

    result["citations"] = _dedupe_citations(citations)
    result["search_queries"] = list(dict.fromkeys(queries))
    return result


# ---------------------------------------------------------------------------
# 3. DeepSeek
# ---------------------------------------------------------------------------
def search_deepseek(
    query: str,
    *,
    model: Optional[str] = None,
    thinking: bool = False,
) -> Dict[str, Any]:
    """DeepSeek Chat Completions with the deepseek_web_search tool.

    With thinking disabled, the model does a straightforward search-and-cite
    pass.  With thinking enabled, it performs "deep thinking search" over
    multiple reasoning steps.
    """
    from openai import OpenAI  # DeepSeek is OpenAI-compatible

    client = OpenAI(
        api_key=_require("DEEPSEEK_API_KEY"),
        base_url="https://api.deepseek.com",
    )
    model = model or os.getenv("DEEPSEEK_MODEL", "deepseek-flash")

    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": query}],
        tools=[{"type": "deepseek_web_search"}],
        extra_body={"thinking": {"type": "enabled" if thinking else "disabled"}},
    )

    result = _empty_result()
    result["raw"] = response

    choice = response.choices[0]
    message = choice.message
    result["answer"] = message.content or ""

    citations: List[Dict[str, str]] = []
    queries: List[str] = []

    # Tool calls carry the search queries (Chat Completions shape).
    for tc in getattr(message, "tool_calls", None) or []:
        fn = getattr(tc, "function", None)
        if fn and getattr(fn, "name", None) == "deepseek_web_search":
            try:
                args = json.loads(getattr(fn, "arguments", "{}"))
            except (json.JSONDecodeError, TypeError):
                args = {}
            for q in args.get("queries", []) or []:
                queries.append(q)
            if args.get("query"):
                queries.append(args["query"])

    # Citations: SDK may expose message.citations, or content blocks.
    for cit in getattr(message, "citations", None) or []:
        if isinstance(cit, dict):
            citations.append(
                {"title": cit.get("title", ""), "url": cit.get("url", "")}
            )
        else:
            citations.append(
                {
                    "title": getattr(cit, "title", "") or "",
                    "url": getattr(cit, "url", "") or "",
                }
            )

    # Fallback: some SDK versions expose content as a list of blocks.
    content = getattr(message, "content", None)
    if isinstance(content, list):
        text_parts = []
        for block in content:
            btype = block.get("type") if isinstance(block, dict) else getattr(block, "type", None)
            if btype == "text":
                text_parts.append(
                    block.get("text", "") if isinstance(block, dict) else getattr(block, "text", "")
                )
                cits = block.get("citations", []) if isinstance(block, dict) else getattr(block, "citations", []) or []
                for cit in cits:
                    if isinstance(cit, dict):
                        citations.append({"title": cit.get("title", ""), "url": cit.get("url", "")})
                    else:
                        citations.append(
                            {"title": getattr(cit, "title", "") or "", "url": getattr(cit, "url", "") or ""}
                        )
        if text_parts:
            result["answer"] = "".join(text_parts).strip()

    result["citations"] = _dedupe_citations(citations)
    result["search_queries"] = list(dict.fromkeys(queries))
    return result


# ---------------------------------------------------------------------------
# 4. Tavily + any LLM (independent search index)
# ---------------------------------------------------------------------------
def _llm_answer_with_sources(query: str, sources: List[Dict[str, Any]]) -> str:
    """Ask Claude (or OpenAI) to answer strictly from the supplied sources."""
    numbered = []
    for i, s in enumerate(sources, start=1):
        numbered.append(
            f"[{i}] {s.get('title', '')}\n"
            f"URL: {s.get('url', '')}\n"
            f"{s.get('content', '')[:1500]}"
        )
    context = "\n\n".join(numbered)

    prompt = (
        "Answer the question using ONLY the sources below. "
        "Cite every factual claim with the bracketed number of the source, "
        "e.g. [1] or [2]. If the sources do not contain the answer, say so.\n\n"
        f"SOURCES:\n{context}\n\nQUESTION: {query}"
    )

    provider = os.getenv("TAVILY_LLM_PROVIDER", "anthropic").lower()

    if provider == "anthropic":
        import anthropic

        client = anthropic.Anthropic(api_key=_require("ANTHROPIC_API_KEY"))
        model = os.getenv("TAVILY_LLM_MODEL", "claude-sonnet-4-6")
        resp = client.messages.create(
            model=model,
            max_tokens=2048,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(
            getattr(b, "text", "") or ""
            for b in resp.content
            if getattr(b, "type", None) == "text"
        ).strip()

    if provider == "openai":
        from openai import OpenAI

        client = OpenAI(api_key=_require("OPENAI_API_KEY"))
        model = os.getenv("TAVILY_LLM_MODEL", "gpt-4o-mini")
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
        )
        return resp.choices[0].message.content or ""

    raise ValueError(
        f"TAVILY_LLM_PROVIDER must be 'anthropic' or 'openai', got {provider!r}."
    )


def search_tavily(query: str) -> Dict[str, Any]:
    """Tavily search → Claude (or OpenAI) synthesizes a cited answer."""
    import requests

    resp = requests.post(
        "https://api.tavily.com/search",
        json={
            "api_key": _require("TAVILY_API_KEY"),
            "query": query,
            "search_depth": "advanced",
            "include_answer": False,   # let the LLM synthesize
            "max_results": 5,
        },
        timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()

    sources = payload.get("results", [])
    if not sources:
        return {**_empty_result(), "answer": "No web results found."}

    answer = _llm_answer_with_sources(query, sources)

    result = _empty_result()
    result["answer"] = answer
    result["raw"] = payload
    result["search_queries"] = [query]
    result["citations"] = [
        {"title": s.get("title", ""), "url": s.get("url", "")}
        for s in sources
    ]
    return result


# ---------------------------------------------------------------------------
# 5. Provider registry
# ---------------------------------------------------------------------------
PROVIDERS = {
    "claude": search_claude,
    "openai": search_openai,
    "deepseek": search_deepseek,
    "tavily": search_tavily,
}

DEFAULT_PROVIDER = "claude"


def grounded_search(
    query: str,
    provider: str = DEFAULT_PROVIDER,
    **kwargs: Any,
) -> Dict[str, Any]:
    if provider not in PROVIDERS:
        raise ValueError(
            f"Unknown provider {provider!r}. "
            f"Choose from: {', '.join(PROVIDERS)}"
        )
    return PROVIDERS[provider](query, **kwargs)


# ---------------------------------------------------------------------------
# 6. Pretty printer
# ---------------------------------------------------------------------------
def format_result(result: Dict[str, Any], provider: str) -> str:
    """Render the full result (including raw SDK response) as indented JSON."""
    include_raw = os.getenv("INCLUDE_RAW", "1") != "0"   # default: include

    payload = {
        "provider": provider,
        "answer": result.get("answer", ""),
        "citations": result.get("citations", []),
        "search_queries": result.get("search_queries", []),
    }
    if include_raw and result.get("raw") is not None:
        payload["raw"] = _to_jsonable(result["raw"])

    return json.dumps(payload, indent=2, ensure_ascii=False, default=str)


# ---------------------------------------------------------------------------
# 7. CLI
# ---------------------------------------------------------------------------
def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Grounded web search with Claude (default), OpenAI, "
                    "DeepSeek, or Tavily."
    )
    parser.add_argument(
        "--provider", "-p",
        choices=list(PROVIDERS),
        default=DEFAULT_PROVIDER,
        help=f"Backend to use (default: {DEFAULT_PROVIDER}).",
    )
    parser.add_argument(
        "--model", "-m",
        default=None,
        help="Override the provider's default model.",
    )
    parser.add_argument(
        "--max-uses",
        type=int,
        default=5,
        help="Claude only: max web searches per turn (default: 5).",
    )
    parser.add_argument(
        "--list-providers",
        action="store_true",
        help="List available providers and exit.",
    )
    parser.add_argument("query", nargs="*", help="The question to answer.")
    args = parser.parse_args()

    if args.list_providers:
        print(f"Default provider: {DEFAULT_PROVIDER}\n")
        for name in PROVIDERS:
            marker = "  <- default" if name == DEFAULT_PROVIDER else ""
            print(f"  {name}{marker}")
        return

    if not args.query:
        parser.print_help()
        sys.exit(1)

    query = " ".join(args.query)

    kwargs: Dict[str, Any] = {}
    if args.model:
        kwargs["model"] = args.model
    if args.provider == "claude":
        kwargs["max_uses"] = args.max_uses

    try:
        result = grounded_search(query, provider=args.provider, **kwargs)
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    # print(format_result(result, args.provider))
    print(result.get("answer"))


if __name__ == "__main__":
    _main()