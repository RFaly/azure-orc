from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
from app.services.document import DocumentProcessor

router = APIRouter(prefix="/api/v1")
processor = DocumentProcessor()

class AnalyzeRequest(BaseModel):
    document_id: str
    signed_url: str

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "document_id": "doc_123",
                "signed_url": "https://example.com/signed-url-to-document.pdf",
            }
        }
    )

@router.post(
    "/analyze",
    summary="Analyze a document (Signed URL -> Azure Document Intelligence)",
    description=(
        "Runs Azure Document Intelligence model `prebuilt-layout` using the provided signed URL and "
        "returns the JSON result (including optional `keyValuePairs` feature)."
    ),
)
async def analyze_document(request: AnalyzeRequest):
    try:
        result = await processor.process(request.document_id, request.signed_url)
        return {
            "success": True,
            "document_id": request.document_id,
            "adi_result": result
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
