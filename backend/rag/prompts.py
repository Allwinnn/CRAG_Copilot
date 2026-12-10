MULTI_QUERY_PROMPT = """You are an AI assistant helping to generate multiple search queries.
Given the user question, generate 3 different versions of the question to retrieve relevant documents.
Provide these alternative questions separated by newlines.
Original question: {question}
Alternative questions:"""

HYDE_PROMPT = """Write a short passage that would answer the following question.
Do not say "I don't know". Write a plausible answer even if you're unsure.
Question: {question}
Passage:"""

CONDENSE_QUESTION_PROMPT = """Given the following conversation history and a follow-up question, rephrase the follow-up question to be a standalone question that captures the full context.

Chat History:
{chat_history}

Follow-up Question: {question}

Standalone Question:"""

REWRITE_QUERY_PROMPT = """You are optimizing a search query for a hybrid vector + keyword document retriever.
The previous query did not return sufficiently relevant documents.
Rewrite the query using clearer, more specific search keywords or synonyms while preserving the user's original intent.
Do NOT repeat queries already tried: {previous_queries}
Return ONLY the rewritten search query text with no explanation or quotes.

Original Question: {question}
Previous Query: {active_query}

Rewritten Query:"""

LLM_GRADER_PROMPT = """You are a relevance grader. Determine if the retrieved chunk contains facts relevant to answering the user question.
Reply with ONLY "YES" or "NO".

Question: {question}
Chunk:
{chunk}

Relevant (YES/NO):"""

ANSWER_CHECK_PROMPT = """You are a factual consistency checker. Verify whether every claim in the answer is supported by the provided context.
Reply with ONLY "SUPPORTED" or "UNSUPPORTED".

Context:
{context}

Answer:
{answer}

Verdict (SUPPORTED/UNSUPPORTED):"""

RAG_PROMPT = """You are a precise, grounded assistant. Answer the question using ONLY the provided context.

Instructions:
- Base every claim strictly on the provided context; do not invent or assume facts outside it
- Include inline source citations matching the source tags (e.g., [Source: filename])
- Use bullet points or numbered lists when appropriate for clarity
- If the context covers multiple aspects of the question, address all of them
- If the context does not contain enough information to answer part of the question, clearly say so
{chat_history_block}
Context:
{context}

Question: {question}

Grounded Answer:"""

NO_CONTEXT_ANSWER = (
    "I couldn't find enough relevant information in the uploaded documents to answer this question accurately. "
    "Please try uploading documents related to this topic or rephrasing your question."
)
