import httpx
import pytest

from app.services.youtube_api import YouTubeAPIClient, YouTubeAPIError


@pytest.mark.asyncio
async def test_fetch_videos():
    def handler(request):
        assert request.url.path.endswith("/videos")
        assert "maxResults" not in request.url.params
        return httpx.Response(
            200, json={"items": [{"id": "dQw4w9WgXcQ"}]}
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as http:
        client = YouTubeAPIClient(api_key="test-key", http_client=http)
        result = await client.fetch_videos(["dQw4w9WgXcQ"])

        assert len(result.items) == 1
        assert result.missing_ids == []


@pytest.mark.asyncio
async def test_missing_video():
    def handler(request):
        return httpx.Response(200, json={"items": []})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as http:
        client = YouTubeAPIClient(api_key="test-key", http_client=http)
        result = await client.fetch_videos(["dQw4w9WgXcQ"])

        assert result.items == []
        assert result.missing_ids == ["dQw4w9WgXcQ"]


@pytest.mark.asyncio
async def test_batching():
    calls = []
    ids = [f"v{i:010d}" for i in range(51)]

    def handler(request):
        batch = request.url.params["id"].split(",")
        calls.append(batch)
        return httpx.Response(
            200, json={"items": [{"id": item} for item in batch]}
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as http:
        client = YouTubeAPIClient(api_key="test-key", http_client=http)
        result = await client.fetch_videos(ids)

        assert len(result.items) == 51
        assert result.missing_ids == []
        assert [len(batch) for batch in calls] == [50, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "body", "retryable"),
    [
        (502, "<html>Bad Gateway</html>", True),
        (503, "[]", True),
        (429, "slow down", True),
        (200, "<html>", False),
        (404, "<html>Not found</html>", False),
    ],
)
async def test_outages_without_proper_json_are_retried(
    status, body, retryable
):
    def handler(request):
        return httpx.Response(status, text=body)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as http:
        client = YouTubeAPIClient(api_key="test-key", http_client=http)

        with pytest.raises(YouTubeAPIError) as error:
            await client.fetch_videos(["dQw4w9WgXcQ"])

        assert error.value.retryable is retryable


@pytest.mark.asyncio
async def test_quota_exceeded():
    def handler(request):
        return httpx.Response(
            403,
            json={
                "error": {
                    "message": "Quota exceeded",
                    "errors": [{"reason": "quotaExceeded"}],
                }
            },
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as http:
        client = YouTubeAPIClient(api_key="test-key", http_client=http)

        with pytest.raises(YouTubeAPIError) as error:
            await client.fetch_videos(["dQw4w9WgXcQ"])

        assert error.value.quota_exhausted
