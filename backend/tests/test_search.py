import pytest
import pytest_asyncio

from app.models import Channel, User, UserChannel, Video, VideoLibrary
from app.services.search import make_snippet, search_videos, split_terms


@pytest_asyncio.fixture
async def library(session):
    """Two saved channels, one single video, and one of someone else's."""
    user = User(email="one@example.com", password_hash="x")
    other = User(email="two@example.com", password_hash="x")
    code = Channel(youtube_channel_id="code", title="Fireship")
    drama = Channel(youtube_channel_id="drama", title="Drama Box 短剧")
    unsaved = Channel(youtube_channel_id="unsaved", title="Unsaved")
    session.add_all([user, other, code, drama, unsaved])
    await session.flush()

    def video(key, channel, title, description="", views=0):
        row = Video(
            youtube_video_id=key,
            channel_id=channel.id,
            title=title,
            description=description,
            view_count=views,
        )
        session.add(row)
        return row

    video("hooks", code, "10 React Hooks Explained", "Every hook", 50)
    video("react", code, "React in 100 Seconds", "Mentions hooks once", 90)
    video("cpp", code, "C++ in 100 Seconds", "A systems language")
    video("css", code, "CSS tricks", "Cascading rules, 100% covered")
    video("main", code, "The main domain", "Nothing about that topic")
    video("ai", code, "AI is here", "")
    video("gpt", code, "GPT-4 and GPT-3.5 compared", "Since COVID-19")
    video("cn", drama, "贫穷女孩嫁给亿万富翁第一集", "霸道总裁的爱情故事")
    video("hi", drama, "गरीब लड़की की कहानी", "एक अरबपति से शादी")
    video("plot", drama, "Episode 1", "A poor girl marries a billionaire")
    single = video("single", unsaved, "Learn hooks for fishing")
    secret = video("secret", unsaved, "Secret hooks")
    await session.flush()
    session.add_all(
        [
            UserChannel(user_id=user.id, channel_id=code.id),
            UserChannel(user_id=user.id, channel_id=drama.id),
            VideoLibrary(user_id=user.id, video_id=single.id),
            VideoLibrary(user_id=other.id, video_id=secret.id),
        ]
    )
    await session.commit()

    async def search(query, **options):
        result = await search_videos(session, user.id, query, **options)
        return result, [row["youtube_video_id"] for row in result.rows]

    search.code_id = code.id
    search.unsaved_id = unsaved.id
    return search


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "expected"),
    [
        # Best title match first; every word has to match.
        ("react hooks", ["hooks", "react"]),
        ("REACT hook", ["hooks", "react"]),
        ("how to learn hooks", ["single"]),
        # A plot in the description, phrased differently.
        ("poor girl marrying billionaire", ["plot"]),
        # Channel name and title together.
        ("fireship css", ["css"]),
        ("c++", ["cpp"]),
        ("100%", ["css", "react", "cpp"]),
        # Short words match whole words, not "main" or "domain".
        ("ai", ["ai"]),
        # Words inside unspaced Chinese, in titles and descriptions.
        ("亿万富翁", ["cn"]),
        ("总裁", ["cn"]),
        ("लड़की", ["hi"]),
        ("अरबपति शादी", ["hi"]),
        # Punctuation between or around words, without spaces.
        ("亿万富翁？", ["cn"]),
        ("「亿万富翁」", ["cn"]),
        ("亿万富翁，总裁", ["cn"]),
        ("लड़की।", ["hi"]),
        # Numbers written after a hyphen.
        ("gpt 4", ["gpt"]),
        ("gpt-4", ["gpt"]),
        ("gpt 3.5", ["gpt"]),
        ("covid 19", ["gpt"]),
        ("gpt 5", []),
    ],
)
async def test_finds(library, query, expected):
    result, found = await library(query)

    assert result.corrected is None
    assert sorted(found) == sorted(expected)
    if query == "react hooks":
        assert found == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "corrected", "expected"),
    [
        ("recat hoks", "react hooks", ["hooks", "react"]),
        ("react hoks", "react hooks", ["hooks", "react"]),
        ("firship css", "fireship css", ["css"]),
        ("domian", "domain", ["main"]),
    ],
)
async def test_corrects_typos(library, query, corrected, expected):
    result, found = await library(query)

    assert result.corrected == corrected
    assert found == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["zzxxqqvv", "truck", "hooks billionaire"])
async def test_does_not_invent_matches(library, query):
    # "truck" is two edits from "tricks", which is too far for a short word.
    result, found = await library(query)

    assert (result.corrected, found) == (None, [])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    ["", "   ", "???", "zzxxqqvv", "'", "\\", "a' | b:*", "%", "((", ":*"],
)
async def test_odd_queries_are_harmless(library, query):
    await library(query)


@pytest.mark.asyncio
async def test_scopes(library):
    assert sorted((await library("hooks"))[1]) == ["hooks", "react", "single"]
    assert sorted((await library("hooks", scope="channels"))[1]) == [
        "hooks",
        "react",
    ]
    assert (await library("hooks", scope="videos"))[1] == ["single"]


@pytest.mark.asyncio
async def test_channel_filter_cannot_reach_other_libraries(library):
    _, found = await library("seconds", channel_ids=[library.code_id])
    assert sorted(found) == ["cpp", "react"]

    # Filtering by an unsaved channel still only shows the saved video.
    _, found = await library("hooks", channel_ids=[library.unsaved_id])
    assert found == ["single"]


@pytest.mark.asyncio
async def test_other_peoples_videos_never_appear(library):
    for query in ("secret", "secret hooks", "secrte"):
        for scope in ("all", "channels", "videos"):
            assert "secret" not in (await library(query, scope=scope))[1]


@pytest.mark.asyncio
async def test_sort_and_paging(library):
    result, found = await library("react hooks", sort="views")
    assert found == ["react", "hooks"]
    assert result.total == 2

    result, found = await library("react hooks", limit=1, offset=1)
    assert found == ["react"]
    assert result.total == 2


@pytest.mark.asyncio
async def test_says_where_it_matched(library):
    result, _ = await library("billionaire")
    [row] = result.rows
    assert row["description_matched"]
    assert not row["title_matched"]
    assert not row["channel_matched"]


def test_split_terms():
    assert split_terms('How to use "React" hooks, hooks?') == [
        "use",
        "react",
        "hooks",
    ]
    assert split_terms("the who") == ["the", "who"]
    assert split_terms("C++ Node.js don’t “ai”") == [
        "c++",
        "node.js",
        "don’t",
        "ai",
    ]


def test_snippet_surrounds_the_match():
    description = "intro " * 60 + "the Billionaire appears " + "outro " * 60
    snippet = make_snippet(description, ["billionaire"])

    assert "the Billionaire appears" in snippet
    assert snippet.startswith("…intro") and snippet.endswith("outro…")
    assert len(snippet) <= 182
    assert make_snippet("nothing here", ["react"]) is None
    assert make_snippet(None, ["react"]) is None
