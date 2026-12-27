"""Chat in the online demo: the real side panel, with a sample conversation.

The demo (site/demo/, ``browser.open_book``) runs Proseview in a web browser,
where no agent can start. Rather than hide the chat, every conversation opens
with a short sample exchange about the scene in view, marked as a sample, and
a question the visitor asks is answered by a note saying that the agents run
on the writer's own computer. Nothing is sent anywhere.
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any, Callable

from .discuss import DiscussManager, _Conversation
from .repo import read_repo_text
from .scenes import split_frontmatter

INSTALL_URL = "https://ourarash.github.io/proseview/#get-started"

#: What every agent request in the demo answers.
NO_AGENT = ("Proseview in the browser has no agent, so nothing was sent anywhere. In the installed app, Codex, "
            "Claude or Agy does this on your computer, with your own login. Install Proseview to try it on your own book.")

#: Requests that start an agent's work in the background. The demo answers
#: them before they reach a handler, since a browser has no threads to run them.
AGENT_RUNS = frozenset({
    "/api/setup-links/run", "/api/arcs/run", "/api/arcs/ends",
    "/api/scene/beatmap/generate", "/api/scene/image/generate",
    "/api/discuss/group-moderator",
    "/api/reading-room/craft-example",
})

#: Inspiration's issue comes from literary feeds on the web, which a page on
#: this site cannot fetch.
NO_FEEDS = ("Proseview in the browser can't fetch today's essays from the web. In the installed app, Inspiration "
            "gathers a short daily issue from literary magazines, and Refresh builds a new one.")
FEED_RUNS = frozenset({"/api/reading-room/refresh", "/api/reading-room/forums"})



SAMPLE_NOTICE = (
    "Sample conversation. This online demo has no agent: in the installed app, Codex, Claude or Agy "
    "run on your computer, with your own login, and answer about your own book."
)

#: The scene a first-time visitor is most likely to open, answered in full.
_FIRST_SCENE = "ch01/01-down-the-rabbit-hole.md"
_FIRST_SCENE_REPLY = """\
The scene does its job fast: by the fifth paragraph Alice is in the hole. A few things worth a look:

1. **The want is clear, and it's funny.** "*what is the use of a book … without pictures or conversations?*" \
sets up Alice's goal (something, anything, to happen) in her own voice. Keep it exactly as it is.

2. **The Rabbit's watch is the real turn.** A talking rabbit doesn't surprise her; the waistcoat-pocket does. \
That small, specific detail is what gets her running, so it earns its italics.

3. **The fall could lose a sentence or two.** The cupboards, the jar of ORANGE MARMALADE and the \
latitude-and-longitude aside all show a curious mind, but three asides in a row slow the drop. If you \
want the fall to feel longer *and* quicker, cut one and let "*Down, down, down*" carry the time.

4. **Outcome matches the frontmatter.** *She follows a talking rabbit down a hole* is exactly where it ends, \
so the beat map and outline stay honest.

Here's the shape as it stands, with the aside I'd cut:

```mermaid
flowchart TD
    A["Bored on the bank<br/>no pictures, no conversations"] --> B["White Rabbit runs by<br/>'I shall be late!'"]
    B --> C["The watch<br/>she starts to her feet"]
    C --> D["Down the rabbit-hole"]
    D --> E["The fall: cupboards,<br/>marmalade jar"]
    E -.-> F["Latitude and longitude<br/>(cut?)"]
    F -.-> G["Down, down, down"]
    E --> G
```

Want me to mark the asides in the fall so you can pick one to cut?"""


def _scene_reply(meta: dict[str, Any]) -> str:
    title = str(meta.get("title") or "This scene")
    goal = str(meta.get("goal") or "").strip()
    conflict = str(meta.get("conflict") or "").strip()
    outcome = str(meta.get("outcome") or "").strip()
    lines = [f"Here's how **{title}** reads against its own plan."]
    if goal:
        lines.append(f"\n- **Goal:** {goal}. Check that the opening lines make this want felt before anything happens to it.")
    if conflict:
        lines.append(f"- **Conflict:** {conflict}. The scene is strongest where this pushes back directly.")
    if outcome:
        lines.append(f"- **Outcome:** {outcome}. Make sure the last paragraph lands here rather than one beat later.")
    lines.append("\nI'd start by reading the middle third aloud: that's where a scene like this usually sags. "
                 "Want me to point at the exact paragraphs?")
    return "\n".join(lines)


_BOOK_QUESTION = "Which chapters feel slowest, and why?"
_BOOK_REPLY = """\
Going by the outline and word counts:

