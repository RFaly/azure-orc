import re
from typing import Any, Dict, List, Optional, Tuple


class CandidateBuilder:
    def __init__(
        self,
        *,
        tables_limit: int = 160,
        paragraphs_limit: int = 160,
        regex_limit: int = 160,
        selection_marks_limit: int = 180,
        total_limit: int = 220,
    ):
        self._tables_limit = tables_limit
        self._paragraphs_limit = paragraphs_limit
        self._regex_limit = regex_limit
        self._selection_marks_limit = selection_marks_limit
        self._total_limit = total_limit

    @staticmethod
    def _norm_text(s: Optional[str]) -> str:
        if not s:
            return ""
        return re.sub(r"\s+", " ", str(s)).strip()

    @staticmethod
    def _is_placeholder_value(s: Optional[str]) -> bool:
        t = CandidateBuilder._norm_text(s)
        if not t:
            return False
        low = t.lower()
        if re.search(r"\b[àa]\s*compl[ée]ter\b", low) or re.search(r"\b[àa]\s*renseigner\b", low) or re.search(r"\b[àa]\s*pr[ée]ciser\b", low) or re.search(r"\b[àa]\s*remplir\b", low):
            return True
        # Ex: "........", "____", "- - - -", ". . . .", "… …"
        return bool(re.fullmatch(r"[\s._\-·•…]{4,}", t))

    @staticmethod
    def _normalize_placeholder_to_empty(s: Optional[str]) -> str:
        t = CandidateBuilder._norm_text(s)
        return "" if CandidateBuilder._is_placeholder_value(t) else t

    @staticmethod
    def _safe_get_polygon(obj: Dict[str, Any]) -> Optional[List[float]]:
        bounding_regions = obj.get("boundingRegions") or []
        if not bounding_regions:
            return None
        polygon = bounding_regions[0].get("polygon")
        if isinstance(polygon, list) and polygon:
            return polygon
        return None

    @staticmethod
    def _safe_get_page(obj: Dict[str, Any]) -> Optional[int]:
        bounding_regions = obj.get("boundingRegions") or []
        if not bounding_regions:
            return None
        page = bounding_regions[0].get("pageNumber")
        if isinstance(page, int):
            return page
        return None

    @staticmethod
    def _polygon_center(polygon: Optional[List[float]]) -> Optional[Tuple[float, float]]:
        if not isinstance(polygon, list) or len(polygon) < 2:
            return None
        xs = []
        ys = []
        for i, n in enumerate(polygon):
            try:
                f = float(n)
            except Exception:
                return None
            if i % 2 == 0:
                xs.append(f)
            else:
                ys.append(f)
        if not xs or not ys:
            return None
        return (sum(xs) / len(xs), sum(ys) / len(ys))

    @staticmethod
    def _nearest_line_text(page: Dict[str, Any], center: Tuple[float, float]) -> str:
        best = ""
        best_d2: Optional[float] = None
        for line in (page.get("lines") or [])[:220]:
            poly = line.get("polygon") if isinstance(line.get("polygon"), list) else None
            c = CandidateBuilder._polygon_center(poly)
            if not c:
                continue
            dx = c[0] - center[0]
            dy = c[1] - center[1]
            d2 = dx * dx + dy * dy
            if best_d2 is None or d2 < best_d2:
                txt = CandidateBuilder._norm_text(line.get("content"))
                if txt and len(txt) <= 140:
                    best_d2 = d2
                    best = txt
        return best

    def from_selection_marks(self, adi_analysis: Dict[str, Any]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        pages = adi_analysis.get("pages") or []
        n_pages = len([p for p in pages if isinstance(p, dict)])
        per_page_limit = max(6, int(self._selection_marks_limit / max(1, n_pages)))
        per_page_counts: Dict[int, int] = {}
        for page in pages:
            if not isinstance(page, dict):
                continue
            page_number = page.get("pageNumber")
            if isinstance(page_number, int) and per_page_counts.get(page_number, 0) >= per_page_limit:
                continue
            for sm in (page.get("selectionMarks") or []):
                if len(out) >= self._selection_marks_limit:
                    break
                if not isinstance(sm, dict):
                    continue
                poly = sm.get("polygon") if isinstance(sm.get("polygon"), list) else None
                center = self._polygon_center(poly)
                label = self._nearest_line_text(page, center) if center else ""

                state = str(sm.get("state") or "").lower().strip()
                if state == "selected":
                    raw_value = ":selected:"
                elif state == "unselected":
                    raw_value = ":unselected:"
                else:
                    continue

                out.append(
                    {
                        "raw_key": label or "Checkbox",
                        "raw_value": raw_value,
                        "page": page_number if isinstance(page_number, int) else None,
                        "polygon": poly,
                        "source": "selection_mark",
                        "context_only": False,
                    }
                )

                if isinstance(page_number, int):
                    per_page_counts[page_number] = per_page_counts.get(page_number, 0) + 1
                    if per_page_counts[page_number] >= per_page_limit:
                        break

        return out

    @staticmethod
    def _extract_inline_key_values(text: str) -> List[Tuple[str, str]]:
        t = CandidateBuilder._norm_text(text)
        if not t or ":" not in t:
            return []

        label_re = re.compile(r"(?P<k>[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9'’().\- /]{1,60})\s*:")
        matches = list(label_re.finditer(t))
        if not matches:
            return []

        out: List[Tuple[str, str]] = []
        for i, m in enumerate(matches):
            key = CandidateBuilder._norm_text(m.group("k"))
            val_start = m.end()
            val_end = matches[i + 1].start() if i + 1 < len(matches) else len(t)
            val = CandidateBuilder._norm_text(t[val_start:val_end])
            if not key or not val:
                continue
            if len(key) > 70 or len(val) > 260:
                continue
            out.append((key + ":", val))

        if len(out) >= 2:
            return out
        if len(out) == 1:
            k, v = out[0]
            if len(k) <= 32 and len(v) <= 120 and (re.search(r"[@\d%€]", v) or CandidateBuilder._is_placeholder_value(v)):
                return out
        return []

    @staticmethod
    def _collect_element_indexes(adi_analysis: Dict[str, Any]) -> Tuple[Optional[set[int]], Optional[set[int]]]:
        cached = adi_analysis.get("__candidate_builder_element_indexes") if isinstance(adi_analysis, dict) else None
        if isinstance(cached, dict):
            p = cached.get("paragraphs")
            t = cached.get("tables")
            if (p is None or isinstance(p, set)) and (t is None or isinstance(t, set)):
                return p, t

        paragraphs_idx: set[int] = set()
        tables_idx: set[int] = set()

        def add_element_path(p: str) -> None:
            if not isinstance(p, str):
                return
            parts = p.strip().split("/")
            if len(parts) < 3:
                return
            kind = parts[-2]
            try:
                idx = int(parts[-1])
            except Exception:
                return
            if kind == "paragraphs":
                paragraphs_idx.add(idx)
            elif kind == "tables":
                tables_idx.add(idx)

        for section in (adi_analysis.get("sections") or []):
            for el in (section.get("elements") or []):
                add_element_path(el)

        for fig in (adi_analysis.get("figures") or []):
            for el in (fig.get("elements") or []):
                add_element_path(el)

        if not paragraphs_idx and not tables_idx:
            if isinstance(adi_analysis, dict):
                adi_analysis["__candidate_builder_element_indexes"] = {"paragraphs": None, "tables": None}
            return None, None

        out_p = paragraphs_idx or None
        out_t = tables_idx or None
        if isinstance(adi_analysis, dict):
            adi_analysis["__candidate_builder_element_indexes"] = {"paragraphs": out_p, "tables": out_t}
        return out_p, out_t

    def from_content_excerpt(self, adi_analysis: Dict[str, Any], *, max_chars: int = 2500) -> List[Dict[str, Any]]:
        content = self._norm_text(adi_analysis.get("content"))
        if not content:
            return []
        return [
            {
                "raw_key": "Document",
                "raw_value": content[:max_chars],
                "page": None,
                "polygon": None,
                "source": "document_content",
                "context_only": True,
            }
        ]

    def from_sections_excerpt(
        self,
        adi_analysis: Dict[str, Any],
        *,
        max_sections: int = 3,
        max_chars_per_section: int = 900,
        max_total_chars: int = 2000,
    ) -> List[Dict[str, Any]]:
        content = adi_analysis.get("content")
        if not isinstance(content, str) or not content:
            return []

        sections = adi_analysis.get("sections") or []
        if not isinstance(sections, list) or not sections:
            return []

        out: List[Dict[str, Any]] = []
        total = 0
        for i, s in enumerate(sections[:max_sections]):
            spans = s.get("spans") or []
            if not isinstance(spans, list) or not spans:
                continue

            parts: List[str] = []
            for sp in spans[:4]:
                off = sp.get("offset")
                ln = sp.get("length")
                if not isinstance(off, int) or not isinstance(ln, int) or ln <= 0:
                    continue
                piece = content[off : off + ln]
                if piece:
                    parts.append(piece)

            text = self._norm_text(" ".join(parts))
            if not text:
                continue
            text = text[:max_chars_per_section]
            if total + len(text) > max_total_chars:
                break

            out.append(
                {
                    "raw_key": "Section",
                    "raw_value": text,
                    "page": None,
                    "polygon": None,
                    "source": f"sections_excerpt_{i}",
                    "context_only": True,
                }
            )
            total += len(text)

        return out

    def from_key_value_pairs(self, adi_analysis: Dict[str, Any]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for kv in (adi_analysis.get("keyValuePairs") or []):
            key_obj = kv.get("key") or {}
            value_obj = kv.get("value") or {}

            raw_key = self._norm_text(key_obj.get("content"))
            raw_value = self._normalize_placeholder_to_empty(value_obj.get("content"))
            if not raw_key and not raw_value:
                continue

            page = self._safe_get_page(value_obj) or self._safe_get_page(key_obj)
            polygon = self._safe_get_polygon(value_obj) or self._safe_get_polygon(key_obj)

            out.append(
                {
                    "raw_key": raw_key,
                    "raw_value": raw_value,
                    "page": page,
                    "polygon": polygon,
                    "source": "adi_keyValuePairs",
                    "confidence": kv.get("confidence"),
                }
            )
        return out

    def from_paragraphs(self, adi_analysis: Dict[str, Any]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        allowed_paragraphs, _ = self._collect_element_indexes(adi_analysis)
        paragraphs = adi_analysis.get("paragraphs") or []
        pages = adi_analysis.get("pages") or []
        n_pages = len([p for p in pages if isinstance(p, dict)])
        per_page_limit = max(8, int(self._paragraphs_limit / max(1, n_pages)))
        per_page_counts: Dict[int, int] = {}

        email_re = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
        amount_re = re.compile(r"\b\d{1,3}(?:[\s\u00A0]\d{3})*(?:[\.,]\d{2})?\s?(?:€|EUR)\b", re.I)
        date_re = re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b")
        siret_re = re.compile(r"\b\d{14}\b")
        bracket_placeholder_re = re.compile(
            r"(?P<k>.{3,140}?)\s*\[\s*[àa]\s*(?:compl[ée]ter|renseigner|pr[ée]ciser|remplir)[^\]]*\]",
            re.I,
        )
        for p_i, p in enumerate(paragraphs):
            content = self._norm_text(p.get("content"))
            if not content:
                continue

            if allowed_paragraphs is not None and p_i not in allowed_paragraphs:
                low = content.lower()
                digits_only = re.sub(r"\D+", "", content)
                has_strong = (
                    ":" in content
                    or "@" in content
                    or "€" in content
                    or "eur" in low
                    or email_re.search(content)
                    or amount_re.search(content)
                    or date_re.search(content)
                    or (len(digits_only) >= 14 and siret_re.search(content))
                )
                if not has_strong:
                    continue

            page = self._safe_get_page(p)
            polygon = self._safe_get_polygon(p)
            if isinstance(page, int) and per_page_counts.get(page, 0) >= per_page_limit:
                continue

            m_bp = bracket_placeholder_re.search(content)
            if m_bp:
                k = self._norm_text(m_bp.group("k"))
                if k and len(k) <= 80:
                    out.append(
                        {
                            "raw_key": k,
                            "raw_value": "",
                            "page": page,
                            "polygon": polygon,
                            "source": "paragraph_bracket_placeholder",
                            "context_only": False,
                        }
                    )
                    if isinstance(page, int):
                        per_page_counts[page] = per_page_counts.get(page, 0) + 1
                        if per_page_counts[page] >= per_page_limit:
                            continue

            inline_kvs = self._extract_inline_key_values(content)
            if inline_kvs:
                for k, v in inline_kvs:
                    if len(out) >= self._paragraphs_limit:
                        break
                    out.append(
                        {
                            "raw_key": k,
                            "raw_value": self._normalize_placeholder_to_empty(v),
                            "page": page,
                            "polygon": polygon,
                            "source": "paragraph_inline_kv",
                            "context_only": False,
                        }
                    )
                    if isinstance(page, int):
                        per_page_counts[page] = per_page_counts.get(page, 0) + 1
                continue

            if ":" in content and len(content) <= 220:
                parts = [x.strip() for x in content.split(":" )]
                if len(parts) >= 2:
                    key = parts[0]
                    rest = ":".join(parts[1:]).strip()
                    if key and rest:
                        out.append(
                            {
                                "raw_key": key + ":",
                                "raw_value": self._normalize_placeholder_to_empty(rest),
                                "page": page,
                                "polygon": polygon,
                                "source": "paragraph_colon",
                                "context_only": False,
                            }
                        )
                        if isinstance(page, int):
                            per_page_counts[page] = per_page_counts.get(page, 0) + 1
                        continue

            out.append(
                {
                    "raw_key": "Paragraphe",
                    "raw_value": content,
                    "page": page,
                    "polygon": polygon,
                    "source": "paragraph",
                    "context_only": True,
                }
            )
            if isinstance(page, int):
                per_page_counts[page] = per_page_counts.get(page, 0) + 1
        return out

    def from_tables(self, adi_analysis: Dict[str, Any]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        _, allowed_tables = self._collect_element_indexes(adi_analysis)
        tables = adi_analysis.get("tables") or []
        pages = adi_analysis.get("pages") or []
        n_pages = len([p for p in pages if isinstance(p, dict)])
        per_page_limit = max(8, int(self._tables_limit / max(1, n_pages)))
        per_page_counts: Dict[int, int] = {}
        for t_i, table in enumerate(tables):
            if allowed_tables is not None and t_i not in allowed_tables:
                continue
            cells = table.get("cells") or []
            if not cells:
                continue

            headers: Dict[int, str] = {}
            for cell in cells:
                if cell.get("rowIndex") == 0:
                    col = cell.get("columnIndex")
                    if isinstance(col, int):
                        headers[col] = self._norm_text(cell.get("content"))

            for cell in cells:
                if len(out) >= self._tables_limit:
                    break

                content = self._norm_text(cell.get("content"))
                if not content:
                    continue

                page = self._safe_get_page(cell)
                polygon = self._safe_get_polygon(cell)
                if isinstance(page, int) and per_page_counts.get(page, 0) >= per_page_limit:
                    continue
                row_i = cell.get("rowIndex")
                col_i = cell.get("columnIndex")

                inline_kvs = self._extract_inline_key_values(content)
                if inline_kvs:
                    for k, v in inline_kvs:
                        if len(out) >= self._tables_limit:
                            break
                        out.append(
                            {
                                "raw_key": k,
                                "raw_value": self._normalize_placeholder_to_empty(v),
                                "page": page,
                                "polygon": polygon,
                                "source": "table_cell_inline_kv",
                                "table_index": t_i,
                                "row_index": row_i,
                                "col_index": col_i,
                            }
                        )
                        if isinstance(page, int):
                            per_page_counts[page] = per_page_counts.get(page, 0) + 1
                    continue

                if ":" in content and len(content) <= 160:
                    parts = [p.strip() for p in content.split(":", 1)]
                    if len(parts) == 2 and parts[0] and parts[1]:
                        out.append(
                            {
                                "raw_key": parts[0] + ":",
                                "raw_value": self._normalize_placeholder_to_empty(parts[1]),
                                "page": page,
                                "polygon": polygon,
                                "source": "table_cell_colon",
                                "table_index": t_i,
                                "row_index": row_i,
                                "col_index": col_i,
                            }
                        )
                        if isinstance(page, int):
                            per_page_counts[page] = per_page_counts.get(page, 0) + 1
                        continue

                header = headers.get(col_i) if isinstance(col_i, int) else None
                if header and isinstance(row_i, int) and row_i > 0:
                    out.append(
                        {
                            "raw_key": header,
                            "raw_value": content,
                            "page": page,
                            "polygon": polygon,
                            "source": "table_cell",
                            "table_index": t_i,
                            "row_index": row_i,
                            "col_index": col_i,
                        }
                    )
                    if isinstance(page, int):
                        per_page_counts[page] = per_page_counts.get(page, 0) + 1

        return out

    def from_lines_regex(self, adi_analysis: Dict[str, Any]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []

        email_re = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
        phone_re = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?0\)?\s*)?\d(?:[\s.-]?\d){8,}")
        date_re = re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b")
        amount_re = re.compile(r"\b\d{1,3}(?:[\s\u00A0]\d{3})*(?:[\.,]\d{2})?\s?(?:€|EUR)\b", re.I)
        siret_re = re.compile(r"\b\d{14}\b")
        title_per_page_counts: Dict[int, int] = {}
        bracket_placeholder_re = re.compile(
            r"(?P<k>.{3,140}?)\s*\[\s*[àa]\s*(?:compl[ée]ter|renseigner|pr[ée]ciser|remplir)[^\]]*\]",
            re.I,
        )
        checkbox_re = re.compile(
            r"^\s*(?:[-•]\s*)?(?P<mark>☐|☒|□|■|\[\s*[Xx]\s*\]|[Xx]|✓|✔)\s+(?P<label>.{3,140})$"
        )

        pages = adi_analysis.get("pages") or []
        n_pages = len([p for p in pages if isinstance(p, dict)])
        per_page_limit = max(10, int(self._regex_limit / max(1, n_pages)))
        per_page_counts: Dict[int, int] = {}
        for page in pages:
            page_number = page.get("pageNumber")
            if isinstance(page_number, int) and per_page_counts.get(page_number, 0) >= per_page_limit:
                continue
            for line in (page.get("lines") or []):
                if len(out) >= self._regex_limit:
                    break

                text = self._norm_text(line.get("content"))
                if not text:
                    continue

                if len(text) > 320:
                    continue

                polygon = line.get("polygon") if isinstance(line.get("polygon"), list) else None

                if isinstance(page_number, int) and title_per_page_counts.get(page_number, 0) < 4:
                    letters = re.findall(r"[A-Za-zÀ-ÿ]", text)
                    uppers = re.findall(r"[A-ZÀ-ÖØ-Þ]", text)
                    upper_ratio = (len(uppers) / max(1, len(letters))) if letters else 0.0
                    looks_like_title = (
                        (len(text) <= 90 and (upper_ratio >= 0.65 or text.endswith(":")))
                        or (len(text) <= 45 and upper_ratio >= 0.45)
                    )
                    if looks_like_title:
                        out.append(
                            {
                                "raw_key": "Titre",
                                "raw_value": text,
                                "page": page_number,
                                "polygon": polygon,
                                "source": "line_title",
                                "context_only": True,
                            }
                        )
                        title_per_page_counts[page_number] = title_per_page_counts.get(page_number, 0) + 1
                        if len(out) >= self._regex_limit:
                            break

                m_bp = bracket_placeholder_re.search(text)
                if m_bp:
                    k = self._norm_text(m_bp.group("k"))
                    if k and len(k) <= 80:
                        out.append(
                            {
                                "raw_key": k,
                                "raw_value": "",
                                "page": page_number,
                                "polygon": polygon,
                                "source": "line_bracket_placeholder",
                                "context_only": False,
                            }
                        )
                        if isinstance(page_number, int):
                            per_page_counts[page_number] = per_page_counts.get(page_number, 0) + 1
                            if per_page_counts[page_number] >= per_page_limit:
                                continue
                        if len(out) >= self._regex_limit:
                            break

                m = checkbox_re.match(text)
                if m:
                    mark = m.group("mark")
                    label = self._norm_text(m.group("label"))
                    if label:
                        selected_marks = {"x", "X", "✓", "✔", "☒", "■", "[x]", "[X]"}
                        norm_mark = self._norm_text(mark).replace(" ", "")
                        is_selected = norm_mark in selected_marks
                        out.append(
                            {
                                "raw_key": label,
                                "raw_value": ":selected:" if is_selected else ":unselected:",
                                "page": page_number,
                                "polygon": polygon,
                                "source": "line_checkbox",
                                "context_only": False,
                            }
                        )
                        if len(out) >= self._regex_limit:
                            return out

                if ":" in text and len(text) <= 240:
                    inline_kvs = self._extract_inline_key_values(text)
                    for k, v in inline_kvs:
                        out.append(
                            {
                                "raw_key": k,
                                "raw_value": self._normalize_placeholder_to_empty(v),
                                "page": page_number,
                                "polygon": polygon,
                                "source": "line_inline_kv",
                            }
                        )
                        if isinstance(page_number, int):
                            per_page_counts[page_number] = per_page_counts.get(page_number, 0) + 1
                            if per_page_counts[page_number] >= per_page_limit:
                                break
                        if len(out) >= self._regex_limit:
                            break

                low = text.lower()
                digits_only = re.sub(r"\D+", "", text)

                if "@" in text:
                    for m in email_re.findall(text):
                        out.append({"raw_key": "Email", "raw_value": m, "page": page_number, "polygon": polygon, "source": "regex_email"})
                        if isinstance(page_number, int):
                            per_page_counts[page_number] = per_page_counts.get(page_number, 0) + 1
                        if len(out) >= self._regex_limit:
                            break

                if len(digits_only) >= 14:
                    for m in siret_re.findall(text):
                        out.append({"raw_key": "SIRET", "raw_value": m, "page": page_number, "polygon": polygon, "source": "regex_siret"})
                        if isinstance(page_number, int):
                            per_page_counts[page_number] = per_page_counts.get(page_number, 0) + 1
                        if len(out) >= self._regex_limit:
                            break

                if "/" in text or "-" in text:
                    for m in date_re.findall(text):
                        out.append({"raw_key": "Date", "raw_value": m, "page": page_number, "polygon": polygon, "source": "regex_date"})
                        if isinstance(page_number, int):
                            per_page_counts[page_number] = per_page_counts.get(page_number, 0) + 1
                        if len(out) >= self._regex_limit:
                            break

                if "€" in text or "eur" in low:
                    for m in amount_re.findall(text):
                        out.append({"raw_key": "Montant", "raw_value": m, "page": page_number, "polygon": polygon, "source": "regex_amount"})
                        if isinstance(page_number, int):
                            per_page_counts[page_number] = per_page_counts.get(page_number, 0) + 1
                        if len(out) >= self._regex_limit:
                            break

                if len(digits_only) >= 9:
                    phone_match = phone_re.search(text)
                    if phone_match:
                        out.append(
                            {
                                "raw_key": "Téléphone",
                                "raw_value": phone_match.group(0).strip(),
                                "page": page_number,
                                "polygon": polygon,
                                "source": "regex_phone",
                            }
                        )
                        if isinstance(page_number, int):
                            per_page_counts[page_number] = per_page_counts.get(page_number, 0) + 1
                        if len(out) >= self._regex_limit:
                            break

        return out

    @classmethod
    def dedupe(cls, candidates: List[Dict[str, Any]], limit: int = 220) -> List[Dict[str, Any]]:
        seen: set[Tuple[str, str, Optional[int], Optional[int], Optional[int]]] = set()
        out: List[Dict[str, Any]] = []
        for c in candidates:
            k = (
                cls._norm_text(c.get("raw_key")).lower(),
                cls._norm_text(c.get("raw_value")).lower(),
                c.get("page"),
                c.get("table_index") if isinstance(c.get("table_index"), int) else None,
                c.get("row_index") if isinstance(c.get("row_index"), int) else None,
            )
            if k in seen:
                continue
            seen.add(k)
            out.append(c)

        if len(out) <= limit:
            return out

        buckets: Dict[Optional[int], List[Dict[str, Any]]] = {}
        for c in out:
            p = c.get("page") if isinstance(c.get("page"), int) else None
            buckets.setdefault(p, []).append(c)

        pages_sorted = sorted([p for p in buckets.keys() if p is not None])
        if None in buckets:
            pages_sorted.append(None)

        idx: Dict[Optional[int], int] = {p: 0 for p in pages_sorted}
        selected: List[Dict[str, Any]] = []
        while len(selected) < limit:
            progressed = False
            for p in pages_sorted:
                i = idx.get(p, 0)
                items = buckets.get(p) or []
                if i >= len(items):
                    continue
                selected.append(items[i])
                idx[p] = i + 1
                progressed = True
                if len(selected) >= limit:
                    break
            if not progressed:
                break

        return selected

    @staticmethod
    def compact_for_llm(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for c in candidates:
            out.append(
                {
                    "raw_key": c.get("raw_key"),
                    "raw_value": c.get("raw_value"),
                    "page": c.get("page"),
                    "polygon": c.get("polygon"),
                    "source": c.get("source"),
                    "context_only": c.get("context_only"),
                    "table_index": c.get("table_index"),
                    "row_index": c.get("row_index"),
                    "col_index": c.get("col_index"),
                }
            )
        return out
