import os
import json
import re
from typing import Dict, Any, List
import time
import asyncio
from pathlib import Path
from datetime import datetime

from app.services.adi_client import AzureDocumentIntelligenceService
from app.services.candidate_builder import CandidateBuilder
from app.services.llm_enricher import VariableEnricherLLM

class DocumentProcessor:
    def __init__(self):
        self._adi = AzureDocumentIntelligenceService()
        self._candidates = CandidateBuilder()
        self._llm = VariableEnricherLLM()
        self._llm_strict = os.getenv("LLM_STRICT", "0").strip().lower() in {"1", "true", "yes", "y"}

    async def process(self, document_id: str, signed_url: str) -> Dict[str, Any]:
        print(f"[DEBUG] Analyzing: {signed_url[:100]}...")
        adi_analysis = self._adi.analyze_layout(signed_url, features=["keyValuePairs"])

        try:
            ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
            safe_document_id = re.sub(r"[^A-Za-z0-9._-]+", "_", str(document_id))
            repo_root = Path(__file__).resolve().parents[2]
            tmp_dir = repo_root / "tmp"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            out_path = tmp_dir / f"adi_{safe_document_id}_{ts}.json"
            out_path.write_text(json.dumps(adi_analysis, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            print(f"[WARN] Failed to write ADI raw output to project tmp/: {e}")

        pages = adi_analysis.get("pages") or []
        n_pages = len([p for p in pages if isinstance(p, dict)])

        candidates: List[Dict[str, Any]] = []
        candidates.extend(self._candidates.from_content_excerpt(adi_analysis))
        candidates.extend(self._candidates.from_sections_excerpt(adi_analysis))
        if hasattr(self._candidates, "from_pages_excerpt"):
            candidates.extend(self._candidates.from_pages_excerpt(adi_analysis))
        candidates.extend(self._candidates.from_key_value_pairs(adi_analysis))
        candidates.extend(self._candidates.from_selection_marks(adi_analysis))
        candidates.extend(self._candidates.from_tables(adi_analysis))
        candidates.extend(self._candidates.from_paragraphs(adi_analysis))
        candidates.extend(self._candidates.from_lines_regex(adi_analysis))

        per_page_target = 12
        dynamic_limit = max(220, n_pages * per_page_target)
        dynamic_limit = min(dynamic_limit, 1400)
        candidates = CandidateBuilder.dedupe(candidates, limit=dynamic_limit)

        compact = CandidateBuilder.compact_for_llm(candidates)

        try:
            variables = await asyncio.to_thread(self._llm.enrich, compact)
        except Exception as e:
            print(f"[ERROR] LLM enrichment failed, using fallback variables: {e}")
            if self._llm_strict:
                raise
            variables = VariableEnricherLLM.fallback_variables(candidates)

        return {
            "document_id": document_id,
            "signed_url": signed_url,
            "status": "completed",
            "timestamp": time.time(),
            "variables": variables,
            "stats": {
                "adi_keyValuePairs": len(adi_analysis.get("keyValuePairs") or []),
                "candidates": len(candidates),
                "variables": len(variables),
            },
        }
