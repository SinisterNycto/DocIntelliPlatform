import logging
import os
from functools import cache

from app.core.config import settings

logger = logging.getLogger(__name__)


class VectorStoreManager:
    def __init__(self):
        self.index_name = settings.PINECONE_INDEX_NAME
        self._embeddings = None

        # Pinecone vector store relies on the PINECONE_API_KEY env variable
        if settings.PINECONE_API_KEY:
            os.environ["PINECONE_API_KEY"] = settings.PINECONE_API_KEY

    @property
    def embeddings(self):
        """Load the embedding model on first use so importing the app stays cheap."""
        if self._embeddings is None:
            from langchain_huggingface import HuggingFaceEmbeddings

            self._embeddings = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")
        return self._embeddings

    def get_store(self, project_id: str):
        if not settings.PINECONE_API_KEY:
            logger.error("PINECONE_API_KEY is not set.")
            return None

        from langchain_pinecone import PineconeVectorStore

        return PineconeVectorStore(
            index_name=self.index_name,
            embedding=self.embeddings,
            namespace=project_id
        )

    def add_texts(self, project_id: str, texts: list[str], metadatas: list[dict] = None):
        store = self.get_store(project_id)
        if store:
            store.add_texts(texts, metadatas=metadatas)
        else:
            logger.error("Failed to add texts: Pinecone store could not be initialized.")

    def delete_by_source(self, project_id: str, source: str):
        """Remove chunks for one uploaded file or URL. Existing vectors are stored under source."""
        if not settings.PINECONE_API_KEY or not source:
            logger.error("Cannot delete vectors without a Pinecone key and a source.")
            return
        try:
            from pinecone import Pinecone
            index = Pinecone(api_key=settings.PINECONE_API_KEY).Index(self.index_name)
            index.delete(filter={"source": {"$eq": source}}, namespace=project_id)
            logger.info(f"Deleted vectors for source {source} in namespace {project_id}")
        except Exception as e:
            logger.error(f"Error deleting vectors for {source} in {project_id}: {e}")

    def delete_namespace(self, project_id: str):
        store = self.get_store(project_id)
        if store:
            try:
                store.delete(delete_all=True, namespace=project_id)
                logger.info(f"Deleted Pinecone namespace: {project_id}")
            except Exception as e:
                logger.error(f"Error deleting namespace {project_id}: {e}")
        else:
            logger.error("Failed to delete namespace: Pinecone store could not be initialized.")


@cache
def get_vector_store_manager() -> VectorStoreManager:
    return VectorStoreManager()
