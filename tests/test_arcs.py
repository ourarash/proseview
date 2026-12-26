"""Arcs: suggestions from the cast, reading scenes onto a line, and changes from chat."""
import json
import re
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

    def __call__(self, prompt, schema):
        self.prompts.append(prompt)
        if prompt.startswith("You are reading one scene"):
            title = next(t for t in VALUES if f"title: {t};" in prompt or f"title: {t}" in prompt.split("SCENE (", 1)[1][:200])
            return {"value": VALUES[title], "value_b": 0, "confidence": 80, "moment": f"{title} moment", "reason": f"{title} reason.", "quote": QUOTES[title]}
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


def test_a_chat_patch_applies_and_undoes(book):
    arc_id = create(book)["id"]
    patch = {"arc": arc_id, "values": [{"path": "ch01/01-bar.md", "value": 40}]}
    answer = arcs.edit_arcs(book, {"action": "patch", "patch": patch})
    arc = answer["arcs"][0]
    assert arc["scenes"][0]["value"] == 40 and arc["scenes"][0]["source"] == "writer"
    arc = arcs.edit_arcs(book, {"action": "undo", "undo": answer["undo"]})["arcs"][0]
    assert "value" not in arc["scenes"][0]
    # Turning points are gone: a card that only marks one changes nothing.
    with pytest.raises(arcs.ArcsError):
        arcs.edit_arcs(book, {"action": "patch", "patch": {"arc": arc_id, "turns": [{"path": "ch01/01-bar.md", "name": "x"}]}})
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


def test_a_scene_opens_at_the_words_its_value_rests_on(book, monkeypatch):
    arc_id = create(book)["id"]
    run(book, monkeypatch, FakeAgent(), arc_id)
    paragraphs = arcs.read_scene(book, arc_id, "ch02/02-office.md")["paragraphs"]
    (marked,) = [p for p in paragraphs if p["mark"]]
    assert marked["text"][slice(*marked["mark"])] == "she had kissed someone else"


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


def test_turning_points_saved_before_are_kept_in_the_file_but_not_shown(book, monkeypatch):
    arc_id = create(book)["id"]
    path = arcs.store_path(book)
    saved = json.loads(path.read_text())
    saved["arcs"][0]["turns"] = [{"path": "ch02/02-office.md", "name": "She confesses"}]
    saved["arcs"][0]["leadups"] = {"ch02/02-office.md": []}
    path.write_text(json.dumps(saved))
    agent = FakeAgent()
    (arc,) = run(book, monkeypatch, agent, arc_id)["arcs"]
    assert "turns" not in arc and "unchecked" not in arc
    assert all(p.startswith("You are reading one scene") for p in agent.prompts)
    kept = json.loads(path.read_text())["arcs"][0]
    assert kept["turns"] == [{"path": "ch02/02-office.md", "name": "She confesses"}] and "ch02/02-office.md" in kept["leadups"]


def test_each_rating_names_its_key_moment_and_old_ones_are_read_again(book, monkeypatch):
    arc_id = create(book)["id"]
    (arc,) = run(book, monkeypatch, FakeAgent(), arc_id)["arcs"]
    assert arc["scenes"][0]["moment"] == "Bar moment" and arc["pending"] == []
    path = arcs.store_path(book)
    saved = json.loads(path.read_text())
    del saved["arcs"][0]["scenes"]["ch01/01-bar.md"]["moment"]
    path.write_text(json.dumps(saved))
    assert arcs.get_arcs(book)["arcs"][0]["pending"] == ["ch01/01-bar.md"]


def test_copy_to_plan_adds_a_comment_and_never_touches_the_description(book, monkeypatch):
    from proseview import plans
    arc_id = create(book)["id"]
    run(book, monkeypatch, FakeAgent(), arc_id)
    made = arcs.copy_to_plan(book, {"arc": arc_id, "title": "Fix the bar"})["plan"]
    plan = plans.get_plan(book, made["number"])
    assert plan["description"] == "" and made["comment"] == plan["comments"][-1]["n"]
    text = plan["comments"][-1]["body"]
    # The chart is a copy of the arc that Proseview draws as in Arcs, and the
    # table beside it reads in any Markdown app.
    block = re.search(r"```proseview:arc\n(.*)\n```", text).group(1)
    snap = json.loads(block)
    assert snap["name"] and snap["lo"] and snap["hi"] and all("value" in sc and sc.get("moment") for sc in snap["scenes"])
    assert "| 1 | [Bar](<" in text and "Bar moment" in text
    plans.save_plan(book, {"number": plan["number"], "hash": plan["hash"], "description": "My own notes."})
    again = arcs.copy_to_plan(book, {"arc": arc_id, "number": made["number"]})["plan"]
    after = plans.get_plan(book, made["number"])
    assert after["description"] == "My own notes." and len(after["comments"]) == 2 and again["comment"] == after["comments"][-1]["n"]
    # The chart has one dot per row of the table, in the same order.
    body = after["comments"][-1]["body"]
    copied = json.loads(re.search(r"```proseview:arc\n(.*)\n```", body).group(1))["scenes"]
    rows = re.findall(r"^\| (\d+) \| \[([^\]]*)\]", body, re.M)
    assert [sc["title"] for sc in copied] == [r[1] for r in rows]
    # A deleted arc can no longer be copied, and the plan keeps its copy.
    arcs.edit_arcs(book, {"action": "delete", "id": arc_id})
    with pytest.raises(arcs.ArcsError):
        arcs.copy_to_plan(book, {"arc": arc_id, "number": made["number"]})
    assert "## Arc: " in plans.get_plan(book, made["number"])["comments"][-1]["body"]
    # Its scenes still open, marked at their quote, from the copy alone.
    scene = copied[0]
    shown = arcs.read_scene(book, arc_id, scene["path"], scene.get("quote", ""))
    assert shown["ok"] and shown["paragraphs"]
    with pytest.raises(arcs.ArcsError):
        arcs.read_scene(book, arc_id, scene["path"])


