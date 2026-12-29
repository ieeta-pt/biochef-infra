"""The flow of a study done by the editor, in real browsers, as people use it: Ana at 1440 by
900 in Chromium, and Bruno on a phone, in WebKit, the engine of every browser of an iPhone. It
is the proof that version 1 is ready: from a template tried without an account to the end of the
study, through LS Login, the studies registry, the coordinator, and each node's agent and page.

Only on the two silos: a TRE connected by `make tre` has its own LS Login, and goes on with
test_flow.py. `make test T='-k editor'` runs only this.

The test finds things by the role and the name a screen reader reads, never by a class or an id.
A button it cannot find that way is the editor's fault. It waits for what shows on the screen,
with a limit, never for a fixed time. When a step fails, the screen of each browser, the trace
of each one and what their consoles said are kept in .local/test-editor/<time>/.
"""

import base64
import functools
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import pytest
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import expect, sync_playwright

from sites import ROOT, approve_study, approve_workflow, invitations, release, wait

EDITOR = os.environ["EDITOR_URL"]
LOGIN = os.environ["LOGIN_URL"]
COORDINATOR = os.environ["COORDINATOR_URL"]
STUDIES = os.environ["STUDIES_URL"]
PEOPLE = {"ana": ("Ana", "ana@example.org"), "bruno": ("Bruno", "bruno@example.org")}
# A synthetic password, for a copy of keys made for this test only.
PASSWORD = "a synthetic password for the copy of make test"
READS = {name: ROOT / "infra" / "docker" / "silos" / name / "data" / "reads" / "reads.fastq"
         for name in ("silo-a", "silo-b")}
MINUTE = 60_000
# A key code as a screen shows it, in four groups.
CODE = re.compile(r"[\w-]{4} [\w-]{4} [\w-]{4} [\w-]{4}")

# What a page writes in the browser, sent to the test: IndexedDB, both storages, the state of
# the history and cookies, on the editor's pages only.
RECORD = """(() => {
  if (location.origin !== %s) return;
  const note = (where, value) => {
    let text;
    try { text = typeof value === 'string' ? value : JSON.stringify(value, (k, v) => (v instanceof ArrayBuffer || ArrayBuffer.isView(v) ? undefined : v)); } catch { text = String(value); }
    window.__wrote(where, text ?? '').catch(() => undefined);
  };
  const set = Storage.prototype.setItem;
  Storage.prototype.setItem = function (key, value) { note(this === window.sessionStorage ? 'sessionStorage' : 'localStorage', `${key}=${value}`); return set.call(this, key, value); };
  for (const name of ['put', 'add']) {
    const write = IDBObjectStore.prototype[name];
    IDBObjectStore.prototype[name] = function (value, key) { note(`indexedDB ${this.name}`, { key, value }); return write.apply(this, arguments); };
  }
  for (const name of ['pushState', 'replaceState']) {
    const move = History.prototype[name];
    History.prototype[name] = function (state, unused, url) { note('history', { state, url }); return move.apply(this, arguments); };
  }
  const cookie = Object.getOwnPropertyDescriptor(Document.prototype, 'cookie');
  Object.defineProperty(Document.prototype, 'cookie', { configurable: true, get() { return cookie.get.call(this); }, set(value) { note('cookie', value); cookie.set.call(this, value); } });
})();"""

# Which directive of the CSP a request answers to, by what the browser says it is.
DIRECTIVE = {"fetch": "connect-src", "xhr": "connect-src", "eventsource": "connect-src",
             "websocket": "connect-src", "script": "script-src", "stylesheet": "style-src",
             "image": "img-src", "font": "font-src"}
FETCHING = ["default-src", "script-src", "worker-src", "connect-src", "img-src", "font-src", "style-src"]


