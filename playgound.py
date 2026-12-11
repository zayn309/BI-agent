from google import genai
import os
from dotenv import load_dotenv

# Loads variables from .env into the system environment
load_dotenv()

api_key = os.getenv("Google_API_KEY")
debug = os.getenv("DEBUG", "False")

client = genai.Client(api_key=api_key)

for model in client.models.list():
  print(model.name)

