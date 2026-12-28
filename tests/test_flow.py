"""A federated run from the login to the result, for real: LS Login, the studies registry,
the coordinator, and each node's agent and page. `make test` runs it on the two silos (one
gets its tools from the public registry, the other from a registry of its own), and on the
TRE that `make tre` connected.

The editor's part is scripts/researcher.py, until the editor has login, studies and jobs.
Every run makes new people's keys, a new study and new jobs, so it can run again at any time.
"""

import os
import re
import time

import pytest
import requests

import researcher
from sites import compose


def wait(what, seconds, ready):
    """The first true answer of `ready`, asked again until then."""
    deadline = time.monotonic() + seconds
    while True:
        answer = ready()
        if answer:
            return answer
        assert time.monotonic() < deadline, f"gave up after {seconds} s waiting for {what}"
        time.sleep(1)


def polls(person, site):
    """What the coordinator says of the node: online, degraded or offline."""
    return next((node["status"] for node in person.call("coordinator", "GET", "/sites")
                 if node["node"] == site.name), None)


def reached(person, job, wanted):
    """Whether every node's task is in `wanted`. A task that ended otherwise fails the test."""
    states = researcher.states(person, job["job_id"])
    ended = {"refused", "failed", "canceled", "withheld", "partial_delivered"} - {wanted}
    assert not ended & set(states.values()), f"waiting for {wanted}: {states}"
    return set(states.values()) == {wanted}


def release(site, job):
    """The data manager picks the request on the Requests page, opens its run and releases its
    file. The page links only to the run of the request that is picked."""
    page = site.page()
    (run,) = page.links(f"/ui/_/requests?filter=all&selected={job['request_id']}", r"/ui/runs/[^\"/]+")
    assert f"Run of {job['request_id']}" in page.get(run)
    page.click(f"{run}?tab=egress", "Release")


def invitations(email, study_id):
    """The text of each email sent to `email` about the study, from the mail server of
    `make up`, which keeps them all."""
    mail = os.environ["MAIL_URL"] + "/api/v1"
    found = requests.get(f"{mail}/search", params={"query": f"to:{email}"}, timeout=30)
    found.raise_for_status()
    texts = [requests.get(f"{mail}/message/{message['ID']}", timeout=30).json()["Text"]
             for message in found.json()["messages"]]
    return [text for text in texts if study_id in text]


def counted(files):
    """The reads the workflow counted, from its only file."""
    (content,) = files.values()
    return int(re.search(rb"Total reads\s*:\s*(\d+)", content)[1])


