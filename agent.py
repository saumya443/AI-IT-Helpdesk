import json
import logging
import os
import uuid
from typing import Any

from dotenv import load_dotenv
from fastapi import HTTPException
from groq import (
    APIConnectionError,
    APIStatusError,
    AuthenticationError,
    Groq,
    NotFoundError,
    RateLimitError,
)

import database
import rag

load_dotenv(rag.BASE_DIR / ".env")
logger = logging.getLogger("helpdesk.agent")

TICKET_OFFER = "I couldn't resolve this issue completely. Would you like me to create an IT support ticket?"
NO_KNOWLEDGE_ANSWER = (
    "I couldn't find relevant information in the IT knowledge base, so I can't give a "
    "reliable troubleshooting answer. Please try a more specific question or ask IT for help."
)
SYSTEM_PROMPT = """You are an IT helpdesk assistant. The search_knowledge_base tool returns
retrieved IT documentation. Some documents may be explicitly labeled as sample/demo data; when
using those documents, describe the steps as sample guidance, not verified company policy.
Answer troubleshooting questions using the retrieved content only; do not invent settings,
causes, or policies. If the context does not support a useful answer, say so plainly. You may use
get_my_tickets when the employee asks about their requests. Give supported troubleshooting steps
before offering a ticket, and offer one only when the issue remains unresolved or the knowledge
base lacks enough information. Call create_support_ticket with a concise issue description only
to prepare that offer; it never creates a ticket. Never claim a ticket was created unless you
receive a ticket ID. Ticket creation requires separate explicit employee confirmation. Use short
numbered steps where useful."""


def _tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "search_knowledge_base",
                "description": "Retrieve relevant IT troubleshooting document chunks.",
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_support_ticket",
                "description": (
                    "Prepare a support-ticket offer when the problem is unresolved. "
                    "It never creates a ticket without separate employee confirmation."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {"issue": {"type": "string"}},
                    "required": ["issue"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_my_tickets",
                "description": "List tickets belonging to the authenticated employee.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
    ]


def _is_sample_match(match: dict[str, Any]) -> bool:
    metadata = match.get("metadata", {})
    return str(metadata.get("source_id", "")).startswith("demo-")


def _get_client() -> Groq:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Groq is not configured. Set GROQ_API_KEY in AI-IT-Helpdesk/.env.",
        )
    return Groq(api_key=api_key, timeout=45, max_retries=1)


def _groq_completion(client: Groq, **arguments: Any) -> Any:
    try:
        return client.chat.completions.create(
            model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
            **arguments,
        )
    except AuthenticationError as error:
        logger.warning("Groq rejected the configured credentials.")
        raise HTTPException(
            status_code=503,
            detail="Groq rejected its configured API key. Replace it in .env and restart the app.",
        ) from error
    except RateLimitError as error:
        logger.warning("Groq rate limit was reached.")
        raise HTTPException(
            status_code=503,
            detail="Groq is rate-limiting requests. Wait briefly and try again.",
        ) from error
    except NotFoundError as error:
        logger.warning("The configured Groq model is unavailable.")
        raise HTTPException(
            status_code=503,
            detail="The configured Groq model is unavailable. Set GROQ_MODEL to an available model.",
        ) from error
    except APIConnectionError as error:
        logger.warning("Could not connect to Groq.")
        raise HTTPException(
            status_code=502,
            detail="Could not connect to Groq. Check the network and try again.",
        ) from error
    except APIStatusError as error:
        logger.warning("Groq returned HTTP status %s.", error.status_code)
        if error.status_code >= 500:
            detail = "Groq is temporarily unavailable. Please try again."
        else:
            detail = "Groq rejected the request. Check the model and tool configuration."
        raise HTTPException(status_code=502, detail=detail) from error


def _run_tool(
    name: str,
    arguments: dict[str, Any],
    user_id: int,
) -> tuple[dict[str, Any], str | None]:
    if name == "search_knowledge_base":
        query = str(arguments.get("query", "")).strip()
        if not query:
            return {"error": "A search query is required."}, None
        try:
            matches = rag.get_pipeline().search(query)
        except Exception as error:
            logger.exception("Knowledge-base retrieval failed.")
            raise HTTPException(
                status_code=503,
                detail="The IT knowledge base is unavailable. Please try again or contact IT.",
            ) from error
        context = [
            {
                "source": match.get("metadata", {}).get("source", "Unknown document"),
                "page": match.get("metadata", {}).get("page"),
                "similarity_score": round(float(match.get("similarity_score", 0.0)), 3),
                "is_sample": _is_sample_match(match),
                "content": match.get("document", ""),
            }
            for match in matches
        ]
        return {"results": context}, None
    if name == "get_my_tickets":
        tickets = [dict(ticket) for ticket in database.get_user_tickets(user_id)]
        return {"tickets": tickets}, None
    if name == "create_support_ticket":
        issue = str(arguments.get("issue", "")).strip()
        if not issue:
            return {"error": "An issue description is required."}, None
        return {"created": False, "confirmation_required": True}, issue
    return {"error": "Unknown tool."}, None


