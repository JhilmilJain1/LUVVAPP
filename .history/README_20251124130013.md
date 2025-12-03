@"
# LuvvTapp — Virtual Relationship Coach API

A lightweight FastAPI backend that provides an AI-powered relationship coach. The service stores sessions and advice in MongoDB and uses OpenAI's async client to generate supportive, actionable relationship guidance.

## Features
- Chat endpoint for conversational coaching (`/api/chat`).
- Advice generator for short, actionable plans (`/api/advice`).
- User, authentication, relationships, sessions, and advice CRUD endpoints.
- Sanitizes AI responses to remove markdown markers and escape sequences for clean plain-text responses.

## Repo structure (key files)
- `main.py` — FastAPI application and all endpoints.
- `app.py` — (client-side helper code if present in repo)
- `luvvtapp-react/` — frontend (React + Vite) for the app UI.
- `requirements.txt` — Python dependencies.

## Requirements
- Python 3.10+
- MongoDB (local or remote)
- An OpenAI API key with access to chat models

## Environment variables
Place a `.env` in the project root or export these in your environment:

- `OPENAI_API_KEY` — required to call OpenAI APIs.
- `MONGODB_URL` — MongoDB connection string (defaults to `mongodb://localhost:27017`).
- `DATABASE_NAME` — optional DB name (default `luvvtapp_db`).
- `COLLECTION_NAME` — optional sessions collection name (default `session`).

## Install
Create a virtual environment and install dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r [requirements.txt](http://_vscodecontentref_/4)