class MotiveAgent:
    """Fear and desire, scene by scene: Bar and Text share a fear, Doubt shows none."""
    FEAR = {"Bar": "Being left again", "Text": "Being left for good", "Doubt": "", "Office": "Losing her"}
    DESIRE = {"Bar": "To win her back", "Text": "To win her back", "Doubt": "To know the truth", "Office": "To know the truth"}

    def __init__(self, runs=True):
        self.prompts, self.runs = [], runs

    def __call__(self, prompt, schema):
        self.prompts.append(prompt)
        if prompt.startswith("You are reading one scene"):
            title = next(t for t in VALUES if f"title: {t}" in prompt.split("SCENE (", 1)[1][:200])
            out = {}
            for key in schema["required"]:
                if key.endswith("_quote"):
                    continue
                lane = "fear" if key.startswith("fear") else "desire"
                text = (self.FEAR if lane == "fear" else self.DESIRE)[title] if not key.endswith("_b") else ""
                out[key], out[key + "_quote"] = text, QUOTES[title] if text else ""
            return out
        if prompt.startswith("A novelist is tracking"):
            if not self.runs:
                return {"runs": [{"from": 1, "to": 9, "label": "bad"}]}
            rows = re.findall(r"^(\d+)\. (.*)$", prompt, re.M)
            runs, n = [], 0
            while n < len(rows):
                if rows[n][1] == "(nothing)":
                    n += 1
                    continue
                m = n
                while m + 1 < len(rows) and rows[m + 1][1] != "(nothing)" and rows[m + 1][1].split()[:2] == rows[n][1].split()[:2]:
                    m += 1
                runs.append({"from": n + 1, "to": m + 1, "label": rows[n][1]})
                n = m + 1
            return {"runs": runs}
        raise AssertionError(prompt[:80])


def test_fear_and_desire_is_read_in_words_and_grouped_where_it_holds(book, monkeypatch):
    arc_id = create(book, b="", measure="motive")["id"]
    made = next(a for a in arcs.get_arcs(book)["arcs"] if a["id"] == arc_id)
    assert made["kind"] == "words" and made["label"] == "Fear and desire" and [l["key"] for l in made["lanes"]] == ["desire", "fear"]
    state = run(book, monkeypatch, MotiveAgent(), arc_id)
    arc = next(a for a in state["arcs"] if a["id"] == arc_id)
    assert arc["pending"] == []
    by_path = {s["path"]: s for s in arc["scenes"]}
    # Each scene says it in words, with a line from the scene that shows it.
    assert by_path["ch01/01-bar.md"]["words"]["fear"]["text"] == "Being left again"
    assert by_path["ch01/01-bar.md"]["words"]["fear"]["line"]
    # Nothing on the page shows a fear in Doubt, so it is left out.
    assert "fear" not in by_path["ch02/01-doubt.md"]["words"]
    fear = next(l for l in arc["lanes"] if l["key"] == "fear")["runs"]
    desire = next(l for l in arc["lanes"] if l["key"] == "desire")["runs"]
    assert [(r["from"], r["to"]) for r in fear] == [("ch01/01-bar.md", "ch01/02-text.md"), ("ch02/02-office.md", "ch02/02-office.md")]
    assert [r["label"] for r in desire] == ["To win her back", "To know the truth"]
    # A second Update has nothing to read again, and no new grouping to ask for.
    agent = MotiveAgent()
    run(book, monkeypatch, agent, arc_id)
    assert agent.prompts == []
    # It can be copied into a plan, as a timeline and a table of words.
    section = arcs.arc_section(book, arc_id, today="2026-12-24")
    snap = json.loads(re.search(r"```proseview:arc\n(.*)\n```", section).group(1))
    assert snap["kind"] == "words" and snap["lanes"][1]["runs"] == fear
    assert "| # | Scene | Nima: wants | Nima: fears |" in section and "| Being left again |" in section


def test_fear_and_desire_follows_two_people_and_falls_back_to_one_mark_per_scene(book, monkeypatch):
    arc_id = create(book, measure="motive")["id"]
    state = run(book, monkeypatch, MotiveAgent(runs=False), arc_id)
    arc = next(a for a in state["arcs"] if a["id"] == arc_id)
    assert [l["key"] for l in arc["lanes"]] == ["desire", "fear", "desire_b", "fear_b"]
    assert {l["who"] for l in arc["lanes"]} == {"Nima", "Shadi"}
    # A grouping that does not fit the scenes is not used: each scene stands alone.
    fear = next(l for l in arc["lanes"] if l["key"] == "fear")["runs"]
    assert len(fear) == 3 and all(r["from"] == r["to"] for r in fear)
