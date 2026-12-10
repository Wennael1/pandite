"""Vérifications IA hors ligne, avec des données et des clés inventées."""

import asyncio
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import ai, sessions, store

KEY = "cle-factice-tests"
ROOT = Path(__file__).resolve().parents[1]
CONTENT = json.dumps({
    "resultats": [{"identifiant": "R1", "plateforme": "Plateforme fictive", "pseudo": "invente",
                   "niveau": "Possible", "sources": ["source-fictive"], "extraits": []}],
    "resultats_non_inclus": 0,
}, ensure_ascii=False)


@pytest.mark.parametrize("provider, url, token_field, key_header, response", [
    ("anthropic", "https://api.anthropic.com/v1/messages", "max_tokens", "x-api-key",
     {"content": [{"type": "thinking"}, {"type": "text", "text": "OK"}]}),
    ("openai", "https://api.openai.com/v1/chat/completions", "max_completion_tokens", "authorization",
     {"choices": [{"message": {"content": "OK"}}]}),
    ("mistral", "https://api.mistral.ai/v1/chat/completions", "max_tokens", "authorization",
     {"choices": [{"message": {"content": [{"type": "text", "text": "OK"}]}}]}),
    ("compatible", "http://127.0.0.1:3107/v1/chat/completions", "max_tokens", "authorization",
     {"choices": [{"message": {"content": "OK"}}]}),
])
def test_provider_formats(provider, url, token_field, key_header, response):
    model = "claude-sonnet-5-5" if provider == "anthropic" else "modele-factice"
    config = ai.Configuration(provider=provider, model=model, api_key=KEY,
                              base_url="http://127.0.0.1:3107/v1")

    def provider_reply(request):
        assert request.method == "POST"
        assert str(request.url) == url
        assert request.headers[key_header] == (KEY if provider == "anthropic" else f"Bearer {KEY}")
        body = json.loads(request.content)
        assert body["model"] == model
        assert body[token_field] > 0
        assert body["messages"][-1] == {"role": "user", "content": CONTENT}
        if provider == "anthropic":
            assert request.headers["anthropic-version"] == "2026-10-21"
            assert body["system"] == ai.PROMPTS["enquete"]
            assert body["thinking"] == {"type": "between_tools"}
        else:
            assert body["messages"][0] == {"role": "system", "content": ai.PROMPTS["enquete"]}
        if provider == "openai":
            assert body["store"] is False
        return httpx.Response(200, json=response)

    assert asyncio.run(ai.complete(config, "enquete", CONTENT, transport=httpx.MockTransport(provider_reply))) == "OK"


@pytest.mark.parametrize("status, mapped, message", [(401, 502, "clé"), (429, 429, "quota"), (307, 502, "joindre")])
def test_provider_errors_and_no_redirect(status, mapped, message):
    config = ai.Configuration(provider="compatible", model="factice", base_url="http://127.0.0.1:3107/v1")

    def provider_reply(request):
        assert request.url.host == "127.0.0.1"
        assert "authorization" not in request.headers
        return httpx.Response(status, headers={"Location": "http://ailleurs.invalid"}, text=KEY)

    with pytest.raises(ai.AIError, match=message) as error:
        asyncio.run(ai.complete(config, "test", ai.TEST_TEXT, transport=httpx.MockTransport(provider_reply)))
    assert error.value.status == mapped
    assert KEY not in str(error.value)


def test_provider_timeout():
    config = ai.Configuration(provider="compatible", model="factice", base_url="http://127.0.0.1:3107/v1")

    def provider_reply(request):
        raise httpx.ReadTimeout("Détail du fournisseur", request=request)

    with pytest.raises(ai.AIError, match="délai") as error:
        asyncio.run(ai.complete(config, "test", ai.TEST_TEXT, transport=httpx.MockTransport(provider_reply)))
    assert error.value.status == 504


@pytest.mark.parametrize("url", ["file:///tmp/fiction", "http://factice:99999", "http://key@127.0.0.1/v1",
                                 "http://factice/v1?key=x", "https://factice/v1#x"])
def test_compatible_rejects_unsuitable_urls(url):
    with pytest.raises(ai.AIError):
        ai.compatible_base_url(url)


def test_compatible_allows_lan():
    assert ai.compatible_base_url("http://192.168.10.11:11434/v1/") == "http://192.168.10.11:11434/v1"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "DATA_DIR", tmp_path / "session-test")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "test.db")
    from app.main import app

    with TestClient(app) as visitor:
        yield visitor


