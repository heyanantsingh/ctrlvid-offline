import pytest

from app.services.youtube_urls import (
    ChannelRef,
    extract_unique_video_ids,
    extract_video_id,
    parse_channel_ref,
    split_valid_video_ids,
)


VIDEO_ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/watch?v={VIDEO_ID}",
        f"https://youtube.com/watch?v={VIDEO_ID}&t=30",
        f"https://youtu.be/{VIDEO_ID}",
        f"https://www.youtu.be/{VIDEO_ID}",
        f"https://www.youtube.com/shorts/{VIDEO_ID}",
        f"https://www.youtube.com/embed/{VIDEO_ID}",
        f"https://m.youtube.com/watch?v={VIDEO_ID}",
        f"https://music.youtube.com/watch?v={VIDEO_ID}",
        VIDEO_ID,
        f"  {VIDEO_ID}  ",
    ],
)
def test_extract_video_id_accepts_supported_formats(url):
    assert extract_video_id(url) == VIDEO_ID


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not-a-video-id",
        "https://example.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com/channel/UC123",
        "https://youtube.com/watch?v=invalid",
        "https://youtube.com/watch",
        "https://youtu.be/",
        "https://youtube.com/shorts/",
        "ftp://youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
    ],
)
def test_extract_video_id_rejects_invalid_inputs(url):
    with pytest.raises(ValueError):
        extract_video_id(url)


def test_extract_video_id_rejects_non_string_input():
    with pytest.raises(ValueError):
        extract_video_id(None)


def test_extract_unique_video_ids_removes_duplicates():
    urls = [
        f"https://youtube.com/watch?v={VIDEO_ID}",
        f"https://youtu.be/{VIDEO_ID}",
        VIDEO_ID,
    ]

    assert extract_unique_video_ids(urls) == [VIDEO_ID]


def test_extract_unique_video_ids_preserves_input_order():
    first = "dQw4w9WgXcQ"
    second = "jNQXAC9IVRw"

    urls = [
        f"https://youtu.be/{first}",
        f"https://youtu.be/{second}",
        first,
    ]

    assert extract_unique_video_ids(urls) == [first, second]


def test_extract_unique_video_ids_rejects_invalid_input():
    urls = [
        f"https://youtu.be/{VIDEO_ID}",
        "invalid",
    ]

    with pytest.raises(ValueError):
        extract_unique_video_ids(urls)


def test_live_url():
    url = "https://www.youtube.com/live/dQw4w9WgXcQ?feature=share"
    assert extract_video_id(url) == "dQw4w9WgXcQ"


def test_split_valid_video_ids():
    assert split_valid_video_ids(
        ["dQw4w9WgXcQ", "nope", "https://youtu.be/dQw4w9WgXcQ"]
    ) == (["dQw4w9WgXcQ"], ["nope"])


CHANNEL_ID = "UCsBjURrPoezykLs9EqgamOA"


@pytest.mark.parametrize(
    ("value", "lookup", "name"),
    [
        (CHANNEL_ID, "id", CHANNEL_ID),
        (f"https://www.youtube.com/channel/{CHANNEL_ID}", "id", CHANNEL_ID),
        (" @Fireship ", "forHandle", "Fireship"),
        ("https://www.youtube.com/@Fireship", "forHandle", "Fireship"),
        ("m.youtube.com/@Fireship/videos?view=0", "forHandle", "Fireship"),
        ("https://youtube.com/@%E4%B8%AD%E6%96%87", "forHandle", "中文"),
        ("https://www.youtube.com/c/Fireship", "forHandle", "Fireship"),
        ("youtube.com/user/GoogleDevelopers", "forUsername", "GoogleDevelopers"),
    ],
)
def test_channel_links(value, lookup, name):
    assert parse_channel_ref(value) == ChannelRef(lookup, name)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "@",
        "Fireship",
        "https://www.youtube.com/",
        "https://www.youtube.com/channel/UCshort",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://example.com/@Fireship",
        "https://youtube.com.evil.com/@Fireship",
        "javascript://youtube.com/@Fireship",
    ],
)
def test_invalid_channel_links(value):
    with pytest.raises(ValueError):
        parse_channel_ref(value)
