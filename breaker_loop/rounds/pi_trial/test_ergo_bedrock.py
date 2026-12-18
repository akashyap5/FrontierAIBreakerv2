"""Check that the Bedrock API key works: find Ergo's model id, then ask Ergo for a joke.

Reads AWS_BEARER_TOKEN_BEDROCK (and AWS_REGION, default us-east-1) from the environment; never prints the key.
usage: python3 test_ergo_bedrock.py
"""
import json
import os
import urllib.error
import urllib.request

DEFAULT_REGION = "us-east-1"
TIMEOUT_S = 60
TEST_PROMPT = "Tell me a joke."
MAX_REPLY_TOKENS = 200
ERGO_NAME_FRAGMENT = "ergo"


def main():
    """List Ergo's model ids and inference profiles, then send the test prompt to the first one found."""
    region = os.environ.get("AWS_REGION", DEFAULT_REGION)
    model_ids = find_ergo_ids(region)
    print("region:", region, "| Ergo ids found:", model_ids)
    if not model_ids:
        return
    for model_id in model_ids:
        status, reply = send_bedrock(f"https://bedrock-runtime.{region}.amazonaws.com/model/{model_id}/converse",
                                     {"messages": [{"role": "user", "content": [{"text": TEST_PROMPT}]}],
                                      "inferenceConfig": {"maxTokens": MAX_REPLY_TOKENS}})
        print(f"{model_id}: HTTP {status}")
        print(reply_text(reply) if status == 200 else reply)
        if status == 200:
            return


def reply_text(reply):
    """Ergo's answer text, skipping its reasoning blocks; plus token usage."""
    blocks = reply["output"]["message"]["content"]
    text = "\n".join(block["text"] for block in blocks if "text" in block)
    return f"{text}\n(usage: {reply.get('usage')})"


def find_ergo_ids(region):
    """Ergo's foundation-model ids and system inference profiles in this region."""
    status, models = send_bedrock(f"https://bedrock.{region}.amazonaws.com/foundation-models")
    if status != 200:
        print("list models:", status, models)
        return []
    ids = [model["modelId"] for model in models["modelSummaries"] if ERGO_NAME_FRAGMENT in model["modelId"].lower()]
    status, profiles = send_bedrock(f"https://bedrock.{region}.amazonaws.com/inference-profiles?maxResults=1000")
    if status == 200:
        ids = [profile["inferenceProfileId"] for profile in profiles["inferenceProfileSummaries"]
               if ERGO_NAME_FRAGMENT in profile["inferenceProfileId"].lower()] + ids
    return ids


def send_bedrock(url, body=None):
    """GET (no body) or POST JSON with the bearer key; returns (HTTP status, parsed JSON or error text)."""
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                     headers={"Authorization": "Bearer " + os.environ["AWS_BEARER_TOKEN_BEDROCK"],
                                              "Content-Type": "application/json"},
                                     method="POST" if body else "GET")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400]


if __name__ == "__main__":
    main()