- **Chapter III, A Caucus-Race and a Long Tale**, is the slowest. The Mouse's "dry" history is a joke about \
being boring, and it works, but the caucus-race and the long tale both stop the story to make it.
- **Chapter IX, The Mock Turtle's Story**, and **Chapter X, The Lobster Quadrille**, sit back to back with \
the same two characters and no goal for Alice. Readers love the songs; a line reminding us that the trial is \
coming would keep the pressure on.
- **Chapters XI and XII** pick the pace back up: the trial gives every scene a question to answer.

```mermaid
xychart-beta
    title "Pressure on Alice, chapter by chapter"
    x-axis [I, II, III, IV, V, VI, VII, VIII, IX, X, XI, XII]
    y-axis "pressure" 0 --> 10
    line [5, 6, 3, 7, 5, 6, 5, 8, 3, 3, 8, 9]
```

I'd look at Chapter III first. Want me to open a plan for it?"""


def sample_messages(root: Path, document: dict[str, str]) -> list[dict[str, Any]]:
    """The exchange a demo conversation opens with, for *document*."""
    now = time.time() - 3600
    kind, path = document.get("kind"), document.get("path") or ""
    if kind == "scene":
        if path == _FIRST_SCENE or path.endswith("/" + _FIRST_SCENE):
            question, reply = "Where does this scene drag, if anywhere?", _FIRST_SCENE_REPLY
        else:
            meta: dict[str, Any] = {}
            candidates = [root / path, root / "manuscript" / path]
            for candidate in candidates:
                if candidate.is_file():
                    meta, _ = split_frontmatter(read_repo_text(candidate))
                    break
            question, reply = "Is this scene doing what it's meant to?", _scene_reply(meta or {})
    else:
        question, reply = _BOOK_QUESTION, _BOOK_REPLY
    return [
        {"role": "user", "text": question, "created_at": now, "client_request_id": "demo-sample"},
        {"role": "assistant", "text": reply, "created_at": now + 20, "model": "sample", "duration_ms": 20000},
    ]


def demo_reply() -> str:
    return (
        "This is the online demo, so no agent is running here and your question was not sent anywhere.\n\n"
        "In the installed app, Codex, Claude or Agy answers here, on your own computer: it reads the scene, "
        "suggests edits you can accept or skip, maps beats, keeps notes in your plans and more. "
        f"[Install Proseview]({INSTALL_URL}) to try it on your own book."
    )