def _create_offer(user_id: int, issue: str) -> dict[str, Any]:
    offer_id = uuid.uuid4().hex
    database.create_ticket_offer(user_id, offer_id, issue)
    return {
        "answer": f"{NO_KNOWLEDGE_ANSWER}\n\n{TICKET_OFFER}",
        "ticket_offer": issue,
        "ticket_offer_id": offer_id,
        "sources": [],
    }


def _is_ticket_lookup(question: str) -> bool:
    lowered = question.lower()
    return "ticket" in lowered and any(
        word in lowered for word in ("my", "list", "show", "status", "check", "open")
    )


def answer_question(user_id: int, question: str) -> dict[str, Any]:
    sources: dict[str, dict[str, Any]] = {}
    context: dict[str, Any]
    if _is_ticket_lookup(question):
        context, _ = _run_tool("get_my_tickets", {}, user_id)
        context = {"employee_ticket_lookup": context.get("tickets", [])}
    else:
        search_result, _ = _run_tool(
            "search_knowledge_base",
            {"query": question},
            user_id,
        )
        retrieved = search_result.get("results", [])
        if not retrieved:
            return _create_offer(user_id, question)
        context = {"retrieved_it_document_chunks": retrieved}
        for match in retrieved:
            source = str(match.get("source", "Unknown document"))
            page = match.get("page")
            source_key = f"{source}:{page}"
            sources[source_key] = {
                "source": source,
                "page": page,
                "similarity_score": match.get("similarity_score"),
                "is_sample": match.get("is_sample", False),
            }

    client = _get_client()
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": (
                f"{SYSTEM_PROMPT}\n\nRetrieved, authenticated context:\n"
                f"{json.dumps(context, ensure_ascii=True)}"
            ),
        },
        {"role": "user", "content": question},
    ]
    offered_issue: str | None = None
    tools = _tool_definitions()

    for _ in range(5):
        completion = _groq_completion(
            client,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            temperature=0.2,
            max_tokens=900,
        )
        message = completion.choices[0].message
        if not message.tool_calls:
            answer = (message.content or "").strip()
            if not answer:
                raise HTTPException(
                    status_code=502,
                    detail="Groq returned an empty answer. Please try again.",
                )
            if sources and all(source.get("is_sample") for source in sources.values()):
                sample_notice = "SAMPLE GUIDANCE - not verified company policy.\n\n"
                if not answer.startswith(sample_notice):
                    answer = sample_notice + answer
            response: dict[str, Any] = {
                "answer": answer,
                "ticket_offer": None,
                "ticket_offer_id": None,
                "sources": list(sources.values()),
            }
            if offered_issue:
                offer = _create_offer(user_id, offered_issue)
                if TICKET_OFFER not in answer:
                    answer = f"{answer.rstrip()}\n\n{TICKET_OFFER}"
                response.update(
                    {
                        "answer": answer,
                        "ticket_offer": offered_issue,
                        "ticket_offer_id": offer["ticket_offer_id"],
                    }
                )
            return response

        messages.append(
            {
                "role": "assistant",
                "content": message.content,
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.function.name,
                            "arguments": call.function.arguments,
                        },
                    }
                    for call in message.tool_calls
                ],
            }
        )
        for call in message.tool_calls:
            try:
                arguments = json.loads(call.function.arguments or "{}")
                if not isinstance(arguments, dict):
                    raise ValueError("Tool arguments must be a JSON object.")
                result, issue = _run_tool(call.function.name, arguments, user_id)
            except (json.JSONDecodeError, TypeError, ValueError):
                result, issue = {"error": "Tool arguments were invalid."}, None

            if call.function.name == "search_knowledge_base":
                for match in result.get("results", []):
                    source = str(match.get("source", "Unknown document"))
                    page = match.get("page")
                    source_key = f"{source}:{page}"
                    sources[source_key] = {
                        "source": source,
                        "page": page,
                        "similarity_score": match.get("similarity_score"),
                        "is_sample": match.get("is_sample", False),
                    }
            if issue:
                offered_issue = issue
                result["confirmation_required"] = True
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, ensure_ascii=True),
                }
            )

    raise HTTPException(status_code=502, detail="The assistant exceeded its tool-call limit.")


def confirm_support_ticket(user_id: int, offer_id: str, confirmed: bool) -> dict[str, Any]:
    try:
        return database.resolve_ticket_offer(user_id, offer_id, confirmed)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
