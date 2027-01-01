"""A study that changes while it goes on, done by the editor in real browsers. It starts where the
first results of test_editor.py are: Ana gives the study a later end and changes the workflow, she
and Bruno sign version 2, and each node moves to it when its data manager approves it. Until then
version 1 holds there, and a run goes only to nodes that are on the same version. Then Bruno makes
new keys, and goes on with them in version 3.

`make test T='-k study_changes'` runs only this. What it does not repeat of the first version of a
study is in test_editor.py, and a failure is kept in the same place.
"""

import functools
import re
import time
from urllib.parse import quote

from playwright.sync_api import expect

import test_editor
from sites import approve_study, approve_workflow, release, wait
from test_editor import CODE, EDITOR, MINUTE, step, world  # noqa: F401 (the fixture)


def page_of(study, tab=""):
    return f"/#/studies/{quote(study, safe='')}{tab}"


def reaches(person, what, seconds=180):
    """Waits for something on the page, going through LS Login whenever a step sends the page there."""
    deadline = time.monotonic() + seconds
    while True:
        person.through_login(f"^{re.escape(EDITOR)}")
        try:
            expect(what.first).to_be_visible(timeout=5_000)
            return
        except AssertionError:
            assert time.monotonic() < deadline, f"{person.name} waited for {what}: {person.text()[:1500]}"