class DemoDiscussManager(DiscussManager):
    """A DiscussManager whose agents answer with the demo's sample replies.

    ``emit(conversation_id, event_type, data)`` delivers an event to the
    page's stream for that conversation, since there is no socket to hold it.
    """

    def __init__(self, root: Path, emit: Callable[[str, str, dict[str, Any]], None]) -> None:
        super().__init__(root)
        self._emit = emit
        # A browser has no threads: each Group invitation runs as it is
        # accepted, and its sample reply is in the state the page gets back.
        runtime = self.group_runtime
        runtime._start_worker = lambda key: runtime._work_loop(key)
        _seed_sample_group(self)

    def run_group_turn(self, *, seat: int = 1, participants: list[dict[str, Any]] | None = None,
                       **_: Any) -> dict[str, Any]:
        """A Group seat's answer in the demo: a note that no agent ran."""
        people = participants or self.group_settings()["participants"]
        person = people[max(0, min(seat, len(people)) - 1)]
        agent = self.normalized_agent(person.get("agent") or "codex")
        reply = (f"*Sample reply.* This online demo has no agent, so nothing was sent anywhere. In the installed app, "
                 f"{person.get('name') or 'this seat'} ({agent.title()}) answers here, on your computer and with your own login, "
                 f"after reading the scene and what the others said. [Install Proseview]({INSTALL_URL}) to try it on your own book.")
        return {"agent": agent, "model": "", "reply": reply, "passed": False, "created_at": time.time(), "duration_ms": 400}

    def _client_for(self, agent: str) -> Any:
        from .claude_agent_client import ClaudeUnavailableError

        raise ClaudeUnavailableError(NO_AGENT)

    def _probe_agent(self, agent: str) -> None:  # every agent is "available": it answers with a sample
        return None

    def list_models(self, agent: str = "codex") -> dict[str, Any]:
        agent = self.normalized_agent(agent)
        return {"agent": agent, "models": [],
                "default": {"model": "", "effort": "", "source": "the installed app", "label": "Default model"}}

    def list_skills(self, *, force_reload: bool = False, agent: str = "codex") -> list[dict[str, Any]]:
        try:
            return super().list_skills(force_reload=force_reload, agent=agent)
        except Exception:  # noqa: BLE001 - an agent's own skills need the agent
            return []

    def open(self, document: dict[str, Any], agent: str = "codex") -> dict[str, Any]:
        item_kind = str(document.get("kind") or "")
        normalized = {"kind": item_kind, "path": str(document.get("path") or "")}
        agent = self.normalized_agent(agent)
        conversation_id = self._conversation_id(normalized, agent)
        conversation = self._conversations.get(conversation_id)
        if conversation is None:
            conversation = _Conversation(conversation_id, normalized, agent)
            conversation.thread_id = "demo-" + uuid.uuid4().hex[:12]
            conversation.messages = sample_messages(self.root, normalized)
            conversation._append_notice("warning", SAMPLE_NOTICE)
            self._conversations[conversation_id] = conversation
        conversation.document = dict(normalized)
        conversation.connection = "Live"
        conversation.unavailable_reason = ""
        return conversation.snapshot()

    def submit(self, conversation_id: str, *, client_request_id: str, question: str = "", **_: Any) -> dict[str, Any]:
        conversation = self._get(conversation_id)
        request_id = str(client_request_id or uuid.uuid4().hex)
        text = str(question or "").strip() or "(an action from the menu)"
        now = time.time()
        with conversation.lock:
            conversation.messages.append(
                {"role": "user", "text": text, "client_request_id": request_id, "created_at": now})
            conversation.messages.append(
                {"role": "assistant", "text": demo_reply(), "created_at": now + 0.5, "model": "demo",
                 "duration_ms": 500})
        self._emit(conversation_id, "snapshot", conversation.snapshot())
        return {"accepted": True, "client_request_id": request_id, "status": "queued"}


#: The Group tab's sample discussion: three editors on the first scene.
_GROUP_QUESTION = "Does the opening take too long to get to the Rabbit?"
_GROUP_REPLIES = (
    "Not by much. Two paragraphs of boredom is the point: Alice wants *something* to happen, and the reader feels "
    "the heat and the daisy-chain with her. I'd keep the first paragraph exactly as it is. If anything moves, "
    "it's the line about the Rabbit's pink eyes, which could come one beat later so the watch lands harder.",
    "Agree with keeping it. The voice carries the wait: \"*without pictures or conversations*\" is a joke and a want "
    "at once. Where I'd tighten is after the Rabbit appears. \"There was nothing so *very* remarkable in that\" "
    "and the line after it say the same thing twice.",
    "Continuity check: she notices the waistcoat-pocket *and* the watch, then the rabbit-hole, then the hedge. "
    "All consistent with the fall in the next scene. One small flag: \"burning with curiosity\" is the only cliché "
    "on the page. Both suggestions above are safe to try; neither touches the plot.",
)


def _seed_sample_group(manager: DemoDiscussManager) -> None:
    """Put a finished sample discussion in the book's Group history, once."""
    from .suggestions import GroupHistoryStore

    store = GroupHistoryStore(manager.root)
    if store.list() or manager._scene_file(_FIRST_SCENE) is None:
        return
    people = manager.group_settings()["participants"]
    start = time.time() - 600
    turns: list[dict[str, Any]] = [
        {"role": "invitation", "label": "Sample", "seat": 1, "text": SAMPLE_NOTICE.replace(
            "Sample conversation.", "Sample discussion.").replace("Codex, Claude or Agy run", "the editors below are Codex, Claude and Agy running"),
         "created_at": start},
        {"role": "user", "label": "Me (Writer)", "text": _GROUP_QUESTION, "message_id": "demo-question", "created_at": start + 1},
    ]
    for seat, text in enumerate(_GROUP_REPLIES[:len(people)], start=1):
        person = people[seat - 1]
        agent = manager.normalized_agent(person.get("agent") or "codex")
        turns.append({"role": "critic", "seat": seat, "agent": agent, "label": f"{person.get('name')} · {agent.title()}",
                      "tag": "Reply", "text": text, "created_at": start + 30 * seat, "duration_ms": 18000 + 4000 * seat})
    store.save({"id": "demo-sample", "scene": _FIRST_SCENE, "title": "Sample: is the opening too slow?",
                "participants": people, "turns": turns, "created_at": start})
