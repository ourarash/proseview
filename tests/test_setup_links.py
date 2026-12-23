"""Setups and payoffs across scenes: lists, matches, checks, and hand edits."""
import json
import time

import pytest

from proseview import setup_links as sl

FILLER = " ".join(["The rain kept on over the harbour and nobody spoke."] * 12)
SCENES = {
    "ch01/01-key.md": f"---\ntitle: The Key\n---\n\n# The Key\n\n{FILLER}\n\nShe gave me the *brass*\nkey to her office.\n",
    "ch01/02-tape.md": f"---\ntitle: The Tape\n---\n\n{FILLER}\n\nThe tape said do not switch off.\n",
    "ch02/01-door.md": f"---\ntitle: The Door\n---\n\n{FILLER}\n\nThe brass key was still in my pocket.\n",
    "ch02/02-stub.md": "---\ntitle: Stub\n---\n\nTo write.\n",
}
LISTS = {
    "brass*": ("brass key", "She gave me the brass key to her office."),
    "switch off": ("tape note", "The tape said do not switch off."),
    "still in my pocket": ("brass key again", "The brass key was still in my pocket."),
}


class FakeAgent:
    """Answers each step from the text it is given, and records what it saw."""

    def __init__(self):
        self.prompts = []
        self.confidence = 90
        self.kind = "setup"
        self.repeat_of = 0
        self.check = {"real": True, "what": "Office key", "first": "A",
                      "quote_a": "She gave me the brass key", "quote_b": "The brass key was still in my pocket"}

    def __call__(self, prompt, schema):
        self.prompts.append(prompt)
        if prompt.startswith(sl.LIST_PROMPT):
            for mark, (item, quote) in LISTS.items():
                if mark in prompt:
                    return {"could_return": [{"item": item, "quote": quote}, {"item": "made up", "quote": "Never written."}],
                            "from_earlier": []}
        if prompt.startswith(sl.MATCH_PROMPT):
            assert "made up" not in prompt
            ids = {line.split(" ", 1)[1].split(" |")[0]: line.split(" ", 1)[0]
                   for line in prompt.splitlines() if " | " in line}
            if "brass key" in ids and "brass key again" in ids:
                return {"links": [{"a": ids["brass key"], "b": ids["brass key again"], "what": "key"},
                                  {"a": "nope", "b": ids["brass key"], "what": "bad id"}]}
            return {"links": []}
        if prompt.startswith(sl.RATE_PROMPT):
            if self.confidence is None:
                raise RuntimeError("no rating")
            return {"links": [{"n": 1, "kind": self.kind, "confidence": self.confidence, "repeat_of": self.repeat_of, "reason": "The key opens the door."}]}
        return {"links": [{"n": 1, **self.check}]}


@pytest.fixture
def book(tmp_path):
    for rel, text in SCENES.items():
        path = tmp_path / "manuscript" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def run(root, monkeypatch, agent, scope=""):
    monkeypatch.setattr(sl, "_ask_agent", lambda root, m, using, prompt, schema, job: json.dumps(agent(prompt, schema)))
    manager = type("M", (), {"_client_for": lambda self, a: object()})()
    sl.start_run(root, {"scope": scope}, manager)
    for _ in range(200):
        state = sl.get_setup_links(root)
        if not state["job"]["active"]:
            return state
        time.sleep(0.02)
    raise AssertionError("the run did not finish")


def test_finds_a_link_with_quotes_and_lines_from_both_scenes(book, monkeypatch):
    before = sl.get_setup_links(book)
    assert before["links"] == [] and len(before["pending"]) == 3  # the stub has no prose to read
    state = run(book, monkeypatch, FakeAgent())
    assert state["job"]["error"] == "" and state["pending"] == []
    (link,) = state["links"]
    assert link["what"] == "Office key"
    # Found through the emphasis marks and the line wrap, at its line in the file.
    assert link["setup"]["path"] == "ch01/01-key.md"
    assert SCENES["ch01/01-key.md"].split("\n")[link["setup"]["line"] - 1].startswith("She gave me")
    assert link["payoff"]["line"]


def test_flashback_puts_the_setup_on_the_later_page(book, monkeypatch):
    agent = FakeAgent()
    agent.check["first"] = "B"
    (link,) = run(book, monkeypatch, agent)["links"]
    assert link["setup"]["path"] == "ch02/01-door.md"


@pytest.mark.parametrize("change", [{"real": False}, {"quote_b": "The silver key was in my pocket"}])
def test_a_link_without_proof_in_both_scenes_is_dropped(book, monkeypatch, change):
    agent = FakeAgent()
    agent.check.update(change)
    assert run(book, monkeypatch, agent)["links"] == []


