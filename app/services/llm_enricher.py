import json
import os
import re
from typing import Any, Dict, List, Optional
from openai import OpenAI

class VariableEnricherLLM:
    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        max_tokens: int = 3000,
    ):
        api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ValueError("OPENAI_API_KEY is not set")

        self._client = OpenAI(api_key=api_key)
        self._model = model or os.getenv("OPENAI_MODEL", "gpt-5.2")
        env_max = os.getenv("OPENAI_MAX_TOKENS")
        if env_max:
            try:
                max_tokens = int(env_max)
            except Exception:
                pass

        self._max_tokens = max_tokens
        self._strict = os.getenv("LLM_STRICT", "0").strip().lower() in {"1", "true", "yes", "y"}
        self._system_prompt = self._load_system_prompt()

    @staticmethod
    def _load_system_prompt() -> str:
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        path = os.path.join(project_root, "prompt", "extraction_variables_document.txt")
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read().strip()
            if content:
                return content
        except Exception:
            pass

        return (
            "Tu es un expert en extraction intelligente de variables à partir de documents administratifs français. "
            "Tu dois produire UNIQUEMENT du JSON valide, sans Markdown."
        )

    @staticmethod
    def _norm_text(s: Optional[str]) -> str:
        if not s:
            return ""
        return re.sub(r"\s+", " ", str(s)).strip()

    @staticmethod
    def _normalize_boolean_value(value: Any) -> Optional[bool]:
        if isinstance(value, bool):
            return value
        v = VariableEnricherLLM._norm_text(value).lower()
        if v in {"true", "vrai", "oui", ":selected:", "x", "✓", "✔"}:
            return True
        if v in {"false", "faux", "non", ":unselected:"}:
            return False
        return None

    @staticmethod
    def _infer_type(value: str) -> str:
        v = (value or "").strip()
        if not v:
            return "string"

        low = v.lower().strip()
        if low in {":selected:", ":unselected:", "oui", "non", "true", "false", "vrai", "faux", "x", "✓", "✔"}:
            return "booleen"

        digits_only = re.sub(r"\D+", "", v)
        if len(digits_only) == 14:
            return "string"

        if re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", v, re.I):
            return "email"

        if re.search(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", v):
            return "date"

        if re.search(r"\b\d{1,3}(?:[\s\u00A0]\d{3})*(?:[\.,]\d{2})?\s?(?:€|EUR)\b", v, re.I):
            return "number"

        # Nombre "simple" court (évite de transformer adresse/CP en number)
        if re.fullmatch(r"\d{1,9}(?:[\.,]\d+)?", v):
            return "number"

        # Téléphone: signal fort uniquement (évite CP, SIRET-like, etc.)
        if v.startswith("+"):
            digits = digits_only
            if 9 <= len(digits) <= 15:
                return "telephone"
        if re.match(r"^0\d", v) and re.search(r"[\s.\-()]", v):
            digits = digits_only
            if 9 <= len(digits) <= 15:
                return "telephone"

        return "string"

    @staticmethod
    def _infer_strong_expected_type(value: str) -> Optional[str]:
        v = (value or "").strip()
        if not v:
            return None

        low = v.lower().strip()
        if low in {":selected:", ":unselected:", "oui", "non", "true", "false", "vrai", "faux", "x", "✓", "✔"}:
            return "booleen"

        if re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", v, re.I):
            return "email"

        if re.search(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", v):
            return "date"

        if re.search(r"\b\d{1,3}(?:[\s\u00A0]\d{3})*(?:[\.,]\d{2})?\s?(?:€|EUR)\b", v, re.I):
            return "number"

        # Téléphone: signal fort uniquement si +..., ou 0X.. avec séparateurs
        digits_only = re.sub(r"\D+", "", v)
        if v.startswith("+") and 9 <= len(digits_only) <= 15:
            return "telephone"
        if re.match(r"^0\d", v) and re.search(r"[\s.\-()]", v) and 9 <= len(digits_only) <= 15:
            return "telephone"

        return None

    @staticmethod
    def _validate_variables(variables: List[Dict[str, Any]], allowed_types: List[str]) -> List[str]:
        errors: List[str] = []
        if not isinstance(variables, list) or not variables:
            return ["variables must be a non-empty list"]

        for i, v in enumerate(variables):
            if not isinstance(v, dict):
                errors.append(f"variables[{i}] must be an object")
                continue

            name = VariableEnricherLLM._norm_text(v.get("name"))
            vtype = VariableEnricherLLM._norm_text(v.get("type"))
            description = VariableEnricherLLM._norm_text(v.get("description"))
            raw_value_any = v.get("value")
            value = VariableEnricherLLM._norm_text(raw_value_any)

            if not name:
                errors.append(f"variables[{i}].name is empty")
            if name.lower() in {"paragraphe", "paragraph", "selected", "unselected"}:
                errors.append(f"variables[{i}].name is forbidden (generic paragraph)")
            if vtype not in allowed_types:
                errors.append(f"variables[{i}].type must be in allowed_types")
            if not description:
                errors.append(f"variables[{i}].description is empty")
            else:
                words = [w for w in re.split(r"\s+", description) if w]
                if len(words) < 10:
                    errors.append(f"variables[{i}].description too short (<10 words)")
                if len(description) > 400:
                    errors.append(f"variables[{i}].description too long (>400 chars)")
                if description.lower().startswith("valeur extraite"):
                    errors.append(f"variables[{i}].description is generic")

            if vtype == "booleen":
                if VariableEnricherLLM._normalize_boolean_value(raw_value_any) is None:
                    errors.append(f"variables[{i}].value must be true/false for booleen")

            expected = VariableEnricherLLM._infer_strong_expected_type(value)
            if expected and vtype in allowed_types and vtype != expected:
                errors.append(f"variables[{i}].type inconsistent with value (expected {expected})")

        return errors

    @staticmethod
    def _auto_fix_types(variables: List[Dict[str, Any]], allowed_types: List[str]) -> None:
        for v in variables or []:
            if not isinstance(v, dict):
                continue
            value = VariableEnricherLLM._norm_text(v.get("value"))
            expected = VariableEnricherLLM._infer_strong_expected_type(value)
            if expected and expected in allowed_types:
                v["type"] = expected

            if VariableEnricherLLM._norm_text(v.get("type")) == "booleen":
                b = VariableEnricherLLM._normalize_boolean_value(v.get("value"))
                if b is not None:
                    v["value"] = b

    def _call_llm(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        base_kwargs: Dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.1,
        }

        attempts: List[Dict[str, Any]] = [
            {**base_kwargs, "max_completion_tokens": self._max_tokens},
            {**base_kwargs, "max_tokens": self._max_tokens},
            base_kwargs,
        ]

        last_exc: Optional[Exception] = None
        for kwargs in attempts:
            try:
                resp = self._client.chat.completions.create(**kwargs)
                content = resp.choices[0].message.content if resp.choices else ""
                return self._json_from_llm_text(content)
            except TypeError as e:
                last_exc = e
                continue
            except Exception as e:
                msg = str(e)
                if "Unsupported parameter" in msg and (
                    "max_tokens" in msg or "max_completion_tokens" in msg
                ):
                    last_exc = e
                    continue
                raise

        raise RuntimeError(f"OpenAI call failed after retries: {last_exc}")

    @staticmethod
    def _balanced_take_by_page(items: List[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
        if not items or limit <= 0:
            return []
        if len(items) <= limit:
            return items

        buckets: Dict[Optional[int], List[Dict[str, Any]]] = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            p = it.get("page") if isinstance(it.get("page"), int) else None
            buckets.setdefault(p, []).append(it)

        pages_sorted = sorted([p for p in buckets.keys() if p is not None])
        if None in buckets:
            pages_sorted.append(None)

        idx: Dict[Optional[int], int] = {p: 0 for p in pages_sorted}
        selected: List[Dict[str, Any]] = []
        while len(selected) < limit:
            progressed = False
            for p in pages_sorted:
                i = idx.get(p, 0)
                arr = buckets.get(p) or []
                if i >= len(arr):
                    continue
                selected.append(arr[i])
                idx[p] = i + 1
                progressed = True
                if len(selected) >= limit:
                    break
            if not progressed:
                break

        return selected

    @staticmethod
    def _dedupe_variables(variables: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        seen = set()
        out: List[Dict[str, Any]] = []
        for v in variables:
            if not isinstance(v, dict):
                continue
            name = VariableEnricherLLM._norm_text(v.get("name")).lower()
            value = VariableEnricherLLM._norm_text(v.get("value")).lower()
            page = v.get("page")
            key = (name, value, page)
            if key in seen:
                continue
            seen.add(key)
            out.append(v)
        return out

    @staticmethod
    def _json_from_llm_text(text: str) -> Dict[str, Any]:
        t = (text or "").strip()
        try:
            return json.loads(t)
        except Exception:
            pass

        start = t.find("{")
        end = t.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(t[start : end + 1])
        raise ValueError("LLM response is not valid JSON")

    @staticmethod
    def fallback_variables(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return []

    def enrich(self, candidates_compact: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        allowed_types = ["string", "number", "date", "email", "telephone", "booleen", "image", "signature"]

        chunk_size = 0
        env_chunk = os.getenv("LLM_CANDIDATES_CHUNK_SIZE", "")
        if env_chunk:
            try:
                chunk_size = int(env_chunk)
            except Exception:
                chunk_size = 0

        if chunk_size <= 0:
            chunk_size = 120

        all_vars: List[Dict[str, Any]] = []

        context_limit = 45
        env_ctx = os.getenv("LLM_CONTEXT_CANDIDATES_LIMIT", "")
        if env_ctx:
            try:
                context_limit = int(env_ctx)
            except Exception:
                context_limit = 45
        context_limit = max(10, min(context_limit, 120))

        context_candidates = [c for c in candidates_compact if c.get("context_only")]
        extraction_candidates = [c for c in candidates_compact if not c.get("context_only")]
        if not extraction_candidates:
            extraction_candidates = context_candidates

        global_context = self._balanced_take_by_page((extraction_candidates + context_candidates), context_limit)
        chunks = [extraction_candidates]
        if len(extraction_candidates) > chunk_size:
            chunks = [
                extraction_candidates[i : i + chunk_size] for i in range(0, len(extraction_candidates), chunk_size)
            ]

        for chunk in chunks:
            balanced_context = self._balanced_take_by_page(context_candidates, context_limit)
            payload = {
                "allowed_types": allowed_types,
                "candidates": chunk,
                "context_candidates": balanced_context,
            }

            messages = [
                {
                    "role": "system",
                    "content": self._system_prompt,
                },
                {
                    "role": "user",
                    "content": (
                        "Génère la sortie EXACTEMENT au format {\"variables\": [ ... ]}.\n"
                        "Tes valeurs doivent provenir des candidats (raw_value) ou d'un split d'une raw_value.\n\n"
                        "Contraintes description: au moins 10 mots, métier, une seule phrase, non générique, sans commencer par 'Valeur extraite', et idéalement < 250 caractères.\n\n"
                        f"Contexte global (extrait du document, JSON):\n{json.dumps(global_context, ensure_ascii=False)}\n\n"
                        f"Entrée (JSON):\n{json.dumps(payload, ensure_ascii=False)}"
                    ),
                },
            ]

            data = self._call_llm(messages)
            variables = data.get("variables")
            if not isinstance(variables, list):
                raise ValueError("LLM JSON must contain a 'variables' list")

            self._auto_fix_types(variables, allowed_types)
            errors = self._validate_variables(variables, allowed_types)
            if errors:
                repair_messages = [
                    {
                        "role": "system",
                        "content": "Tu corriges une sortie JSON d'extraction de variables. Retourne UNIQUEMENT un JSON valide, sans Markdown.",
                    },
                    {
                        "role": "user",
                        "content": (
                            "Ta réponse précédente ne respecte pas les contraintes. Corrige-la sans perdre d'informations.\n\n"
                            "Contraintes: sortie STRICTE au format {\"variables\": [ ... ]}. Chaque variable DOIT avoir name, value, description, type, page, polygon.\n"
                            "- type doit être dans allowed_types.\n"
                            "- description doit être NON VIDE, métier, 10 à 20 mots, et ne doit pas commencer par 'Valeur extraite'.\n"
                            "- INTERDIT: name='paragraphe' (ou équivalent), name='selected'/'unselected', et value=paragraphe entier.\n\n"
                            f"allowed_types: {json.dumps(allowed_types, ensure_ascii=False)}\n\n"
                            f"Erreurs à corriger: {json.dumps(errors, ensure_ascii=False)}\n\n"
                            "Candidats (JSON):\n"
                            f"{json.dumps(payload, ensure_ascii=False)}\n\n"
                            "Sortie précédente (JSON) à corriger: \n"
                            f"{json.dumps(data, ensure_ascii=False)}\n"
                        ),
                    },
                ]
                data = self._call_llm(repair_messages)
                variables = data.get("variables")
                if not isinstance(variables, list):
                    raise ValueError("LLM JSON must contain a 'variables' list")

                self._auto_fix_types(variables, allowed_types)
                errors = self._validate_variables(variables, allowed_types)

                desc_attempts = 0
                while errors and desc_attempts < 2:
                    only_desc_bool_errors = True
                    for e in errors:
                        if ("description" not in e) and ("booleen" not in e):
                            only_desc_bool_errors = False
                            break
                    if not only_desc_bool_errors:
                        break
                    desc_attempts += 1
                    desc_only_messages = [
                        {
                            "role": "system",
                            "content": "Tu corriges une sortie JSON d'extraction. Retourne UNIQUEMENT un JSON valide, sans Markdown.",
                        },
                        {
                            "role": "user",
                            "content": (
                                "Corrige UNIQUEMENT: (a) les descriptions trop courtes/trop longues/génériques, (b) les valeurs booleennes invalides.\n"
                                "Ne change PAS: name, type, page, polygon.\n"
                                "Ne change PAS: value, sauf si type=booleen (la mettre en true/false).\n"
                                "Règles description: EXACTEMENT une phrase en français, 12 à 30 mots (compte les mots), métier, pas 'Valeur extraite'.\n"
                                "Règles booleen: value doit être true ou false.\n"
                                "N'invente jamais de nouvelles variables ni de nouvelles values.\n\n"
                                f"allowed_types: {json.dumps(allowed_types, ensure_ascii=False)}\n\n"
                                f"Contexte global (extrait du document, JSON):\n{json.dumps(global_context, ensure_ascii=False)}\n\n"
                                f"Candidats (JSON):\n{json.dumps(payload, ensure_ascii=False)}\n\n"
                                f"Erreurs à corriger: {json.dumps(errors, ensure_ascii=False)}\n\n"
                                "Sortie (JSON) à corriger: \n"
                                f"{json.dumps(data, ensure_ascii=False)}\n"
                            ),
                        },
                    ]
                    data = self._call_llm(desc_only_messages)
                    variables = data.get("variables")
                    if not isinstance(variables, list):
                        raise ValueError("LLM JSON must contain a 'variables' list")

                    self._auto_fix_types(variables, allowed_types)
                    errors = self._validate_variables(variables, allowed_types)
                if errors and self._strict:
                    raise ValueError(f"LLM output invalid after repair: {errors}")

            for v in variables:
                if not isinstance(v, dict):
                    continue

                name = self._norm_text(v.get("name"))
                value = self._norm_text(v.get("value"))
                description = self._norm_text(v.get("description"))
                vtype = self._norm_text(v.get("type"))

                if vtype == "booleen":
                    b = self._normalize_boolean_value(v.get("value"))
                    if b is None:
                        if self._strict:
                            raise ValueError("LLM returned invalid booleen value")
                        continue
                    value = b

                if not description:
                    if self._strict:
                        raise ValueError("LLM returned empty description")
                    continue

                # Protection: ne jamais renvoyer les variables génériques issues des paragraphes
                if name.lower() in {"paragraphe", "paragraph"} or description.lower().startswith("valeur extraite"):
                    if self._strict:
                        raise ValueError("LLM returned generic paragraph output")
                    continue

                if vtype not in allowed_types:
                    if self._strict:
                        raise ValueError("LLM returned invalid type")
                    vtype = self._infer_type(value)

                all_vars.append(
                    {
                        "name": name,
                        "value": value,
                        "description": description,
                        "type": vtype,
                        "page": v.get("page"),
                        "polygon": v.get("polygon"),
                    }
                )

        return self._dedupe_variables(all_vars)