def test_session_configuration_consent_and_audit(client, monkeypatch):
    calls = []

    async def complete(config, action, content):
        calls.append((config, action, content))
        if action == "test":
            raise ai.AIError(429, "Quota atteint.")
        return '{"synthese":"Résultat R1 à vérifier.","pivots":[],"dorks":[]}'

    monkeypatch.setattr(ai, "complete", complete)
    config = {"provider": "compatible", "model": "modele-factice", "base_url": "http://127.0.0.1:3107/v1",
              "api_key": KEY}
    for method, route in [("GET", "config"), ("PUT", "config"), ("DELETE", "config"), ("GET", "audit"),
                          ("POST", "test"), ("POST", "analyze")]:
        assert client.request(method, f"/api/ai/{route}").status_code == 403
    client.post("/api/terms")
    response = client.put("/api/ai/config", json=config)
    assert response.status_code == 200 and KEY not in response.text
    assert response.json()["key_set"]
    sid = client.cookies[sessions.COOKIE]
    session = sessions.Session(sid)
    storage = (session.dir / "ai.json").read_bytes()
    assert storage.startswith(sessions.ENCRYPTED) and KEY.encode() not in storage
    assert session.ai_configuration()["api_key"] == KEY
    assert KEY not in client.get("/api/ai/config").text
    malformed = client.put("/api/ai/config", json={**config, "api_key": {"value": KEY}})
    assert malformed.status_code == 422 and KEY not in malformed.text
    assert client.get("/api/ai/audit").json() == []
    revision = response.json()["configuration"]["revision"]
    body = {"revision": revision, "action": "enquete", "content": CONTENT, "redacted": True}
    for confirmed in (False, 1, "true", None):
        assert client.post("/api/ai/analyze", json={**body, "confirmed": confirmed}).status_code == 422
    assert client.post("/api/ai/analyze", json=body).status_code == 422
    for invalid in ("x" * (ai.MAX_CONTENT + 1), '{"page_entière":"contenu fictif"}'):
        assert client.post("/api/ai/analyze", json={**body, "confirmed": True, "content": invalid}).status_code == 422
    assert client.post("/api/ai/test", json={"revision": "perimee", "confirmed": True}).status_code == 409
    assert not calls

    result = client.post("/api/ai/analyze", json={**body, "confirmed": True})
    assert result.status_code == 200
    assert result.json()["synthese"] == "Résultat R1 à vérifier."
    assert calls[-1][1:] == ("enquete", CONTENT)
    audit = client.get("/api/ai/audit").json()
    sent = ai.PROMPTS["enquete"] + "\n\n" + CONTENT
    assert audit == [{"at": audit[0]["at"], "provider": "compatible", "model": "modele-factice",
                      "characters": len(sent), "sha256": hashlib.sha256(sent.encode()).hexdigest(), "redacted": True}]
    assert audit[0]["at"].endswith("Z")

    assert client.post("/api/ai/test", json={"revision": revision, "confirmed": True}).status_code == 429
    assert calls[-1][1:] == ("test", ai.TEST_TEXT)
    assert len(client.get("/api/ai/audit").json()) == 2

    updated = client.put("/api/ai/config", json={**config, "api_key": "", "base_url": "http://127.0.0.1:3108/v1"})
    assert updated.status_code == 200 and not updated.json()["key_set"]
    assert client.post("/api/ai/test", json={"revision": revision, "confirmed": True}).status_code == 409
    client.cookies.clear()
    client.post("/api/terms")
    assert client.get("/api/ai/config").json()["configuration"] is None
    assert client.get("/api/ai/audit").json() == []
    client.cookies.set(sessions.COOKIE, sid)
    assert client.delete("/api/ai/config").status_code == 204
    assert session.ai_configuration() is None
    assert client.delete("/api/me").status_code == 204
    assert asyncio.run(store.ai_audit_list(sid)) == []


def test_browser_preview_uses_export_redaction():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js indisponible")
    script = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const nodes = {};
const make = () => ({
  events: {}, textContent: "", checked: false,
  addEventListener(name, callback) { this.events[name] = callback; },
  setAttribute() {}, remove() {},
  showModal() { opened(); },
  close() { this.events.close(); },
});
let opened;
const opening = new Promise((resolve) => { opened = resolve; });
const sends = [];
const doc = {
  getElementById(id) { return nodes[id] ?? null; },
  createElement() {
    const dialog = make();
    Object.defineProperty(dialog, "innerHTML", {
      set() {
        for (const id of ["destination", "redaction-option", "redacted", "preview-note", "confirmed",
          "send", "cancel", "dialog-status", "system", "content"]) nodes["ai-" + id] = make();
        nodes["ai-redacted"].checked = true;
      },
    });
    return dialog;
  },
  body: { append() {} },
};
const context = vm.createContext({ document: doc, URL, fetch: async (url, options) => {
  if (options.method === "GET") return { ok: true, json: async () => ({
    configuration: { provider: "compatible", model: "factice", revision: "revision-factice" },
    prompts: { enquete: "Instruction" }, max_content: 16000,
  }) };
  sends.push(JSON.parse(options.body));
  return { ok: true, json: async () => ({ synthese: "Suggestion" }) };
} });
for (const filename of ["redaction", "ai"]) {
  vm.runInContext(fs.readFileSync("app/static/js/" + filename + ".js", "utf8"), context);
}
const assistant = vm.runInContext("panditeAI", context);
const entries = [{ level: "Probable", query: { type: "name", value: "Zafigue Fictivon" }, result: {
  platform: "Plateforme fictive", module: "module-factice", url: "https://exemple.invalid/image.png",
  data: { username: "factice", bio: "Zafigue Fictivon — alias@exemple.invalid" },
} }];
(async () => {
  const operation = assistant.run(make(), make(), "enquete", entries);
  await opening;
  assert.equal(nodes["ai-send"].disabled, true);
  await nodes["ai-send"].events.click();
  assert.equal(sends.length, 0);
  assert.match(nodes["ai-content"].textContent, /\[Nom masqué\]/);
  assert.doesNotMatch(nodes["ai-content"].textContent, /alias@exemple|image\.png|Fictivon/);
  nodes["ai-redacted"].checked = false;
  nodes["ai-redacted"].events.change();
  assert.match(nodes["ai-content"].textContent, /alias@exemple/);
  nodes["ai-confirmed"].checked = true;
  nodes["ai-confirmed"].events.change();
  nodes["ai-redacted"].checked = true;
  nodes["ai-redacted"].events.change();
  assert.equal(nodes["ai-confirmed"].checked, false);
  assert.equal(sends.length, 0);
  nodes["ai-confirmed"].checked = true;
  nodes["ai-confirmed"].events.change();
  const preview = nodes["ai-content"].textContent;
  await nodes["ai-send"].events.click();
  assert.equal((await operation).synthese, "Suggestion");
  assert.deepEqual(sends, [{ revision: "revision-factice", confirmed: true, action: "enquete",
    content: preview, redacted: true }]);
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run([node, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
