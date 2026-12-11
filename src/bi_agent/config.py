"""Settings read from the project's .env file."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

DATABASE_URL = os.environ["DATABASE_URL"]  # owner: data generator and tests
AGENT_DATABASE_URL = os.environ["AGENT_DATABASE_URL"]  # read-only user: the agent's queries

GOOGLE_API_KEY = os.environ["Google_API_KEY"]
LLM_MODEL_SQL = os.environ["LLM_MODEL_SQL"]
LLM_MODEL_FAST = os.environ["LLM_MODEL_FAST"]

MAX_ROWS = int(os.environ["MAX_ROWS"])
QUERY_TIMEOUT_S = int(os.environ["QUERY_TIMEOUT_S"])
MAX_REPAIR_ATTEMPTS = int(os.environ["MAX_REPAIR_ATTEMPTS"])