class Person:
    """Someone in a browser of their own, signed in through LS Login like anyone."""

    def __init__(self, world, name, browser, options):
        self.name, (self.label, self.email) = name, PEOPLE.get(name.split()[0], (name, None))
        self.world, self.phone = world, bool(options.get("is_mobile"))
        self.context = browser.new_context(**options, ignore_https_errors=True, accept_downloads=True)
        self.context.tracing.start(screenshots=True, snapshots=True)
        self.context.expose_binding("__wrote", lambda source, where, text: world.written.append((self.name, where, text)))
        self.context.add_init_script(RECORD % json.dumps(urlsplit(EDITOR)._replace(path="").geturl()))
        self.context.on("request", self._asked)
        self.context.on("response", self._token)
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: world.errors.append(f"{self.name}: {error}"))
        self.page.on("console", lambda message: world.console.append(f"{self.name} {message.type}: {message.text}"))

    def _asked(self, request):
        # Where the page was when it asked, since the same frame later goes to LS Login and back.
        try:
            page = request.frame.url
        except BrowserError:
            page = ""
        self.world.requests.append((self.name, page, request))

    def _token(self, response):
        # The tokens LS Login gives, to look for them later in what the pages wrote.
        if response.url.startswith(LOGIN) and response.request.method == "POST" and "token" in response.url:
            try:
                answer = response.json()
            except (BrowserError, ValueError):
                return
            for kind in ("access_token", "refresh_token", "id_token"):
                if answer.get(kind):
                    self.world.tokens.append((self.name, kind, answer[kind]))

    def send(self, button):
        """Sends a run, and gives what the coordinator answered: its job and its request."""
        with self.page.expect_response(lambda response: response.request.method == "POST" and re.search(
                r"/api/v1/studies/[^/]+/jobs$", response.url) is not None, timeout=2 * MINUTE) as answer:
            self.tap(button)
        assert answer.value.ok, f"{self.name}'s run: {answer.value.status} {answer.value.text()[:300]}"
        return answer.value.json()

    def go(self, path):
        self.page.goto(EDITOR + path)

    def tap(self, locator):
        locator.tap() if self.phone else locator.click()

    def role(self, role, name=None, **options):
        return self.page.get_by_role(role, **({"name": name} if name is not None else {}), **options)

    def through_login(self, until, seconds=120):
        """Goes through LS Login, when a step sends the page there, until the address matches."""
        deadline = time.monotonic() + seconds
        while not re.search(until, self.page.url):
            assert time.monotonic() < deadline, f"{self.name} did not get to {until} ({self.page.url})"
            if self.page.url.startswith(LOGIN):
                choose = self.page.locator("select")
                consent = self.role("button", "Consent")
                if choose.count():
                    options = choose.locator("option")
                    (value,) = [options.nth(i).get_attribute("value") for i in range(options.count())
                                if options.nth(i).inner_text().startswith(self.label)]
                    choose.select_option(value)
                    self.role("button", "Login").click()
                    self.page.wait_for_load_state()
                    continue
                if consent.count():
                    consent.click()
                    self.page.wait_for_load_state()
                    continue
            try:
                self.page.wait_for_url(re.compile(until), timeout=1000)
            except BrowserError:
                pass

    def sign_in(self, then="#/"):
        self.tap(self.role("button", re.compile("^Sign in")).first)
        self.page.wait_for_url(lambda url: url.startswith(LOGIN), timeout=MINUTE)
        self.through_login(f"^{re.escape(EDITOR)}/{then}")

    def menu(self):
        """The bar, or on a phone the menu that holds it."""
        if self.phone:
            self.tap(self.role("button", re.compile("^Menu")).first)

    def notice(self, study, title, seconds=180):
        """Reads the notices again until the one of this study is there, and gives it. The
        studies of earlier runs are still there, so it is found by the study's name too."""
        deadline = time.monotonic() + seconds
        while True:
            self.page.reload()
            self.menu()
            self.tap(self.role("button", re.compile("^Needs you")).first)
            item = (self.role("dialog", "Needs you").get_by_role("listitem").filter(has_text=study)
                    .filter(has=self.page.get_by_role("heading", name=title)))
            try:
                expect(item.first).to_be_visible(timeout=10_000)
                return item.first
            except AssertionError:
                assert time.monotonic() < deadline, f"{self.name} never saw the notice {getattr(title, 'pattern', title)}"

    def shot(self, name):
        self.page.screenshot(path=self.world.folder / f"{name}.png")

    def text(self):
        return re.sub(r"\s+", " ", self.page.locator("main").inner_text())


