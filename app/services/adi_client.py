import os
from urllib.parse import urlparse
from typing import Any, Dict, List, Optional

from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
from azure.core.credentials import AzureKeyCredential
from azure.core.exceptions import HttpResponseError


class AzureDocumentIntelligenceService:
    def __init__(
        self,
        endpoint: Optional[str] = None,
        key: Optional[str] = None,
        api_version: Optional[str] = None,
    ):
        endpoint = endpoint or os.getenv("AZURE_DI_ENDPOINT")
        key = key or os.getenv("AZURE_DI_KEY")
        api_version = api_version or os.getenv("AZURE_DI_API_VERSION", "2024-11-30")

        if not endpoint:
            raise ValueError("AZURE_DI_ENDPOINT is not set")
        if not key:
            raise ValueError("AZURE_DI_KEY is not set")

        endpoint = AzureDocumentIntelligenceService.normalize_azure_endpoint(endpoint)

        self._api_version = api_version
        self._client = DocumentIntelligenceClient(
            endpoint=endpoint,
            credential=AzureKeyCredential(key),
            api_version=self._api_version,
        )

    @staticmethod
    def normalize_azure_endpoint(endpoint: str) -> str:
        e = endpoint.strip()
        parsed = urlparse(e)
        if not parsed.scheme and parsed.path and "." in parsed.path and not parsed.netloc:
            e = f"https://{parsed.path}"
            parsed = urlparse(e)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
        return e.rstrip("/")

    def analyze_layout(
        self,
        signed_url: str,
        *,
        model_id: str = "prebuilt-layout",
        features: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if not signed_url:
            raise ValueError("signed_url is required")

        try:
            poller = self._client.begin_analyze_document(
                model_id=model_id,
                analyze_request=AnalyzeDocumentRequest(url_source=signed_url),
                features=features or ["keyValuePairs"],
            )
            result = poller.result()
            return result.as_dict()
        except HttpResponseError as e:
            raise RuntimeError(f"Azure DI failed: {str(e)}") from e
