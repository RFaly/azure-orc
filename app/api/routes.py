from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
import app.core.config
from app.services.document import DocumentProcessor
from typing import Any, Dict, List

router = APIRouter(prefix="/api/v1")
processor = DocumentProcessor()


def _format_variables_object(variables: List[Dict[str, Any]]):
    out: Dict[str, Dict[str, Any]] = {}
    counts: Dict[str, int] = {}

    for v in variables or []:
        if not isinstance(v, dict):
            continue
        base = str(v.get("name") or "").strip() or "variable"

        if base not in counts:
            counts[base] = 1
            key = base
        else:
            counts[base] += 1
            n = counts[base]
            if n == 2 and base in out:
                first = out.pop(base)
                out[f"{base}_1"] = {**first, "nom": f"{base}_1"}
            key = f"{base}_{n}"

        out[key] = {
            "nom": key,
            "bbox": v.get("polygon") or [],
            "page": v.get("page") if v.get("page") is not None else 0,
            "valeur": v.get("value") if v.get("value") is not None else "",
            "description": v.get("description") or "",
            "type_de_variable": "boolean" if (v.get("type") == "booleen") else (v.get("type") or "string"),
        }

    return out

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
        variables_list = result.get("variables") or []
        variables_obj = _format_variables_object(variables_list)
        return {
            "success": True,
            "document_id": request.document_id,
            "variables": variables_obj,
            "stats": result.get("stats"),
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