def shows(person, said, seconds=180):
    """Opens the page again until it says it: the editor reads the study every 30 seconds."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            expect(person.page.get_by_text(said).first).to_be_visible(timeout=10_000)
            return
        except AssertionError:
            assert time.monotonic() < deadline, f"{person.name} never saw {said}: {person.text()[:1500]}"
            person.page.reload()


def has_results(page, run):
    """Whether the data manager can release what this run gave, which comes once it ends."""
    runs = page.links(f"/ui/_/requests?filter=all&selected={run['request_id']}", r"/ui/runs/[^\"/]+")
    return bool(runs) and page.can(f"{runs[0]}?tab=egress", "Release")


def let_out(setup, run, *names):
    """The data manager of each of these nodes lets the results of a run go, once they are there."""
    for site in setup.sites:
        if site.name in names:
            wait(f"the results of the run in {site.name}", 300, functools.partial(has_results, site.page(), run))
            release(site, run["request_id"])


class TestStudyChanges:
    def test_1_a_study_that_already_has_results(self, world, setup):  # noqa: F811
        for number in range(1, 10):
            getattr(test_editor.TestEditor(), f"_{number}")(world, setup)

    def test_2_ana_shares_a_second_version_of_the_workflow(self, world, setup):  # noqa: F811
        self._2(world, setup)

    @step
    def _2(self, world, setup):  # noqa: F811
        """The same steps and one more, which the study counts as version 2 of the workflow."""
        ana = world.people["ana"]
        ana.go("/#/build")
        info = ana.page.get_by_role("group").filter(has_text="Fastq Info (GTO)")
        expect(info.first).to_be_visible(timeout=MINUTE)
        info.first.click()
        ana.role("button", re.compile(r"^Sort \(coreutils\)")).first.click()
        expect(ana.page.get_by_text(re.compile("This change makes .*version 2")).first).to_be_visible(timeout=MINUTE)
        ana.go("/#/build/run")
        place = ana.role("radio", re.compile(f"The study {re.escape(world.kept['name'])}"))
        expect(place).to_be_enabled(timeout=2 * MINUTE)
        place.check()
        ana.role("button", "Share it and ask for approval").click()
        share = ana.role("dialog", re.compile("^Share it with"))
        share.get_by_role("textbox", name="Name").fill(world.kept["workflow"])
        share.get_by_role("button", name="Share and ask").click()
        expect(share).to_be_hidden(timeout=MINUTE)
        for site in setup.sites:
            approve_workflow(site, world.kept["study"])

    def test_3_she_sees_what_changed_between_the_two(self, world, setup):  # noqa: F811
        self._3(world, setup)

    @step
    def _3(self, world, setup):  # noqa: F811
        ana = world.people["ana"]
        ana.go(page_of(world.kept["study"], "/members"))
        expect(ana.role("heading", "What changed from 1 to 2")).to_be_visible(timeout=MINUTE)
        shows(ana, "Approved in every node")
        table = ana.page.get_by_role("table").filter(has_text="Blocks and connections")
        expect(table.get_by_role("row").filter(has_text=re.compile(r"^Sort \(coreutils\)\s*Not in it"))).to_have_count(1)
        ana.shot("changes_03_two_versions_of_the_workflow")

    def test_4_ana_gives_the_study_a_later_end_and_both_sign_version_2(self, world, setup):  # noqa: F811
        self._4(world, setup)

    @step
    def _4(self, world, setup):  # noqa: F811
        ana, bruno = world.people["ana"], world.people["bruno"]
        ends = ana.page.get_by_label("Ends")
        expect(ends).to_have_value(re.compile("-06-30$"), timeout=MINUTE)
        year = world.kept["year"] = ends.input_value()[:4]
        ends.fill(f"{year}-09-30")
        ana.role("button", "Review and sign version 2").click()
        expect(ana.page.get_by_text(f"The study ends on 30 Sep {year}")).to_be_visible(timeout=MINUTE)
        expect(ana.page.get_by_text(f"Before, on 30 Jun {year}")).to_be_visible()
        ana.role("checkbox", re.compile("I read what I am signing")).click()
        ana.role("button", "Sign version 2", exact=True).click()
        reaches(ana, ana.page.get_by_text(re.compile("^You signed version 2 at")))
        ana.shot("changes_04_ana_signed")
        bruno.go(page_of(world.kept["study"]))
        bruno.tap(bruno.role("checkbox", re.compile("I read what I am signing")))
        expect(bruno.page.get_by_text(f"Before, on 30 Jun {year}")).to_be_visible()
        bruno.shot("changes_04_bruno_reads_what_changes")
        bruno.tap(bruno.role("button", "Sign version 2", exact=True))
        reaches(bruno, bruno.page.get_by_text(re.compile("2 of 2 signed")))

    def test_5_version_1_holds_and_runs_while_no_node_approved_the_new_one(self, world, setup):  # noqa: F811
        self._5(world, setup)

    @step
    def _5(self, world, setup):  # noqa: F811
        ana = world.people["ana"]
        ana.go(page_of(world.kept["study"]))
        shows(ana, "2 of 2 signed")
        expect(ana.page.get_by_text("Has not decided yet, so version 1 holds there")).to_have_count(2, timeout=MINUTE)
        ana.role("link", re.compile(f"^Run {re.escape(world.kept['workflow'])}")).first.click()
        send = ana.role("button", re.compile("^Send to"))
        expect(send).to_have_text("Send to 2 nodes", timeout=2 * MINUTE)
        run = ana.send(send)
        ana.through_login(r"/#/studies/[^/]+$")
        assert run["study_version"] == 1, run["study_version"]
        let_out(setup, run, "silo-a", "silo-b")

    def test_6_one_node_approves_and_each_run_goes_with_one_version(self, world, setup):  # noqa: F811
        self._6(world, setup)

    @step
    def _6(self, world, setup):  # noqa: F811
        ana, (first, second) = world.people["ana"], setup.sites
        approve_study(first, {"study_id": world.kept["study"]}, world.kept["name"], "ana")
        approve_workflow(first, world.kept["study"])
        ana.go(page_of(world.kept["study"]))
        shows(ana, f"Waiting for {second.name}")
        ana.role("link", re.compile(f"^Run {re.escape(world.kept['workflow'])}")).first.click()
        said = ana.page.get_by_role("status").filter(has_text="one run goes only to nodes on the same version")
        expect(said).to_be_visible(timeout=MINUTE)
        instead = ana.role("button", re.compile("^Run with version 2 instead"))
        if instead.count():
            instead.click()
        expect(said).to_contain_text(f"This run goes with version 2 of the study. {second.name} runs with version 1")
        ana.shot("changes_06_two_versions_at_once")
        send = ana.role("button", re.compile("^Send to"))
        expect(send).to_have_text(f"Send to {first.name}", timeout=2 * MINUTE)
        run = ana.send(send)
        ana.through_login(r"/#/studies/[^/]+$")
        assert run["study_version"] == 2, run["study_version"]
        let_out(setup, run, first.name)

    def test_7_both_nodes_are_on_version_2_and_the_history_says_it_all(self, world, setup):  # noqa: F811
        self._7(world, setup)

    @step
    def _7(self, world, setup):  # noqa: F811
        ana, second, name = world.people["ana"], setup.sites[1], world.kept["workflow"]
        approve_study(second, {"study_id": world.kept["study"]}, world.kept["name"], "ana")
        approve_workflow(second, world.kept["study"])
        ana.go(page_of(world.kept["study"]))
        shows(ana, "2, accepted by both nodes")
        expect(ana.page.get_by_text(re.compile("holds there"))).to_have_count(0)
        ana.go(page_of(world.kept["study"], "/history"))
        for said in ("You signed version 2 of the study.", "Bruno Demo signed version 2 of the study.",
                     f"{second.name} approved version 2 of the study.",
                     f"You ran {name}, version 2, in silo-a. It did not go to silo-b.",
                     f"{name}, version 2, sent results from silo-a."):
            expect(ana.page.get_by_role("listitem").filter(has_text=said).first).to_be_visible(timeout=MINUTE)
        # Nothing a node said is left out because its signature did not check.
        expect(ana.page.get_by_text(re.compile("is not here"))).to_have_count(0)
        ana.shot("changes_07_history")
        ana.go("/#/account")
        data = ana.role("list", "Data you can use")
        rows = data.get_by_role("listitem").filter(has_text=world.kept["name"])
        expect(rows).to_have_count(2, timeout=MINUTE)
        expect(rows.filter(has_text=f"30 Sep {world.kept['year']}")).to_have_count(2)
        ana.shot("changes_07_data_ana_can_use")

    def test_8_bruno_makes_new_keys_and_goes_on_with_version_3(self, world, setup):  # noqa: F811
        self._8(world, setup)

    @step
    def _8(self, world, setup):  # noqa: F811
        """The node checks his new keys against LS Login before it approves the version, and then
        takes a run signed with them. It is refused over his access to the data, which nobody gave
        him, and not over the keys."""
        ana, bruno, first = world.people["ana"], world.people["bruno"], setup.sites[0]
        bruno.go("/#/account")
        bruno.tap(bruno.role("button", "Make new keys"))
        bruno.tap(bruno.role("group", "Make new keys?").get_by_role("button", name="Make new keys"))
        bruno.tap(bruno.role("button", "Make them without a copy"))
        study = (bruno.role("region", re.compile("other keys for you$")).get_by_role("listitem")
                 .filter(has_text=world.kept["name"]))
        reaches(bruno, study)
        (code,) = CODE.findall(bruno.page.get_by_text(CODE).first.inner_text())
        assert code != world.kept["bruno_code"]
        bruno.tap(study.get_by_role("button", name="Send these keys"))
        expect(study).to_contain_text("Sent.", timeout=MINUTE)
        bruno.shot("changes_08_bruno_sent_his_new_keys")

        ana.go(page_of(world.kept["study"], "/members"))
        shows(ana, "Has new keys")
        ask = ana.role("group", re.compile("to confirm$"))
        assert CODE.findall(ask.inner_text()) == [code], ask.inner_text()
        ask.get_by_role("button", name="It is the same, confirm").click()
        expect(ask).to_be_hidden(timeout=MINUTE)
        ana.role("button", "Review and sign version 3").click()
        expect(ana.page.get_by_text("Bruno Demo has new keys")).to_be_visible(timeout=MINUTE)
        ana.role("checkbox", re.compile("I read what I am signing")).click()
        ana.role("button", "Sign version 3", exact=True).click()
        reaches(ana, ana.page.get_by_text(re.compile("^You signed version 3 at")))

        bruno.go(page_of(world.kept["study"]))
        shows(bruno, "Sign version 3 of")
        bruno.tap(bruno.role("checkbox", re.compile("I read what I am signing")))
        bruno.tap(bruno.role("button", "Sign version 3", exact=True))
        reaches(bruno, bruno.page.get_by_text(re.compile("2 of 2 signed")))
        approve_study(first, {"study_id": world.kept["study"]}, world.kept["name"], "ana")
        approve_workflow(first, world.kept["study"])
        shows(bruno, f"Waiting for {setup.sites[1].name}")
        bruno.tap(bruno.role("link", re.compile(f"^Run {re.escape(world.kept['workflow'])}")).first)
        send = bruno.role("button", re.compile("^Send to"))
        expect(send).to_have_text(f"Send to {first.name}", timeout=2 * MINUTE)
        run = bruno.send(send)
        bruno.through_login(r"/#/studies/[^/]+$")
        assert run["study_version"] == 3, run["study_version"]
        refused = bruno.role("button", re.compile("Refused"))
        expect(refused.first).to_be_visible(timeout=3 * MINUTE)
        bruno.tap(refused.first)
        expect(bruno.page.get_by_text("Your access to this data is not approved yet.").first).to_be_visible(timeout=MINUTE)
        bruno.shot("changes_08_bruno_refused_over_his_access")

    def test_9_nothing_went_wrong_in_the_pages(self, world, setup):  # noqa: F811
        self._9(world, setup)

    @step
    def _9(self, world, setup):  # noqa: F811
        assert not world.errors, world.errors
