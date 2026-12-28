import httpx


VIDEO_A = "aaaaaaaaaaa"
VIDEO_B = "bbbbbbbbbbb"
CHANNEL = "UC" + "x" * 22


class FakeYouTube:
    """Answers the YouTube API from in-memory dictionaries."""

    def __init__(self):
        self.videos = {}
        self.channels = {}
        self.uploads = []
        self.failing = None
        self.quota_exceeded = False
        self.requests = []
        self.add_channel(CHANNEL)
        self.add_video(VIDEO_A)
        self.add_video(VIDEO_B)

    def add_channel(self, channel_id):
        self.channels[channel_id] = {
            "id": channel_id,
            "snippet": {
                "title": "A channel",
                "customUrl": "@achannel",
                "description": "About it",
                "publishedAt": "2020-01-01T00:00:00Z",
            },
            "contentDetails": {
                "relatedPlaylists": {"uploads": "UU" + channel_id[2:]}
            },
            "statistics": {"subscriberCount": "1200"},
        }

    def add_video(self, video_id, channel_id=CHANNEL, title="A video"):
        self.videos[video_id] = {
            "id": video_id,
            "snippet": {
                "title": title,
                "channelId": channel_id,
                "publishedAt": "2024-05-01T10:30:00Z",
                "thumbnails": {
                    "default": {"url": "small.jpg"},
                    "high": {"url": "large.jpg"},
                },
            },
            "contentDetails": {"duration": "PT1H2M3S"},
            "statistics": {"viewCount": "5000000000"},
        }

    def add_uploads(self, count, published="2024-05-01T10:30:00Z"):
        """Give CHANNEL this many uploads, listed newest first."""
        for number in range(count):
            video_id = f"u{number:010d}"
            self.add_video(video_id)
            self.uploads.append((video_id, published))

    def __call__(self, request):
        resource = request.url.path.rsplit("/", 1)[-1]
        params = request.url.params
        self.requests.append((resource, dict(params)))

        if self.quota_exceeded:
            return self._error(403, "quotaExceeded")
        if resource == self.failing:
            return self._error(500, "backendError")
        if resource == "playlistItems":
            return self._uploads_page(params)

        if resource == "search":
            # One that's gone by the time it's looked up, and one twice.
            ids = ["UC" + "g" * 22, CHANNEL, CHANNEL]
            known = ids if params["q"] == "a channel" else []
            items = [{"id": {"channelId": one}} for one in known]
            return httpx.Response(200, json={"items": items})

        found = getattr(self, resource)

        if "id" in params:
            ids = params["id"].split(",")
            items = [found[i] for i in ids if i in found]
        else:
            name = params.get("forHandle") or params.get("forUsername")
            items = [
                item
                for item in found.values()
                if item["snippet"].get("customUrl") == f"@{name}"
            ]

        # The real API leaves "items" out when nothing matches.
        return httpx.Response(200, json={"items": items} if items else {})

    def _uploads_page(self, params):
        token = params.get("pageToken", "0")

        if not token.isdigit():
            return self._error(400, "invalidPageToken")

        start = int(token)
        page = self.uploads[start : start + 50]
        body = {
            "items": [
                {
                    "contentDetails": {
                        "videoId": video_id,
                        "videoPublishedAt": published,
                    }
                }
                for video_id, published in page
            ]
        }

        if start + 50 < len(self.uploads):
            body["nextPageToken"] = str(start + 50)

        return httpx.Response(200, json=body)

    @staticmethod
    def _error(status, reason):
        return httpx.Response(
            status,
            json={"error": {"message": "boom", "errors": [{"reason": reason}]}},
        )
