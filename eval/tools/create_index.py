"""Create the dedicated eval index (all-MiniLM-L6-v2: 384 dims, cosine) if it is missing.

Usage (from eval/, with PINECONE_API_KEY in the environment): python -m tools.create_index
"""

import os
import sys
import time

INDEX = "docintelli-eval"
DIMENSION = 384


def main() -> None:
    from pinecone import Pinecone, ServerlessSpec

    api_key = os.environ.get("PINECONE_API_KEY")
    if not api_key:
        sys.exit("PINECONE_API_KEY is not set")
    pc = Pinecone(api_key=api_key)
    if not pc.has_index(INDEX):
        pc.create_index(
            name=INDEX,
            dimension=DIMENSION,
            metric="cosine",
            spec=ServerlessSpec(cloud="aws", region="us-east-1"),
        )
    for _ in range(60):
        if pc.describe_index(INDEX).status["ready"]:
            print(f"{INDEX}: ready")
            return
        time.sleep(2)
    sys.exit(f"{INDEX}: not ready after 120 s")


if __name__ == "__main__":
    main()
