"""Talk to the REAL chat API from the terminal, the way the browser will: log in, send messages, watch the stream.

    python -m scripts.try_chat                          (the API on http://localhost:8000 + the 5 MCP servers)
    python -m scripts.try_chat --email you@example.com

Each message is one real agent turn (OpenAI, roughly one US cent). Commands while chatting:
    /new        start a new conversation          /list       your conversations
    /history    this conversation from the DB     /quit       (or an empty line) stop
Your password is asked for with getpass (not shown, not saved). Nothing here is part of the app.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import time
from typing import Any

import httpx

API = "http://localhost:8000/api/v1"


def show_reply(data: dict[str, Any], started: float) -> None:
    print(f"\n  دليل ({time.perf_counter() - started:.1f} ث): {data['text']}")
    for card in data["cards"]:
        price = f"{card['price_egp']:,} جنيه" if card["price_egp"] else "السعر مش متاح"
        print(f"    [كارت] {card['code']} | {card['type_ar']} | {card['area_m2']:g} م | الدور {card['floor']} | "
              f"{card['finishing_ar']} | تسليم {card['delivery']} | {price}")
    for i, text in enumerate(data["suggestions"], 1):
        print(f"    ({i}) {text}")
    if data["awaiting_confirmation"]:
        print("    [أزرار: أكد / لأ]")


async def send(client: httpx.AsyncClient, conversation_id: str | None, text: str) -> str | None:
    """One message → prints every SSE event as it arrives. Returns the conversation id."""
    started = time.perf_counter()
    async with client.stream("POST", "/chat/messages", json={"text": text, "conversation_id": conversation_id},
                             timeout=httpx.Timeout(10, read=120)) as r:
        if r.status_code != 200:
            body = json.loads(await r.aread())
            print(f"  رفض قبل الستريم: HTTP {r.status_code} {body['error']['code']}: {body['error']['message_ar']}")
            return conversation_id
        event = ""
        async for line in r.aiter_lines():
            if line.startswith(":"):
                print("  (ping)")
            elif line.startswith("event: "):
                event = line.removeprefix("event: ")
            elif line.startswith("data: "):
                data = json.loads(line.removeprefix("data: "))
                if event == "status":
                    print(f"  ... {data['text']}   [{data['key']}, {time.perf_counter() - started:.1f} ث]")
                elif event == "reply":
                    show_reply(data, started)
                    return str(data["conversation_id"])
                elif event == "error":
                    print(f"  خطأ في نص الستريم: {data['code']}: {data['message_ar']}")
    return conversation_id


async def main(email: str) -> None:
    async with httpx.AsyncClient(base_url=API, headers={"X-Captcha-Token": "local"}) as client:
        r = await client.post("/auth/login", json={"identifier": email, "password": getpass.getpass("الباسورد: ")})
        if r.status_code != 200:
            print("الدخول فشل:", r.json()["error"]["message_ar"])
            return
        client.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        print(f"أهلًا يا {r.json()['customer']['first_name']}. اكتب رسالتك (/new /list /history /quit)")
        conversation: str | None = None
        while (text := (await asyncio.to_thread(input, "\nانت: ")).strip()) and text != "/quit":
            if text == "/new":
                conversation = None
                print("  محادثة جديدة.")
            elif text == "/list":
                for c in (await client.get("/chat/conversations")).json()["conversations"]:
                    print(f"  {c['id']}  {c['last_message_at']}  {c['title']}")
            elif text == "/history":
                if conversation is None:
                    print("  لسه مفيش محادثة.")
                    continue
                page = (await client.get(f"/chat/conversations/{conversation}/messages")).json()
                for m in page["messages"]:
                    extra = f"  cards={[c['code'] for c in m['cards']]}" if m["cards"] else ""
                    print(f"  #{m['id']} {m['role']}: {m['text'][:80]}{extra}  suggestions={m['suggestions']}")
            else:
                conversation = await send(client, conversation, text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email", default="medowasef@gmail.com")
    asyncio.run(main(parser.parse_args().email))
