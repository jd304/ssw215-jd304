import os
from pathlib import Path

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    OpenAI,
)
from pydantic import BaseModel, Field

load_dotenv(Path(__file__).with_name(".env"))

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
client = OpenAI(api_key=OPENAI_API_KEY or "not-configured")


class BookDetails(BaseModel):
    genre: str = Field(description="A short book genre of one or two words")
    summary: str = Field(description="A book summary of one or two sentences")


class AIRefusalError(Exception):
    pass


class AIServiceUnavailableError(Exception):
    pass


def generate_summary(content: str) -> BookDetails:
    if not OPENAI_API_KEY:
        raise AIServiceUnavailableError

    try:
        completion = client.beta.chat.completions.parse(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Extract the book genre and write a one- or two-sentence "
                        "summary from the provided book content."
                    ),
                },
                {"role": "user", "content": content},
            ],
            response_format=BookDetails,
            temperature=0.1,
        )
    except (APIConnectionError, APITimeoutError) as error:
        raise AIServiceUnavailableError from error
    except APIStatusError as error:
        if error.status_code >= 500:
            raise AIServiceUnavailableError from error
        if error.status_code in (400, 422):
            raise AIRefusalError from error
        raise

    message = completion.choices[0].message
    if message.refusal:
        raise AIRefusalError
    if message.parsed is None:
        raise AIServiceUnavailableError

    return message.parsed


def extract_book_details(content: str) -> BookDetails:
    return generate_summary(content)

