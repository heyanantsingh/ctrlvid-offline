# CtrlVid Offline

**Your own searchable YouTube library, on your own computer.** Follow channels,
save videos, get transcripts, search by meaning, and ask questions that are
answered with links to the exact moment.

```text
You:      What did they say about saving money?

CtrlVid:  Pay your savings account first, on the day you're paid. [1]
          Rent and the car matter more than coffee. [2]

          [1] A budget that survives real life, at 6:28
          [2] A budget that survives real life, at 3:23
```

- **[Use it](#use-it)** if you just want to run it.
- **[How it works](#how-it-works)** if you're curious.
- **[Learn from it](#learn-from-it)** if you'd like to understand the code, or
  change it.

"Offline" means it's installed on your computer and keeps your library there. It
still needs the internet for YouTube and for the AI, and doesn't download
videos.

There's also **[CtrlVid Web](https://github.com/heyanantsingh/ctrlvid-web)**, a
lighter version that runs entirely in a browser. This one does more:

| | CtrlVid Offline | CtrlVid Web |
| --- | --- | --- |
| Needs | Docker | Node.js, to start it |
| Save videos, collections, transcripts, search, Ask | ✅ | ✅ |
| Follow channels | ✅ all videos are searchable | ✅ you save the ones you want |
| Search by meaning, across languages | ✅ | |
| Works with the page closed | ✅ | |
| More than one person, each with their own library | ✅ | |

## Use it

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/)
   and open it.
2. Download this project (the green **Code** button, then **Download ZIP**),
   and open a terminal in its folder.
3. Run:

```bash
docker compose up -d --build
```

The first time takes several minutes, or longer on a slow connection. If it
stops with an error, run it again first: a download was probably cut off, and it
keeps what it already has.

Then open http://localhost:3000. It asks you to create an account, which exists
only on your computer, and shows you how to get your keys:

| Key | What it's for | |
| --- | --- | --- |
| **None** | Saving videos, collections, searching titles, pasting transcripts | |
| Google Gemini | Transcripts written for you, and the Ask page | Optional |
| YouTube | Finding and following channels. Also descriptions, lengths and dates | Optional |
| Groq | The Ask page, when Gemini has no room | Optional |

All three keys are free to make, with daily limits.

### Before you use it

- **You have to be 18 or older**, as Google and Groq ask of anyone who uses
  their AI.
- Each key is a deal between you and that service. Google's terms say Gemini is
  for professional or business purposes and not for consumer use, and Groq's say
  something similar. They don't say what that means for a tool you run yourself
  with your own key, so [read](https://aistudio.google.com/docs/terms)
  [them](https://console.groq.com/docs/legal/services-agreement) and decide.
- With a free Gemini key, Google may use what you send to improve its products,
  and people may read it. Keep private things out of it.
- By using it you agree to
  [YouTube's Terms of Service](https://www.youtube.com/t/terms).

The app shows all of this before you start, and has a page about privacy.

### Good to know

- Hindi is written in English letters ("naya phone"), so searching for "phone"
  finds it. In Settings you can choose Hindi letters instead: search by meaning
  understands those much better.
- You can ask follow-up questions, like "why does he say that?".
- The AI can mishear words and get answers wrong. Every answer links to the
  moments it comes from, so you can check.

### Everyday things

| To | Run |
| --- | --- |
| Stop it | `docker compose stop` |
| Start it again | `docker compose up -d`, or just open Docker |
| Update it | Download the new version, and run the first command again |
| Save a copy of your library | `docker compose exec -T db pg_dump -U ctrlvid -Fc ctrlvid > ctrlvid.dump` |
| Set a new password | `docker compose exec api python -m scripts.create_user you@example.com` |

To delete your library, press **Delete everything** in Settings.

> [!WARNING]
> `docker compose down -v` deletes your whole library. Without `-v`, it's kept.

### What leaves your computer

YouTube is asked about the videos and channels you add, and again every few
weeks, and their pictures come from there. With a Gemini key, Google gets the links of videos you want
transcripts for. When you ask a question, Google gets it, along with the
transcripts or descriptions needed to answer it. Groq, or another service you
choose, only gets the parts that match. Search by meaning runs on your
computer. Keys are kept in a file of their own, not in the database.

## How it works

Three programs work together. Docker starts them all.

```mermaid
flowchart LR
    you(["You"]) --> web
    subgraph computer["Your computer"]
        web["<b>web</b><br/>what you see<br/>Next.js"] --> api
        api["<b>api</b><br/>does the work<br/>Python, FastAPI"] <--> db[("<b>db</b><br/>remembers<br/>PostgreSQL")]
    end
    api --> youtube["YouTube"]
    api --> ai["Gemini, Groq"]
```

### The life of a video

```mermaid
sequenceDiagram
    actor You
    participant web
    participant api
    participant Worker as Workers, in the background
    participant YouTube
    participant Gemini
    You->>web: paste a link
    web->>api: add this video
    api->>YouTube: what is it?
    YouTube-->>api: title, length, channel
    api-->>You: saved
    You->>api: get a transcript
    loop five minutes at a time
        Worker->>Gemini: what's said from 5:00 to 10:00?
        Gemini-->>Worker: words, with times
        Worker->>Worker: save it, so nothing is lost
    end
    Worker->>Worker: turn each passage into numbers, for searching by meaning
```

*Workers* are loops that run all the time next to the part that answers you.
There are four, in [`backend/app/workers`](backend/app/workers):

| Worker | What it does |
| --- | --- |
| [`channel_worker.py`](backend/app/workers/channel_worker.py) | Imports channels, and looks for new videos every day |
| [`transcript_worker.py`](backend/app/workers/transcript_worker.py) | Gets transcripts written, part by part |
| [`embedding_worker.py`](backend/app/workers/embedding_worker.py) | Turns text into numbers, for searching by meaning |
| [`details_worker.py`](backend/app/workers/details_worker.py) | Keeps titles, descriptions and view counts less than 30 days old, as YouTube asks |

### How it finds things

**By words.** PostgreSQL keeps an index, like the one at the back of a book. If
nothing matches, the spelling is corrected and it tries again.

**By meaning.** A small language model turns every text into 384 numbers. Texts
that mean similar things get similar numbers, whatever words or language they
use. So "how to save money" finds a video called "घर का बजट".

**To answer a question**, an AI reads your transcripts, about five hours of
speech at once. If you have more, it first picks the videos to read, and both
lists are merged to find the best passages of the others. It has to say which
passage each sentence comes from.

```mermaid
flowchart LR
    q["Your question"] --> f{"Does it<br/>all fit?"}
    f -->|yes| ai["AI writes an answer<br/>from only these"]
    f -->|no| p["Videos the AI picks,<br/>and the best passages<br/>of the others"]
    p --> ai
    ai --> c{"Does it say<br/>where from?"}
    c -->|yes| s["Shown, with links"]
    c -->|no| n["Not shown"]
```

### What's in the database

```mermaid
erDiagram
    USERS ||--o{ VIDEO_LIBRARY : saves
    USERS ||--o{ USER_CHANNELS : follows
    USERS ||--o{ COLLECTIONS : makes
    USERS ||--o{ TRANSCRIPTS : has
    CHANNELS ||--o{ VIDEOS : publishes
    CHANNELS ||--o{ USER_CHANNELS : ""
    VIDEOS ||--o{ VIDEO_LIBRARY : ""
    VIDEOS ||--o{ TRANSCRIPTS : ""
    COLLECTIONS ||--o{ COLLECTION_VIDEOS : holds
    VIDEOS ||--o{ COLLECTION_VIDEOS : ""
    TRANSCRIPTS ||--o{ TRANSCRIPT_PASSAGES : "is cut into"
```

A video is stored once, however many people save it or channels bring it in.
Who saved it is a separate, tiny row.

## Learn from it

### Seven ideas worth taking with you

<details>
<summary><b>1. A job that can be interrupted at any moment</b></summary>

Importing a channel takes many steps, and your computer may go to sleep in the
middle. So each page of results is saved *together with* the bookmark to the
next one, in one transaction. Either both are there or neither is. It can't
skip a page or do one twice.

Look at `_import_page` in
[`channel_worker.py`](backend/app/workers/channel_worker.py).
</details>

<details>
<summary><b>2. Borrowing work instead of owning it</b></summary>

A worker doesn't mark a job "mine". It borrows it for a few minutes. If it
crashes, the time runs out and another takes over, and if the first one wakes
up again, it notices and stops. This is called a *lease*.

Look at `claim_next_job` in
[`import_jobs.py`](backend/app/services/import_jobs.py).
</details>

<details>
<summary><b>3. Two ways of searching beat one</b></summary>

Search by meaning is bad at names, and search by words is bad at everything
said differently. Merging two rankings needs no clever formula: high in either
list is good, being in both is better.

Look at `_best_of_both` in [`search.py`](backend/app/services/search.py).
</details>

<details>
<summary><b>4. Never trust an AI's answer</b></summary>

It has to end each sentence with the number of a source, like `[3]`. The app
checks that the source exists and links to that moment. An answer without any
isn't shown.

Look at `read_answer` in [`answers.py`](backend/app/services/answers.py).
</details>

<details>
<summary><b>5. Go by meaning, not by words</b></summary>

The answer to "what's his main point?" isn't in any one sentence, so no search
finds it. Someone has to read the whole thing. If that's too much, the AI first
says which videos sound right and which words an answer would probably use, and
only then gets the text.

Look at `gather` in [`answers.py`](backend/app/services/answers.py).
</details>

<details>
<summary><b>6. Say the same thing to everyone who can't log in</b></summary>

"No such account" would tell a stranger who has one. So a wrong email and a
wrong password get the same message, and take equally long.

Look at `login` in [`auth.py`](backend/app/api/v1/auth.py), and `DUMMY_HASH` in
[`security.py`](backend/app/core/security.py).
</details>

<details>
<summary><b>7. Test without the internet</b></summary>

The tests use pretend versions of YouTube and Gemini that can be told to fail,
be busy, or run out of quota. Real ones don't do that when you want them to.

Look at [`fakes.py`](backend/tests/fakes.py).
</details>

### Find your way around

```text
backend/
├── app/
│   ├── api/        what can be asked for, and by whom
│   ├── services/   how it's done. Most of the thinking is here
│   ├── workers/    what happens in the background
│   ├── models/     the tables of the database
│   ├── schemas/    what questions and answers look like
│   └── core/       settings, passwords, the connection to the database
├── alembic/        every change to the tables, in order
├── scripts/        things you run by hand
└── tests/          examples of what should happen, checked automatically
frontend/src/
├── app/            the pages, and actions.ts: everything buttons can do
├── components/     the parts pages are made of
└── lib/            talking to the backend
```

**A good first walk:** follow "add a video" from
[`add-links-form.tsx`](frontend/src/components/add-links-form.tsx) to `addVideos`
in [`actions.ts`](frontend/src/app/actions.ts), then
[`video_library.py`](backend/app/api/v1/video_library.py),
[`video_importer.py`](backend/app/services/video_importer.py) and
[`youtube_api.py`](backend/app/services/youtube_api.py). Five files, and you've
seen every layer.

### Set it up to change it

Copy `.env.example` to `.env`, choose a POSTGRES_PASSWORD, and set up once:

```bash
docker compose up -d db
cd backend
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m scripts.download_model
cd ../frontend && npm install
```

Then start each of these in its own terminal. They use the same database and
address as the Docker version, so stop that first:
`docker compose stop api web`.

```bash
cd backend && .venv/bin/python -m uvicorn app.main:app --reload
```

```bash
cd frontend && npm run dev
```

http://localhost:8000/docs lists everything the backend can do, and lets you
try it.

### Change something

| Try this | Where | Level |
| --- | --- | --- |
| Change the colors | [`globals.css`](frontend/src/app/globals.css) | 🌱 |
| Check channels twice a day | `SYNC_INTERVAL_HOURS` in [`.env.example`](.env.example) | 🌱 |
| Try another AI model, even one on your own computer | `AI_MODEL` in [`.env.example`](.env.example) | 🌱 |
| Let answers be longer | `INSTRUCTIONS` in [`answers.py`](backend/app/services/answers.py) | 🌿 |
| Show more "similar in meaning" results | `MAX_RELATED` in [`search.py`](backend/app/services/search.py) | 🌿 |
| Leave out videos longer than two hours from automatic transcripts | [`automatic.py`](backend/app/services/automatic.py) | 🌿 |
| Give the `bookmarks` table a page. It's there, but nothing uses it yet | [`bookmark.py`](backend/app/models/bookmark.py) | 🌳 |

After each change, run the tests. They need the database running, and use one
of their own, so your library is safe.

```bash
cd backend && .venv/bin/python -m pytest -q
cd frontend && npm run lint && npm run build
```

### Words you'll meet

| Word | What it means here |
| --- | --- |
| **API** | A way for programs to ask each other for something |
| **Embedding** | A text's meaning, as a list of numbers |
| **Migration** | A step that changes the tables without losing what's in them |
| **Passage** | A few sentences of a transcript, with their time |
| **Quota** | How much a service lets you use per day |
| **Transaction** | Several changes that happen all together or not at all |
| **Worker** | A loop that does slow things in the background |

## Settings

Keys and options can also go in a file called `.env`: copy
[`.env.example`](.env.example) to start. Keys added in the app go before those.
Any service with an OpenAI-style API can answer questions, including
[Ollama](https://ollama.com) on your own computer.

## Before you put it online

It's made for one person, or a few who trust each other, on their own computer.
You'd then be the one offering an app, so read the rules first:
[YouTube's](https://developers.google.com/youtube/terms/developer-policies) and
[Google's for Gemini](https://aistudio.google.com/docs/terms). Among other
things, an app offered to people in the EU, Norway, Iceland, Liechtenstein,
Switzerland or the UK may only use Gemini with a paid key. Check that the
privacy page is true for your copy, and change `SOURCE` in
[`credit.tsx`](frontend/src/components/credit.tsx) to where yours is.

## Licence

[MIT](LICENSE): do what you like with it, but there's no guarantee.

Independent, and not made or endorsed by YouTube or Google.
