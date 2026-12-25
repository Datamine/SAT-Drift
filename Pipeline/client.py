"""Resumable OpenAI vision and OpenRouter requests. All caches are private."""

import hashlib
import json
import os
import time
import urllib.error
import urllib.request


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def post(endpoint, key, payload):
    request = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Authorization": "Bearer " + os.environ[key],
            "Content-Type": "application/json",
        },
    )
    for n in range(4):
        try:
            with urllib.request.urlopen(request, timeout=150) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or n == 3:
                raise
            time.sleep(2**n)


class Client:
    def __init__(self, directory, live=False):
        self.cache = directory / "cache"
        self.live = live

    def request(self, tag, body, *, router, decode):
        # The trial tag prevents identical requests on independent attempts from collapsing.
        endpoint, key = (
            ("https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY")
            if router
            else ("https://api.openai.com/v1/responses", "OPENAI_API_KEY")
        )
        payload = json.dumps(body, ensure_ascii=False, sort_keys=True).encode()
        digest = hashlib.sha256(
            json.dumps([tag, endpoint]).encode() + payload
        ).hexdigest()
        path = self.cache / (digest + ".json")
        if path.exists():
            return load(path)["result"]
        if not self.live:
            raise RuntimeError(
                f"Cache miss for {tag}. Use --live only for authorized inputs. API fees apply."
            )
        response = post(endpoint, key, payload)
        if router:
            choice = response["choices"][0]
            if choice["finish_reason"] not in ("stop", "length"):
                raise ValueError("Provider error or blocked completion")
            message = choice["message"]
        else:
            if response["status"] != "completed":
                raise ValueError("Incomplete OpenAI response")
            message = {
                "content": next(
                    c["text"]
                    for r in response["output"]
                    if r["type"] == "message"
                    for c in r["content"]
                    if c["type"] == "output_text"
                )
            }
        result = decode(message, response)
        write(
            path,
            dict(
                tag=tag,
                model=response.get("model"),
                request_id=response.get("id"),
                provider=response.get("provider"),
                usage=response.get("usage"),
                result=result,
            ),
        )
        return result

    def vision(self, tag, prompt, images=(), model="gpt-5.4-mini", effort="none"):
        content = [dict(type="input_text", text=prompt)]
        content.extend(
            dict(type="input_image", image_url=image, detail="high") for image in images
        )
        body = dict(
            model=model,
            store=False,
            reasoning=dict(effort=effort),
            max_output_tokens=6000,
            input=[dict(role="user", content=content)],
            text={"format": {"type": "json_object"}},
        )
        return self.request(
            tag, body, router=False, decode=lambda m, r: json.loads(m["content"])
        )

    def rows(self, tag, prompt, rows, width, model="gpt-5.4", effort="low"):
        text = prompt + "\n" + json.dumps(rows, ensure_ascii=False)

        def unpack(answer):
            values = answer["rows"]
            if len(values) != len(rows) or any(len(r) != width + 1 for r in values):
                raise ValueError(f"{tag}: wrong number of rows or fields")
            result = {str(r[0]): r[1:] for r in values}
            if set(result) != {str(r[0]) for r in rows}:
                raise ValueError(f"{tag}: mismatched item IDs")
            return result

        if "/" not in model:
            return unpack(self.vision(tag, text, model=model, effort=effort))
        body = dict(
            model=model,
            messages=[dict(role="user", content=text)],
            reasoning={"effort": effort},
            response_format={"type": "json_object"},
            max_tokens=4500,
        )
        return self.request(
            tag, body, router=True, decode=lambda m, r: unpack(json.loads(m["content"]))
        )
