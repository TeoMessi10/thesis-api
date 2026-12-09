"""Externa klienter skapas en gång och återanvänds i hela appen.

Backend ansluter till Supabase med secret-nyckel (kringgår RLS).
Den nyckeln får aldrig nå frontend.
"""
from anthropic import Anthropic
from anthropic.types import Message
from openai import OpenAI
from supabase import Client, create_client

from app.config import settings

openai_client = OpenAI(api_key=settings.openai_api_key)
anthropic_client = Anthropic(api_key=settings.anthropic_api_key)
supabase: Client = create_client(settings.supabase_url, settings.supabase_key)


def claude_text(response: Message) -> str:
    """Textinnehållet ur ett Claude-svar.

    Nyare modeller kan inleda med thinking-block — plocka alla textblock,
    aldrig blint content[0]."""
    text = "".join(block.text for block in response.content if block.type == "text")
    if not text:
        raise ValueError("Claude returnerade inget textsvar")
    return text
