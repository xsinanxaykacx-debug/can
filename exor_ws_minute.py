import asyncio
import json
import os
import re
from datetime import datetime
from pathlib import Path

from playwright.async_api import async_playwright

BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / "KAYITLAR"
OUT_DIR.mkdir(parents=True, exist_ok=True)

LOG_PATH = OUT_DIR / "canli_ws_log.jsonl"
STATE_PATH = OUT_DIR / "canli_dakikalar.json"

MINUTES = {}
LOCK = asyncio.Lock()


def as_int(value):
    if value is None or isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        return int(value)

    match = re.search(r"^\s*(\d+)", str(value).strip())
    return int(match.group(1)) if match else None


def get_event_id(obj):
    if not isinstance(obj, dict):
        return None

    for key in ("eid", "eventId", "event_id", "i", "id"):
        value = obj.get(key)

        if value is not None:
            return str(value)

    return None


def find_minutes(obj, inherited_id=None):
    results = []

    if isinstance(obj, dict):
        event_id = get_event_id(obj) or inherited_id

        message_type = str(
            obj.get("type")
            or obj.get("name")
            or obj.get("event")
            or ""
        )

        data = obj.get("data")

        if isinstance(data, dict):
            data_id = get_event_id(data) or event_id

            minute_value = data.get("min")

            if minute_value is None:
                minute_value = data.get("dk")

            minute = as_int(minute_value)

            if data_id and minute is not None:
                results.append({
                    "event_id": data_id,
                    "minute": minute,
                    "message_type": message_type
                })

        minute_value = obj.get("min")

        if minute_value is None:
            minute_value = obj.get("dk")

        minute = as_int(minute_value)

        if event_id and minute is not None:
            results.append({
                "event_id": event_id,
                "minute": minute,
                "message_type": message_type
            })

        for value in obj.values():
            if isinstance(value, (dict, list)):
                results.extend(find_minutes(value, event_id))

    elif isinstance(obj, list):
        for item in obj:
            results.extend(find_minutes(item, inherited_id))

    return results


def decode_frame(payload):
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8", errors="replace")

    if not isinstance(payload, str):
        return None

    payload = payload.strip()

    if not payload:
        return None

    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        for marker in ("{", "["):
            position = payload.find(marker)

            if position >= 0:
                try:
                    return json.loads(payload[position:])
                except json.JSONDecodeError:
                    pass

    return None


async def save_records(records, raw):
    if not records:
        return

    now = datetime.now().astimezone().isoformat(timespec="seconds")

    latest = {}

    for record in records:
        event_id = str(record["event_id"])

        latest[event_id] = {
            "event_id": event_id,
            "minute": record["minute"],
            "message_type": record.get("message_type", ""),
            "updated_at": now
        }

    async with LOCK:
        MINUTES.update(latest)

        with LOG_PATH.open("a", encoding="utf-8") as file:
            file.write(json.dumps({
                "captured_at": now,
                "records": list(latest.values()),
                "raw": raw[:5000]
            }, ensure_ascii=False) + "\n")

        temp_path = STATE_PATH.with_suffix(".tmp")

        temp_path.write_text(
            json.dumps({
                "updated_at": now,
                "minutes": MINUTES
            }, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )

        os.replace(temp_path, STATE_PATH)

    for event_id, record in latest.items():
        print(
            f"[DAKİKA] event_id={event_id} "
            f"dk={record['minute']}'"
        )


async def main():
    print("=" * 55)
    print("EXOR WEBSOCKET DAKİKA YAKALAYICI")
    print("=" * 55)

    print(f"Kayıt dosyası: {LOG_PATH}")
    print(f"Anlık veriler: {STATE_PATH}")
    print()

    async with async_playwright() as p:

        browser = await p.chromium.launch(
            headless=False
        )

        context = await browser.new_context()
        page = await context.new_page()

        def on_websocket(ws):
            print(f"[WEBSOCKET] {ws.url}")

            def on_frame(payload):
                parsed = decode_frame(payload)

                if parsed is None:
                    return

                records = find_minutes(parsed)

                if not records:
                    return

                if isinstance(payload, bytes):
                    raw = payload.decode(
                        "utf-8",
                        errors="replace"
                    )
                else:
                    raw = str(payload)

                asyncio.create_task(
                    save_records(records, raw)
                )

            ws.on("framereceived", on_frame)

        page.on("websocket", on_websocket)

        try:
            await page.goto(
                "https://www.iddaa.com",
                wait_until="domcontentloaded",
                timeout=60000
            )

            print()
            print("İddaa açıldı.")
            print("Canlı Futbol sayfasına gir.")
            print("Dakika mesajları geldikçe dosyaya yazılacak.")
            print("Durdurmak için CTRL+C.")
            print()

            await page.wait_for_timeout(
                24 * 60 * 60 * 1000
            )

        finally:
            await context.close()
            await browser.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nYakalama durduruldu.")