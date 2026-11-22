"""RAG for the outfit assistant: retrieval, evidence check and grounded generation.

It sits on top of ``src/infra`` (the Chroma index) and follows the stages of the
course notebooks (``RAG_Chroma_Colab``): search -> context -> answer.

* ``retriever``  - from what the assistant understood to the sources it grounds on.
* ``evidence``   - does the corpus cover the occasion the user asked about?
* ``prompt``     - the augmented prompt: instructions + sources + verified data.
* ``generator``  - the LLM call (Groq) and the citations of the answer.
* ``evaluation`` - Recall@k and MRR, as in section 7 of the Chroma notebook.

The package reads only ``data/`` through the index and never the evaluation's
ground truth (``eval/fixtures/``).
"""
