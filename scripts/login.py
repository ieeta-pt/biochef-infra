"""Logs a person in at the mock LS Login, as the editor does it: a public client with PKCE.

The mock has no passwords. It shows a list of people, and skips it when the request
names one (`username_hint`). Only the standard library, so it runs in any container.
"""

import base64
import hashlib
import http.cookiejar
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

SCOPE = "openid profile email ga4gh_passport_v1"


class _Stop(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _base64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def login_nonce():
    """The nonce of the editor's login, which the coordinator asks for."""
    return "biochef.login." + _base64url(secrets.token_bytes(32))


def tokens(person, nonce=None, scope=SCOPE, issuer=None):
    """The person's ID and access tokens. `person` is the sub: ana@example.org.

    Once an hour the mock clears old logins, and answers 500 to one made in the same
    instant. It keeps nothing of that login, so the person logs in again.
    """
    for attempt in range(3):
        try:
            return _login(person, nonce, scope, issuer)
        except urllib.error.HTTPError as failed:
            if failed.code < 500 or attempt == 2:
                raise RuntimeError(f"LS Login answered {failed.code} to {person}") from None
            time.sleep(1)


def _login(person, nonce, scope, issuer):
    issuer = issuer or os.environ["LS_LOGIN_ISSUER"]
    client = os.environ["BIOCHEF_EDITOR_CLIENT_ID"]
    redirect = os.environ["EDITOR_URL"] + "/"
    browser = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), _Stop)
    verifier = secrets.token_urlsafe(48)
    url = issuer + "authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client, "redirect_uri": redirect, "scope": scope,
        "state": secrets.token_urlsafe(8), "nonce": nonce or login_nonce(), "username_hint": person,
        "code_challenge": _base64url(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256"})
    for _ in range(10):
        try:
            answer = browser.open(url, timeout=20)
            raise RuntimeError(f"LS Login answered {answer.status} instead of sending {person} back")
        except urllib.error.HTTPError as moved:
            if moved.code not in (301, 302, 303):
                raise
            url = urllib.parse.urljoin(url, moved.headers["Location"])
        if url.startswith(redirect + "?"):
            break
    answer = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    if "code" not in answer:
        raise RuntimeError(f"LS Login gave {person} no code: {answer}")
    form = urllib.parse.urlencode({
        "grant_type": "authorization_code", "code": answer["code"], "redirect_uri": redirect,
        "client_id": client, "code_verifier": verifier}).encode()
    with urllib.request.urlopen(issuer + "token", data=form, timeout=20) as response:
        return json.load(response)
