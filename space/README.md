---
title: DocIntelli v2
emoji: 📚
colorFrom: blue
colorTo: indigo
sdk: gradio
sdk_version: "6.33.0"
python_version: "3.12"
app_file: app.py
pinned: false
license: mit
---

The API of [DocIntelli](https://github.com/SinisterNycto/DocIntelliPlatform), a privacy-first documentation assistant that answers with citations or refuses. This Space runs the backend only (the API, a Celery worker and beat, and Redis in one process); the web app lives on Vercel. It is uploaded from the repository's `space/` folder with `make space-push`; see `docs/deploy.md` there.
