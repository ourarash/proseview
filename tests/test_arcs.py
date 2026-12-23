"""Arcs: suggestions from the cast, reading scenes onto a line, turns and lead-ups."""
import json
import time

import pytest

from proseview import arcs
from proseview import setup_links as sl

FILLER = " ".join(["The rain kept on over the harbour and nobody spoke."] * 12)


def scene(title, cast, line):
    names = "".join(f"\n  - {c}" for c in cast)
    return f"---\ntitle: {title}\ncharacters:{names}\n---\n\n{FILLER}\n\n{line}\n"


SCENES = {
    "ch01/01-bar.md": scene("Bar", ["Nima", "Shadi"], "She laughed at his joke and stayed."),
    "ch01/02-text.md": scene("Text", ["Nima", "Shadi (by text)"], "Her message said she missed him."),
    "ch02/01-doubt.md": scene("Doubt", ["Nima", "Shadi", "Amir"], "He wondered who she was texting at night."),
    "ch02/02-office.md": scene("Office", ["Nima", "Shadi"], "She told him she had kissed someone else."),
    "ch02/03-alone.md": scene("Alone", ["Amir"], "Amir walked home alone."),
    "ch02/04-stub.md": "---\ntitle: Stub\ncharacters:\n  - Nima\n  - Shadi\n---\n\nTo write.\n",
}
VALUES = {"Bar": 60, "Text": 70, "Doubt": 45, "Office": 10}
QUOTES = {"Bar": "She laughed at his joke and stayed", "Text": "Her message said she missed him",
          "Doubt": "He wondered who she was texting", "Office": "she had kissed someone else"}


class FakeAgent:
    def __init__(self):
        self.prompts = []
        self.judged = []
        self.verdict = "thin"
        self.leadups = [{"scene": 3, "kind": "lead-up", "confidence": 80, "what": "Late texts", "reason": "He doubts her texts.",
                         "from_quote": "He wondered who she was texting", "to_quote": "she had kissed someone else"},
                        {"scene": 1, "kind": "lead-up", "confidence": 80, "what": "Made up", "reason": "x",
                         "from_quote": "Never written anywhere", "to_quote": "she had kissed someone else"}]

    def __call__(self, prompt, schema):
        self.prompts.append(prompt)
        if prompt.startswith("You are reading one scene"):
            title = next(t for t in VALUES if f"title: {t};" in prompt or f"title: {t}" in prompt.split("SCENE (", 1)[1][:200])
            return {"value": VALUES[title], "value_b": 0, "confidence": 80, "reason": f"{title} reason.", "quote": QUOTES[title]}
        if prompt.startswith("Below is a turn"):
            return {"leadups": self.leadups}
        if prompt.startswith("You are a careful editor"):
            self.judged.append(prompt)
            return {"who": "Nima", "verdict": self.verdict, "reason": "Only the night pushes him.", "missing": "a reason inside the relationship"}
        if prompt.startswith("A novelist wants"):
            return {"lo": "doesn't trust him", "hi": "trusts him fully", "shape": "one"}
        raise AssertionError(prompt[:80])


@pytest.fixture
def book(tmp_path):
    for rel, text in SCENES.items():
        path = tmp_path / "manuscript" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def manager():
    return type("M", (), {"_client_for": lambda self, a: object()})()


def run(root, monkeypatch, agent, arc_id):
    monkeypatch.setattr(sl, "_ask_agent", lambda root, m, using, prompt, schema, job: json.dumps(agent(prompt, schema)))
    arcs.start_run(root, {"id": arc_id}, manager())
    for _ in range(300):
        state = arcs.get_arcs(root)
        if not state["job"]["active"]:
            return state
        time.sleep(0.02)
    raise AssertionError("the run did not finish")


def create(root, **body):
    return arcs.edit_arcs(root, {"action": "create", "a": "Nima", "b": "Shadi", **body})


def test_suggestions_come_from_the_scenes_characters(book):
    state = arcs.get_arcs(book)
    first = state["suggestions"][0]
    assert (first["a"], first["b"], first["scenes"], first["remote"]) == ("Nima", "Shadi", 5, 1)
    assert {"name": "Amir", "scenes": 2} in state["cast"]
    create(book)
    assert all((s["a"], s["b"]) != ("Nima", "Shadi") for s in arcs.get_arcs(book)["suggestions"])


def test_an_arc_follows_shared_scenes_and_marks_who_is_apart(book):
    (arc,) = create(book)["arcs"]
    assert [s["title"] for s in arc["scenes"]] == ["Bar", "Text", "Doubt", "Office", "Stub"]
    assert [s["presence"] for s in arc["scenes"]][:2] == ["both", "one"]
    assert arc["scenes"][-1]["sketch"] and arc["pending"] == [s["path"] for s in arc["scenes"][:4]]
    assert (arc["lo"], arc["hi"], arc["shape"]) == ("apart", "close", "one")