def test_a_true_but_useless_link_is_dropped(book, monkeypatch):
    agent = FakeAgent()
    agent.confidence = 49
    state = run(book, monkeypatch, agent)
    assert state["links"] == [] and state["job"]["found"] == 0 and state["pending"] == []


def test_a_failed_rating_keeps_the_link(book, monkeypatch):
    agent = FakeAgent()
    agent.confidence = None
    state = run(book, monkeypatch, agent)
    assert len(state["links"]) == 1 and state["pending"] == [] and state["job"]["error"] == ""


def test_only_changed_scenes_are_read_again(book, monkeypatch):
    run(book, monkeypatch, FakeAgent())
    agent = FakeAgent()
    run(book, monkeypatch, agent)
    assert agent.prompts == []
    scene = book / "manuscript/ch01/02-tape.md"
    scene.write_text(scene.read_text() + "\nA new last line.\n")
    assert sl.get_setup_links(book)["pending"] == ["ch01/02-tape.md"]
    state = run(book, monkeypatch, agent)
    assert sum(p.startswith(sl.LIST_PROMPT) for p in agent.prompts) == 1
    assert len(state["links"]) == 1


def test_a_chapter_can_be_read_alone(book, monkeypatch):
    state = run(book, monkeypatch, FakeAgent(), scope="ch01")
    assert state["pending"] == ["ch02/01-door.md"] and state["links"] == []
    assert len(run(book, monkeypatch, FakeAgent(), scope="ch02")["links"]) == 1


def test_dismissed_links_stay_away_and_can_come_back(book, monkeypatch):
    (link,) = run(book, monkeypatch, FakeAgent())["links"]
    assert sl.edit_setup_links(book, {"action": "dismiss", "id": link["id"]})["links"] == []
    scene = book / "manuscript/ch02/01-door.md"
    scene.write_text(scene.read_text() + "\nMore.\n")
    assert run(book, monkeypatch, FakeAgent())["links"] == []
    assert len(sl.edit_setup_links(book, {"action": "restore", "id": link["id"]})["links"]) == 1


def test_links_added_by_hand_need_real_quotes_and_survive_edits(book, monkeypatch):
    add = {"action": "add", "what": "Tape", "setup": {"path": "ch01/02-tape.md", "quote": "do not switch off"},
           "payoff": {"path": "ch02/01-door.md", "quote": "not in the scene"}}
    with pytest.raises(sl.SetupLinksError, match="The Door"):
        sl.edit_setup_links(book, add)
    add["payoff"]["quote"] = "still in my pocket"
    assert len(sl.edit_setup_links(book, add)["links"]) == 1
    with pytest.raises(sl.SetupLinksError, match="already"):
        sl.edit_setup_links(book, add)
    scene = book / "manuscript/ch02/01-door.md"
    scene.write_text(scene.read_text().replace("still in my pocket", "gone"))
    by_hand = [x for x in run(book, monkeypatch, FakeAgent())["links"] if x["source"] == "writer"]
    assert by_hand[0]["payoff"]["line"] is None  # kept, and shown as changed


def test_found_links_go_when_their_words_do(book, monkeypatch):
    run(book, monkeypatch, FakeAgent())
    scene = book / "manuscript/ch02/01-door.md"
    scene.write_text(scene.read_text().replace("The brass key was still in my pocket.", "Nothing."))
    monkeypatch.setitem(LISTS, "Nothing.", ("nothing", "Nothing."))
    assert run(book, monkeypatch, FakeAgent())["links"] == []


def test_a_failed_run_says_why_and_keeps_scenes_pending(book, monkeypatch):
    def broken(prompt, schema):
        raise RuntimeError("out of credit")
    state = run(book, monkeypatch, broken)
    assert state["job"]["error"] == "out of credit" and len(state["pending"]) == 3


def test_an_unreadable_file_is_never_overwritten(book):
    path = sl.store_path(book)
    path.parent.mkdir(parents=True)
    path.write_text("{broken")
    with pytest.raises(sl.SetupLinksError):
        sl.edit_setup_links(book, {"action": "dismiss", "id": "x"})
    assert path.read_text() == "{broken"


def test_answers_with_a_missing_brace_still_parse():
    assert sl._parse_json('Here:\n{"links": []') == {"links": []}
    with pytest.raises(ValueError):
        sl._parse_json("sorry")


def test_passages_mark_the_linked_words_through_emphasis_and_wraps(book, monkeypatch):
    (link,) = run(book, monkeypatch, FakeAgent())["links"]
    answer = sl.read_passages(book, link["id"])
    for end, words in (("setup", "She gave me the brass key"), ("payoff", "The brass key was still in my pocket")):
        (hit,) = [p for p in answer[end] if p["mark"]]
        assert hit["text"][slice(*hit["mark"])] == words
    with pytest.raises(sl.SetupLinksError):
        sl.read_passages(book, "gone")


