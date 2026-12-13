# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Existing codebase: Python FastAPI backend (`app.py`) serving a static front end (`static/`), plain HTML/CSS/JS, no build step. Runs locally on Windows via `start.bat` (http://127.0.0.1:8000). SQLite for persistence.

## Users

A creator who runs several YouTube channels / TikTok accounts, some for clients. They work alone at a desktop, batch-producing short vertical clips from long videos, publishing them, then checking which clips performed on which account.

## Product Purpose

Turn a long video into ready-to-post vertical clips (9:16, a situation title on top, word-by-word subtitles), publish them to YouTube Shorts and TikTok, and track per-clip, per-account performance in one place. Success: less time from source video to published clip, and a clear view of what works.

## Positioning

Local-first: transcription (faster-whisper) and rendering (ffmpeg) run on the user's PC; only clip selection/titles go to Gemini. Multi-account by design (creator + clients).

## Operating Context

- Source videos: long recordings (podcasts, streams, interviews) dropped from disk.
- Pipeline: transcribe → Gemini picks moments + titles → ffmpeg renders → user reviews/edits titles → publish.
- Accounts: connected via official OAuth (YouTube Data/Analytics API through the user's Google Cloud project; TikTok for Developers app). The user supplies the client IDs/secrets in a settings screen.
- Stats are pulled from the platforms per published clip.

## Capabilities and Constraints

- Gemini key in `start.bat` (`GEMINI_API_KEY`), model `gemini-3.5-flash`.
- TikTok publishing of public posts requires TikTok app audit; before audit, uploads are private/drafts. Must be stated in the UI, not hidden.
- YouTube upload quota is limited by the user's Google Cloud project.
- No real stats exist until accounts are connected: never show fake numbers.

## Brand Commitments

Name: ClipMaker. French UI, informal "tu".

## Evidence on Hand

No users, testimonials or metrics. Do not fabricate any.

## Product Principles

1. Source video to publishable clip in as few steps as possible.
2. Every number shown is real and traceable to a platform or a render.
3. Accounts are first-class: every clip, publication and stat belongs to an account.
4. Honest about platform limits (quotas, TikTok audit).
