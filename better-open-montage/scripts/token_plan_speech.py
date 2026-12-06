"""Project speech synthesis and ASR via the user's Token Plan endpoints.

https://help.aliyun.com/zh/model-studio/token-plan-speech-synthesis
https://help.aliyun.com/zh/model-studio/token-plan-speech-recognition
"""

import argparse
import base64
import json
import os
from pathlib import Path

from dotenv import dotenv_values
import requests


ROOT = Path(__file__).resolve().parents[1]
BASE = "https://token-plan.cn-beijing.maas.aliyuncs.com"


def error_payload(response, key):
    body = response.text.replace(key, "[REDACTED]")
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        data = {"code": "NonJsonResponse", "message": "Token Plan returned a non-JSON error response."}
    if not isinstance(data, dict):
        data = {"code": "UnexpectedResponse", "message": "Token Plan returned an unexpected error response."}
    return {"http_status": response.status_code, **data}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["synthesize", "recognize"])
    parser.add_argument("--request", type=Path)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    key = os.environ.get("TOKEN_PLAN_API_KEY") or dotenv_values(args.env_file, interpolate=False).get("TOKEN_PLAN_API_KEY")
    if not key:
        raise SystemExit("Token Plan Key missing")
    headers = {"Authorization": "Bearer " + key}
    if args.result.exists():
        raise SystemExit("Result exists. Inspect it before repeating a cloud request.")
    args.result.parent.mkdir(parents=True, exist_ok=True)

    if args.operation == "recognize":
        suffix = args.audio.suffix.lstrip(".")
        encoded = base64.b64encode(args.audio.read_bytes()).decode()
        payload = {
            "model": "qwen-audio-3.0-asr-flash",
            "input": {"messages": [{"role": "user", "content": [
                {"type": "input_audio", "input_audio": {"data": f"data:audio/{suffix};base64,{encoded}"}}
            ]}]},
            "parameters": {"format": suffix, "language_hints": ["zh"]},
        }
        try:
            with args.result.open("x") as pending:
                json.dump({"state": "recognition_pending", "model": payload["model"]}, pending)
        except FileExistsError:
            raise SystemExit("Result reserved by another request; inspect it before repeating.")
        try:
            response = requests.post(
                BASE + "/api/v1/services/aigc/multimodal-generation/generation",
                headers=headers, json=payload, timeout=(20, 180),
            )
        except requests.RequestException:
            raise SystemExit("Recognition response unavailable; inspect pending result before any repeat request.")
        data = (json.loads(response.text.replace(key, "[REDACTED]")) if response.ok
                else error_payload(response, key))
        args.result.write_text(json.dumps(data, ensure_ascii=False, indent=2))
        output = data.get("output", {})
        print(json.dumps({"http_status": response.status_code, "text": output.get("text"), "timestamp_words": len(output.get("sentence", {}).get("words", [])), "code": data.get("code"), "message": data.get("message")}, ensure_ascii=False))
        if not response.ok:
            raise SystemExit(1)
        return

    if args.audio.exists() or args.result.exists():
        raise SystemExit("Output exists. Inspect it before making another synthesis request.")
    if not args.request:
        parser.error("synthesize requires --request")
    payload = json.loads(args.request.read_text())
    args.audio.parent.mkdir(parents=True, exist_ok=True)
    try:
        with args.result.open("x") as pending:
            json.dump({"state": "synthesis_pending", "model": payload.get("model")}, pending)
    except FileExistsError:
        raise SystemExit("Result reserved by another request; inspect it before repeating.")
    events = []
    chunks = bytearray()
    audio_url = None
    try:
        with requests.post(
            BASE + "/api/v1/services/audio/tts/SpeechSynthesizer",
            headers={**headers, "X-DashScope-SSE": "enable"},
            json=payload, stream=True, timeout=(20, 180),
        ) as response:
            if not response.ok:
                data = error_payload(response, key)
                args.result.write_text(json.dumps(data, ensure_ascii=False, indent=2))
                print(json.dumps({"http_status": response.status_code, "code": data.get("code"), "message": data.get("message")}, ensure_ascii=False))
                raise SystemExit(1)
            if "text/event-stream" not in response.headers.get("Content-Type", ""):
                data = json.loads(response.text.replace(key, "[REDACTED]"))
                events.append(data)
                audio_url = data.get("output", {}).get("audio", {}).get("url")
            else:
                for line in response.iter_lines():
                    if not line.startswith(b"data:"):
                        continue
                    content = line[5:].strip()
                    if content == b"[DONE]":
                        break
                    data = json.loads(content.decode().replace(key, "[REDACTED]"))
                    output = data.get("output", {})
                    audio = output.get("audio", {})
                    if audio.get("data"):
                        decoded = base64.b64decode(audio["data"])
                        chunks.extend(decoded)
                        audio["data"] = "[audio bytes omitted]"
                        audio["chunk_bytes"] = len(decoded)
                    if audio.get("url"):
                        audio_url = audio["url"]
                    events.append(data)
            args.result.write_text(json.dumps({"events": events}, ensure_ascii=False, indent=2))
    except requests.RequestException:
        raise SystemExit("Synthesis response unavailable; preserve the pending result and inspect before repeating.")

    if audio_url:
        try:
            download = requests.get(audio_url, timeout=(20, 120))
            download.raise_for_status()
            args.audio.write_bytes(download.content)
        except requests.RequestException:
            raise SystemExit("Audio download unavailable; synthesis events were saved. Retry the saved URL, not synthesis.")
    elif chunks:
        args.audio.write_bytes(chunks)
    else:
        raise SystemExit("Synthesis returned no audio. Inspect the result file.")
    word_count = sum(len(event.get("output", {}).get("sentence", {}).get("words", [])) for event in events)
    print(json.dumps({"audio_saved": str(args.audio), "audio_bytes": args.audio.stat().st_size, "events": len(events), "timestamp_entries": word_count}, ensure_ascii=False))


if __name__ == "__main__":
    main()