def test_a_run_names_the_scenes_it_is_working_on(book, monkeypatch):
    seen = []
    agent = FakeAgent()

    def watching(prompt, schema):
        seen.extend(sl.job_status(book)["doing"])
        return agent(prompt, schema)
    state = run(book, monkeypatch, watching)
    assert {"Reading The Key", "Comparing The Key with The Door"} <= set(seen)
    assert state["job"]["doing"] == [] and state["job"]["recent"] == ["Office key"]


def test_a_chat_patch_applies_whole_and_can_be_undone(book, monkeypatch):
    (link,) = run(book, monkeypatch, FakeAgent())["links"]
    before = sl._load(book)["links"]
    moved = {"id": link["id"], "what": "The key", "payoff": {"quote": "still in my pocket"}}

    # One bad item means nothing changes.
    with pytest.raises(sl.SetupLinksError):
        sl.edit_setup_links(book, {"action": "patch", "patch": {"change": [moved], "remove": ["gone"]}})
    assert sl._load(book)["links"] == before

    answer = sl.edit_setup_links(book, {"action": "patch", "patch": {"change": [moved]}})
    (now,) = answer["links"]
    assert (now["id"], now["what"], now["payoff"]["quote"], now["source"]) == (link["id"], "The key", "still in my pocket", "writer")
    (back,) = sl.edit_setup_links(book, {"action": "patch", "patch": answer["undo"]})["links"]
    assert (back["what"], back["payoff"]["quote"]) == (link["what"], link["payoff"]["quote"])

    answer = sl.edit_setup_links(book, {"action": "patch", "patch": {"remove": [link["id"]]}})
    assert answer["links"] == [] and [d["id"] for d in answer["dismissed"]] == [link["id"]]
    answer = sl.edit_setup_links(book, {"action": "patch", "patch": answer["undo"]})
    assert [x["id"] for x in answer["links"]] == [link["id"]] and answer["dismissed"] == []


@pytest.mark.parametrize("patch", [None, {}, {"add": ["x"]}, {"remove": "abc"}, {"change": [{"id": "gone"}]}])
def test_a_bad_chat_patch_is_refused(book, patch):
    with pytest.raises(sl.SetupLinksError):
        sl.edit_setup_links(book, {"action": "patch", "patch": patch})


def test_every_chat_is_told_about_links(book):
    from proseview.discuss import DiscussManager
    (book / ".proseview.yaml").write_text("discuss:\n  developer_instructions: Mine.\n")
    manager = DiscussManager(book, client_factory=lambda *a, **k: None)
    text = manager._effective_developer_instructions()
    assert text.startswith("Mine.") and "proseview:links-patch" in text and ".proseview/setup_links.json" in text


def test_passages_read_as_plain_text():
    (first, second) = sl._marked("> *Dear* Nima,\n> come home.\n\nHe did > not.", "Nima, come")
    assert first["text"] == "Dear Nima, come home." and first["text"][slice(*first["mark"])] == "Nima, come"
    assert second == {"text": "He did > not.", "mark": None}


def test_a_link_says_why_what_kind_and_how_sure(book, monkeypatch):
    agent = FakeAgent()
    agent.kind, agent.confidence = "echo", 72
    state = run(book, monkeypatch, agent)
    (link,) = state["links"]
    assert (link["kind"], link["confidence"], link["reason"]) == ("echo", 72, "The key opens the door.")
    assert state["unexplained"] == 0
    # The agent judges the words with the text around them.
    (prompt,) = [p for p in agent.prompts if p.startswith(sl.RATE_PROMPT)]
    assert ">>She gave me the brass key<<" in prompt


def test_links_from_before_reasons_get_one_and_are_never_dropped(book, monkeypatch):
    run(book, monkeypatch, FakeAgent())
    data = sl._load(book)
    for key in ("kind", "confidence", "reason"):
        del data["links"][0][key]
    data["links"][0]["score"] = 2
    sl._save(book, data)
    state = sl.get_setup_links(book)
    assert state["pending"] == [] and state["unexplained"] == 1

    agent = FakeAgent()
    agent.confidence = 30
    (link,) = run(book, monkeypatch, agent)["links"]
    assert link["reason"] and link["confidence"] == 30 and "score" not in link
    assert len(agent.prompts) == 1


def test_scenes_read_before_echoes_are_offered_again(book, monkeypatch):
    run(book, monkeypatch, FakeAgent())
    data = sl._load(book)
    for entry in data["scenes"].values():
        del entry["version"]
    sl._save(book, data)
    state = sl.get_setup_links(book)
    assert state["again"] == len(state["pending"]) == state["read"] > 0
    state = run(book, monkeypatch, FakeAgent())
    assert state["pending"] == [] and len(state["links"]) == 1


