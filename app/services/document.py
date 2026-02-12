import os
from urllib.parse import urlparse
from typing import Dict, Any
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
from azure.core.credentials import AzureKeyCredential
from azure.core.exceptions import HttpResponseError
import time

class DocumentProcessor:
    def __init__(self):
        # Azure DI Client
        endpoint = os.getenv("AZURE_DI_ENDPOINT")
        key = os.getenv("AZURE_DI_KEY")
        if not endpoint:
            raise ValueError("AZURE_DI_ENDPOINT is not set")
        if not key:
            raise ValueError("AZURE_DI_KEY is not set")

        # CORRECTION #1 : Appel DIRECT (pas self)
        endpoint = DocumentProcessor._normalize_azure_endpoint(endpoint)  # ← STATIC
        print(f"[DEBUG] AZURE endpoint: {endpoint}")
        
        self._di_api_version = "2024-11-30"
        print(f"[DEBUG] API version: {self._di_api_version}")
        
        try:
            self.client = DocumentIntelligenceClient(
                endpoint=endpoint,
                credential=AzureKeyCredential(key),
                api_version=self._di_api_version,
            )
            print("[DEBUG] Azure DI client created OK!")
        except Exception as e:
            print(f"[ERROR] Client creation failed: {e}")
            raise

    @staticmethod  # ← STATIC METHOD
    def _normalize_azure_endpoint(endpoint: str) -> str:
        e = endpoint.strip()
        parsed = urlparse(e)
        if not parsed.scheme and parsed.path and "." in parsed.path and not parsed.netloc:
            e = f"https://{parsed.path}"
            parsed = urlparse(e)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
        return e.rstrip("/")

    async def process(self, document_id: str, signed_url: str) -> Dict[str, Any]:
        if not signed_url:
            raise ValueError("signed_url is required")
        try:
            print(f"[DEBUG] Analyzing: {signed_url[:100]}...")
            poller = self.client.begin_analyze_document(
                model_id="prebuilt-layout",
                analyze_request=AnalyzeDocumentRequest(url_source=signed_url),
                features=["keyValuePairs"],
            )
            result = poller.result()
            print("[DEBUG] Azure DI analysis completed!")
        except HttpResponseError as e:
            print(f"[ERROR] Azure DI HTTP {e.status_code}: {e.message}")
            raise RuntimeError(f"Azure DI failed: {str(e)}") from e

        return {
            "document_id": document_id,
            "signed_url": signed_url,
            "adi_analysis": result.as_dict(),
            "status": "completed",
            "timestamp": time.time(),
        }
