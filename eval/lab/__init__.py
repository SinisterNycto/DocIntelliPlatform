"""Offline retrieval lab: screens retrieval configurations without Pinecone, MongoDB or an LLM.

It runs the app's own chunker, embedder adapters, fusion and reranker over the eval corpora in
memory. Numbers from here are screening results; the committed truth is the black-box stack
run (see eval/README.md).
"""
