from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, dynamic_prompt
from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import BaseCheckpointSaver

from backend.config import load_settings
from backend.prompts.system_prompt import SYSTEM_PROMPT


def openai_api_key() -> str:
    """Read the key on each model call so a new .env is picked up without a code change."""
    settings = load_settings()
    if not settings.openai_api_key:
        raise RuntimeError(
            "Set OPENAI_API_KEY in backend/.env or the environment, then retry."
        )
    return settings.openai_api_key


def _freelancer_turns(messages: list[Any]) -> int:
    return sum(1 for message in messages if getattr(message, "type", None) == "human")


def _review_turn(thread_id: str) -> int:
    """Pick 8, 9, or 10 once per conversation and keep that count."""
    if not thread_id:
        return 9
    return 8 + (sum(thread_id.encode()) % 3)


def _turn_instruction(turn: int, review_at: int) -> str:
    if turn <= 1:
        return (
            "THIS TURN: This is the freelancer's first message. "
            'The first sentence must introduce you as "NegoMateAI". '
            "Then speak as a new client whose project you invent. "
            "Do not take the project, budget, or deadline from their message. "
            "After the introduction, use at most 2 sentences and ask one question. "
            "Do not give scores."
        )
    if turn >= review_at:
        return (
            f"THIS TURN: This is freelancer message {turn}. "
            f"The evaluation point for this conversation is message {review_at}. "
            "Stop acting as the client. "
            "Give marks out of 10 for Negotiation Skills, Communication, "
            "Professionalism, and Overall Performance. "
            "Then one short explanation and one practical improvement suggestion. "
            "Do not keep negotiating."
        )
    return (
        f"THIS TURN: This is freelancer message {turn}. "
        f"Keep the same client until message {review_at}. "
        "Reply in 1-2 sentences. Ask only one question. "
        "No advice, no coaching, and no scores."
    )


@dynamic_prompt
def negotiation_prompt(request: ModelRequest) -> str:
    """Apply the saved prompt plus the rule for this exact turn."""
    messages = request.state.get("messages", [])
    thread_id = ""
    execution = getattr(request.runtime, "execution_info", None)
    if execution is not None and execution.thread_id:
        thread_id = execution.thread_id
    turn = _freelancer_turns(messages)
    review_at = _review_turn(thread_id)
    return f"{SYSTEM_PROMPT}\n\n{_turn_instruction(turn, review_at)}"


def build_agent(checkpointer: BaseCheckpointSaver) -> Any:
    """Build the negotiation practice agent.

    Short-term memory is the checkpointer: each session_id is a thread_id,
    and Postgres stores that thread's messages between turns.
    """
    return create_agent(
        model=ChatOpenAI(model="gpt-4o", api_key=openai_api_key),
        tools=[],
        system_prompt=SYSTEM_PROMPT,
        middleware=[negotiation_prompt],
        checkpointer=checkpointer,
        name="client-negotiation-practice",
    )


def latest_reply(messages: list[BaseMessage]) -> str:
    for message in reversed(messages):
        if message.type == "ai":
            return _message_text(message)
    if not messages:
        return ""
    return _message_text(messages[-1])


def _message_text(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict):
            text = block.get("text")
            if isinstance(text, str):
                parts.append(text)
    return "".join(parts)
