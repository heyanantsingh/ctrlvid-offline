import asyncio
import json
import stat
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio

from app.api.v1.setup import get_http
from app.core import config
from app.core.config import Settings, settings
from app.main import app
from app.services import api_keys
from app.services.transcript_jobs import pause_all
from app.workers import channel_worker, transcript_worker
from test_api import ME, api, auth_headers, log_in, user  # noqa: F401
from test_transcript_jobs import add_job, jobs, videos  # noqa: F401


SETUP = "/api/v1/setup"
ACCOUNT = f"{SETUP}/account"
KEYS = f"{SETUP}/keys"
NEW = {"email": " Me@Example.com ", "password": "long enough"}

pytestmark = pytest.mark.asyncio


class Services:
    """Stands in for YouTube, Google and Groq, and notes what they're sent."""

    def __init__(self):
        self.reply = httpx.Response(200, json={"items": []})
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture
def services(api):  # noqa: F811
    services = Services()
    http = httpx.AsyncClient(transport=httpx.MockTransport(services))
    app.dependency_overrides[get_http] = lambda: http
    return services


@pytest.fixture(autouse=True)
def keys_file(tmp_path, monkeypatch):
    """A place of its own for keys, and an .env that only has one."""
    path = tmp_path / "data" / "keys.json"
    monkeypatch.setattr(config, "KEYS_FILE", path)
    monkeypatch.setenv("YOUTUBE_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("AI_API_KEY", "from-env-file")

    # Put back afterwards, as saving a key changes the shared settings.
    for field in api_keys.FIELDS.values():
        monkeypatch.setattr(settings, field, getattr(Settings(), field))
    return path


async def states(api, headers):  # noqa: F811
    body = (await api.get(KEYS, headers=headers)).json()
    return {
        key["name"]: (key["is_set"], key["is_saved"]) for key in body["keys"]
    }


def refused(status, reason, message="No."):
    return httpx.Response(
        status,
        json={"error": {"message": message, "errors": [{"reason": reason}]}},
    )


async def test_first_account(api, session):  # noqa: F811
    assert (await api.get(SETUP)).json() == {"has_account": False}

    created = await api.post(ACCOUNT, json=NEW)

    assert created.status_code == 201
    token = created.json()["access_token"]
    me = await api.get(ME, headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == "me@example.com"
    assert (await log_in(api, "me@example.com", "long enough")).is_success
    assert (await api.get(SETUP)).json() == {"has_account": True}


async def test_only_the_first_account(api, user):  # noqa: F811
    refused = await api.post(ACCOUNT, json=NEW)

    assert refused.status_code == 409
    assert (await log_in(api, "me@example.com", "long enough")).status_code == 401


@pytest.mark.parametrize(
    "change",
    [
        {"password": "short"},
        {"email": "nobody"},
        {"email": "a b@example.com"},
        {"email": "a\x00@example.com"},
        {"email": "a" * 320 + "@example.com"},
    ],
)
async def test_bad_first_accounts(api, change):  # noqa: F811
    assert (await api.post(ACCOUNT, json=NEW | change)).status_code == 422
    assert (await api.get(SETUP)).json() == {"has_account": False}


async def test_keys_need_a_login(api, services):  # noqa: F811
    assert (await api.get(KEYS)).status_code == 401
    added = await api.put(f"{KEYS}/gemini", json={"key": "a-new-key"})
    assert added.status_code == 401
    assert (await api.delete(f"{KEYS}/gemini")).status_code == 401
    assert services.requests == []


async def test_adding_and_removing_a_key(api, user, services, keys_file):  # noqa: F811
    headers = await auth_headers(api)
    assert await states(api, headers) == {
        "youtube": (False, False),
        "gemini": (False, False),
        "ai": (True, False),
    }

    for name in ("youtube", "gemini", "ai"):
        added = await api.put(
            f"{KEYS}/{name}", json={"key": f" new-{name}-key\n"}, headers=headers
        )
        assert added.status_code == 204

    assert set((await states(api, headers)).values()) == {(True, True)}
    assert settings.youtube_api_key == "new-youtube-key"
    # It goes before the one in .env, also after a restart.
    assert settings.ai_api_key == Settings().ai_api_key == "new-ai-key"
    assert "new-" not in (await api.get(KEYS, headers=headers)).text
    assert stat.S_IMODE(keys_file.stat().st_mode) == 0o600
    assert stat.S_IMODE(keys_file.parent.stat().st_mode) == 0o700
    assert [p.name for p in keys_file.parent.iterdir()] == ["keys.json"]

    for name in ("youtube", "ai"):
        gone = await api.delete(f"{KEYS}/{name}", headers=headers)
        assert gone.status_code == 204

    assert await states(api, headers) == {
        "youtube": (False, False),
        "gemini": (True, True),
        "ai": (True, False),
    }
    assert settings.ai_api_key == "from-env-file"
    assert json.loads(keys_file.read_text()) == {
        "gemini_api_key": "new-gemini-key"
    }


async def test_keys_are_only_sent_in_headers_to_their_service(
    api, user, services, monkeypatch  # noqa: F811
):
    monkeypatch.setattr(settings, "ai_base_url", "https://ai.test/v1/")
    headers = await auth_headers(api)

    for name in ("youtube", "gemini", "ai"):
        await api.put(
            f"{KEYS}/{name}", json={"key": "secret-key"}, headers=headers
        )

    assert [request.url.host for request in services.requests] == [
        "www.googleapis.com",
        "generativelanguage.googleapis.com",
        "ai.test",
    ]
    assert not any("secret" in str(r.url) for r in services.requests)
    assert services.requests[2].url.path == "/v1/models"


@pytest.mark.parametrize(
    ("name", "reply", "message"),
    [
        (
            "youtube",
            refused(400, "badRequest", "API key not valid. Please pass"),
            "YouTube didn't accept this key",
        ),
        ("youtube", refused(403, "accessNotConfigured"), "Do step 2"),
        ("youtube", refused(403, "forbidden"), "isn't allowed"),
        ("youtube", refused(503, "backendError"), "Couldn't reach YouTube"),
        ("youtube", httpx.ConnectError("off"), "Couldn't reach YouTube"),
        ("gemini", httpx.Response(400), "Google didn't accept"),
        ("gemini", httpx.Response(500), "Couldn't reach Google"),
        ("gemini", httpx.ConnectError("off"), "Couldn't reach Google"),
        ("ai", httpx.Response(401), "Groq didn't accept"),
    ],
)
async def test_keys_that_do_not_work_are_not_saved(
    api, user, services, keys_file, name, reply, message  # noqa: F811
):
    services.reply = reply

    response = await api.put(
        f"{KEYS}/{name}",
        json={"key": "wrong-key"},
        headers=await auth_headers(api),
    )

    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert "wrong-key" not in response.text
    assert not keys_file.exists()


@pytest.mark.parametrize(
    ("name", "reply"),
    [
        ("youtube", refused(403, "quotaExceeded")),
        ("gemini", httpx.Response(429)),
        ("ai", httpx.Response(404)),
    ],
)
async def test_good_keys_are_saved_whatever_else_is_wrong(
    api, user, services, name, reply  # noqa: F811
):
    services.reply = reply
    headers = await auth_headers(api)

    await api.put(f"{KEYS}/{name}", json={"key": "good-key"}, headers=headers)

    assert (await states(api, headers))[name] == (True, True)


@pytest.mark.parametrize(
    "key", ["", "short", "two words", "new\nline-key", "kéy-with-é", "a" * 501]
)
async def test_what_cannot_be_a_key(api, user, services, key):  # noqa: F811
    response = await api.put(
        f"{KEYS}/gemini", json={"key": key}, headers=await auth_headers(api)
    )
    assert response.status_code == 422
    assert services.requests == []


async def test_unknown_keys(api, user, services):  # noqa: F811
    response = await api.put(
        f"{KEYS}/secret_key",
        json={"key": "a-new-key"},
        headers=await auth_headers(api),
    )
    assert response.status_code == 422


async def test_a_new_key_ends_the_wait(
    api, session, user, videos, services  # noqa: F811
):
    await add_job(session, user, videos["short"])
    later = datetime.now(UTC) + timedelta(hours=5)
    await pause_all(session, later, "The limit is used up.")
    await session.commit()

    await api.put(
        f"{KEYS}/gemini",
        json={"key": "a-new-key"},
        headers=await auth_headers(api),
    )

    [job] = await jobs(session)
    assert (job.resume_at, job.last_error) == (None, None)


async def test_workers_start_and_stop_with_their_keys(sessions, monkeypatch):
    """No restart is needed after adding, changing or removing a key."""
    used = []

    async def note(sessions, client):
        used.append(getattr(client, "api_key", None) or client._api_key)
        return False

    async def nothing(sessions):
        pass

    monkeypatch.setattr(channel_worker, "schedule_checks", nothing)
    monkeypatch.setattr(channel_worker, "run_next_job", note)
    monkeypatch.setattr(transcript_worker, "transcribe_next_part", note)

    for module, run, field in (
        (channel_worker, channel_worker.run_worker, "youtube_api_key"),
        (
            transcript_worker,
            transcript_worker.run_transcript_worker,
            "gemini_api_key",
        ),
    ):
        used.clear()
        monkeypatch.setattr(module, "POLL_SECONDS", 0.001)
        worker = asyncio.create_task(run(sessions))

        try:
            for key in (None, "first", "second", None, "third"):
                monkeypatch.setattr(settings, field, key)
                await asyncio.sleep(0.05)
                seen = len(used)
                await asyncio.sleep(0.05)
                assert set(used[seen:]) == ({key} if key else set())
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)


async def test_the_login_key_is_made_once(tmp_path, monkeypatch):
    path = tmp_path / "new" / "secret_key"
    monkeypatch.setattr(config, "SECRET_KEY_FILE", path)
    monkeypatch.setenv("SECRET_KEY", "")

    first = Settings().secret_key

    assert len(first) == 64 and Settings().secret_key == first
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    monkeypatch.setenv("SECRET_KEY", "mine" * 8)
    assert Settings().secret_key == "mine" * 8


async def test_starting_twice_at_once_makes_one_login_key(
    tmp_path, monkeypatch
):
    path = tmp_path / "new" / "secret_key"
    monkeypatch.setattr(config, "SECRET_KEY_FILE", path)

    keys = await asyncio.gather(
        *(asyncio.to_thread(config._saved_secret_key) for _ in range(20))
    )

    assert len(set(keys)) == 1 and len(keys[0]) == 64
    assert [file.name for file in path.parent.iterdir()] == ["secret_key"]
