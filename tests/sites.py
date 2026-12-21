"""The nodes the test uses, as their data managers do: through each node's own page, behind
its own login. Nothing here reaches into an agent, except to stop it and start it
again, and to renew its certificate, as its operator does."""

import html
import json
import re
import subprocess
import time
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent


def compose(unit, *arguments):
    done = subprocess.run(["scripts/compose.sh", unit, *arguments], cwd=ROOT, text=True,
                          capture_output=True)
    assert done.returncode == 0, f"{unit}: {' '.join(arguments)}: {done.stderr or done.stdout}"
    return done.stdout


class _Buttons(HTMLParser):
    """The page's enabled buttons, by what they say, and the names of its checkboxes."""

    def __init__(self, text):
        super().__init__()
        self.buttons, self.boxes, self._open = {}, [], None
        self.feed(text)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == "button" and "disabled" not in attributes and attributes.get("hx-post"):
            self._open = (attributes["hx-post"], [])
        if tag == "input" and attributes.get("type") == "checkbox" and attributes.get("name"):
            self.boxes.append(attributes["name"])

    def handle_data(self, data):
        if self._open:
            self._open[1].append(data)

    def handle_endtag(self, tag):
        if tag == "button" and self._open:
            self.buttons["".join(self._open[1]).strip()] = self._open[0]
            self._open = None


class Page:
    """A node's page in its data manager's browser, logged in at the node's own door."""

    def __init__(self, url, person):
        # Again after a 500, for the reason scripts/login.py gives.
        for _ in range(3):
            self.url, self.http = url, requests.Session()
            # The door sends the browser to LS Login, which asks who it is: username_hint picks.
            login = self.http.get(f"{url}/ui/inbox", allow_redirects=False, timeout=30)
            assert login.is_redirect, f"{url} let someone in with no login"
            page = self.http.get(f"{login.headers['Location']}&username_hint={person}", timeout=30)
            if page.status_code < 500:
                break
            time.sleep(1)
        assert page.ok and page.url.startswith(url), f"{person} at {url}: {page.status_code}"

    def get(self, path):
        answer = self.http.get(self.url + path, timeout=30)
        answer.raise_for_status()
        return answer.text

    def links(self, path, pattern):
        return sorted(set(re.findall(rf'href="({pattern})"', self.get(path))))

    def can(self, path, button):
        """Whether the page offers a button whose text starts with `button`."""
        return any(text.startswith(button) for text in _Buttons(self.get(path)).buttons)

    def click(self, path, button):
        """Ticks what the page asks to confirm, and clicks."""
        text = self.get(path)
        page = _Buttons(text)
        target = next((post for label, post in page.buttons.items() if label.startswith(button)),
                      None)
        assert target, f"{self.url}{path} has no '{button}': {sorted(page.buttons)}"
        token = re.search(r'name="csrf-token" content="([^"]+)"', text)[1]
        answer = self.http.post(
            self.url + target, data=dict.fromkeys(page.boxes, "on"), timeout=30,
            headers={"X-CSRF-Token": token, "HX-Request": "true", "Origin": self.url})
        said = html.unescape(re.sub(r"<[^>]+>|\s+", " ", answer.text)).strip()
        assert answer.status_code == 200, f"{button} at {self.url}{path}: {answer.status_code} {said}"


class Silo:
    """A silo of `make up`. A TRE connected by `make tre` brings a class with the same
    methods, in biochef/site.py of its folder."""

    def __init__(self, name, settings):
        self.name = name
        self.page_url = settings[f"{name.upper().replace('-', '_')}_DOOR_URL"]
        values = dict(line.split("=", 1) for line in
                      (ROOT / "env" / f"{name}.env").read_text().splitlines() if "=" in line)
        self.data_manager, self.tools_from = values["DATA_MANAGER"], values["TOOLS_FROM"]
        reads = ROOT / "infra" / "docker" / "silos" / name / "data" / "reads" / "reads.fastq"
        self.reads = len(reads.read_text().splitlines()) // 4

    def page(self):
        return Page(self.page_url, self.data_manager)

    def forget_tools(self):
        """So that the run gets its tool from where this node gets its tools, every time."""
        compose(self.name, "exec", "-T", "agent", "sh", "-c", 'rm -rf "$BIOCHEF_TOOL_CACHE"/*')

    def grant_access(self, person, study):
        """The data access committee's decision. Here LS Login signs the visas itself, and the
        data manager confirms on the page that the committee approved."""

    def certificate(self):
        """What the site list has to know it by."""
        return json.loads(compose(self.name, "exec", "-T", "agent",
                                  "python", "-m", "node.keys", "export"))["certificate"]

    def started(self):
        """When its agent's process started."""
        return compose(self.name, "exec", "-T", "agent", "cut", "-d ", "-f22", "/proc/1/stat")

    def renew_certificate(self):
        """The next certificate, on the site list with everyone else as they are."""
        compose(self.name, "exec", "-T", "agent", "sh", "-c",
                "python -m node.keys renew > /data/node.json.new && mv /data/node.json.new /data/node.json")
        subprocess.run(["scripts/sitelist.sh"], cwd=ROOT, check=True, capture_output=True, text=True)
        return json.loads(compose(self.name, "exec", "-T", "agent",
                                  "cat", "/data/node.json"))["certificate"]

    @contextmanager
    def offline(self):
        compose(self.name, "stop", "agent")
        try:
            yield
        finally:
            compose(self.name, "up", "--detach", "--wait", "--no-recreate", "agent")
