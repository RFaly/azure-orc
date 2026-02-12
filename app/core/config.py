import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    AZURE_DI_ENDPOINT = os.getenv("AZURE_DI_ENDPOINT")
    AZURE_DI_KEY = os.getenv("AZURE_DI_KEY")
    AZURE_DI_API_VERSION = os.getenv("AZURE_DI_API_VERSION", "2024-11-30")

    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    
    DATABASE_URL = "postgresql://user:pass@localhost:5433/llamadb"
    PGVECTOR_CONN_STRING = "postgresql://user:pass@localhost:5433/llamadb"