class World:
    """The two browsers, what the pages write, ask and say, and where a failure is kept."""

    def __init__(self, playwright):
        self.playwright = playwright
        self.folder = ROOT / ".local" / "test-editor" / datetime.now().strftime("%Y-%m-%d_%H%M%S")
        self.folder.mkdir(parents=True)
        self.written, self.tokens, self.requests, self.errors, self.console = [], [], [], [], []
        self.people, self.kept, self.browsers = {}, {}, []

    def launch(self, kind):
        try:
            # The whole Chromium: the smaller headless shell draws nothing on some versions of macOS.
            browser = getattr(self.playwright, kind).launch(**({"channel": "chromium"} if kind == "chromium" else {}))
        except BrowserError as error:
            if "missing dependencies" in str(error) or "install-deps" in str(error):
                pytest.fail(f"{kind} needs libraries this system does not have. Install them with:\n"
                            f"  PLAYWRIGHT_BROWSERS_PATH={ROOT}/.local/browsers uv run --no-project --with "
                            f"playwright==1.66.1 playwright install-deps chromium webkit\n{error}")
            raise
        self.browsers.append(browser)
        return browser

    def person(self, name, kind, options):
        self.people[name] = Person(self, name, self.launch(kind), options)
        return self.people[name]

    def keep(self):
        """What a failure leaves: the screen, the trace and the console of each browser."""
        for person in self.people.values():
            try:
                person.page.screenshot(path=self.folder / f"failed_{person.name.replace(' ', '_')}.png")
                person.context.tracing.stop(path=self.folder / f"trace_{person.name.replace(' ', '_')}.zip")
            except BrowserError:
                pass
        (self.folder / "console.txt").write_text("\n".join(self.console + self.errors) + "\n")
        return (f"\nThe screens, the traces and the consoles are in {self.folder}\n"
                f"Open a trace with: PLAYWRIGHT_BROWSERS_PATH={ROOT}/.local/browsers uv run --no-project "
                f"--with playwright==1.66.1 playwright show-trace {self.folder}/trace_ana.zip")

    def close(self):
        for person in self.people.values():
            try:
                person.context.tracing.stop()
            except BrowserError:
                pass
        for browser in self.browsers:
            browser.close()


@pytest.fixture(scope="class")
def world(setup):
    if setup.name != "two-silos":
        pytest.skip("only on the two silos: a TRE has its own LS Login")
    with sync_playwright() as playwright:
        found = World(playwright)
        yield found
        found.close()


def step(test):
    """A step of the flow. When it fails, the browsers are kept, and the message says where."""

    @functools.wraps(test)
    def run(self, world, setup):
        try:
            return test(self, world, setup)
        except Exception as error:
            raise AssertionError(f"{type(error).__name__}: {error}{world.keep()}") from error

    return run


def flip(text):
    """The same base64 with one byte changed in the middle."""
    middle = len(text) // 2
    return text[:middle] + ("A" if text[middle] != "A" else "B") + text[middle + 1:]


def ties_keys(token):
    """If an ID token is the one that ties a person's keys to them. Its nonce is the hash of the
    keys, and the services do not take it as a login."""
    claims = token.split(".")[1]
    nonce = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4))).get("nonce", "")
    return bool(nonce) and not nonce.startswith("biochef.login.")


def expect_sum(person, setup):
    """The run's result, opened: what each node counted, and the sum the editor makes."""
    ready = person.role("button", re.compile("Ready$"))
    expect(ready.or_(person.page.get_by_role("row").filter(has_text="Total reads")).first).to_be_visible(timeout=MINUTE)
    if ready.count():
        ready.first.click()
    row = person.page.get_by_role("row").filter(has_text="Total reads").first
    counts = [str(site.reads) for site in setup.sites] + [str(sum(site.reads for site in setup.sites))]
    expect(row.get_by_role("cell")).to_have_text(counts, timeout=MINUTE)
    assert counts[-1] == "65", counts


def the_study(person):
    return unquote(urlsplit(person.page.url).fragment.split("/")[2])