class TestFlow:
    def test_two_people_log_in(self, setup, tmp_path_factory):
        home = tmp_path_factory.mktemp("people")
        for name in ("ana", "bruno"):
            setup.kept[name] = researcher.Person(name, issuer=setup.issuer, home=home).new_keys()
        for site in setup.sites:
            wait(f"{site.name} online at the coordinator", 60,
                 lambda: polls(setup.kept["ana"], site) == "online")

    def test_they_make_a_study(self, setup):
        ana, bruno = setup.kept["ana"], setup.kept["bruno"]
        setup.kept["study"] = researcher.propose(
            ana, [bruno], [site.name for site in setup.sites], setup.workflow,
            name="make test", goal=f"make test at {researcher.at()}")
        assert not researcher.approved(ana, setup.kept["study"])

    def test_the_invitation_came_by_email_and_opens_the_editor(self, setup):
        (text,) = invitations(setup.kept["bruno"].sub, setup.kept["study"]["study_id"])
        (link,) = re.findall(r"https://\S+/#/invite/\S+", text)
        assert link.startswith(os.environ["EDITOR_URL"] + "/#/invite/")
        page = requests.get(link, timeout=30)
        assert page.ok and '<div id="root">' in page.text

    def test_each_data_manager_approves_it_on_their_page(self, setup):
        study = setup.kept["study"]
        for site in setup.sites:
            page = site.page()
            # By its heading, which starts with its name, or its id on an agent that shows
            # no names: the page also lists the others that wait.
            heading = ('<section aria-label="make test', f'<section aria-label="{study["study_id"]}')
            version = wait(f"the study on the page of {site.name}", 60, lambda: next(
                (link for link in page.links("/ui/inbox", r"/ui/inbox/study/[^\"/]+")
                 if study["study_id"] in (html := page.get(link)) and any(h in html for h in heading)),
                None))
            # Only Ana: Bruno's access is never granted.
            site.grant_access(setup.kept["ana"], study)
            wait(f"{site.name} to check the members and their access", 180,
                 lambda: page.can(version, "Approve and sign"))
            page.click(version, "Approve and sign")
            workflow = wait(f"the workflow on the page of {site.name}", 60, lambda: next(
                (link for link in page.links("/ui/inbox", r"/ui/workflows/[^\"/]+")
                 if study["study_id"] in page.get(link) and page.can(link, "Approve")), None))
            page.click(workflow, "Approve")

    def test_the_signed_approvals_come_back(self, setup):
        wait("every approval at the studies registry, signed by its node", 60,
             lambda: researcher.approved(setup.kept["bruno"], setup.kept["study"]))

    def test_who_has_no_access_is_refused(self, setup):
        bruno = setup.kept["bruno"]
        job = researcher.submit(bruno, setup.kept["study"])
        wait("every node's refusal", 120, lambda: reached(bruno, job, "refused"))
        assert researcher.results(bruno, job["job_id"]) == {}

    def test_a_job_runs_inside_each_node(self, setup):
        ana = setup.kept["ana"]
        for site in setup.sites:
            site.forget_tools()
        job = setup.kept["job"] = researcher.submit(ana, setup.kept["study"])
        wait("every node's run", 300, lambda: reached(ana, job, "barrier_1"))
        assert researcher.results(ana, job["job_id"]) == {}, "a result left before its release"

    def test_the_result_comes_back_once_released(self, setup):
        ana, job = setup.kept["ana"], setup.kept["job"]
        for site in setup.sites:
            release(site, job)
        wait("every node's result", 60, lambda: reached(ana, job, "partial_delivered"))
        opened = researcher.results(ana, job["job_id"])
        assert {name: counted(files) for name, files in opened.items()} == {
            site.name: site.reads for site in setup.sites}

    def test_nobody_else_sees_the_job(self, setup):
        bruno, job = setup.kept["bruno"], setup.kept["job"]
        for path in (f"/jobs/{job['job_id']}", f"/jobs/{job['job_id']}/partials"):
            with pytest.raises(researcher.Refused) as refused:
                bruno.call("coordinator", "GET", path)
            assert refused.value.status == 404

    def test_a_job_waits_for_a_node_that_is_offline(self, setup):
        ana, site = setup.kept["ana"], setup.sites[0]
        with site.offline():
            job = researcher.submit(ana, setup.kept["study"], [site.name])
            wait(f"the coordinator to miss {site.name}", 60, lambda: polls(ana, site) == "offline")
            assert researcher.states(ana, job["job_id"]) == {site.name: "queued"}
        wait("the run, once the node is back", 300, lambda: reached(ana, job, "barrier_1"))
        setup.kept["waiting"] = job

    def test_a_result_waits_for_a_coordinator_that_is_down(self, setup):
        ana, site, job = setup.kept["ana"], setup.sites[0], setup.kept["waiting"]
        compose("central", "stop", "coordinator")
        try:
            with pytest.raises((researcher.Refused, requests.RequestException)):
                researcher.submit(ana, setup.kept["study"], [site.name])
            release(site, job)
            time.sleep(16)      # longer than a lease: three polls, of 5 seconds each
        finally:
            compose("central", "up", "--detach", "--wait", "--no-recreate", "coordinator")
        wait("the result, once the coordinator is back", 120,
             lambda: reached(ana, job, "partial_delivered"))
        assert counted(researcher.results(ana, job["job_id"])[site.name]) == site.reads

    def test_a_node_renews_its_certificate_and_goes_on(self, setup):
        bruno, site = setup.kept["bruno"], setup.sites[0]
        if not hasattr(site, "renew_certificate"):
            pytest.skip("only on the silos")
        before, started = site.certificate(), site.started()
        renewed = site.renew_certificate()
        assert renewed != before
        wait("the node to change to it, once the coordinator refuses the old one", 60,
             lambda: site.certificate() == renewed)
        job = researcher.submit(bruno, setup.kept["study"], [site.name])
        wait("its answer to a job", 60, lambda: reached(bruno, job, "refused"))
        assert site.started() == started


def test_the_silos_cover_both_ways_to_get_tools():
    from sites import Silo
    import os
    assert {Silo(name, os.environ).tools_from for name in ("silo-a", "silo-b")} == {"public", "silo"}