def test_ends_fill_in_names_and_bad_arcs_are_refused(book):
    (arc,) = create(book, measure="power")["arcs"]
    assert (arc["hi"], arc["lo"], arc["shape"]) == ("Nima has the upper hand", "Shadi has the upper hand", "one")
    with pytest.raises(arcs.ArcsError, match="already exists"):
        create(book, measure="power")
    with pytest.raises(arcs.ArcsError, match="needs two"):
        arcs.edit_arcs(book, {"action": "create", "a": "Nima", "measure": "close"})
    with pytest.raises(arcs.ArcsError, match="second character"):
        arcs.edit_arcs(book, {"action": "create", "a": "Amir", "b": "Nobody"})
    with pytest.raises(arcs.ArcsError, match="own words|goes up"):
        create(book, measure="custom")


def test_reading_places_each_scene_with_a_checked_quote(book, monkeypatch):
    arc_id = create(book)["id"]
    state = run(book, monkeypatch, FakeAgent(), arc_id)
    (arc,) = state["arcs"]
    assert state["job"]["error"] == "" and arc["pending"] == []
    assert [s.get("value") for s in arc["scenes"]] == [60, 70, 45, 10, None]
    assert arc["scenes"][3]["line"] and arc["scenes"][3]["reason"] == "Office reason."


def test_a_changed_scene_is_read_again_and_a_hand_value_is_kept(book, monkeypatch):
    arc_id = create(book)["id"]
    agent = FakeAgent()
    run(book, monkeypatch, agent, arc_id)
    arcs.edit_arcs(book, {"action": "patch", "patch": {"arc": arc_id, "values": [{"path": "ch01/01-bar.md", "value": 30}]}})
    path = book / "manuscript" / "ch02" / "01-doubt.md"
    path.write_text(path.read_text() + "\nMore.\n")
    agent.prompts.clear()
    (arc,) = run(book, monkeypatch, agent, arc_id)["arcs"]
    assert len(agent.prompts) == 1 and "title: Doubt" in agent.prompts[0]
    assert arc["scenes"][0]["value"] == 30 and arc["scenes"][0]["source"] == "writer"


def test_turns_get_lead_ups_with_real_quotes_and_a_flag(book, monkeypatch):
    arc_id = create(book)["id"]
    arcs.edit_arcs(book, {"action": "turn", "id": arc_id, "path": "ch02/02-office.md", "name": "She confesses"})
    state = run(book, monkeypatch, FakeAgent(), arc_id)
    (turn,) = state["arcs"][0]["turns"]
    assert turn["name"] == "She confesses" and turn["checked"]
    assert [x["what"] for x in turn["leadups"]] == ["Late texts"]
    assert turn["leadups"][0]["from"]["line"]
    assert turn["flag"]["level"] == "thin" and turn["flag"]["title"] == "Reads as thinly set up"
    assert "What may be missing: a reason inside the relationship" in turn["flag"]["text"]


def test_saved_links_into_a_turn_count_as_lead_ups(book, monkeypatch):
    arc_id = create(book)["id"]
    arcs.edit_arcs(book, {"action": "turn", "id": arc_id, "path": "ch02/02-office.md", "name": "She confesses"})
    sl.edit_setup_links(book, {"action": "add", "what": "Laugh", "setup": {"path": "ch01/01-bar.md", "quote": "She laughed at his joke"},
                               "payoff": {"path": "ch02/02-office.md", "quote": "she had kissed someone else"}})
    (turn,) = run(book, monkeypatch, FakeAgent(), arc_id)["arcs"][0]["turns"]
    assert {x["source"] for x in turn["leadups"]} == {"agent", "links"}


def test_a_dismissed_lead_up_stays_gone_until_restored(book, monkeypatch):
    arc_id = create(book)["id"]
    arcs.edit_arcs(book, {"action": "turn", "id": arc_id, "path": "ch02/02-office.md", "name": "She confesses"})
    (turn,) = run(book, monkeypatch, FakeAgent(), arc_id)["arcs"][0]["turns"]
    lid = turn["leadups"][0]["id"]
    assert arcs.edit_arcs(book, {"action": "dismiss", "id": arc_id, "leadup": lid})["arcs"][0]["turns"][0]["leadups"] == []
    assert arcs.edit_arcs(book, {"action": "restore", "id": arc_id, "leadup": lid})["arcs"][0]["turns"][0]["leadups"]
    passages = arcs.read_passages(book, arc_id, "ch02/02-office.md", lid)
    assert any(p["mark"] for p in passages["from"]) and any(p["mark"] for p in passages["to"])