class TestEditor:
    def test_1_ana_tries_a_template_without_an_account(self, world, setup):
        self._1(world, setup)

    @step
    def _1(self, world, setup):
        ana = world.person("ana", "chromium", {"viewport": {"width": 1440, "height": 900}})
        world.person("bruno", "webkit", dict(world.playwright.devices["iPhone 15"]))
        world.kept["stamp"] = datetime.now().strftime("%H:%M:%S")
        ana.go("/#/build")
        ana.role("button", re.compile("^A template")).click()
        ana.role("button", re.compile("^Reverse complement")).first.click()
        ana.role("button", "Put it on the canvas").click()
        ana.role("button", "Run Reverse complement here").click()
        steps = ana.page.get_by_role("group").filter(has_text=re.compile(r"\(GTO\)"))
        expect(steps.filter(has_text="Done")).to_have_count(3, timeout=2 * MINUTE)
        ana.shot("01_ana_template")

    def test_2_she_builds_the_workflow_and_tests_it_with_a_file_per_node(self, world, setup):
        self._2(world, setup)

    @step
    def _2(self, world, setup):
        ana = world.people["ana"]
        ana.role("button", "Clear", exact=True).click()
        ana.role("button", "Clear the canvas").click()
        expect(ana.page.get_by_role("group").filter(has_text="Done")).to_have_count(0)
        ana.go("/#/build?tool=gto.fastq.info&try=1")
        info = ana.page.get_by_role("group").filter(has_text="Fastq Info (GTO)")
        expect(info.filter(has_text="Done")).to_be_visible(timeout=2 * MINUTE)
        start = ana.role("dialog", "What do you start from?")
        if start.count():
            ana.page.keyboard.press("Escape")
            expect(start).to_be_hidden()
        # An empty spot of the canvas, so the panel shows the canvas and what it is tested with.
        ana.role("application").click(position={"x": 40, "y": 600})
        ana.role("radio", re.compile("^My files, one per node")).click()
        for name in ("silo-a", "silo-b"):
            with ana.page.expect_file_chooser() as chosen:
                ana.role("button", "Add files").click()
            chosen.value.set_files(READS[name])
        expect(ana.page.get_by_role("list", name=re.compile("^Files of")).get_by_role("listitem")).to_have_count(2)
        info.first.click()
        ana.role("button", re.compile("^Sum across nodes")).first.click()
        ana.role("button", re.compile("^Run .* here$")).click()
        joined = ana.page.get_by_role("group").filter(has_text="Sum across nodes")
        expect(joined.filter(has_text="Done")).to_be_visible(timeout=2 * MINUTE)
        joined.first.click()
        ana.role("tab", "Output").click()
        table = ana.role("region", "What Sum across nodes gave")
        expect(table.get_by_role("row").filter(has_text="Total reads")).to_contain_text("65")
        ana.shot("02_ana_sum_in_the_browser")

    def test_3_she_signs_in_and_the_workflow_stays(self, world, setup):
        self._3(world, setup)

    @step
    def _3(self, world, setup):
        ana = world.people["ana"]
        ana.go("/#/studies")
        ana.sign_in("#/studies")
        ana.go("/#/build")
        expect(ana.page.get_by_role("group").filter(has_text="Sum across nodes")).to_be_visible(timeout=MINUTE)
        expect(ana.page.get_by_role("group").filter(has_text="Fastq Info (GTO)")).to_be_visible()
        ana.shot("03_ana_signed_in")

    def test_4_she_makes_the_study_with_a_copy_of_her_keys_and_invites_bruno(self, world, setup):
        self._4(world, setup)

    @step
    def _4(self, world, setup):
        ana = world.people["ana"]
        name = world.kept["name"] = f"make test with the editor {world.kept['stamp']}"
        ana.go("/#/studies/new")
        expect(ana.role("heading", "New study")).to_be_visible(timeout=MINUTE)
        ana.role("textbox", "Name").fill(name)
        ana.role("textbox", "What it is for").fill("Count the reads of silo-a and silo-b, and add them up, as make test does.")
        ana.page.get_by_label("Ends").fill(f"{datetime.now().year + 1}-06-30")
        ana.role("button", "Next, data").click()
        boxes = ana.page.get_by_role("checkbox")
        expect(boxes.first).to_be_visible(timeout=MINUTE)
        for box in boxes.all():
            box.click()
        ana.role("button", "Next, what may leave").click()
        ana.role("button", "Next, people").click()
        ana.page.get_by_label("Add someone by email").fill(PEOPLE["bruno"][1])
        ana.role("button", "Add", exact=True).click()
        ana.role("button", "Next, sign and send").click()
        ana.role("checkbox", re.compile("I read what I am signing")).click()
        ana.role("button", "Sign and send", exact=True).click()
        keys = ana.role("dialog", "Your keys")
        keys.get_by_label(re.compile("^A password for the copy")).fill(PASSWORD)
        keys.get_by_label("The password again").fill(PASSWORD)
        with ana.page.expect_download(timeout=MINUTE) as copy:
            keys.get_by_role("button", name="Make the keys and save the copy").click()
        world.kept["copy"] = world.folder / "copy_of_ana_keys.age"
        copy.value.save_as(world.kept["copy"])
        keys.get_by_role("button", name="I have the file").click()
        ana.through_login(r"/#/studies/sha256")
        expect(ana.role("heading", "People")).to_be_visible(timeout=MINUTE)
        world.kept["study"] = the_study(ana)
        ana.shot("04_ana_made_the_study")

    def test_5_bruno_opens_the_email_on_his_phone_accepts_and_makes_his_keys(self, world, setup):
        self._5(world, setup)

    @step
    def _5(self, world, setup):
        bruno = world.people["bruno"]
        (text,) = wait("the invitation in the mail", 60, lambda: invitations(PEOPLE["bruno"][1], world.kept["study"]))
        (link,) = re.findall(r"https://\S+/#/invite/\S+", text)
        bruno.page.goto(link)
        # After LS Login the invitation waits at the top of his studies.
        bruno.sign_in("#/studies")
        accept = bruno.role("button", "Accept", exact=True)
        expect(accept).to_be_visible(timeout=MINUTE)
        bruno.tap(accept)
        bruno.tap(bruno.role("dialog", "Your keys").get_by_role("button", name="Make them without a copy"))
        bruno.through_login(r"/#/")
        card = bruno.role("region", re.compile("^You accepted")).filter(has_text=world.kept["name"])
        expect(card).to_contain_text(CODE, timeout=2 * MINUTE)
        (world.kept["bruno_code"],) = CODE.findall(card.inner_text())
        # The cards of earlier runs, made with other keys, say so. This one is of the keys he has.
        expect(card).not_to_contain_text("other keys")
        card.scroll_into_view_if_needed()
        bruno.shot("05_bruno_accepted")

    def test_6_ana_compares_his_key_code_and_both_sign_version_1(self, world, setup):
        self._6(world, setup)

    @step
    def _6(self, world, setup):
        ana, bruno, name = world.people["ana"], world.people["bruno"], world.kept["name"]
        panel = ana.notice(name, re.compile("accepted your invitation$"))
        panel.get_by_role("button", name="Compare their key code").click()
        confirm = panel.get_by_role("button", name="It is the same, confirm")
        expect(confirm).to_be_visible(timeout=MINUTE)
        shown = CODE.findall(panel.inner_text())
        assert shown == [world.kept["bruno_code"]], f"Ana's screen shows {shown}, Bruno's {world.kept['bruno_code']}"
        ana.shot("06a_ana_compares")
        confirm.click()
        expect(confirm).to_be_hidden(timeout=MINUTE)
        ana.page.keyboard.press("Escape")
        ana.notice(name, re.compile("^Sign version 1 of")).get_by_role("link", name="Read and sign it").click()
        ana.role("checkbox", re.compile("I read what I am signing")).click()
        ana.role("button", "Sign version 1 and send it").click()
        ana.through_login(r"/#/studies/sha256")
        expect(ana.page.get_by_text(re.compile("1 of 2 signed"))).to_be_visible(timeout=2 * MINUTE)
        bruno.tap(bruno.notice(name, re.compile("^Sign version 1 of")).get_by_role("link", name="Read and sign it"))
        bruno.tap(bruno.role("checkbox", re.compile("I read what I am signing")))
        bruno.tap(bruno.role("button", "Sign version 1", exact=True))
        bruno.through_login(r"/#/studies/sha256")
        expect(bruno.page.get_by_text(re.compile("2 of 2 signed"))).to_be_visible(timeout=2 * MINUTE)
        bruno.shot("06b_bruno_signed")

    def test_7_the_nodes_approve_the_version_and_the_workflow_she_shares(self, world, setup):
        self._7(world, setup)

    @step
    def _7(self, world, setup):
        ana, name, study = world.people["ana"], world.kept["name"], world.kept["study"]
        for site in setup.sites:
            approve_study(site, {"study_id": study}, name, "ana")
        ana.go("/#/build/run")
        expect(ana.role("heading", "Where it runs")).to_be_visible(timeout=MINUTE)
        expect(ana.role("radio", re.compile("^The study")).first).to_be_visible(timeout=MINUTE)
        find = ana.role("searchbox", "Find a study")
        if find.count():
            find.fill(name)
        place = ana.role("radio", re.compile(f"The study {re.escape(name)}"))
        expect(place).to_be_enabled(timeout=2 * MINUTE)
        place.check()
        ana.role("button", "Share it and ask for approval").click()
        share = ana.role("dialog", re.compile("^Share it with"))
        workflow = world.kept["workflow"] = f"Count reads {world.kept['stamp']}"
        share.get_by_role("textbox", name="Name").fill(workflow)
        share.get_by_role("button", name="Share and ask").click()
        expect(share).to_be_hidden(timeout=MINUTE)
        for site in setup.sites:
            approve_workflow(site, study)
        ana.shot("07_ana_shared")

    def test_a_forged_approval_does_not_count(self, world, setup):
        self._forged(world, setup)

    @step
    def _forged(self, world, setup):
        """The registry says what each node decided, but only the node signs it. A signature
        changed on the way, or an approval the node never signed, shows as not verified."""
        ana, study = world.people["ana"], world.kept["study"]

        def forge(route):
            answer = route.fetch()
            body = answer.json()

            def walk(value):
                if isinstance(value, dict):
                    if value.get("node") == "silo-a" and isinstance(value.get("decisions"), list):
                        for decision in value["decisions"]:
                            decision["signature"] = flip(decision["signature"])
                    if value.get("node") == "silo-b" and isinstance(value.get("decisions"), list):
                        value["state"], value["decisions"] = "approved", []
                    for inner in value.values():
                        walk(inner)
                elif isinstance(value, list):
                    for inner in value:
                        walk(inner)

            walk(body)
            route.fulfill(response=answer, json=body)

        address = f"{STUDIES}/api/v1/studies/{quote(study, safe='')}"
        ana.page.route(lambda url: url.split("?")[0] == address, forge)
        try:
            ana.go(f"/#/studies/{quote(study, safe='')}")
            for site in setup.sites:
                expect(ana.page.get_by_text(f"Not verified. {site.name}'s signature does not match the list of nodes.")).to_be_visible(timeout=MINUTE)
            expect(ana.page.get_by_text(re.compile(r"accepted by 0 of 2 nodes"))).to_be_visible()
            expect(ana.role("link", re.compile(f"^Run {re.escape(world.kept['workflow'])}"))).to_have_count(0)
            ana.shot("07b_ana_forged_approval")
        finally:
            ana.page.unroute_all()

    def test_8_ana_runs_it_and_bruno_without_access_is_refused(self, world, setup):
        self._8(world, setup)

    @step
    def _8(self, world, setup):
        ana, bruno, name, workflow = (world.people["ana"], world.people["bruno"], world.kept["name"],
                                      world.kept["workflow"])
        ana.notice(name, re.compile(f"approved {re.escape(workflow)}")).get_by_role("link", name="Run it").click()
        send = ana.role("button", re.compile("^Send to"))
        expect(send).to_have_text("Send to 2 nodes", timeout=2 * MINUTE)
        expect(send).to_be_enabled()
        world.kept["run"] = ana.send(send)
        ana.through_login(r"/#/studies/[^/]+$")
        bruno.go(f"/#/studies/{quote(world.kept['study'], safe='')}")
        bruno.tap(bruno.role("link", re.compile(f"^Run {re.escape(workflow)}")))
        send = bruno.role("button", re.compile("^Send to"))
        expect(send).to_have_text("Send to 2 nodes", timeout=2 * MINUTE)
        bruno.send(send)
        bruno.through_login(r"/#/studies/[^/]+$")
        boxes = bruno.role("button", re.compile("Refused"))
        expect(boxes).to_have_count(2, timeout=3 * MINUTE)
        for index, site in enumerate(setup.sites):
            bruno.tap(boxes.nth(index))
            said = bruno.page.get_by_text("Your access to this data is not approved yet.")
            expect(said.first).to_be_visible(timeout=MINUTE)
            bruno.shot(f"08_bruno_refused_{site.name}")
            bruno.page.go_back()
            expect(boxes).to_have_count(2, timeout=MINUTE)

    def test_9_nothing_opens_before_the_release_and_the_sum_after(self, world, setup):
        self._9(world, setup)

    @step
    def _9(self, world, setup):
        ana, name, study, run = world.people["ana"], world.kept["name"], world.kept["study"], world.kept["run"]
        results = f"/#/studies/{quote(study, safe='')}/results"
        ana.go(results)
        expect(ana.page.get_by_text(re.compile("^No results yet"))).to_be_visible(timeout=MINUTE)
        expect(ana.role("button", re.compile("Ready$"))).to_have_count(0)
        ana.shot("09a_ana_before_the_release")
        # Away from the results, which count as seen once open, so the notice comes.
        ana.go(f"/#/studies/{quote(study, safe='')}")
        for site in setup.sites:
            wait(f"the run waiting in {site.name}", 300, lambda: site.page().links(
                f"/ui/_/requests?filter=all&selected={run['request_id']}", r"/ui/runs/[^\"/]+"))
            release(site, run["request_id"])
        ana.notice(name, "Results are ready").get_by_role("link", name="See the results").click()
        expect_sum(ana, setup)
        ana.shot("09b_ana_sum")

    def test_10_ana_brings_her_keys_from_the_copy_into_an_empty_browser(self, world, setup):
        self._10(world, setup)

    @step
    def _10(self, world, setup):
        other = world.person("ana elsewhere", "chromium", {"viewport": {"width": 1440, "height": 900}})
        other.go("/#/account")
        other.sign_in("#/")
        other.go("/#/account")
        other.role("button", "Bring my keys from a copy").click()
        with other.page.expect_file_chooser() as chosen:
            other.role("button", "Choose the file").click()
        chosen.value.set_files(world.kept["copy"])
        other.role("textbox", "Its password").fill(PASSWORD)
        other.role("button", "Bring the keys").click()
        other.through_login(r"/#/account")
        expect(other.page.get_by_text(re.compile("Brought from your copy"))).to_be_visible(timeout=MINUTE)
        other.shot("10a_ana_keys_from_the_copy")

    def test_a_result_changed_on_the_way_does_not_open(self, world, setup):
        self._changed(world, setup)

    @step
    def _changed(self, world, setup):
        """In the browser that never opened it, where nothing of it is kept yet."""
        ana, study = world.people["ana elsewhere"], world.kept["study"]

        def change(route):
            answer = route.fetch()
            body = answer.json()
            for partial in body if isinstance(body, list) else body.get("partials", []):
                if partial.get("node") == "silo-a" and partial.get("ciphertext"):
                    partial["ciphertext"] = flip(partial["ciphertext"])
            route.fulfill(response=answer, json=body)

        ana.page.route(re.compile(re.escape(COORDINATOR) + r"/api/v1/.*partials"), change)
        try:
            ana.go(f"/#/studies/{quote(study, safe='')}/results")
            ready = ana.role("button", re.compile("Ready$"))
            changed = ana.page.get_by_text("This result changed on the way. It was not opened.")
            expect(ready.or_(changed).first).to_be_visible(timeout=MINUTE)
            if ready.count():
                ready.first.click()
            expect(changed.first).to_be_visible(timeout=MINUTE)
            ana.shot("10b_ana_changed_byte")
        finally:
            ana.page.unroute_all()

    def test_10b_the_result_opens_there_as_it_left_the_nodes(self, world, setup):
        self._10b(world, setup)

    @step
    def _10b(self, world, setup):
        other = world.people["ana elsewhere"]
        other.page.reload()
        expect_sum(other, setup)
        other.shot("10c_ana_same_sum_elsewhere")

    def test_11_a_node_that_was_away_refuses_a_run_once_the_study_ended(self, world, setup):
        self._11(world, setup)

    @step
    def _11(self, world, setup):
        ana, study, workflow = world.people["ana"], world.kept["study"], world.kept["workflow"]
        away, page = setup.sites[0], f"/#/studies/{quote(study, safe='')}"
        with away.offline():
            ana.go(page)
            ana.role("link", re.compile(f"^Run {re.escape(workflow)}")).click()
            for site in setup.sites[1:]:
                ana.role("checkbox", re.compile(site.name)).uncheck()
            send = ana.role("button", re.compile("^Send to"))
            expect(send).to_have_text(f"Send to {away.name}", timeout=2 * MINUTE)
            ana.send(send)
            ana.through_login(r"/#/studies/[^/]+$")
            ana.go(f"{page}/members")
            ana.role("button", "End the study").click()
            ask = ana.role("group", "End the study")
            ask.get_by_role("radio", name="End it now").click()
            finish = ask.get_by_role("radio", name="Let my run finish")
            if finish.count():
                finish.click()
            ask.get_by_role("button", name="End the study").click()
            expect(ana.role("heading", "The study ended").first).to_be_visible(timeout=MINUTE)
        ana.go(page)
        refused = ana.role("button", re.compile("Refused"))
        deadline = time.monotonic() + 300
        while not refused.count():
            assert time.monotonic() < deadline, f"{away.name} never refused the run: {ana.text()[:1500]}"
            ana.page.reload()
            try:
                expect(refused.first).to_be_visible(timeout=10_000)
            except AssertionError:
                pass
        refused.first.click()
        expect(ana.page.get_by_text("The study has ended.").first).to_be_visible(timeout=MINUTE)
        assert away.name in ana.text() and "Not verified" not in ana.text(), ana.text()[:1500]
        expect(ana.role("link", re.compile("^Run "))).to_have_count(0)
        ana.shot("11_ana_the_study_ended")

    def test_no_token_is_written_in_the_browser(self, world, setup):
        self._tokens(world, setup)

    @step
    def _tokens(self, world, setup):
        """The ID token of a login lives in sessionStorage and nowhere else, and that it is found
        there proves the search works. The one that ties a person's keys to them stays with the keys
        and goes in the documents of the study, for the nodes to check. No access token or refresh
        token anywhere."""
        kinds = {kind for _, kind, _ in world.tokens}
        assert {"access_token", "id_token"} <= kinds, f"LS Login gave {sorted(kinds)}"
        logins = {token for _, kind, token in world.tokens if kind == "id_token" and not ties_keys(token)}
        found, wrong = set(), []
        for who, kind, token in world.tokens:
            if kind == "id_token" and token not in logins:
                continue
            for person, where, text in world.written:
                if person == who and token in text:
                    if token in logins and where == "sessionStorage":
                        found.add(who)
                    else:
                        # Where, and what was written before it, never the token itself.
                        wrong.append(f"{who}: {kind} in {where}, after {text.split(token)[0][-60:]}")
        assert not wrong, wrong
        assert found == {who for who, _, token in world.tokens if token in logins}, f"the ID token was found in sessionStorage only for {sorted(found)}"

    def test_every_request_is_one_the_csp_allows(self, world, setup):
        self._csp(world, setup)

    @step
    def _csp(self, world, setup):
        import requests

        policy = requests.get(EDITOR + "/", timeout=30).headers["Content-Security-Policy"]
        directives = {}
        for part in policy.split(";"):
            words = part.split()
            if words:
                directives[words[0]] = words[1:]
        editor = urlsplit(EDITOR)._replace(path="", query="", fragment="").geturl()
        outside, checked = [], set()
        for who, frame, request in world.requests:
            if not frame.startswith(EDITOR) or request.is_navigation_request():
                continue
            checked.add(who.split()[0])
            # A kind the browser does not name, like a worker's script or a blob, may answer to any
            # directive that fetches. What the browser blocked shows in the console, checked below.
            kinds = [DIRECTIVE[request.resource_type]] if request.resource_type in DIRECTIVE else FETCHING
            allowed = [word for kind in kinds for word in directives.get(kind, directives["default-src"])]
            address = urlsplit(request.url)
            origin = f"{address.scheme}://{address.netloc}"
            if not (f"{address.scheme}:" in allowed or origin in allowed
                    or ("'self'" in allowed and origin == editor)):
                outside.append(f"{who} {request.resource_type} {request.url[:120]}")
        assert checked == {"ana", "bruno"}, f"only the requests of {sorted(checked)} were checked"
        assert not outside, outside
        said = [line for line in world.console if "Content Security Policy" in line or "Content-Security-Policy" in line]
        assert not said, said

    def test_no_request_came_through_the_connection_of_another_name(self, world, setup):
        """What Safari does when one certificate covers several names, and Caddy answers 421."""
        said = [line for line in world.console if re.search(r"(?:code|status)(?: of)?:? 421", line)]
        assert not said, said

    def test_no_page_threw_an_error_nobody_caught(self, world, setup):
        assert not world.errors, world.errors