def test_new_words_need_a_new_reason(book, monkeypatch):
    (link,) = run(book, monkeypatch, FakeAgent())["links"]
    patch = lambda change: sl.edit_setup_links(book, {"action": "patch", "patch": {"change": [{"id": link["id"], **change}]}})
    assert patch({"what": "The key"})["links"][0]["reason"] == link["reason"]
    answer = patch({"payoff": {"path": "ch02/01-door.md", "quote": "still in my pocket"}})
    assert answer["links"][0]["reason"] == link["reason"]  # overlapping words are the same link
    answer = patch({"reason": "She trusts him with the office.", "kind": "echo"})
    assert (answer["links"][0]["reason"], answer["links"][0]["kind"]) == ("She trusts him with the office.", "echo")


def test_a_new_link_that_repeats_a_kept_one_is_dropped(book, monkeypatch):
    (link,) = run(book, monkeypatch, FakeAgent())["links"]
    data = sl._load(book)
    twin = {"id": "twin", "what": "Key again", "source": "agent", "setup": {"path": "ch01/01-key.md", "quote": "brass key"},
            "payoff": {"path": "ch02/01-door.md", "quote": "in my pocket"}}
    data["links"].append(twin)
    sl._save(book, data)
    agent = FakeAgent()
    agent.repeat_of = 2  # the saved one, listed after the one to judge
    assert [x["id"] for x in run(book, monkeypatch, agent)["links"]] == [link["id"]]
    sl._save(book, data)
    agent.repeat_of = 1  # nonsense: a link cannot repeat itself away
    assert len(run(book, monkeypatch, agent)["links"]) == 2


def test_a_search_uses_and_remembers_the_chosen_agent(book, monkeypatch):
    assert sl.get_setup_links(book)["using"] == {"agent": "claude", "model": "", "effort": ""}
    seen = []

    class Manager:
        def _client_for(self, agent):
            seen.append(agent)
            return object()

        def _run_ephemeral_attempt(self, **call):
            seen.append((call["turn_params"].get("model"), call["turn_params"].get("effort")))
            call["one_off"].error = "stop here"
            return False

    for bad in ({"agent": "other"}, {"agent": "codex", "effort": "extreme"}, "codex"):
        with pytest.raises(sl.SetupLinksError):
            sl.start_run(book, {"using": bad}, Manager())
    choice = {"agent": "codex", "model": "gpt-x", "effort": "low"}
    sl.start_run(book, {"using": choice}, Manager())
    while sl.job_status(book)["active"]:
        time.sleep(0.01)
    assert set(seen) == {"codex", ("gpt-x", "low")}
    assert sl.get_setup_links(book)["using"] == choice


def test_an_undo_gives_back_what_the_search_found(book, monkeypatch):
    (link,) = run(book, monkeypatch, FakeAgent())["links"]
    patch = lambda change: sl.edit_setup_links(book, {"action": "patch", "patch": {"change": [{"id": link["id"], **change}]}})
    # A new name keeps it the search's link, with its rating.
    (named,) = patch({"what": "The key"})["links"]
    assert (named["what"], named["source"], named["confidence"]) == ("The key", "agent", link["confidence"])
    # New words make it the writer's; undoing them gives it back.
    answer = patch({"payoff": {"quote": "still in my pocket"}})
    assert answer["links"][0]["source"] == "writer" and "confidence" not in answer["links"][0]
    (back,) = sl.edit_setup_links(book, {"action": "patch", "patch": answer["undo"]})["links"]
    assert (back["source"], back["confidence"], back["payoff"]["quote"]) == ("agent", link["confidence"], link["payoff"]["quote"])


def test_a_patch_can_clear_a_reason(book, monkeypatch):
    (link,) = run(book, monkeypatch, FakeAgent())["links"]
    assert link["reason"]
    answer = sl.edit_setup_links(book, {"action": "patch", "patch": {"change": [{"id": link["id"], "reason": ""}]}})
    assert not answer["links"][0].get("reason")
    (back,) = sl.edit_setup_links(book, {"action": "patch", "patch": answer["undo"]})["links"]
    assert back["reason"] == link["reason"]


def test_a_chapter_search_leaves_links_elsewhere_alone(book, monkeypatch):
    (link,) = run(book, monkeypatch, FakeAgent())["links"]
    door = book / "manuscript/ch02/01-door.md"
    door.write_text(door.read_text().replace("still in my pocket", "gone"))
    other = book / "manuscript/ch03/01-new.md"
    other.parent.mkdir()
    other.write_text(f"---\ntitle: New\n---\n\n{FILLER}\n\nThe tape said do not switch off.\n")
    assert [x["id"] for x in run(book, monkeypatch, FakeAgent(), scope="ch03")["links"]] == [link["id"]]


def test_true_is_not_a_number():
    assert sl.is_whole(3) and not sl.is_whole(True) and not sl.is_whole("3")