def test_a_chat_patch_applies_and_undoes(book):
    arc_id = create(book)["id"]
    patch = {"arc": arc_id, "turns": [{"path": "ch02/02-office.md", "name": "She confesses"}], "values": [{"path": "ch01/01-bar.md", "value": 40}]}
    answer = arcs.edit_arcs(book, {"action": "patch", "patch": patch})
    arc = answer["arcs"][0]
    assert arc["turns"][0]["name"] == "She confesses" and arc["scenes"][0]["value"] == 40
    arc = arcs.edit_arcs(book, {"action": "undo", "undo": answer["undo"]})["arcs"][0]
    assert arc["turns"] == [] and "value" not in arc["scenes"][0]
    with pytest.raises(arcs.ArcsError):
        arcs.edit_arcs(book, {"action": "patch", "patch": {"arc": arc_id, "values": [{"path": "nope.md", "value": 1}]}})


def test_ends_for_your_own_measure_are_suggested(book, monkeypatch):
    monkeypatch.setattr(sl, "_ask_agent", lambda root, m, using, prompt, schema, job: json.dumps(FakeAgent()(prompt, schema)))
    answer = arcs.suggest_ends(book, {"label": "how much she trusts him", "a": "Nima", "b": "Shadi"}, manager())
    assert (answer["lo"], answer["hi"], answer["shape"]) == ("doesn't trust him", "trusts him fully", "one")


def test_an_unreadable_store_is_never_overwritten(book):
    path = arcs.store_path(book)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{oops")
    with pytest.raises(arcs.ArcsError):
        create(book)
    assert path.read_text() == "{oops"


def test_every_chat_is_told_about_arcs_and_what_if():
    from proseview.discuss import DiscussManager
    note = DiscussManager._links_note()
    assert "proseview:arcs-patch" in note and "proseview:arc-whatif" in note


def test_the_verdict_sees_every_lead_up_and_how_far_back_it_is(book, monkeypatch):
    arc_id = create(book)["id"]
    arcs.edit_arcs(book, {"action": "turn", "id": arc_id, "path": "ch02/02-office.md", "name": "She confesses"})
    agent = FakeAgent()
    agent.verdict = "set up"
    (turn,) = run(book, monkeypatch, agent, arc_id)["arcs"][0]["turns"]
    (prompt,) = agent.judged
    assert "Late texts (Doubt, just before the turn)" in prompt and ">>He wondered who she was texting<<" in prompt
    assert turn["flag"] == {"level": "ok", "title": "Reads as set up", "text": "Only the night pushes him.", "who": "Nima"}
    # A verdict the agent cannot give leaves the lead-ups without a flag.
    agent.verdict = "maybe"
    path = book / "manuscript" / "ch02" / "02-office.md"
    path.write_text(path.read_text() + "\nLater.\n")
    (turn,) = run(book, monkeypatch, agent, arc_id)["arcs"][0]["turns"]
    assert turn["flag"] == {} and turn["leadups"]


def test_a_scene_opens_at_the_words_its_value_rests_on(book, monkeypatch):
    arc_id = create(book)["id"]
    run(book, monkeypatch, FakeAgent(), arc_id)
    paragraphs = arcs.read_scene(book, arc_id, "ch02/02-office.md")["paragraphs"]
    (marked,) = [p for p in paragraphs if p["mark"]]
    assert marked["text"][slice(*marked["mark"])] == "she had kissed someone else"


def test_the_verdict_leaves_out_a_dismissed_link(book, monkeypatch):
    (book / ".proseview").mkdir(exist_ok=True)
    sl.edit_setup_links(book, {"action": "add", "what": "Her texts", "setup": {"path": "ch01/02-text.md", "quote": "Her message said she missed him"},
                               "payoff": {"path": "ch02/02-office.md", "quote": "she had kissed someone else"}})
    arc_id = create(book)["id"]
    state = arcs.edit_arcs(book, {"action": "turn", "id": arc_id, "path": "ch02/02-office.md", "name": "She confesses"})
    (lead,) = state["arcs"][0]["turns"][0]["leadups"]
    arcs.edit_arcs(book, {"action": "dismiss", "id": arc_id, "leadup": lead["id"]})
    agent = FakeAgent()
    run(book, monkeypatch, agent, arc_id)
    assert agent.judged and not any("Her texts" in p for p in agent.judged)


def test_a_scene_named_twice_in_a_patch_still_undoes(book):
    arc_id = create(book)["id"]
    twice = [{"path": "ch01/01-bar.md", "value": 40}, {"path": "ch01/01-bar.md", "value": 90}]
    answer = arcs.edit_arcs(book, {"action": "patch", "patch": {"arc": arc_id, "values": twice}})
    assert answer["arcs"][0]["scenes"][0]["value"] == 90
    arc = arcs.edit_arcs(book, {"action": "undo", "undo": answer["undo"]})["arcs"][0]
    assert "value" not in arc["scenes"][0]
    with pytest.raises(arcs.ArcsError):
        arcs.edit_arcs(book, {"action": "patch", "patch": {"arc": arc_id, "values": [{"path": "ch01/01-bar.md", "value": True}]}})


def test_titles_are_left_out_of_the_names_of_the_ends():
    assert [arcs._short(n) for n in ("Professor Ann Hale", "Dr. Reed", "Drew Reed")] == ["Hale", "Reed", "Drew Reed"]
