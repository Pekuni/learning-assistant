# Placeholder: custom or fine-tuned embedding model.
#
# The main pipeline uses ZhipuAI embedding (see knowledge.index.store and knowledge.index.embedding).
# To use a custom or fine-tuned embedding model:
#   - Implement an Embeddings-like interface (embed_documents, embed_query),
#   - Replace the embedding_function in get_vector_store() / add_documents(),
#   - Or inject via config / env (e.g. EMBEDDING_MODEL pointing to a local or custom endpoint).
# This file is a placeholder; no implementation here.
