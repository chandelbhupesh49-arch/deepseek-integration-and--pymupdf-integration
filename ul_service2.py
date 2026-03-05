# # # # ul_service.py  (DROP-IN REPLACEMENT) — Row-merging v2
# # # #
# # # # What this v2 patch fixes (holistically, across UL PDFs):
# # # # 1) Wrong PROPERTY vs CONDITION attachment when the next row is actually a NEW property
# # # #    - Moisture incorrectly becoming CONDITION under Carbon Black Content
# # # #    - MVR incorrectly becoming CONDITION under MFR
# # # #    - Injection tables where "Drying Time" becomes a sticky header and everything becomes CONDITIONS under it
# # # #
# # # # Key changes vs your current code:
# # # # A) Safer _group_lines merge:
# # # #    - Still uses (block,line) first (your preference)
# # # #    - When merging chunks with similar y, additionally require:
# # # #        * strong y-overlap OR low x-overlap (columns), to avoid adjacent-row merges
# # # #
# # # # B) Layout-aware “indentation model” per SECTION (per page):
# # # #    - Learns "property indent" and (if present) "condition indent" from label-left-x positions
# # # #    - Uses this to decide if a label is a peer PROPERTY row (reset current_property) or a CONDITION
# # # #    - Works generally, without per-product hardcoding
# # # #
# # # # C) Remove table-row labels like "Desiccant Dryer" / "Mold Temperature" from condition-like tokens:
# # # #    - These are property names in UL processing tables, not conditions
# # # #    - Conditions are primarily numeric / flow-direction / frequency / time-temperature patterns
# # # #
# # # # This patch intentionally does NOT change General-table handling yet.

# # # import os
# # # import re
# # # import unicodedata
# # # import statistics
# # # from pathlib import Path
# # # from typing import Any, Dict, Iterator, List, Optional, Tuple

# # # try:
# # #     import fitz  # PyMuPDF
# # # except ImportError:
# # #     fitz = None

# # # if fitz is None:
# # #     raise ImportError("PyMuPDF not found. Please install it with 'pip install pymupdf'.")


# # # # ---------------- constants / regex ----------------
# # # DASHES = {"", "--", "-", "—", "––", "–"}

# # # SECTION_NAMES = {
# # #     "General", "Physical", "Mechanical", "Thermal", "Electrical",
# # #     "Processing", "Chemical", "Rheological", "Environmental", "Optical", "Other",
# # #     "Hardness", "Impact", "Injection", "Extrusion", "Aging", "Notes",
# # #     "Flammability", "Fill Analysis", "Additional Information", "Films", "Elastomers",
# # # }

# # # STD_RE = re.compile(r"\b(ISO|ASTM|DIN|IEC|EN|UL|SAE|JIS|VDA)\b", re.I)

# # # UNIT_HINT_RE = re.compile(
# # #     r"("
# # #     r"%|°C|°F|K|"
# # #     r"g/10\s*min|g/10min|g/10\s*min\.?|"
# # #     r"g/cm3|g/cm³|g/cm|"
# # #     r"kg/m3|kg/m³|"
# # #     r"MPa|GPa|kPa|Pa|bar|"
# # #     r"ohms·m|ohms·cm|ohm|ohms|Ω|"
# # #     r"cm3/10min|cm³/10min|cm3|cm³|"
# # #     r"kV/mm|kV|V|"
# # #     r"J/m|kJ/m2|kJ/m²|"
# # #     r"μgC/g|ugC/g|"
# # #     r"sec|s|min|hr|h|"
# # #     r"ppm|ppb|"
# # #     r"m/min|mm/min|"
# # #     r"W/m/K|W/mK|"
# # #     r"J/kg/°C|J/kg°C|J/kg/K|"
# # #     r"cm/cm/°C|cm/cm°C|"
# # #     r")\b|[/·²³]",
# # #     re.I,
# # # )

# # # METHOD_HINT_RE = re.compile(
# # #     r"\b(DSC|DMA|TGA|Karl\s*Fisher|Karl\s*Fischer|K-Fischer|FTIR)\b",
# # #     re.I
# # # )

# # # GENERAL_FIELD_SKIP_RE = re.compile(
# # #     r"^(Search for UL Yellow Card|UL Yellow Card(\s*\d+)?|Literature\s*\d+|Multi-Point Data)$",
# # #     re.I
# # # )

# # # NOISE_SUBSTRINGS = [
# # #     "the information presented here was acquired by ul",
# # #     "the information presented here",
# # #     "assumes no responsibility",
# # #     "cannot and will not take responsibility",
# # #     "validated with the manufacturer",
# # #     "strongly encourages",
# # #     "upon final product",
# # #     "final product or material selection",
# # #     "this website provides links",
# # #     "links to other websites",
# # #     "owned by third",
# # #     "third party",
# # #     "producer of the product",
# # #     "www.ulprospector.com",
# # #     "ul prospector |",
# # #     "all rights reserved",
# # #     "form no.",
# # #     "document created:",
# # #     "comparative purposes only",
# # #     "this information is provided for comparative",
# # #     "typical values",
# # # ]

# # # _STOP_TOKENS = {
# # #     "ul", "yellow", "card", "prospector", "pdf", "datasheet", "data", "sheet", "material",
# # #     "copy", "final"
# # # }

# # # _BULLET_TOKENS = {"•", "·", "▪", "◦", "●"}


# # # # ---------------- text helpers ----------------
# # # def _norm(s: str) -> str:
# # #     if s is None:
# # #         return ""
# # #     s = str(s).replace("\u00A0", " ")
# # #     s = unicodedata.normalize("NFKC", s)
# # #     s = re.sub(r"\s+", " ", s).strip()
# # #     return s

# # # def _norm_header(s: str) -> str:
# # #     s = _norm(s)
# # #     return s.replace("®", "").replace("™", "")

# # # def _strip_bullet(s: str) -> str:
# # #     s = _norm(s)
# # #     return re.sub(r"^\s*[•\-\u2022·]\s*", "", s).strip()

# # # def _is_noise(text: str) -> bool:
# # #     t = _norm(text).lower()
# # #     return any(x in t for x in NOISE_SUBSTRINGS)

# # # def _has_numeric(s: str) -> bool:
# # #     if not s:
# # #         return False
# # #     if re.search(r"[<>]=?\s*\d", s):
# # #         return True
# # #     return any(ch.isdigit() for ch in s)

# # # def _is_value_like_token(txt: str) -> bool:
# # #     if not txt:
# # #         return False
# # #     if txt in DASHES:
# # #         return True
# # #     if _has_numeric(txt):
# # #         return True
# # #     if re.search(r"\b(V-\d|5VA|HB|PLC)\b", txt, flags=re.I):
# # #         return True
# # #     return False

# # # def _filename_tokens(filename_hint: Optional[str]) -> List[str]:
# # #     if not filename_hint:
# # #         return []
# # #     name = os.path.basename(filename_hint)
# # #     name = re.sub(r"\.pdf$", "", name, flags=re.I)
# # #     name = unicodedata.normalize("NFKC", name)
# # #     name = name.replace("®", "").replace("™", "")
# # #     raw = re.split(r"[\s\-\_\(\)\[\]\{\}\/\\,]+", name.lower())
# # #     toks: List[str] = []
# # #     for t in raw:
# # #         t = t.strip()
# # #         if not t or t in _STOP_TOKENS:
# # #             continue
# # #         if len(t) >= 2:
# # #             toks.append(t)
# # #     return toks

# # # def _is_brand_only_value(val: str, filename_hint: Optional[str]) -> bool:
# # #     v = _norm_header(val).lower()
# # #     if not v or any(ch.isdigit() for ch in v):
# # #         return False
# # #     v = v.replace("tm", "").strip()
# # #     if not v:
# # #         return False
# # #     toks = [t for t in _filename_tokens(filename_hint) if not t.isdigit()]
# # #     if not toks:
# # #         return False
# # #     if any(v == t for t in toks) and len(v) <= 12:
# # #         return True
# # #     if len(v) <= 14 and " " not in v and any(t in v for t in toks):
# # #         return True
# # #     return False


# # # # ---------------- geometry + indentation model ----------------
# # # def _median_word_height(words: List[Tuple]) -> float:
# # #     hs: List[float] = []
# # #     for w in words:
# # #         try:
# # #             y0, y1 = float(w[1]), float(w[3])
# # #             if y1 > y0:
# # #                 hs.append(y1 - y0)
# # #         except Exception:
# # #             pass
# # #     return float(statistics.median(hs)) if hs else 10.0

# # # def _cluster(xs: List[float], gap: float) -> List[List[float]]:
# # #     if not xs:
# # #         return []
# # #     xs = sorted(xs)
# # #     clusters = [[xs[0]]]
# # #     for x in xs[1:]:
# # #         if x - clusters[-1][-1] > gap:
# # #             clusters.append([x])
# # #         else:
# # #             clusters[-1].append(x)
# # #     return clusters

# # # def _row_label_left_x(ws: List[Tuple], label_end: float) -> Optional[float]:
# # #     xs: List[float] = []
# # #     for w in ws:
# # #         txt = _norm(w[4])
# # #         if not txt or txt in _BULLET_TOKENS:
# # #             continue
# # #         x0, x1 = float(w[0]), float(w[2])
# # #         xc = (x0 + x1) / 2.0
# # #         if xc < label_end:
# # #             xs.append(x0)
# # #     return min(xs) if xs else None

# # # def _infer_indent_model(xs: List[float]) -> Dict[str, Optional[float]]:
# # #     """
# # #     Returns:
# # #       prop_x: left-most dominant indent
# # #       thr: midpoint between prop_x and first meaningful indent to the right (condition indent)
# # #       ready: whether we found a 2-indent structure
# # #     """
# # #     if not xs:
# # #         return {"prop_x": None, "thr": None, "ready": False}

# # #     # bin by small gap; UL indents are usually stable to a few points
# # #     cl = _cluster(xs, gap=4.0)
# # #     stats = [(sum(c) / len(c), len(c)) for c in cl if c]
# # #     stats.sort(key=lambda t: t[0])

# # #     prop_x = stats[0][0]
# # #     cond_x = None
# # #     for cx, cn in stats[1:]:
# # #         if (cx - prop_x) >= 7.0 and cn >= 2:
# # #             cond_x = cx
# # #             break

# # #     if cond_x is None:
# # #         return {"prop_x": prop_x, "thr": None, "ready": False}

# # #     return {"prop_x": prop_x, "thr": (prop_x + cond_x) / 2.0, "ready": True}


# # # # ---------------- row grouping (safer merge) ----------------
# # # def _group_lines(words: List[Tuple], y_tol: float = 2.0) -> List[Tuple[float, List[Tuple]]]:
# # #     """
# # #     Hybrid grouping:
# # #     - group by (block,line) when available
# # #     - merge chunks across columns only when y-close AND (strong y overlap OR low x overlap)
# # #       -> avoids merging adjacent rows within the same column.
# # #     """
# # #     if not words:
# # #         return []

# # #     with_bl = 0
# # #     for w in words:
# # #         if len(w) >= 7 and w[5] is not None and w[6] is not None:
# # #             with_bl += 1
# # #     use_bl = (with_bl / max(1, len(words))) >= 0.30

# # #     h = _median_word_height(words)
# # #     dyn_y_tol = max(float(y_tol), 0.35 * h, 1.5)

# # #     if use_bl:
# # #         groups: Dict[Tuple[int, int], List[Tuple]] = {}
# # #         for w in words:
# # #             if len(w) >= 7 and w[5] is not None and w[6] is not None:
# # #                 key = (int(w[5]), int(w[6]))
# # #             else:
# # #                 key = (-1, -1)
# # #             groups.setdefault(key, []).append(w)

# # #         chunks: List[Dict[str, Any]] = []
# # #         for ws in groups.values():
# # #             ys = [float(x[1]) for x in ws]
# # #             yc = sum(ys) / max(1, len(ys))
# # #             x0 = min(float(w[0]) for w in ws)
# # #             x1 = max(float(w[2]) for w in ws)
# # #             y0 = min(float(w[1]) for w in ws)
# # #             y1 = max(float(w[3]) for w in ws)
# # #             chunks.append({"yc": yc, "ws": ws, "x0": x0, "x1": x1, "y0": y0, "y1": y1})

# # #         chunks.sort(key=lambda c: (c["yc"], c["x0"]))

# # #         merged: List[Dict[str, Any]] = []
# # #         for c in chunks:
# # #             if not merged:
# # #                 merged.append(c)
# # #                 continue

# # #             p = merged[-1]
# # #             if abs(c["yc"] - p["yc"]) > dyn_y_tol:
# # #                 merged.append(c)
# # #                 continue

# # #             inter_y = min(c["y1"], p["y1"]) - max(c["y0"], p["y0"])
# # #             y_ov = 0.0
# # #             if inter_y > 0:
# # #                 y_ov = inter_y / max(min(c["y1"] - c["y0"], p["y1"] - p["y0"]), 1e-6)

# # #             inter_x = min(c["x1"], p["x1"]) - max(c["x0"], p["x0"])
# # #             x_ov = 0.0
# # #             if inter_x > 0:
# # #                 x_ov = inter_x / max(min(c["x1"] - c["x0"], p["x1"] - p["x0"]), 1e-6)

# # #             if y_ov >= 0.60 or x_ov <= 0.25:
# # #                 new_ws = p["ws"] + c["ws"]
# # #                 ys2 = [float(x[1]) for x in new_ws]
# # #                 p["yc"] = sum(ys2) / max(1, len(ys2))
# # #                 p["ws"] = new_ws
# # #                 p["x0"] = min(p["x0"], c["x0"])
# # #                 p["x1"] = max(p["x1"], c["x1"])
# # #                 p["y0"] = min(p["y0"], c["y0"])
# # #                 p["y1"] = max(p["y1"], c["y1"])
# # #             else:
# # #                 merged.append(c)

# # #         out: List[Tuple[float, List[Tuple]]] = []
# # #         for c in merged:
# # #             out.append((float(c["yc"]), sorted(c["ws"], key=lambda w: float(w[0]))))
# # #         return out

# # #     ws_sorted = sorted(words, key=lambda w: (float(w[1]), float(w[0])))
# # #     lines: List[Tuple[float, List[Tuple]]] = []
# # #     cur: List[Tuple] = []
# # #     cur_y: Optional[float] = None
# # #     for w in ws_sorted:
# # #         y = float(w[1])
# # #         if cur_y is None or abs(y - cur_y) <= dyn_y_tol:
# # #             cur.append(w)
# # #             cur_y = y if cur_y is None else (cur_y + y) / 2
# # #         else:
# # #             lines.append((cur_y, sorted(cur, key=lambda x: float(x[0]))))
# # #             cur, cur_y = [w], y
# # #     if cur:
# # #         lines.append((cur_y if cur_y is not None else 0.0, sorted(cur, key=lambda x: float(x[0]))))
# # #     return lines


# # # def _find_unit_test_header(lines: List[Tuple[float, List[Tuple]]]) -> Optional[Tuple[float, List[Tuple]]]:
# # #     best = None
# # #     best_score = 0
# # #     for y, ws in lines:
# # #         toks = [_norm(w[4]).lower() for w in ws]
# # #         score = 0
# # #         if "unit" in toks:
# # #             score += 3
# # #         if "test" in toks:
# # #             score += 2
# # #         if "method" in toks:
# # #             score += 2
# # #         if score > best_score:
# # #             best_score = score
# # #             best = (y, ws)
# # #     return best if best_score >= 3 else None


# # # def _infer_label_end_guess(words: List[Tuple], header_y: Optional[float], unit_x0: Optional[float]) -> float:
# # #     if header_y is None:
# # #         return 200.0
# # #     xs: List[float] = []
# # #     for w in words:
# # #         x0, y0, txt = float(w[0]), float(w[1]), _norm(w[4])
# # #         if not txt:
# # #             continue
# # #         low = txt.lower()
# # #         if low in {"unit", "test", "method"}:
# # #             continue
# # #         if not (header_y - 45 <= y0 <= header_y + 18):
# # #             continue
# # #         if x0 <= 80:
# # #             continue
# # #         if unit_x0 is not None and x0 >= unit_x0 - 2:
# # #             continue
# # #         xs.append(x0)
# # #     if xs:
# # #         return max(160.0, min(xs) - 10.0)
# # #     return 200.0


# # # def _infer_value_cols_from_data(page, header_y: float, label_end: float, unit_x0: Optional[float]) -> List[Dict[str, float]]:
# # #     words = page.get_text("words")
# # #     right_limit = float(unit_x0) if unit_x0 is not None else float(page.rect.width) - 2
# # #     xs: List[float] = []
# # #     for w in words:
# # #         x0, y0, x1, txt = float(w[0]), float(w[1]), float(w[2]), _norm(w[4])
# # #         if not _is_value_like_token(txt):
# # #             continue
# # #         if not (header_y + 8 <= y0 <= header_y + 750):
# # #             continue
# # #         xc = (x0 + x1) / 2
# # #         if xc <= label_end + 8:
# # #             continue
# # #         if xc >= right_limit - 5:
# # #             continue
# # #         xs.append(xc)

# # #     clusters = _cluster(xs, gap=35.0)
# # #     centers = [sum(c) / len(c) for c in clusters]
# # #     centers.sort()

# # #     if not centers:
# # #         return [{"x0": label_end + 1, "x1": right_limit - 1}]

# # #     mids = [(centers[i] + centers[i + 1]) / 2 for i in range(len(centers) - 1)]
# # #     cols: List[Dict[str, float]] = []
# # #     left = label_end + 1
# # #     for i in range(len(centers)):
# # #         right = mids[i] if i < len(mids) else right_limit - 1
# # #         cols.append({"x0": left, "x1": right})
# # #         left = right
# # #     return cols


# # # def _compute_header_texts(page, value_cols: List[Dict[str, float]], header_y: float) -> List[str]:
# # #     words = page.get_text("words")
# # #     y_top = header_y - 110
# # #     y_bot = header_y + 14
# # #     out: List[str] = []
# # #     for c in value_cols:
# # #         toks = []
# # #         for w in words:
# # #             x0, y0, x1, txt = float(w[0]), float(w[1]), float(w[2]), _norm_header(w[4])
# # #             if not txt or txt in _BULLET_TOKENS or txt in DASHES:
# # #                 continue
# # #             low = txt.lower()
# # #             if low in {"unit", "test", "method"}:
# # #                 continue
# # #             if not (y_top <= y0 <= y_bot):
# # #                 continue
# # #             xc = (x0 + x1) / 2
# # #             if c["x0"] <= xc <= c["x1"]:
# # #                 toks.append((y0, x0, txt))
# # #         toks.sort()
# # #         out.append(_norm(" ".join(t[2] for t in toks)))
# # #     return out


# # # def _infer_general_bounds_from_bullets(
# # #     words: List[Tuple],
# # #     label_end: float,
# # #     page_width: float,
# # #     target_center: float,
# # # ) -> Optional[Dict[str, float]]:
# # #     bullet_xs: List[float] = []
# # #     for w in words:
# # #         tok = _norm(w[4])
# # #         if tok not in _BULLET_TOKENS:
# # #             continue
# # #         x0 = float(w[0])
# # #         y0 = float(w[1])
# # #         if y0 > 560:
# # #             continue
# # #         if x0 <= label_end + 10:
# # #             continue
# # #         bullet_xs.append(x0)

# # #     if not bullet_xs:
# # #         return None

# # #     clusters = _cluster(bullet_xs, gap=60.0)
# # #     centers = sorted([sum(c) / len(c) for c in clusters if c])
# # #     if not centers:
# # #         return None

# # #     best_i = 0
# # #     best_d = abs(centers[0] - target_center)
# # #     for i, cx in enumerate(centers[1:], start=1):
# # #         d = abs(cx - target_center)
# # #         if d < best_d:
# # #             best_d = d
# # #             best_i = i

# # #     left_edge = label_end + 1.0
# # #     right_edge = page_width - 2.0
# # #     if len(centers) > 1:
# # #         mids = [(centers[i] + centers[i + 1]) / 2.0 for i in range(len(centers) - 1)]
# # #         if best_i > 0:
# # #             left_edge = max(left_edge, mids[best_i - 1])
# # #         if best_i < len(mids):
# # #             right_edge = min(right_edge, mids[best_i])

# # #     pad_l = 35.0
# # #     pad_r = 35.0
# # #     x0 = max(label_end + 1.0, left_edge - pad_l)
# # #     x1 = min(page_width - 2.0, right_edge + pad_r)
# # #     if x1 <= x0 + 10:
# # #         return None
# # #     return {"x0": x0, "x1": x1}


# # # def _shrink_bounds_around_center(bounds: Dict[str, float], center: float, max_width: float, page_width: float) -> Dict[str, float]:
# # #     bw = float(bounds["x1"]) - float(bounds["x0"])
# # #     if bw <= max_width:
# # #         return bounds
# # #     half = max_width / 2.0
# # #     x0 = max(0.0, center - half)
# # #     x1 = min(page_width - 2.0, center + half)
# # #     if x1 <= x0 + 10:
# # #         return bounds
# # #     return {"x0": x0, "x1": x1}


# # # # ---------------- splitting: ONLY target material column + unit/method + condition ----------------
# # # def _split_cols(
# # #     *,
# # #     label_end: float,
# # #     target_bounds: Dict[str, float],
# # #     unit_x0: Optional[float],
# # #     test_x0: Optional[float],
# # #     ws: List[Tuple],
# # #     unit_pad: float = 12.0,
# # #     test_pad: float = 12.0,
# # # ) -> Tuple[str, str, str, str]:
# # #     label_parts: List[str] = []
# # #     value_parts: List[str] = []
# # #     unit_parts: List[str] = []
# # #     method_parts: List[str] = []

# # #     tx0 = float(target_bounds["x0"])
# # #     tx1 = float(target_bounds["x1"])

# # #     for w in sorted(ws, key=lambda w: float(w[0])):
# # #         txt = _norm(w[4])
# # #         if not txt or txt in _BULLET_TOKENS:
# # #             continue
# # #         x0, x1 = float(w[0]), float(w[2])
# # #         xc = (x0 + x1) / 2

# # #         if xc < label_end:
# # #             label_parts.append(txt)
# # #             continue

# # #         if unit_x0 is not None and xc >= float(unit_x0) - unit_pad:
# # #             if test_x0 is not None and xc >= float(test_x0) - test_pad:
# # #                 method_parts.append(txt)
# # #             else:
# # #                 unit_parts.append(txt)
# # #             continue

# # #         if tx0 <= xc <= tx1:
# # #             value_parts.append(txt)

# # #     return (
# # #         _norm(" ".join(label_parts)),
# # #         _norm(" ".join(value_parts)),
# # #         _norm(" ".join(unit_parts)),
# # #         _norm(" ".join(method_parts)),
# # #     )


# # # # ---------------- parsing helpers ----------------
# # # def _split_label_and_method(label_s: str, method_s: str) -> Tuple[str, str]:
# # #     label_s = _norm(label_s)
# # #     method_s = _norm(method_s)
# # #     default_method = method_s

# # #     m = re.search(r"\(([^)]+)\)", label_s)
# # #     if m:
# # #         inside = _norm(m.group(1))
# # #         if STD_RE.search(inside) or METHOD_HINT_RE.search(inside):
# # #             prop = _norm(label_s[:m.start()]).strip(" -:")
# # #             if prop:
# # #                 return prop, default_method or inside

# # #     m2 = re.search(r"^(.*?)(\b(?:ISO|ASTM|DIN|IEC|EN|UL|SAE|JIS|VDA)\b.*)$", label_s, flags=re.I)
# # #     if m2:
# # #         prop = _norm(m2.group(1)).strip(" -:")
# # #         meth = _norm(m2.group(2))
# # #         if prop:
# # #             return prop, default_method or meth

# # #     return label_s, default_method


# # # def _split_inline_unit_and_method(value_s: str, unit_s: str, method_s: str) -> Tuple[str, str, str]:
# # #     value_s = _norm(value_s)
# # #     unit_s = _norm(unit_s)
# # #     method_s = _norm(method_s)

# # #     if not value_s:
# # #         return value_s, unit_s, method_s
# # #     if unit_s and method_s:
# # #         return value_s, unit_s, method_s

# # #     pat = re.compile(
# # #         r"^(?P<val>[<>]=?\s*[-+]?\d+(?:\.\d+)?(?:E[+-]?\d+)?(?:\s*(?:to|-)\s*[-+]?\d+(?:\.\d+)?(?:E[+-]?\d+)?)?)\s+"
# # #         r"(?P<unit>[A-Za-z°%μΩ/·²³0-9\.\-]+(?:\s*/\s*[A-Za-z0-9°%μΩ]+)?)"
# # #         r"(?:\s+(?P<rest>.+))?$",
# # #         re.I
# # #     )
# # #     m = pat.match(value_s)
# # #     if m and (not unit_s):
# # #         val = _norm(m.group("val"))
# # #         unit = _norm(m.group("unit")).replace(" ", "")
# # #         unit = unit.replace("cm3", "cm3").replace("cm³", "cm3")
# # #         rest = _norm(m.group("rest") or "")
# # #         if UNIT_HINT_RE.search(unit) or unit.lower() in {"ppm", "ppb", "%", "j/m"} or "g/10" in unit.lower():
# # #             unit_s = unit
# # #             value_s = val
# # #             if rest and not method_s:
# # #                 method_s = rest

# # #     if unit_s.lower() == "min" and ("g/10" in value_s.lower() or "/10" in value_s):
# # #         unit_s = "g/10 min"

# # #     return value_s, unit_s, method_s


# # # # ---------------- heuristics: condition-like labels ----------------
# # # # IMPORTANT: v2 removes "desiccant dryer", "mold temperature", etc. from condition-like tokens.
# # # # Those are property names in UL processing tables.
# # # _CONDITION_LIKE_TOKENS = {
# # #     "break", "yield", "elongation",  # common mechanical sub-rows
# # #     "flow", "across flow", "transverse", "md", "td",
# # #     "unannealed", "annealed",
# # #     "m-scale",
# # #     "shore", "shore a", "shore d", "shorea", "shored",
# # # }

# # # def _is_condition_like_label(label: str) -> bool:
# # #     s = _norm(label)
# # #     if not s:
# # #         return False
# # #     sl = s.lower()

# # #     if sl in _CONDITION_LIKE_TOKENS:
# # #         return True

# # #     # numeric condition patterns: temperature, frequency, pressure, time/temp combos, "-- 3"
# # #     if re.search(r"\b-?\d+(\.\d+)?\s*°\s*c\b", sl):
# # #         return True
# # #     if re.search(r"\b-?\d+(\.\d+)?\s*(mhz|khz|hz)\b", sl):
# # #         return True
# # #     if re.search(r"\b-?\d+(\.\d+)?\s*(mpa|gpa|kpa|pa|bar)\b", sl):
# # #         return True
# # #     if re.search(r"°\s*c.*\b(hr|h|min|sec|s)\b", sl):
# # #         return True
# # #     if re.fullmatch(r"--\s*\d+", sl):
# # #         return True

# # #     # classic MFR condition pattern "190°C/2.16 kg" etc.
# # #     if re.search(r"°\s*c\s*/\s*[-+]?\d", sl) and ("kg" in sl or "g" in sl):
# # #         return True

# # #     return False


# # # def _is_measurement_row(value_s: str, unit_s: str, method_s: str, method_default: str) -> bool:
# # #     value_s = _norm(value_s)
# # #     unit_s = _norm(unit_s)
# # #     method_s = _norm(method_s)
# # #     method_default = _norm(method_default)

# # #     if not value_s or value_s in DASHES:
# # #         return False
# # #     if not (_has_numeric(value_s) or re.search(r"\b(V-\d|5VA|HB|PLC)\b", value_s, flags=re.I)):
# # #         return False

# # #     if unit_s and UNIT_HINT_RE.search(unit_s):
# # #         return True
# # #     if method_s and (STD_RE.search(method_s) or METHOD_HINT_RE.search(method_s) or len(method_s) >= 3):
# # #         return True
# # #     if method_default:
# # #         return True
# # #     return False


# # # def _append_method_to_last(out_lines: List[str], last_idx: Optional[int], more_method: str) -> None:
# # #     if last_idx is None:
# # #         return
# # #     more_method = _norm(more_method)
# # #     if not more_method:
# # #         return
# # #     line = out_lines[last_idx]
# # #     if "TEST_METHOD=" not in line:
# # #         return
# # #     prefix, old = line.rsplit("TEST_METHOD=", 1)
# # #     old_m = _norm(old)
# # #     if not old_m:
# # #         new_m = more_method
# # #     else:
# # #         if more_method.lower() in old_m.lower():
# # #             new_m = old_m
# # #         else:
# # #             new_m = f"{old_m}; {more_method}"
# # #     out_lines[last_idx] = prefix + "TEST_METHOD=" + new_m


# # # # ---------------- page-text helpers ----------------
# # # def _infer_product_name_and_description(page_text: str) -> Dict[str, str]:
# # #     out = {"name": "", "description": ""}
# # #     if not page_text:
# # #         return out
# # #     lines = [ln.strip() for ln in page_text.splitlines() if ln.strip()]

# # #     grade = ""
# # #     for ln in lines:
# # #         if re.fullmatch(r"[A-Za-z]{0,8}\d{3,8}[A-Za-z0-9\-\(\)\/]*", ln) or re.fullmatch(r"\d{3,8}[A-Za-z0-9\-\(\)\/]*", ln):
# # #             grade = ln
# # #             break
# # #     out["name"] = grade

# # #     if grade:
# # #         try:
# # #             idx = lines.index(grade)
# # #             for nxt in lines[idx + 1: idx + 10]:
# # #                 if nxt in SECTION_NAMES or _is_noise(nxt):
# # #                     break
# # #                 if len(nxt) >= 12:
# # #                     out["description"] = _norm(nxt)
# # #                     break
# # #         except ValueError:
# # #             pass
# # #     return out

# # # def _extract_availability_from_page_text(page_text: str) -> str:
# # #     if not page_text:
# # #         return ""
# # #     lines = [_norm(ln) for ln in page_text.splitlines() if _norm(ln)]
# # #     idx = None
# # #     for i, ln in enumerate(lines):
# # #         if ln.lower() == "availability":
# # #             idx = i
# # #             break
# # #     if idx is None:
# # #         return ""

# # #     items: List[str] = []
# # #     seen = set()
# # #     for ln in lines[idx + 1:]:
# # #         if ln in SECTION_NAMES:
# # #             break
# # #         cleaned = _strip_bullet(ln)
# # #         if not cleaned or cleaned.lower() == "availability":
# # #             continue
# # #         if cleaned in seen:
# # #             break
# # #         seen.add(cleaned)
# # #         items.append(cleaned)
# # #     return "; ".join(items)


# # # # ---------------- General post-processing ----------------
# # # _REGION_TOKENS = {"africa", "middle", "east", "asia", "pacific", "europe", "latin", "america", "north", "south"}

# # # def _clean_general_candidate(field: str, value: str) -> str:
# # #     v = _norm(value)
# # #     if not v:
# # #         return ""
# # #     if " --" in v:
# # #         v = v.split(" --", 1)[0].strip()
# # #     if "•" in v:
# # #         v = v.split("•", 1)[0].strip()
# # #     v = re.sub(r"\bGeneric\b", "", v, flags=re.I).strip()
# # #     parts = [p.strip() for p in re.split(r"[;|]+", v) if p.strip()]
# # #     seen = set()
# # #     out = []
# # #     for p in parts:
# # #         pl = p.lower()
# # #         if pl in seen:
# # #             continue
# # #         seen.add(pl)
# # #         out.append(p)
# # #     return _norm("; ".join(out))

# # # def _general_value_suspicious(field: str, value: str) -> bool:
# # #     f = _norm(field).lower()
# # #     v = _norm(value)
# # #     vl = v.lower()
# # #     if not v:
# # #         return True
# # #     if ";" in v and sum(1 for t in _REGION_TOKENS if t in vl) >= 2:
# # #         return True
# # #     if f == "generic symbol" and (len(v) > 18 or ";" in v or "," in v):
# # #         return True
# # #     return False

# # # def _postprocess_general_lines(lines: List[str]) -> List[str]:
# # #     gen_re = re.compile(r"^SECTION=General \| FIELD=(.*?) \| VALUE=(.*)$")
# # #     kept_meta_fields = {"name", "description", "availability"}

# # #     meta_lines: List[str] = []
# # #     meta_seen = set()

# # #     order: List[str] = []
# # #     candidates: Dict[str, List[str]] = {}

# # #     for ln in lines:
# # #         m = gen_re.match(ln)
# # #         if not m:
# # #             continue
# # #         field = _norm(m.group(1))
# # #         val = _clean_general_candidate(field, m.group(2))
# # #         fl = field.lower()

# # #         if fl in kept_meta_fields:
# # #             if fl not in meta_seen:
# # #                 meta_seen.add(fl)
# # #                 meta_lines.append(ln)
# # #             continue

# # #         if field not in candidates:
# # #             candidates[field] = []
# # #             order.append(field)
# # #         candidates[field].append(val)

# # #     best: Dict[str, str] = {}
# # #     for field in order:
# # #         vals = candidates.get(field, [])
# # #         chosen = ""
# # #         for v in vals:
# # #             if not _general_value_suspicious(field, v):
# # #                 chosen = v
# # #                 break
# # #         if not chosen and vals:
# # #             chosen = vals[0]
# # #         if chosen:
# # #             best[field] = chosen

# # #     new_lines: List[str] = []
# # #     insertion_idx = 0
# # #     for ln in lines:
# # #         m = gen_re.match(ln)
# # #         if m:
# # #             field_l = _norm(m.group(1)).lower()
# # #             if field_l in kept_meta_fields:
# # #                 new_lines.append(ln)
# # #                 insertion_idx = len(new_lines)
# # #         else:
# # #             new_lines.append(ln)

# # #     recon: List[str] = []
# # #     for field in order:
# # #         if field in best:
# # #             recon.append(f"SECTION=General | FIELD={field} | VALUE={best[field]}")

# # #     return new_lines[:insertion_idx] + recon + new_lines[insertion_idx:]


# # # # ---------------- target column selection ----------------
# # # def _choose_target_header_from_doc(doc, filename_hint: Optional[str]) -> str:
# # #     toks = _filename_tokens(filename_hint)
# # #     seen: Dict[str, int] = {}
# # #     for pi in range(len(doc)):
# # #         page = doc[pi]
# # #         words = page.get_text("words")
# # #         if not words:
# # #             continue
# # #         lines = _group_lines(words)
# # #         header = _find_unit_test_header(lines)
# # #         if not header:
# # #             continue

# # #         header_y, header_ws = header
# # #         unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
# # #         unit_x0 = float(unit_word[0]) if unit_word else None

# # #         label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
# # #         value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
# # #         label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
# # #         value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)
# # #         header_texts = _compute_header_texts(page, value_cols, header_y)
# # #         if not header_texts:
# # #             continue

# # #         counts = []
# # #         for h in header_texts:
# # #             hl = _norm_header(h).lower()
# # #             c = sum(1 for t in toks if t in hl) if toks else 0
# # #             counts.append(c)

# # #         best = max(counts) if counts else 0
# # #         cand = [i for i, c in enumerate(counts) if c == best] if counts else [0]
# # #         cand2 = [i for i in cand if "generic" not in (_norm_header(header_texts[i]).lower())]
# # #         if cand2:
# # #             cand = cand2

# # #         alpha = [t for t in toks if not t.isdigit()]
# # #         if alpha and len(cand) > 1:
# # #             best2 = -1
# # #             besti = cand[0]
# # #             for i in cand:
# # #                 hl = _norm_header(header_texts[i]).lower()
# # #                 c2 = sum(1 for t in alpha if t in hl)
# # #                 if c2 > best2:
# # #                     best2 = c2
# # #                     besti = i
# # #             if best2 > 0:
# # #                 cand = [besti]

# # #         chosen_header = _norm_header(header_texts[cand[0]]).lower()
# # #         if chosen_header:
# # #             seen[chosen_header] = seen.get(chosen_header, 0) + 1

# # #     if not seen:
# # #         return ""
# # #     return max(seen.items(), key=lambda kv: kv[1])[0]

# # # def _infer_locked_target_bounds(doc, target_header_norm: str, filename_hint: Optional[str]) -> Optional[Dict[str, float]]:
# # #     toks = _filename_tokens(filename_hint)
# # #     for pi in range(len(doc)):
# # #         page = doc[pi]
# # #         words = page.get_text("words")
# # #         if not words:
# # #             continue
# # #         lines = _group_lines(words)
# # #         header = _find_unit_test_header(lines)
# # #         if not header:
# # #             continue

# # #         header_y, header_ws = header
# # #         unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
# # #         unit_x0 = float(unit_word[0]) if unit_word else None

# # #         label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
# # #         value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
# # #         label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
# # #         value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)
# # #         header_texts = _compute_header_texts(page, value_cols, header_y)
# # #         if not header_texts:
# # #             continue

# # #         if target_header_norm:
# # #             for i, h in enumerate(header_texts):
# # #                 if target_header_norm in _norm_header(h).lower():
# # #                     return value_cols[i]

# # #         if toks:
# # #             counts = []
# # #             for h in header_texts:
# # #                 hl = _norm_header(h).lower()
# # #                 counts.append(sum(1 for t in toks if t in hl))
# # #             best = max(counts)
# # #             cand = [i for i, c in enumerate(counts) if c == best]
# # #             cand2 = [i for i in cand if "generic" not in (_norm_header(header_texts[i]).lower())]
# # #             if cand2:
# # #                 cand = cand2
# # #             return value_cols[cand[0]]

# # #     return None


# # # # ---------------- main extraction ----------------
# # # def extract_ul_product_only_text(pdf_path: str, filename_hint: Optional[str] = None) -> str:
# # #     doc = fitz.open(pdf_path)
# # #     out_lines: List[str] = []

# # #     try:
# # #         page0_text = doc[0].get_text("text") if len(doc) > 0 else ""
# # #         meta = _infer_product_name_and_description(page0_text)
# # #         if meta.get("name"):
# # #             out_lines.append(f"SECTION=General | FIELD=Name | VALUE={meta['name']}")
# # #         if meta.get("description"):
# # #             out_lines.append(f"SECTION=General | FIELD=Description | VALUE={meta['description']}")
# # #         avail = _extract_availability_from_page_text(page0_text)
# # #         if avail:
# # #             out_lines.append(f"SECTION=General | FIELD=Availability | VALUE={avail}")

# # #         target_header_norm = _choose_target_header_from_doc(doc, filename_hint)
# # #         locked_bounds = _infer_locked_target_bounds(doc, target_header_norm, filename_hint)
# # #         if locked_bounds is None:
# # #             locked_bounds = {"x0": 220.0, "x1": float(doc[0].rect.width) - 2}

# # #         for pi in range(len(doc)):
# # #             page = doc[pi]
# # #             page_text_l = (page.get_text("text") or "").lower()
# # #             if "where to buy" in page_text_l:
# # #                 continue

# # #             words = page.get_text("words")
# # #             if not words:
# # #                 continue

# # #             lines = _group_lines(words)
# # #             header = _find_unit_test_header(lines)

# # #             unit_x0: Optional[float] = None
# # #             test_x0: Optional[float] = None
# # #             label_end: float = 200.0
# # #             target_bounds = locked_bounds

# # #             if header:
# # #                 header_y, header_ws = header
# # #                 unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
# # #                 test_word = next((w for w in header_ws if _norm(w[4]).lower() == "test"), None)
# # #                 method_word = next((w for w in header_ws if _norm(w[4]).lower() == "method"), None)

# # #                 unit_x0 = float(unit_word[0]) if unit_word else None
# # #                 if test_word:
# # #                     test_x0 = float(test_word[0])
# # #                 elif method_word:
# # #                     test_x0 = float(method_word[0])

# # #                 label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
# # #                 value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
# # #                 label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
# # #                 value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)

# # #                 header_texts = _compute_header_texts(page, value_cols, header_y)
# # #                 if target_header_norm and header_texts:
# # #                     for i, htxt in enumerate(header_texts):
# # #                         if target_header_norm in _norm_header(htxt).lower():
# # #                             target_bounds = value_cols[i]
# # #                             break

# # #             page_w = float(page.rect.width)
# # #             target_center = (float(target_bounds["x0"]) + float(target_bounds["x1"])) / 2.0
# # #             general_bounds = _infer_general_bounds_from_bullets(words, 200.0, page_w, target_center)
# # #             if general_bounds is None:
# # #                 general_bounds = _shrink_bounds_around_center(target_bounds, target_center, 420.0, page_w)

# # #             # -------- Pre-pass: learn indentation per SECTION for THIS PAGE --------
# # #             page_indent_samples: Dict[str, List[float]] = {}
# # #             tmp_section: Optional[str] = None
# # #             for _, ws in lines:
# # #                 # Determine section by reading label text (safe: uses label_end + target_bounds)
# # #                 label_s, val_s, unit_s, method_s = _split_cols(
# # #                     label_end=(200.0 if tmp_section == "General" else label_end),
# # #                     target_bounds=(general_bounds if tmp_section == "General" else target_bounds),
# # #                     unit_x0=(None if tmp_section == "General" else unit_x0),
# # #                     test_x0=(None if tmp_section == "General" else test_x0),
# # #                     ws=ws,
# # #                 )
# # #                 label_s = _norm(label_s)
# # #                 if label_s in SECTION_NAMES:
# # #                     tmp_section = label_s
# # #                     continue
# # #                 if tmp_section is None or tmp_section in {"General", "Notes"}:
# # #                     continue

# # #                 # Skip table header lines
# # #                 row_l = f"{label_s} {val_s} {unit_s} {method_s}".lower()
# # #                 if "unit" in row_l and ("test" in row_l or "method" in row_l):
# # #                     continue

# # #                 lx = _row_label_left_x(ws, float(label_end))
# # #                 if lx is not None and label_s and label_s not in DASHES:
# # #                     page_indent_samples.setdefault(tmp_section, []).append(float(lx))

# # #             page_indent_model: Dict[str, Dict[str, Optional[float]]] = {
# # #                 sec: _infer_indent_model(xs) for sec, xs in page_indent_samples.items()
# # #             }

# # #             # -------- Actual extraction pass --------
# # #             current_section: Optional[str] = None

# # #             current_general_field: Optional[str] = None
# # #             general_accum: List[str] = []

# # #             current_property: Optional[str] = None
# # #             current_method_default: str = ""
# # #             last_prop_idx: Optional[int] = None

# # #             # header lifespan guard
# # #             last_row_was_property_header = False
# # #             last_header_label_x: Optional[float] = None

# # #             def flush_general():
# # #                 nonlocal current_general_field, general_accum
# # #                 if current_general_field and general_accum:
# # #                     v = "; ".join([x for x in general_accum if x])
# # #                     if v:
# # #                         out_lines.append(f"SECTION=General | FIELD={current_general_field} | VALUE={v}")
# # #                 current_general_field = None
# # #                 general_accum = []

# # #             def reset_property_state():
# # #                 nonlocal current_property, current_method_default, last_prop_idx
# # #                 nonlocal last_row_was_property_header, last_header_label_x
# # #                 current_property = None
# # #                 current_method_default = ""
# # #                 last_prop_idx = None
# # #                 last_row_was_property_header = False
# # #                 last_header_label_x = None

# # #             for _, ws in lines:
# # #                 if current_section == "General":
# # #                     label_end_for_split = 200.0
# # #                     bounds_for_split = general_bounds
# # #                     unit_x0_for_split = None
# # #                     test_x0_for_split = None
# # #                 else:
# # #                     label_end_for_split = label_end
# # #                     bounds_for_split = target_bounds
# # #                     unit_x0_for_split = unit_x0
# # #                     test_x0_for_split = test_x0

# # #                 row_label_x = _row_label_left_x(ws, float(label_end_for_split))

# # #                 label_s, val_s, unit_s, method_s = _split_cols(
# # #                     label_end=label_end_for_split,
# # #                     target_bounds=bounds_for_split,
# # #                     unit_x0=unit_x0_for_split,
# # #                     test_x0=test_x0_for_split,
# # #                     ws=ws,
# # #                 )

# # #                 label_s = _norm(label_s)
# # #                 val_s = _norm(val_s)
# # #                 unit_s = _norm(unit_s)
# # #                 method_s = _norm(method_s)

# # #                 if not (label_s or val_s or unit_s or method_s):
# # #                     continue
# # #                 if _is_noise(f"{label_s} {val_s} {unit_s} {method_s}"):
# # #                     continue
# # #                 if val_s and _is_brand_only_value(val_s, filename_hint):
# # #                     continue

# # #                 if label_s in SECTION_NAMES:
# # #                     flush_general()
# # #                     reset_property_state()
# # #                     current_section = label_s
# # #                     continue

# # #                 if current_section is None or current_section == "Notes":
# # #                     continue

# # #                 row_l = f"{label_s} {val_s} {unit_s} {method_s}".lower()
# # #                 if "unit" in row_l and ("test" in row_l or "method" in row_l):
# # #                     flush_general()
# # #                     reset_property_state()
# # #                     continue

# # #                 # ---------------- General handling ----------------
# # #                 if current_section == "General":
# # #                     if label_s and GENERAL_FIELD_SKIP_RE.match(label_s):
# # #                         flush_general()
# # #                         continue

# # #                     if (not label_s) and (val_s or unit_s or method_s):
# # #                         if current_general_field:
# # #                             v = _strip_bullet(" ".join([val_s, unit_s, method_s]).strip())
# # #                             if v and v not in DASHES:
# # #                                 general_accum.append(v)
# # #                         continue

# # #                     if not label_s:
# # #                         continue

# # #                     if current_general_field and label_s != current_general_field:
# # #                         flush_general()
# # #                     current_general_field = label_s

# # #                     if val_s and val_s not in DASHES:
# # #                         v = _strip_bullet(val_s)
# # #                         if v and v not in DASHES:
# # #                             general_accum.append(v)
# # #                     continue

# # #                 # ---------------- method-only continuation ----------------
# # #                 if (not label_s) and (not val_s) and (not unit_s) and method_s:
# # #                     _append_method_to_last(out_lines, last_prop_idx, method_s)
# # #                     continue

# # #                 # ---------------- property header row detection ----------------
# # #                 label_clean = "" if label_s in DASHES else label_s

# # #                 header_like = False
# # #                 if label_clean and (not val_s or val_s in DASHES) and (not unit_s) and (not method_s) and (not _is_condition_like_label(label_clean)):
# # #                     header_like = True

# # #                 if label_clean and (not val_s or val_s in DASHES) and (
# # #                     STD_RE.search(label_clean) or METHOD_HINT_RE.search(label_clean) or STD_RE.search(method_s) or METHOD_HINT_RE.search(method_s)
# # #                 ) and (not _is_condition_like_label(label_clean)):
# # #                     header_like = True

# # #                 if header_like:
# # #                     prop, meth_default = _split_label_and_method(label_clean, method_s)
# # #                     if current_section == "Flammability" and re.search(r"\bmm\b", prop, flags=re.I):
# # #                         continue
# # #                     current_property = prop
# # #                     current_method_default = meth_default or current_method_default
# # #                     last_row_was_property_header = True
# # #                     last_header_label_x = row_label_x
# # #                     continue

# # #                 # ---------------- data rows ----------------
# # #                 if not method_s and current_method_default:
# # #                     method_s = current_method_default

# # #                 val_s, unit_s, method_s = _split_inline_unit_and_method(val_s, unit_s, method_s)

# # #                 # MFR heuristic
# # #                 if current_property and ("melt mass-flow rate" in current_property.lower() or "mfr" in current_property.lower()):
# # #                     if unit_s.lower() == "min" and ("1133" in method_s or "iso 1133" in method_s.lower()):
# # #                         unit_s = "g/10 min"

# # #                 # --- PROPERTY vs CONDITION decision (v2) ---
# # #                 model = page_indent_model.get(current_section, {"prop_x": None, "thr": None, "ready": False})
# # #                 prop_x = model.get("prop_x")
# # #                 thr = model.get("thr")
# # #                 ready = bool(model.get("ready"))

# # #                 def at_property_indent(x: Optional[float]) -> bool:
# # #                     if x is None:
# # #                         return False
# # #                     if ready and thr is not None:
# # #                         return float(x) <= float(thr)
# # #                     # fallback: within a few points of prop_x
# # #                     if prop_x is not None and float(x) <= float(prop_x) + 4.0:
# # #                         return True
# # #                     return False

# # #                 prop = current_property or (label_clean or label_s)
# # #                 cond = ""

# # #                 if current_property and label_clean and label_clean != current_property and val_s:
# # #                     cond_like = _is_condition_like_label(label_clean)

# # #                     # header lifespan guard: peer rows after a header become new properties
# # #                     if last_row_was_property_header and (not cond_like):
# # #                         if (last_header_label_x is not None and row_label_x is not None and abs(float(row_label_x) - float(last_header_label_x)) <= 4.0) or at_property_indent(row_label_x):
# # #                             current_property = None
# # #                             current_method_default = ""

# # #                     # indentation-based override: peer row -> new property
# # #                     if current_property and (not cond_like) and at_property_indent(row_label_x):
# # #                         current_property = None
# # #                         current_method_default = ""

# # #                     if current_property:
# # #                         prop = current_property
# # #                         cond = label_clean
# # #                     else:
# # #                         prop = label_clean
# # #                         cond = ""
# # #                         current_property = prop
# # #                         if method_s:
# # #                             current_method_default = method_s

# # #                 elif not current_property and label_clean and val_s and (not _is_condition_like_label(label_clean)):
# # #                     # establish property context for bare property rows
# # #                     if at_property_indent(row_label_x) or prop_x is None:
# # #                         current_property = label_clean
# # #                         if method_s:
# # #                             current_method_default = method_s
# # #                         prop = label_clean

# # #                 # clear header flag after consuming first data row after header
# # #                 last_row_was_property_header = False
# # #                 last_header_label_x = None

# # #                 if (not label_clean) and current_property:
# # #                     prop = current_property
# # #                     cond = ""

# # #                 if val_s and _is_measurement_row(val_s, unit_s, method_s, current_method_default):
# # #                     out_lines.append(
# # #                         f"SECTION={current_section} | PROPERTY={prop} | CONDITION={cond} | "
# # #                         f"VALUE={val_s} | UNIT={unit_s} | TEST_METHOD={method_s}"
# # #                     )
# # #                     last_prop_idx = len(out_lines) - 1
# # #                     continue

# # #                 if val_s and val_s not in DASHES:
# # #                     field_name = (label_clean or label_s) or current_property
# # #                     if not field_name:
# # #                         continue
# # #                     if STD_RE.search(val_s) and not _has_numeric(val_s.replace("ISO", "").replace("ASTM", "").replace("IEC", "").replace("DIN", "").replace("EN", "").replace("UL", "")):
# # #                         continue
# # #                     out_lines.append(f"SECTION={current_section} | FIELD={field_name} | VALUE={_strip_bullet(val_s)}")

# # #             flush_general()

# # #     finally:
# # #         doc.close()

# # #     out_lines = _postprocess_general_lines(out_lines)

# # #     cleaned: List[str] = []
# # #     seen = set()
# # #     for ln in out_lines:
# # #         ln = _norm(ln)
# # #         if not ln or ln in seen:
# # #             continue
# # #         seen.add(ln)
# # #         cleaned.append(ln)

# # #     return "\n".join(cleaned).strip()


# # # def iter_ul_pages(pdf_path: str, filename_hint: Optional[str] = None) -> Iterator[Dict[str, Any]]:
# # #     p = Path(pdf_path)
# # #     if not p.exists():
# # #         raise FileNotFoundError(f"PDF not found: {pdf_path}")

# # #     doc = fitz.open(pdf_path)
# # #     try:
# # #         yield {"event": "meta", "pages": len(doc), "mode": "ul_product_only"}

# # #         text_once = extract_ul_product_only_text(pdf_path, filename_hint=filename_hint)

# # #         for i in range(len(doc)):
# # #             page_no = i + 1
# # #             yield {"event": "page_start", "page": page_no}
# # #             if page_no == 1:
# # #                 yield {"event": "page", "page": page_no, "text": text_once}
# # #             else:
# # #                 yield {"event": "page", "page": page_no, "text": ""}

# # #     finally:
# # #         doc.close()



# # # ------------------------------------------updated code ------------------------------------------

# # # ul_service.py  (DROP-IN REPLACEMENT) — Row-merging v2.1
# # #
# # # This patch extends your Row-merging v2 to fix Celanex-style cases where a *new property row*
# # # contains an inline test condition in parentheses, e.g.:
# # #   "Melt Volume-Flow Rate (MVR) (250°C/2.16 kg)"
# # #
# # # Problem (holistic, not Celanex-only):
# # # - Your condition classifier sees "250°C/2.16 kg" and treats the whole label as "condition-like",
# # #   so it gets attached as CONDITION under the previous property (MFR).
# # #
# # # Fix (holistic):
# # # - Detect "PROPERTY NAME + (inline condition)" patterns and split them:
# # #     label -> base_property + inline_condition
# # # - When such a split exists AND there is a value, force the row to be treated as a NEW PROPERTY row
# # #   (peer row), not a condition under the previous property.
# # # - Preserve the inline condition as CONDITION for that new property row.
# # #
# # # This does NOT hardcode product names; it works for any UL tables that use this labeling pattern.

# # # import os
# # # import re
# # # import unicodedata
# # # import statistics
# # # from pathlib import Path
# # # from typing import Any, Dict, Iterator, List, Optional, Tuple

# # # try:
# # #     import fitz  # PyMuPDF
# # # except ImportError:
# # #     fitz = None

# # # if fitz is None:
# # #     raise ImportError("PyMuPDF not found. Please install it with 'pip install pymupdf'.")


# # # # ---------------- constants / regex ----------------
# # # DASHES = {"", "--", "-", "—", "––", "–"}

# # # SECTION_NAMES = {
# # #     "General", "Physical", "Mechanical", "Thermal", "Electrical",
# # #     "Processing", "Chemical", "Rheological", "Environmental", "Optical", "Other",
# # #     "Hardness", "Impact", "Injection", "Extrusion", "Aging", "Notes",
# # #     "Flammability", "Fill Analysis", "Additional Information", "Films", "Elastomers",
# # # }

# # # STD_RE = re.compile(r"\b(ISO|ASTM|DIN|IEC|EN|UL|SAE|JIS|VDA)\b", re.I)

# # # UNIT_HINT_RE = re.compile(
# # #     r"("
# # #     r"%|°C|°F|K|"
# # #     r"g/10\s*min|g/10min|g/10\s*min\.?|"
# # #     r"g/cm3|g/cm³|g/cm|"
# # #     r"kg/m3|kg/m³|"
# # #     r"MPa|GPa|kPa|Pa|bar|"
# # #     r"ohms·m|ohms·cm|ohm|ohms|Ω|"
# # #     r"cm3/10min|cm³/10min|cm3|cm³|"
# # #     r"kV/mm|kV|V|"
# # #     r"J/m|kJ/m2|kJ/m²|"
# # #     r"μgC/g|ugC/g|"
# # #     r"sec|s|min|hr|h|"
# # #     r"ppm|ppb|"
# # #     r"m/min|mm/min|"
# # #     r"W/m/K|W/mK|"
# # #     r"J/kg/°C|J/kg°C|J/kg/K|"
# # #     r"cm/cm/°C|cm/cm°C|"
# # #     r")\b|[/·²³]",
# # #     re.I,
# # # )

# # # METHOD_HINT_RE = re.compile(
# # #     r"\b(DSC|DMA|TGA|Karl\s*Fisher|Karl\s*Fischer|K-Fischer|FTIR)\b",
# # #     re.I
# # # )

# # # GENERAL_FIELD_SKIP_RE = re.compile(
# # #     r"^(Search for UL Yellow Card|UL Yellow Card(\s*\d+)?|Literature\s*\d+|Multi-Point Data)$",
# # #     re.I
# # # )

# # # NOISE_SUBSTRINGS = [
# # #     "the information presented here was acquired by ul",
# # #     "the information presented here",
# # #     "assumes no responsibility",
# # #     "cannot and will not take responsibility",
# # #     "validated with the manufacturer",
# # #     "strongly encourages",
# # #     "upon final product",
# # #     "final product or material selection",
# # #     "this website provides links",
# # #     "links to other websites",
# # #     "owned by third",
# # #     "third party",
# # #     "producer of the product",
# # #     "www.ulprospector.com",
# # #     "ul prospector |",
# # #     "all rights reserved",
# # #     "form no.",
# # #     "document created:",
# # #     "comparative purposes only",
# # #     "this information is provided for comparative",
# # #     "typical values",
# # # ]

# # # _STOP_TOKENS = {
# # #     "ul", "yellow", "card", "prospector", "pdf", "datasheet", "data", "sheet", "material",
# # #     "copy", "final"
# # # }

# # # _BULLET_TOKENS = {"•", "·", "▪", "◦", "●"}


# # # # ---------------- text helpers ----------------
# # # def _norm(s: str) -> str:
# # #     if s is None:
# # #         return ""
# # #     s = str(s).replace("\u00A0", " ")
# # #     s = unicodedata.normalize("NFKC", s)
# # #     s = re.sub(r"\s+", " ", s).strip()
# # #     return s

# # # def _norm_header(s: str) -> str:
# # #     s = _norm(s)
# # #     return s.replace("®", "").replace("™", "")

# # # def _strip_bullet(s: str) -> str:
# # #     s = _norm(s)
# # #     return re.sub(r"^\s*[•\-\u2022·]\s*", "", s).strip()

# # # def _is_noise(text: str) -> bool:
# # #     t = _norm(text).lower()
# # #     return any(x in t for x in NOISE_SUBSTRINGS)

# # # def _has_numeric(s: str) -> bool:
# # #     if not s:
# # #         return False
# # #     if re.search(r"[<>]=?\s*\d", s):
# # #         return True
# # #     return any(ch.isdigit() for ch in s)

# # # def _is_value_like_token(txt: str) -> bool:
# # #     if not txt:
# # #         return False
# # #     if txt in DASHES:
# # #         return True
# # #     if _has_numeric(txt):
# # #         return True
# # #     if re.search(r"\b(V-\d|5VA|HB|PLC)\b", txt, flags=re.I):
# # #         return True
# # #     return False

# # # def _filename_tokens(filename_hint: Optional[str]) -> List[str]:
# # #     if not filename_hint:
# # #         return []
# # #     name = os.path.basename(filename_hint)
# # #     name = re.sub(r"\.pdf$", "", name, flags=re.I)
# # #     name = unicodedata.normalize("NFKC", name)
# # #     name = name.replace("®", "").replace("™", "")
# # #     raw = re.split(r"[\s\-\_\(\)\[\]\{\}\/\\,]+", name.lower())
# # #     toks: List[str] = []
# # #     for t in raw:
# # #         t = t.strip()
# # #         if not t or t in _STOP_TOKENS:
# # #             continue
# # #         if len(t) >= 2:
# # #             toks.append(t)
# # #     return toks

# # # def _is_brand_only_value(val: str, filename_hint: Optional[str]) -> bool:
# # #     v = _norm_header(val).lower()
# # #     if not v or any(ch.isdigit() for ch in v):
# # #         return False
# # #     v = v.replace("tm", "").strip()
# # #     if not v:
# # #         return False
# # #     toks = [t for t in _filename_tokens(filename_hint) if not t.isdigit()]
# # #     if not toks:
# # #         return False
# # #     if any(v == t for t in toks) and len(v) <= 12:
# # #         return True
# # #     if len(v) <= 14 and " " not in v and any(t in v for t in toks):
# # #         return True
# # #     return False


# # # # ---------------- geometry + indentation model ----------------
# # # def _median_word_height(words: List[Tuple]) -> float:
# # #     hs: List[float] = []
# # #     for w in words:
# # #         try:
# # #             y0, y1 = float(w[1]), float(w[3])
# # #             if y1 > y0:
# # #                 hs.append(y1 - y0)
# # #         except Exception:
# # #             pass
# # #     return float(statistics.median(hs)) if hs else 10.0

# # # def _cluster(xs: List[float], gap: float) -> List[List[float]]:
# # #     if not xs:
# # #         return []
# # #     xs = sorted(xs)
# # #     clusters = [[xs[0]]]
# # #     for x in xs[1:]:
# # #         if x - clusters[-1][-1] > gap:
# # #             clusters.append([x])
# # #         else:
# # #             clusters[-1].append(x)
# # #     return clusters

# # # def _row_label_left_x(ws: List[Tuple], label_end: float) -> Optional[float]:
# # #     xs: List[float] = []
# # #     for w in ws:
# # #         txt = _norm(w[4])
# # #         if not txt or txt in _BULLET_TOKENS:
# # #             continue
# # #         x0, x1 = float(w[0]), float(w[2])
# # #         xc = (x0 + x1) / 2.0
# # #         if xc < label_end:
# # #             xs.append(x0)
# # #     return min(xs) if xs else None

# # # def _infer_indent_model(xs: List[float]) -> Dict[str, Optional[float]]:
# # #     if not xs:
# # #         return {"prop_x": None, "thr": None, "ready": False}

# # #     cl = _cluster(xs, gap=4.0)
# # #     stats = [(sum(c) / len(c), len(c)) for c in cl if c]
# # #     stats.sort(key=lambda t: t[0])

# # #     prop_x = stats[0][0]
# # #     cond_x = None
# # #     for cx, cn in stats[1:]:
# # #         if (cx - prop_x) >= 7.0 and cn >= 2:
# # #             cond_x = cx
# # #             break

# # #     if cond_x is None:
# # #         return {"prop_x": prop_x, "thr": None, "ready": False}

# # #     return {"prop_x": prop_x, "thr": (prop_x + cond_x) / 2.0, "ready": True}


# # # # ---------------- row grouping (safer merge) ----------------
# # # def _group_lines(words: List[Tuple], y_tol: float = 2.0) -> List[Tuple[float, List[Tuple]]]:
# # #     if not words:
# # #         return []

# # #     with_bl = 0
# # #     for w in words:
# # #         if len(w) >= 7 and w[5] is not None and w[6] is not None:
# # #             with_bl += 1
# # #     use_bl = (with_bl / max(1, len(words))) >= 0.30

# # #     h = _median_word_height(words)
# # #     dyn_y_tol = max(float(y_tol), 0.35 * h, 1.5)

# # #     if use_bl:
# # #         groups: Dict[Tuple[int, int], List[Tuple]] = {}
# # #         for w in words:
# # #             if len(w) >= 7 and w[5] is not None and w[6] is not None:
# # #                 key = (int(w[5]), int(w[6]))
# # #             else:
# # #                 key = (-1, -1)
# # #             groups.setdefault(key, []).append(w)

# # #         chunks: List[Dict[str, Any]] = []
# # #         for ws in groups.values():
# # #             ys = [float(x[1]) for x in ws]
# # #             yc = sum(ys) / max(1, len(ys))
# # #             x0 = min(float(w[0]) for w in ws)
# # #             x1 = max(float(w[2]) for w in ws)
# # #             y0 = min(float(w[1]) for w in ws)
# # #             y1 = max(float(w[3]) for w in ws)
# # #             chunks.append({"yc": yc, "ws": ws, "x0": x0, "x1": x1, "y0": y0, "y1": y1})

# # #         chunks.sort(key=lambda c: (c["yc"], c["x0"]))

# # #         merged: List[Dict[str, Any]] = []
# # #         for c in chunks:
# # #             if not merged:
# # #                 merged.append(c)
# # #                 continue

# # #             p = merged[-1]
# # #             if abs(c["yc"] - p["yc"]) > dyn_y_tol:
# # #                 merged.append(c)
# # #                 continue

# # #             inter_y = min(c["y1"], p["y1"]) - max(c["y0"], p["y0"])
# # #             y_ov = 0.0
# # #             if inter_y > 0:
# # #                 y_ov = inter_y / max(min(c["y1"] - c["y0"], p["y1"] - p["y0"]), 1e-6)

# # #             inter_x = min(c["x1"], p["x1"]) - max(c["x0"], p["x0"])
# # #             x_ov = 0.0
# # #             if inter_x > 0:
# # #                 x_ov = inter_x / max(min(c["x1"] - c["x0"], p["x1"] - p["x0"]), 1e-6)

# # #             if y_ov >= 0.60 or x_ov <= 0.25:
# # #                 new_ws = p["ws"] + c["ws"]
# # #                 ys2 = [float(x[1]) for x in new_ws]
# # #                 p["yc"] = sum(ys2) / max(1, len(ys2))
# # #                 p["ws"] = new_ws
# # #                 p["x0"] = min(p["x0"], c["x0"])
# # #                 p["x1"] = max(p["x1"], c["x1"])
# # #                 p["y0"] = min(p["y0"], c["y0"])
# # #                 p["y1"] = max(p["y1"], c["y1"])
# # #             else:
# # #                 merged.append(c)

# # #         out: List[Tuple[float, List[Tuple]]] = []
# # #         for c in merged:
# # #             out.append((float(c["yc"]), sorted(c["ws"], key=lambda w: float(w[0]))))
# # #         return out

# # #     ws_sorted = sorted(words, key=lambda w: (float(w[1]), float(w[0])))
# # #     lines: List[Tuple[float, List[Tuple]]] = []
# # #     cur: List[Tuple] = []
# # #     cur_y: Optional[float] = None
# # #     for w in ws_sorted:
# # #         y = float(w[1])
# # #         if cur_y is None or abs(y - cur_y) <= dyn_y_tol:
# # #             cur.append(w)
# # #             cur_y = y if cur_y is None else (cur_y + y) / 2
# # #         else:
# # #             lines.append((cur_y, sorted(cur, key=lambda x: float(x[0]))))
# # #             cur, cur_y = [w], y
# # #     if cur:
# # #         lines.append((cur_y if cur_y is not None else 0.0, sorted(cur, key=lambda x: float(x[0]))))
# # #     return lines


# # # def _find_unit_test_header(lines: List[Tuple[float, List[Tuple]]]) -> Optional[Tuple[float, List[Tuple]]]:
# # #     best = None
# # #     best_score = 0
# # #     for y, ws in lines:
# # #         toks = [_norm(w[4]).lower() for w in ws]
# # #         score = 0
# # #         if "unit" in toks:
# # #             score += 3
# # #         if "test" in toks:
# # #             score += 2
# # #         if "method" in toks:
# # #             score += 2
# # #         if score > best_score:
# # #             best_score = score
# # #             best = (y, ws)
# # #     return best if best_score >= 3 else None


# # # def _infer_label_end_guess(words: List[Tuple], header_y: Optional[float], unit_x0: Optional[float]) -> float:
# # #     if header_y is None:
# # #         return 200.0
# # #     xs: List[float] = []
# # #     for w in words:
# # #         x0, y0, txt = float(w[0]), float(w[1]), _norm(w[4])
# # #         if not txt:
# # #             continue
# # #         low = txt.lower()
# # #         if low in {"unit", "test", "method"}:
# # #             continue
# # #         if not (header_y - 45 <= y0 <= header_y + 18):
# # #             continue
# # #         if x0 <= 80:
# # #             continue
# # #         if unit_x0 is not None and x0 >= unit_x0 - 2:
# # #             continue
# # #         xs.append(x0)
# # #     if xs:
# # #         return max(160.0, min(xs) - 10.0)
# # #     return 200.0


# # # def _infer_value_cols_from_data(page, header_y: float, label_end: float, unit_x0: Optional[float]) -> List[Dict[str, float]]:
# # #     words = page.get_text("words")
# # #     right_limit = float(unit_x0) if unit_x0 is not None else float(page.rect.width) - 2
# # #     xs: List[float] = []
# # #     for w in words:
# # #         x0, y0, x1, txt = float(w[0]), float(w[1]), float(w[2]), _norm(w[4])
# # #         if not _is_value_like_token(txt):
# # #             continue
# # #         if not (header_y + 8 <= y0 <= header_y + 750):
# # #             continue
# # #         xc = (x0 + x1) / 2
# # #         if xc <= label_end + 8:
# # #             continue
# # #         if xc >= right_limit - 5:
# # #             continue
# # #         xs.append(xc)

# # #     clusters = _cluster(xs, gap=35.0)
# # #     centers = [sum(c) / len(c) for c in clusters]
# # #     centers.sort()

# # #     if not centers:
# # #         return [{"x0": label_end + 1, "x1": right_limit - 1}]

# # #     mids = [(centers[i] + centers[i + 1]) / 2 for i in range(len(centers) - 1)]
# # #     cols: List[Dict[str, float]] = []
# # #     left = label_end + 1
# # #     for i in range(len(centers)):
# # #         right = mids[i] if i < len(mids) else right_limit - 1
# # #         cols.append({"x0": left, "x1": right})
# # #         left = right
# # #     return cols


# # # def _compute_header_texts(page, value_cols: List[Dict[str, float]], header_y: float) -> List[str]:
# # #     words = page.get_text("words")
# # #     y_top = header_y - 110
# # #     y_bot = header_y + 14
# # #     out: List[str] = []
# # #     for c in value_cols:
# # #         toks = []
# # #         for w in words:
# # #             x0, y0, x1, txt = float(w[0]), float(w[1]), float(w[2]), _norm_header(w[4])
# # #             if not txt or txt in _BULLET_TOKENS or txt in DASHES:
# # #                 continue
# # #             low = txt.lower()
# # #             if low in {"unit", "test", "method"}:
# # #                 continue
# # #             if not (y_top <= y0 <= y_bot):
# # #                 continue
# # #             xc = (x0 + x1) / 2
# # #             if c["x0"] <= xc <= c["x1"]:
# # #                 toks.append((y0, x0, txt))
# # #         toks.sort()
# # #         out.append(_norm(" ".join(t[2] for t in toks)))
# # #     return out


# # # def _infer_general_bounds_from_bullets(
# # #     words: List[Tuple],
# # #     label_end: float,
# # #     page_width: float,
# # #     target_center: float,
# # # ) -> Optional[Dict[str, float]]:
# # #     bullet_xs: List[float] = []
# # #     for w in words:
# # #         tok = _norm(w[4])
# # #         if tok not in _BULLET_TOKENS:
# # #             continue
# # #         x0 = float(w[0])
# # #         y0 = float(w[1])
# # #         if y0 > 560:
# # #             continue
# # #         if x0 <= label_end + 10:
# # #             continue
# # #         bullet_xs.append(x0)

# # #     if not bullet_xs:
# # #         return None

# # #     clusters = _cluster(bullet_xs, gap=60.0)
# # #     centers = sorted([sum(c) / len(c) for c in clusters if c])
# # #     if not centers:
# # #         return None

# # #     best_i = 0
# # #     best_d = abs(centers[0] - target_center)
# # #     for i, cx in enumerate(centers[1:], start=1):
# # #         d = abs(cx - target_center)
# # #         if d < best_d:
# # #             best_d = d
# # #             best_i = i

# # #     left_edge = label_end + 1.0
# # #     right_edge = page_width - 2.0
# # #     if len(centers) > 1:
# # #         mids = [(centers[i] + centers[i + 1]) / 2.0 for i in range(len(centers) - 1)]
# # #         if best_i > 0:
# # #             left_edge = max(left_edge, mids[best_i - 1])
# # #         if best_i < len(mids):
# # #             right_edge = min(right_edge, mids[best_i])

# # #     pad_l = 35.0
# # #     pad_r = 35.0
# # #     x0 = max(label_end + 1.0, left_edge - pad_l)
# # #     x1 = min(page_width - 2.0, right_edge + pad_r)
# # #     if x1 <= x0 + 10:
# # #         return None
# # #     return {"x0": x0, "x1": x1}


# # # def _shrink_bounds_around_center(bounds: Dict[str, float], center: float, max_width: float, page_width: float) -> Dict[str, float]:
# # #     bw = float(bounds["x1"]) - float(bounds["x0"])
# # #     if bw <= max_width:
# # #         return bounds
# # #     half = max_width / 2.0
# # #     x0 = max(0.0, center - half)
# # #     x1 = min(page_width - 2.0, center + half)
# # #     if x1 <= x0 + 10:
# # #         return bounds
# # #     return {"x0": x0, "x1": x1}


# # # # ---------------- splitting: ONLY target material column + unit/method + condition ----------------
# # # def _split_cols(
# # #     *,
# # #     label_end: float,
# # #     target_bounds: Dict[str, float],
# # #     unit_x0: Optional[float],
# # #     test_x0: Optional[float],
# # #     ws: List[Tuple],
# # #     unit_pad: float = 12.0,
# # #     test_pad: float = 12.0,
# # # ) -> Tuple[str, str, str, str]:
# # #     label_parts: List[str] = []
# # #     value_parts: List[str] = []
# # #     unit_parts: List[str] = []
# # #     method_parts: List[str] = []

# # #     tx0 = float(target_bounds["x0"])
# # #     tx1 = float(target_bounds["x1"])

# # #     for w in sorted(ws, key=lambda w: float(w[0])):
# # #         txt = _norm(w[4])
# # #         if not txt or txt in _BULLET_TOKENS:
# # #             continue
# # #         x0, x1 = float(w[0]), float(w[2])
# # #         xc = (x0 + x1) / 2

# # #         if xc < label_end:
# # #             label_parts.append(txt)
# # #             continue

# # #         if unit_x0 is not None and xc >= float(unit_x0) - unit_pad:
# # #             if test_x0 is not None and xc >= float(test_x0) - test_pad:
# # #                 method_parts.append(txt)
# # #             else:
# # #                 unit_parts.append(txt)
# # #             continue

# # #         if tx0 <= xc <= tx1:
# # #             value_parts.append(txt)

# # #     return (
# # #         _norm(" ".join(label_parts)),
# # #         _norm(" ".join(value_parts)),
# # #         _norm(" ".join(unit_parts)),
# # #         _norm(" ".join(method_parts)),
# # #     )


# # # # ---------------- parsing helpers ----------------
# # # def _split_label_and_method(label_s: str, method_s: str) -> Tuple[str, str]:
# # #     label_s = _norm(label_s)
# # #     method_s = _norm(method_s)
# # #     default_method = method_s

# # #     m = re.search(r"\(([^)]+)\)", label_s)
# # #     if m:
# # #         inside = _norm(m.group(1))
# # #         if STD_RE.search(inside) or METHOD_HINT_RE.search(inside):
# # #             prop = _norm(label_s[:m.start()]).strip(" -:")
# # #             if prop:
# # #                 return prop, default_method or inside

# # #     m2 = re.search(r"^(.*?)(\b(?:ISO|ASTM|DIN|IEC|EN|UL|SAE|JIS|VDA)\b.*)$", label_s, flags=re.I)
# # #     if m2:
# # #         prop = _norm(m2.group(1)).strip(" -:")
# # #         meth = _norm(m2.group(2))
# # #         if prop:
# # #             return prop, default_method or meth

# # #     return label_s, default_method


# # # def _split_inline_unit_and_method(value_s: str, unit_s: str, method_s: str) -> Tuple[str, str, str]:
# # #     value_s = _norm(value_s)
# # #     unit_s = _norm(unit_s)
# # #     method_s = _norm(method_s)

# # #     if not value_s:
# # #         return value_s, unit_s, method_s
# # #     if unit_s and method_s:
# # #         return value_s, unit_s, method_s

# # #     pat = re.compile(
# # #         r"^(?P<val>[<>]=?\s*[-+]?\d+(?:\.\d+)?(?:E[+-]?\d+)?(?:\s*(?:to|-)\s*[-+]?\d+(?:\.\d+)?(?:E[+-]?\d+)?)?)\s+"
# # #         r"(?P<unit>[A-Za-z°%μΩ/·²³0-9\.\-]+(?:\s*/\s*[A-Za-z0-9°%μΩ]+)?)"
# # #         r"(?:\s+(?P<rest>.+))?$",
# # #         re.I
# # #     )
# # #     m = pat.match(value_s)
# # #     if m and (not unit_s):
# # #         val = _norm(m.group("val"))
# # #         unit = _norm(m.group("unit")).replace(" ", "")
# # #         unit = unit.replace("cm3", "cm3").replace("cm³", "cm3")
# # #         rest = _norm(m.group("rest") or "")
# # #         if UNIT_HINT_RE.search(unit) or unit.lower() in {"ppm", "ppb", "%", "j/m"} or "g/10" in unit.lower():
# # #             unit_s = unit
# # #             value_s = val
# # #             if rest and not method_s:
# # #                 method_s = rest

# # #     if unit_s.lower() == "min" and ("g/10" in value_s.lower() or "/10" in value_s):
# # #         unit_s = "g/10 min"

# # #     return value_s, unit_s, method_s


# # # # ---------------- condition-like heuristics ----------------
# # # # IMPORTANT: keeps processing-table property labels OUT of condition-like tokens.
# # # _CONDITION_LIKE_TOKENS = {
# # #     "break", "yield", "elongation",
# # #     "flow", "across flow", "transverse", "md", "td",
# # #     "unannealed", "annealed",
# # #     "m-scale",
# # #     "shore", "shore a", "shore d", "shorea", "shored",
# # # }

# # # def _is_condition_like_label(label: str) -> bool:
# # #     s = _norm(label)
# # #     if not s:
# # #         return False
# # #     sl = s.lower()

# # #     if sl in _CONDITION_LIKE_TOKENS:
# # #         return True

# # #     if re.search(r"\b-?\d+(\.\d+)?\s*°\s*c\b", sl):
# # #         return True
# # #     if re.search(r"\b-?\d+(\.\d+)?\s*(mhz|khz|hz)\b", sl):
# # #         return True
# # #     if re.search(r"\b-?\d+(\.\d+)?\s*(mpa|gpa|kpa|pa|bar)\b", sl):
# # #         return True
# # #     if re.search(r"°\s*c.*\b(hr|h|min|sec|s)\b", sl):
# # #         return True
# # #     if re.fullmatch(r"--\s*\d+", sl):
# # #         return True

# # #     if re.search(r"°\s*c\s*/\s*[-+]?\d", sl) and ("kg" in sl or "g" in sl):
# # #         return True

# # #     return False


# # # # NEW (v2.1): detect "PROPERTY NAME + (inline condition)" and split it.
# # # _PAREN_TAIL_RE = re.compile(r"\(([^()]*)\)\s*$")

# # # def _looks_like_inline_condition(text: str) -> bool:
# # #     """
# # #     Guard to avoid treating "(ISO 1133)" as a condition.
# # #     True only when the text looks like a test condition (temp/freq/pressure/time/load/etc.).
# # #     """
# # #     t = _norm(text)
# # #     if not t:
# # #         return False
# # #     tl = t.lower()
# # #     # Strong signals: degree sign, slash with numbers, or explicit units
# # #     if "°" in t:
# # #         return True
# # #     if "/" in t and re.search(r"\d", t):
# # #         return True
# # #     if re.search(r"\b(mhz|khz|hz|mpa|gpa|kpa|bar|kg|g|n|hr|h|min|sec|s)\b", tl):
# # #         # Avoid mistaking "ISO 1133" as condition
# # #         if STD_RE.search(t):
# # #             return False
# # #         return True
# # #     # Pure numeric with comparator is also a condition-like snippet
# # #     if re.fullmatch(r"[<>]=?\s*[-+]?\d+(\.\d+)?", t):
# # #         return True
# # #     return False

# # # def _split_property_label_with_inline_condition(label: str) -> Tuple[str, str]:
# # #     """
# # #     Splits:
# # #       "Melt Volume-Flow Rate (MVR) (250°C/2.16 kg)" -> ("Melt Volume-Flow Rate (MVR)", "250°C/2.16 kg")
# # #     Works generically for any property label with trailing condition parentheses.
# # #     """
# # #     s = _norm(label)
# # #     if not s:
# # #         return "", ""

# # #     conds: List[str] = []
# # #     cur = s
# # #     while True:
# # #         m = _PAREN_TAIL_RE.search(cur)
# # #         if not m:
# # #             break
# # #         inside = _norm(m.group(1))
# # #         if _looks_like_inline_condition(inside) or _is_condition_like_label(inside):
# # #             conds.insert(0, inside)
# # #             cur = _norm(cur[:m.start()]).rstrip()
# # #             continue
# # #         break

# # #     base = _norm(cur)
# # #     cond = _norm(" ".join(conds))
# # #     if base and cond:
# # #         return base, cond
# # #     return s, ""


# # # def _is_measurement_row(value_s: str, unit_s: str, method_s: str, method_default: str) -> bool:
# # #     value_s = _norm(value_s)
# # #     unit_s = _norm(unit_s)
# # #     method_s = _norm(method_s)
# # #     method_default = _norm(method_default)

# # #     if not value_s or value_s in DASHES:
# # #         return False
# # #     if not (_has_numeric(value_s) or re.search(r"\b(V-\d|5VA|HB|PLC)\b", value_s, flags=re.I)):
# # #         return False

# # #     if unit_s and UNIT_HINT_RE.search(unit_s):
# # #         return True
# # #     if method_s and (STD_RE.search(method_s) or METHOD_HINT_RE.search(method_s) or len(method_s) >= 3):
# # #         return True
# # #     if method_default:
# # #         return True
# # #     return False


# # # def _append_method_to_last(out_lines: List[str], last_idx: Optional[int], more_method: str) -> None:
# # #     if last_idx is None:
# # #         return
# # #     more_method = _norm(more_method)
# # #     if not more_method:
# # #         return
# # #     line = out_lines[last_idx]
# # #     if "TEST_METHOD=" not in line:
# # #         return
# # #     prefix, old = line.rsplit("TEST_METHOD=", 1)
# # #     old_m = _norm(old)
# # #     if not old_m:
# # #         new_m = more_method
# # #     else:
# # #         if more_method.lower() in old_m.lower():
# # #             new_m = old_m
# # #         else:
# # #             new_m = f"{old_m}; {more_method}"
# # #     out_lines[last_idx] = prefix + "TEST_METHOD=" + new_m


# # # # ---------------- page-text helpers ----------------
# # # def _infer_product_name_and_description(page_text: str) -> Dict[str, str]:
# # #     out = {"name": "", "description": ""}
# # #     if not page_text:
# # #         return out
# # #     lines = [ln.strip() for ln in page_text.splitlines() if ln.strip()]

# # #     grade = ""
# # #     for ln in lines:
# # #         if re.fullmatch(r"[A-Za-z]{0,8}\d{3,8}[A-Za-z0-9\-\(\)\/]*", ln) or re.fullmatch(r"\d{3,8}[A-Za-z0-9\-\(\)\/]*", ln):
# # #             grade = ln
# # #             break
# # #     out["name"] = grade

# # #     if grade:
# # #         try:
# # #             idx = lines.index(grade)
# # #             for nxt in lines[idx + 1: idx + 10]:
# # #                 if nxt in SECTION_NAMES or _is_noise(nxt):
# # #                     break
# # #                 if len(nxt) >= 12:
# # #                     out["description"] = _norm(nxt)
# # #                     break
# # #         except ValueError:
# # #             pass
# # #     return out

# # # def _extract_availability_from_page_text(page_text: str) -> str:
# # #     if not page_text:
# # #         return ""
# # #     lines = [_norm(ln) for ln in page_text.splitlines() if _norm(ln)]
# # #     idx = None
# # #     for i, ln in enumerate(lines):
# # #         if ln.lower() == "availability":
# # #             idx = i
# # #             break
# # #     if idx is None:
# # #         return ""

# # #     items: List[str] = []
# # #     seen = set()
# # #     for ln in lines[idx + 1:]:
# # #         if ln in SECTION_NAMES:
# # #             break
# # #         cleaned = _strip_bullet(ln)
# # #         if not cleaned or cleaned.lower() == "availability":
# # #             continue
# # #         if cleaned in seen:
# # #             break
# # #         seen.add(cleaned)
# # #         items.append(cleaned)
# # #     return "; ".join(items)


# # # # ---------------- General post-processing ----------------
# # # _REGION_TOKENS = {"africa", "middle", "east", "asia", "pacific", "europe", "latin", "america", "north", "south"}

# # # def _clean_general_candidate(field: str, value: str) -> str:
# # #     v = _norm(value)
# # #     if not v:
# # #         return ""
# # #     if " --" in v:
# # #         v = v.split(" --", 1)[0].strip()
# # #     if "•" in v:
# # #         v = v.split("•", 1)[0].strip()
# # #     v = re.sub(r"\bGeneric\b", "", v, flags=re.I).strip()
# # #     parts = [p.strip() for p in re.split(r"[;|]+", v) if p.strip()]
# # #     seen = set()
# # #     out = []
# # #     for p in parts:
# # #         pl = p.lower()
# # #         if pl in seen:
# # #             continue
# # #         seen.add(pl)
# # #         out.append(p)
# # #     return _norm("; ".join(out))

# # # def _general_value_suspicious(field: str, value: str) -> bool:
# # #     f = _norm(field).lower()
# # #     v = _norm(value)
# # #     vl = v.lower()
# # #     if not v:
# # #         return True
# # #     if ";" in v and sum(1 for t in _REGION_TOKENS if t in vl) >= 2:
# # #         return True
# # #     if f == "generic symbol" and (len(v) > 18 or ";" in v or "," in v):
# # #         return True
# # #     return False

# # # def _postprocess_general_lines(lines: List[str]) -> List[str]:
# # #     gen_re = re.compile(r"^SECTION=General \| FIELD=(.*?) \| VALUE=(.*)$")
# # #     kept_meta_fields = {"name", "description", "availability"}

# # #     meta_lines: List[str] = []
# # #     meta_seen = set()

# # #     order: List[str] = []
# # #     candidates: Dict[str, List[str]] = {}

# # #     for ln in lines:
# # #         m = gen_re.match(ln)
# # #         if not m:
# # #             continue
# # #         field = _norm(m.group(1))
# # #         val = _clean_general_candidate(field, m.group(2))
# # #         fl = field.lower()

# # #         if fl in kept_meta_fields:
# # #             if fl not in meta_seen:
# # #                 meta_seen.add(fl)
# # #                 meta_lines.append(ln)
# # #             continue

# # #         if field not in candidates:
# # #             candidates[field] = []
# # #             order.append(field)
# # #         candidates[field].append(val)

# # #     best: Dict[str, str] = {}
# # #     for field in order:
# # #         vals = candidates.get(field, [])
# # #         chosen = ""
# # #         for v in vals:
# # #             if not _general_value_suspicious(field, v):
# # #                 chosen = v
# # #                 break
# # #         if not chosen and vals:
# # #             chosen = vals[0]
# # #         if chosen:
# # #             best[field] = chosen

# # #     new_lines: List[str] = []
# # #     insertion_idx = 0
# # #     for ln in lines:
# # #         m = gen_re.match(ln)
# # #         if m:
# # #             field_l = _norm(m.group(1)).lower()
# # #             if field_l in kept_meta_fields:
# # #                 new_lines.append(ln)
# # #                 insertion_idx = len(new_lines)
# # #         else:
# # #             new_lines.append(ln)

# # #     recon: List[str] = []
# # #     for field in order:
# # #         if field in best:
# # #             recon.append(f"SECTION=General | FIELD={field} | VALUE={best[field]}")

# # #     return new_lines[:insertion_idx] + recon + new_lines[insertion_idx:]


# # # # ---------------- target column selection ----------------
# # # def _choose_target_header_from_doc(doc, filename_hint: Optional[str]) -> str:
# # #     toks = _filename_tokens(filename_hint)
# # #     seen: Dict[str, int] = {}
# # #     for pi in range(len(doc)):
# # #         page = doc[pi]
# # #         words = page.get_text("words")
# # #         if not words:
# # #             continue
# # #         lines = _group_lines(words)
# # #         header = _find_unit_test_header(lines)
# # #         if not header:
# # #             continue

# # #         header_y, header_ws = header
# # #         unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
# # #         unit_x0 = float(unit_word[0]) if unit_word else None

# # #         label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
# # #         value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
# # #         label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
# # #         value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)
# # #         header_texts = _compute_header_texts(page, value_cols, header_y)
# # #         if not header_texts:
# # #             continue

# # #         counts = []
# # #         for h in header_texts:
# # #             hl = _norm_header(h).lower()
# # #             c = sum(1 for t in toks if t in hl) if toks else 0
# # #             counts.append(c)

# # #         best = max(counts) if counts else 0
# # #         cand = [i for i, c in enumerate(counts) if c == best] if counts else [0]
# # #         cand2 = [i for i in cand if "generic" not in (_norm_header(header_texts[i]).lower())]
# # #         if cand2:
# # #             cand = cand2

# # #         alpha = [t for t in toks if not t.isdigit()]
# # #         if alpha and len(cand) > 1:
# # #             best2 = -1
# # #             besti = cand[0]
# # #             for i in cand:
# # #                 hl = _norm_header(header_texts[i]).lower()
# # #                 c2 = sum(1 for t in alpha if t in hl)
# # #                 if c2 > best2:
# # #                     best2 = c2
# # #                     besti = i
# # #             if best2 > 0:
# # #                 cand = [besti]

# # #         chosen_header = _norm_header(header_texts[cand[0]]).lower()
# # #         if chosen_header:
# # #             seen[chosen_header] = seen.get(chosen_header, 0) + 1

# # #     if not seen:
# # #         return ""
# # #     return max(seen.items(), key=lambda kv: kv[1])[0]

# # # def _infer_locked_target_bounds(doc, target_header_norm: str, filename_hint: Optional[str]) -> Optional[Dict[str, float]]:
# # #     toks = _filename_tokens(filename_hint)
# # #     for pi in range(len(doc)):
# # #         page = doc[pi]
# # #         words = page.get_text("words")
# # #         if not words:
# # #             continue
# # #         lines = _group_lines(words)
# # #         header = _find_unit_test_header(lines)
# # #         if not header:
# # #             continue

# # #         header_y, header_ws = header
# # #         unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
# # #         unit_x0 = float(unit_word[0]) if unit_word else None

# # #         label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
# # #         value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
# # #         label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
# # #         value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)
# # #         header_texts = _compute_header_texts(page, value_cols, header_y)
# # #         if not header_texts:
# # #             continue

# # #         if target_header_norm:
# # #             for i, h in enumerate(header_texts):
# # #                 if target_header_norm in _norm_header(h).lower():
# # #                     return value_cols[i]

# # #         if toks:
# # #             counts = []
# # #             for h in header_texts:
# # #                 hl = _norm_header(h).lower()
# # #                 counts.append(sum(1 for t in toks if t in hl))
# # #             best = max(counts)
# # #             cand = [i for i, c in enumerate(counts) if c == best]
# # #             cand2 = [i for i in cand if "generic" not in (_norm_header(header_texts[i]).lower())]
# # #             if cand2:
# # #                 cand = cand2
# # #             return value_cols[cand[0]]

# # #     return None


# # # # ---------------- main extraction ----------------
# # # def extract_ul_product_only_text(pdf_path: str, filename_hint: Optional[str] = None) -> str:
# # #     doc = fitz.open(pdf_path)
# # #     out_lines: List[str] = []

# # #     try:
# # #         page0_text = doc[0].get_text("text") if len(doc) > 0 else ""
# # #         meta = _infer_product_name_and_description(page0_text)
# # #         if meta.get("name"):
# # #             out_lines.append(f"SECTION=General | FIELD=Name | VALUE={meta['name']}")
# # #         if meta.get("description"):
# # #             out_lines.append(f"SECTION=General | FIELD=Description | VALUE={meta['description']}")
# # #         avail = _extract_availability_from_page_text(page0_text)
# # #         if avail:
# # #             out_lines.append(f"SECTION=General | FIELD=Availability | VALUE={avail}")

# # #         target_header_norm = _choose_target_header_from_doc(doc, filename_hint)
# # #         locked_bounds = _infer_locked_target_bounds(doc, target_header_norm, filename_hint)
# # #         if locked_bounds is None:
# # #             locked_bounds = {"x0": 220.0, "x1": float(doc[0].rect.width) - 2}

# # #         for pi in range(len(doc)):
# # #             page = doc[pi]
# # #             page_text_l = (page.get_text("text") or "").lower()
# # #             if "where to buy" in page_text_l:
# # #                 continue

# # #             words = page.get_text("words")
# # #             if not words:
# # #                 continue

# # #             lines = _group_lines(words)
# # #             header = _find_unit_test_header(lines)

# # #             unit_x0: Optional[float] = None
# # #             test_x0: Optional[float] = None
# # #             label_end: float = 200.0
# # #             target_bounds = locked_bounds

# # #             if header:
# # #                 header_y, header_ws = header
# # #                 unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
# # #                 test_word = next((w for w in header_ws if _norm(w[4]).lower() == "test"), None)
# # #                 method_word = next((w for w in header_ws if _norm(w[4]).lower() == "method"), None)

# # #                 unit_x0 = float(unit_word[0]) if unit_word else None
# # #                 if test_word:
# # #                     test_x0 = float(test_word[0])
# # #                 elif method_word:
# # #                     test_x0 = float(method_word[0])

# # #                 label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
# # #                 value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
# # #                 label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
# # #                 value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)

# # #                 header_texts = _compute_header_texts(page, value_cols, header_y)
# # #                 if target_header_norm and header_texts:
# # #                     for i, htxt in enumerate(header_texts):
# # #                         if target_header_norm in _norm_header(htxt).lower():
# # #                             target_bounds = value_cols[i]
# # #                             break

# # #             page_w = float(page.rect.width)
# # #             target_center = (float(target_bounds["x0"]) + float(target_bounds["x1"])) / 2.0
# # #             general_bounds = _infer_general_bounds_from_bullets(words, 200.0, page_w, target_center)
# # #             if general_bounds is None:
# # #                 general_bounds = _shrink_bounds_around_center(target_bounds, target_center, 420.0, page_w)

# # #             # -------- Pre-pass: learn indentation per SECTION for THIS PAGE --------
# # #             page_indent_samples: Dict[str, List[float]] = {}
# # #             tmp_section: Optional[str] = None
# # #             for _, ws in lines:
# # #                 label_s, val_s, unit_s, method_s = _split_cols(
# # #                     label_end=(200.0 if tmp_section == "General" else label_end),
# # #                     target_bounds=(general_bounds if tmp_section == "General" else target_bounds),
# # #                     unit_x0=(None if tmp_section == "General" else unit_x0),
# # #                     test_x0=(None if tmp_section == "General" else test_x0),
# # #                     ws=ws,
# # #                 )
# # #                 label_s = _norm(label_s)
# # #                 if label_s in SECTION_NAMES:
# # #                     tmp_section = label_s
# # #                     continue
# # #                 if tmp_section is None or tmp_section in {"General", "Notes"}:
# # #                     continue
# # #                 row_l = f"{label_s} {val_s} {unit_s} {method_s}".lower()
# # #                 if "unit" in row_l and ("test" in row_l or "method" in row_l):
# # #                     continue
# # #                 lx = _row_label_left_x(ws, float(label_end))
# # #                 if lx is not None and label_s and label_s not in DASHES:
# # #                     page_indent_samples.setdefault(tmp_section, []).append(float(lx))

# # #             page_indent_model: Dict[str, Dict[str, Optional[float]]] = {
# # #                 sec: _infer_indent_model(xs) for sec, xs in page_indent_samples.items()
# # #             }

# # #             # -------- Actual extraction pass --------
# # #             current_section: Optional[str] = None

# # #             current_general_field: Optional[str] = None
# # #             general_accum: List[str] = []

# # #             current_property: Optional[str] = None
# # #             current_method_default: str = ""
# # #             last_prop_idx: Optional[int] = None

# # #             last_row_was_property_header = False
# # #             last_header_label_x: Optional[float] = None

# # #             def flush_general():
# # #                 nonlocal current_general_field, general_accum
# # #                 if current_general_field and general_accum:
# # #                     v = "; ".join([x for x in general_accum if x])
# # #                     if v:
# # #                         out_lines.append(f"SECTION=General | FIELD={current_general_field} | VALUE={v}")
# # #                 current_general_field = None
# # #                 general_accum = []

# # #             def reset_property_state():
# # #                 nonlocal current_property, current_method_default, last_prop_idx
# # #                 nonlocal last_row_was_property_header, last_header_label_x
# # #                 current_property = None
# # #                 current_method_default = ""
# # #                 last_prop_idx = None
# # #                 last_row_was_property_header = False
# # #                 last_header_label_x = None

# # #             for _, ws in lines:
# # #                 if current_section == "General":
# # #                     label_end_for_split = 200.0
# # #                     bounds_for_split = general_bounds
# # #                     unit_x0_for_split = None
# # #                     test_x0_for_split = None
# # #                 else:
# # #                     label_end_for_split = label_end
# # #                     bounds_for_split = target_bounds
# # #                     unit_x0_for_split = unit_x0
# # #                     test_x0_for_split = test_x0

# # #                 row_label_x = _row_label_left_x(ws, float(label_end_for_split))

# # #                 label_s, val_s, unit_s, method_s = _split_cols(
# # #                     label_end=label_end_for_split,
# # #                     target_bounds=bounds_for_split,
# # #                     unit_x0=unit_x0_for_split,
# # #                     test_x0=test_x0_for_split,
# # #                     ws=ws,
# # #                 )

# # #                 label_s = _norm(label_s)
# # #                 val_s = _norm(val_s)
# # #                 unit_s = _norm(unit_s)
# # #                 method_s = _norm(method_s)

# # #                 if not (label_s or val_s or unit_s or method_s):
# # #                     continue
# # #                 if _is_noise(f"{label_s} {val_s} {unit_s} {method_s}"):
# # #                     continue
# # #                 if val_s and _is_brand_only_value(val_s, filename_hint):
# # #                     continue

# # #                 if label_s in SECTION_NAMES:
# # #                     flush_general()
# # #                     reset_property_state()
# # #                     current_section = label_s
# # #                     continue

# # #                 if current_section is None or current_section == "Notes":
# # #                     continue

# # #                 row_l = f"{label_s} {val_s} {unit_s} {method_s}".lower()
# # #                 if "unit" in row_l and ("test" in row_l or "method" in row_l):
# # #                     flush_general()
# # #                     reset_property_state()
# # #                     continue

# # #                 # ---------------- General handling ----------------
# # #                 if current_section == "General":
# # #                     if label_s and GENERAL_FIELD_SKIP_RE.match(label_s):
# # #                         flush_general()
# # #                         continue

# # #                     if (not label_s) and (val_s or unit_s or method_s):
# # #                         if current_general_field:
# # #                             v = _strip_bullet(" ".join([val_s, unit_s, method_s]).strip())
# # #                             if v and v not in DASHES:
# # #                                 general_accum.append(v)
# # #                         continue

# # #                     if not label_s:
# # #                         continue

# # #                     if current_general_field and label_s != current_general_field:
# # #                         flush_general()
# # #                     current_general_field = label_s

# # #                     if val_s and val_s not in DASHES:
# # #                         v = _strip_bullet(val_s)
# # #                         if v and v not in DASHES:
# # #                             general_accum.append(v)
# # #                     continue

# # #                 # ---------------- method-only continuation ----------------
# # #                 if (not label_s) and (not val_s) and (not unit_s) and method_s:
# # #                     _append_method_to_last(out_lines, last_prop_idx, method_s)
# # #                     continue

# # #                 # ---------------- property header row detection ----------------
# # #                 label_clean = "" if label_s in DASHES else label_s

# # #                 header_like = False
# # #                 if label_clean and (not val_s or val_s in DASHES) and (not unit_s) and (not method_s) and (not _is_condition_like_label(label_clean)):
# # #                     header_like = True

# # #                 if label_clean and (not val_s or val_s in DASHES) and (
# # #                     STD_RE.search(label_clean) or METHOD_HINT_RE.search(label_clean) or STD_RE.search(method_s) or METHOD_HINT_RE.search(method_s)
# # #                 ) and (not _is_condition_like_label(label_clean)):
# # #                     header_like = True

# # #                 if header_like:
# # #                     prop, meth_default = _split_label_and_method(label_clean, method_s)
# # #                     if current_section == "Flammability" and re.search(r"\bmm\b", prop, flags=re.I):
# # #                         continue
# # #                     current_property = prop
# # #                     current_method_default = meth_default or current_method_default
# # #                     last_row_was_property_header = True
# # #                     last_header_label_x = row_label_x
# # #                     continue

# # #                 # ---------------- data rows ----------------
# # #                 if not method_s and current_method_default:
# # #                     method_s = current_method_default

# # #                 val_s, unit_s, method_s = _split_inline_unit_and_method(val_s, unit_s, method_s)

# # #                 # MFR heuristic
# # #                 if current_property and ("melt mass-flow rate" in current_property.lower() or "mfr" in current_property.lower()):
# # #                     if unit_s.lower() == "min" and ("1133" in method_s or "iso 1133" in method_s.lower()):
# # #                         unit_s = "g/10 min"

# # #                 # --- PROPERTY vs CONDITION decision (v2.1) ---
# # #                 model = page_indent_model.get(current_section, {"prop_x": None, "thr": None, "ready": False})
# # #                 prop_x = model.get("prop_x")
# # #                 thr = model.get("thr")
# # #                 ready = bool(model.get("ready"))

# # #                 def at_property_indent(x: Optional[float]) -> bool:
# # #                     if x is None:
# # #                         return False
# # #                     if ready and thr is not None:
# # #                         return float(x) <= float(thr)
# # #                     if prop_x is not None and float(x) <= float(prop_x) + 4.0:
# # #                         return True
# # #                     return False

# # #                 # NEW: split "PROPERTY + (inline condition)" labels
# # #                 base_label, inline_cond = _split_property_label_with_inline_condition(label_clean)
# # #                 base_label = _norm(base_label)
# # #                 inline_cond = _norm(inline_cond)

# # #                 prop = current_property or (base_label or label_clean or label_s)
# # #                 cond = ""

# # #                 if current_property and base_label and base_label != current_property and val_s:
# # #                     cond_like = _is_condition_like_label(base_label)

# # #                     # If this label contains an inline condition, it is a NEW property row by definition.
# # #                     # (This fixes MVR under MFR, etc.)
# # #                     if inline_cond:
# # #                         current_property = None
# # #                         current_method_default = ""

# # #                     # header lifespan guard: peer rows after a header become new properties
# # #                     if current_property and last_row_was_property_header and (not cond_like):
# # #                         if (last_header_label_x is not None and row_label_x is not None and abs(float(row_label_x) - float(last_header_label_x)) <= 4.0) or at_property_indent(row_label_x):
# # #                             current_property = None
# # #                             current_method_default = ""

# # #                     # indentation-based override: peer row -> new property
# # #                     if current_property and (not cond_like) and at_property_indent(row_label_x):
# # #                         current_property = None
# # #                         current_method_default = ""

# # #                     if current_property:
# # #                         prop = current_property
# # #                         cond = base_label  # treat as condition under current property
# # #                     else:
# # #                         prop = base_label
# # #                         cond = inline_cond  # keep inline condition with this new property
# # #                         current_property = prop
# # #                         if method_s:
# # #                             current_method_default = method_s

# # #                 elif not current_property and base_label and val_s and (not _is_condition_like_label(base_label)):
# # #                     if at_property_indent(row_label_x) or prop_x is None:
# # #                         current_property = base_label
# # #                         if method_s:
# # #                             current_method_default = method_s
# # #                         prop = base_label
# # #                         cond = inline_cond  # if present

# # #                 last_row_was_property_header = False
# # #                 last_header_label_x = None

# # #                 if (not base_label) and current_property:
# # #                     prop = current_property
# # #                     cond = ""

# # #                 if val_s and _is_measurement_row(val_s, unit_s, method_s, current_method_default):
# # #                     out_lines.append(
# # #                         f"SECTION={current_section} | PROPERTY={prop} | CONDITION={cond} | "
# # #                         f"VALUE={val_s} | UNIT={unit_s} | TEST_METHOD={method_s}"
# # #                     )
# # #                     last_prop_idx = len(out_lines) - 1
# # #                     continue

# # #                 if val_s and val_s not in DASHES:
# # #                     field_name = (base_label or label_clean or label_s) or current_property
# # #                     if not field_name:
# # #                         continue
# # #                     if STD_RE.search(val_s) and not _has_numeric(val_s.replace("ISO", "").replace("ASTM", "").replace("IEC", "").replace("DIN", "").replace("EN", "").replace("UL", "")):
# # #                         continue
# # #                     out_lines.append(f"SECTION={current_section} | FIELD={field_name} | VALUE={_strip_bullet(val_s)}")

# # #             flush_general()

# # #     finally:
# # #         doc.close()

# # #     out_lines = _postprocess_general_lines(out_lines)

# # #     cleaned: List[str] = []
# # #     seen = set()
# # #     for ln in out_lines:
# # #         ln = _norm(ln)
# # #         if not ln or ln in seen:
# # #             continue
# # #         seen.add(ln)
# # #         cleaned.append(ln)

# # #     return "\n".join(cleaned).strip()


# # # def iter_ul_pages(pdf_path: str, filename_hint: Optional[str] = None) -> Iterator[Dict[str, Any]]:
# # #     p = Path(pdf_path)
# # #     if not p.exists():
# # #         raise FileNotFoundError(f"PDF not found: {pdf_path}")

# # #     doc = fitz.open(pdf_path)
# # #     try:
# # #         yield {"event": "meta", "pages": len(doc), "mode": "ul_product_only"}

# # #         text_once = extract_ul_product_only_text(pdf_path, filename_hint=filename_hint)

# # #         for i in range(len(doc)):
# # #             page_no = i + 1
# # #             yield {"event": "page_start", "page": page_no}
# # #             if page_no == 1:
# # #                 yield {"event": "page", "page": page_no, "text": text_once}
# # #             else:
# # #                 yield {"event": "page", "page": page_no, "text": ""}

# # #     finally:
# # #         doc.close()



# # # ------------------------------------------Grand finale ------------------------------------------

# # # ul_service.py  (DROP-IN REPLACEMENT) — Row-merging v2.2
# # #
# # # Goal of v2.2:
# # # Fix “sticky header” / subheader row-merging in UL tables *holistically* (no property hardcoding),
# # # especially for cases like CELANEX Injection where a header row (e.g., "Drying Time") causes many
# # # subsequent peer-property rows (Processing (Melt) Temp, Mold Temperature, etc.) to be incorrectly
# # # attached as CONDITIONS under the header.
# # #
# # # What’s new vs your current v2.1:
# # # 1) Adds a "condition-band" capture between label column and value column:
# # #    - Many UL tables have an unlabeled "test condition" subcolumn (e.g., "250°C/2.16 kg")
# # #      that sits between label and value.
# # #    - Previously this band was discarded by _split_cols, so “(250°C/2.16 kg)” could be lost,
# # #      and the parser might mis-assign the next property (MVR) as a CONDITION under MFR.
# # #
# # # 2) Adds a “subheader/property reset” detector:
# # #    - Tracks whether current_property came from a label-only header row.
# # #    - If we’re under a header-like property and we have already seen at least one “condition row”,
# # #      then a subsequent indented label that looks like a *property name* is promoted to a NEW property
# # #      even if it’s indented like conditions (fixes the Celanex Injection sticky behavior).
# # #
# # # 3) Keeps what already works:
# # #    - Directional/short condition tokens (Flow, Across Flow, MD/TD, Break, etc.) stay CONDITIONS.
# # #    - Numeric condition patterns (°C, MHz, MPa, "190°C/2.16 kg") stay CONDITIONS.
# # #    - Method inheritance + method-only continuation is unchanged.
# # #
# # # NOTE: This patch still does not address General-table bleed; it’s focused on row-merging.

# # import os
# # import re
# # import unicodedata
# # import statistics
# # from pathlib import Path
# # from typing import Any, Dict, Iterator, List, Optional, Tuple

# # try:
# #     import fitz  # PyMuPDF
# # except ImportError:
# #     fitz = None

# # if fitz is None:
# #     raise ImportError("PyMuPDF not found. Please install it with 'pip install pymupdf'.")


# # # ---------------- constants / regex ----------------
# # DASHES = {"", "--", "-", "—", "––", "–"}

# # SECTION_NAMES = {
# #     "General", "Physical", "Mechanical", "Thermal", "Electrical",
# #     "Processing", "Chemical", "Rheological", "Environmental", "Optical", "Other",
# #     "Hardness", "Impact", "Injection", "Extrusion", "Aging", "Notes",
# #     "Flammability", "Fill Analysis", "Additional Information", "Films", "Elastomers",
# # }

# # STD_RE = re.compile(r"\b(ISO|ASTM|DIN|IEC|EN|UL|SAE|JIS|VDA)\b", re.I)

# # UNIT_HINT_RE = re.compile(
# #     r"("
# #     r"%|°C|°F|K|"
# #     r"g/10\s*min|g/10min|g/10\s*min\.?|"
# #     r"g/cm3|g/cm³|g/cm|"
# #     r"kg/m3|kg/m³|"
# #     r"MPa|GPa|kPa|Pa|bar|"
# #     r"ohms·m|ohms·cm|ohm|ohms|Ω|"
# #     r"cm3/10min|cm³/10min|cm3|cm³|"
# #     r"kV/mm|kV|V|"
# #     r"J/m|kJ/m2|kJ/m²|"
# #     r"μgC/g|ugC/g|"
# #     r"sec|s|min|hr|h|"
# #     r"ppm|ppb|"
# #     r"m/min|mm/min|"
# #     r"W/m/K|W/mK|"
# #     r"J/kg/°C|J/kg°C|J/kg/K|"
# #     r"cm/cm/°C|cm/cm°C|"
# #     r")\b|[/·²³]",
# #     re.I,
# # )

# # METHOD_HINT_RE = re.compile(
# #     r"\b(DSC|DMA|TGA|Karl\s*Fisher|Karl\s*Fischer|K-Fischer|FTIR)\b",
# #     re.I
# # )

# # GENERAL_FIELD_SKIP_RE = re.compile(
# #     r"^(Search for UL Yellow Card|UL Yellow Card(\s*\d+)?|Literature\s*\d+|Multi-Point Data)$",
# #     re.I
# # )

# # NOISE_SUBSTRINGS = [
# #     "the information presented here was acquired by ul",
# #     "the information presented here",
# #     "assumes no responsibility",
# #     "cannot and will not take responsibility",
# #     "validated with the manufacturer",
# #     "strongly encourages",
# #     "upon final product",
# #     "final product or material selection",
# #     "this website provides links",
# #     "links to other websites",
# #     "owned by third",
# #     "third party",
# #     "producer of the product",
# #     "www.ulprospector.com",
# #     "ul prospector |",
# #     "all rights reserved",
# #     "form no.",
# #     "document created:",
# #     "comparative purposes only",
# #     "this information is provided for comparative",
# #     "typical values",
# # ]

# # _STOP_TOKENS = {
# #     "ul", "yellow", "card", "prospector", "pdf", "datasheet", "data", "sheet", "material",
# #     "copy", "final"
# # }

# # _BULLET_TOKENS = {"•", "·", "▪", "◦", "●"}


# # # ---------------- text helpers ----------------
# # def _norm(s: str) -> str:
# #     if s is None:
# #         return ""
# #     s = str(s).replace("\u00A0", " ")
# #     s = unicodedata.normalize("NFKC", s)
# #     s = re.sub(r"\s+", " ", s).strip()
# #     return s

# # def _norm_header(s: str) -> str:
# #     s = _norm(s)
# #     return s.replace("®", "").replace("™", "")

# # def _strip_bullet(s: str) -> str:
# #     s = _norm(s)
# #     return re.sub(r"^\s*[•\-\u2022·]\s*", "", s).strip()

# # def _is_noise(text: str) -> bool:
# #     t = _norm(text).lower()
# #     return any(x in t for x in NOISE_SUBSTRINGS)

# # def _has_numeric(s: str) -> bool:
# #     if not s:
# #         return False
# #     if re.search(r"[<>]=?\s*\d", s):
# #         return True
# #     return any(ch.isdigit() for ch in s)

# # def _is_value_like_token(txt: str) -> bool:
# #     if not txt:
# #         return False
# #     if txt in DASHES:
# #         return True
# #     if _has_numeric(txt):
# #         return True
# #     if re.search(r"\b(V-\d|5VA|HB|PLC)\b", txt, flags=re.I):
# #         return True
# #     return False

# # def _filename_tokens(filename_hint: Optional[str]) -> List[str]:
# #     if not filename_hint:
# #         return []
# #     name = os.path.basename(filename_hint)
# #     name = re.sub(r"\.pdf$", "", name, flags=re.I)
# #     name = unicodedata.normalize("NFKC", name)
# #     name = name.replace("®", "").replace("™", "")
# #     raw = re.split(r"[\s\-\_\(\)\[\]\{\}\/\\,]+", name.lower())
# #     toks: List[str] = []
# #     for t in raw:
# #         t = t.strip()
# #         if not t or t in _STOP_TOKENS:
# #             continue
# #         if len(t) >= 2:
# #             toks.append(t)
# #     return toks

# # def _is_brand_only_value(val: str, filename_hint: Optional[str]) -> bool:
# #     v = _norm_header(val).lower()
# #     if not v or any(ch.isdigit() for ch in v):
# #         return False
# #     v = v.replace("tm", "").strip()
# #     if not v:
# #         return False
# #     toks = [t for t in _filename_tokens(filename_hint) if not t.isdigit()]
# #     if not toks:
# #         return False
# #     if any(v == t for t in toks) and len(v) <= 12:
# #         return True
# #     if len(v) <= 14 and " " not in v and any(t in v for t in toks):
# #         return True
# #     return False


# # # ---------------- geometry + indentation model ----------------
# # def _median_word_height(words: List[Tuple]) -> float:
# #     hs: List[float] = []
# #     for w in words:
# #         try:
# #             y0, y1 = float(w[1]), float(w[3])
# #             if y1 > y0:
# #                 hs.append(y1 - y0)
# #         except Exception:
# #             pass
# #     return float(statistics.median(hs)) if hs else 10.0

# # def _cluster(xs: List[float], gap: float) -> List[List[float]]:
# #     if not xs:
# #         return []
# #     xs = sorted(xs)
# #     clusters = [[xs[0]]]
# #     for x in xs[1:]:
# #         if x - clusters[-1][-1] > gap:
# #             clusters.append([x])
# #         else:
# #             clusters[-1].append(x)
# #     return clusters

# # def _row_label_left_x(ws: List[Tuple], label_end: float) -> Optional[float]:
# #     xs: List[float] = []
# #     for w in ws:
# #         txt = _norm(w[4])
# #         if not txt or txt in _BULLET_TOKENS:
# #             continue
# #         x0, x1 = float(w[0]), float(w[2])
# #         xc = (x0 + x1) / 2.0
# #         if xc < label_end:
# #             xs.append(x0)
# #     return min(xs) if xs else None

# # def _infer_indent_model(xs: List[float]) -> Dict[str, Optional[float]]:
# #     if not xs:
# #         return {"prop_x": None, "thr": None, "ready": False}

# #     cl = _cluster(xs, gap=4.0)
# #     stats = [(sum(c) / len(c), len(c)) for c in cl if c]
# #     stats.sort(key=lambda t: t[0])

# #     prop_x = stats[0][0]
# #     cond_x = None
# #     for cx, cn in stats[1:]:
# #         if (cx - prop_x) >= 7.0 and cn >= 2:
# #             cond_x = cx
# #             break

# #     if cond_x is None:
# #         return {"prop_x": prop_x, "thr": None, "ready": False}

# #     return {"prop_x": prop_x, "thr": (prop_x + cond_x) / 2.0, "ready": True}


# # # ---------------- row grouping (safer merge) ----------------
# # def _group_lines(words: List[Tuple], y_tol: float = 2.0) -> List[Tuple[float, List[Tuple]]]:
# #     if not words:
# #         return []

# #     with_bl = 0
# #     for w in words:
# #         if len(w) >= 7 and w[5] is not None and w[6] is not None:
# #             with_bl += 1
# #     use_bl = (with_bl / max(1, len(words))) >= 0.30

# #     h = _median_word_height(words)
# #     dyn_y_tol = max(float(y_tol), 0.35 * h, 1.5)

# #     if use_bl:
# #         groups: Dict[Tuple[int, int], List[Tuple]] = {}
# #         for w in words:
# #             if len(w) >= 7 and w[5] is not None and w[6] is not None:
# #                 key = (int(w[5]), int(w[6]))
# #             else:
# #                 key = (-1, -1)
# #             groups.setdefault(key, []).append(w)

# #         chunks: List[Dict[str, Any]] = []
# #         for ws in groups.values():
# #             ys = [float(x[1]) for x in ws]
# #             yc = sum(ys) / max(1, len(ys))
# #             x0 = min(float(w[0]) for w in ws)
# #             x1 = max(float(w[2]) for w in ws)
# #             y0 = min(float(w[1]) for w in ws)
# #             y1 = max(float(w[3]) for w in ws)
# #             chunks.append({"yc": yc, "ws": ws, "x0": x0, "x1": x1, "y0": y0, "y1": y1})

# #         chunks.sort(key=lambda c: (c["yc"], c["x0"]))

# #         merged: List[Dict[str, Any]] = []
# #         for c in chunks:
# #             if not merged:
# #                 merged.append(c)
# #                 continue

# #             p = merged[-1]
# #             if abs(c["yc"] - p["yc"]) > dyn_y_tol:
# #                 merged.append(c)
# #                 continue

# #             inter_y = min(c["y1"], p["y1"]) - max(c["y0"], p["y0"])
# #             y_ov = 0.0
# #             if inter_y > 0:
# #                 y_ov = inter_y / max(min(c["y1"] - c["y0"], p["y1"] - p["y0"]), 1e-6)

# #             inter_x = min(c["x1"], p["x1"]) - max(c["x0"], p["x0"])
# #             x_ov = 0.0
# #             if inter_x > 0:
# #                 x_ov = inter_x / max(min(c["x1"] - c["x0"], p["x1"] - p["x0"]), 1e-6)

# #             if y_ov >= 0.60 or x_ov <= 0.25:
# #                 new_ws = p["ws"] + c["ws"]
# #                 ys2 = [float(x[1]) for x in new_ws]
# #                 p["yc"] = sum(ys2) / max(1, len(ys2))
# #                 p["ws"] = new_ws
# #                 p["x0"] = min(p["x0"], c["x0"])
# #                 p["x1"] = max(p["x1"], c["x1"])
# #                 p["y0"] = min(p["y0"], c["y0"])
# #                 p["y1"] = max(p["y1"], c["y1"])
# #             else:
# #                 merged.append(c)

# #         out: List[Tuple[float, List[Tuple]]] = []
# #         for c in merged:
# #             out.append((float(c["yc"]), sorted(c["ws"], key=lambda w: float(w[0]))))
# #         return out

# #     ws_sorted = sorted(words, key=lambda w: (float(w[1]), float(w[0])))
# #     lines: List[Tuple[float, List[Tuple]]] = []
# #     cur: List[Tuple] = []
# #     cur_y: Optional[float] = None
# #     for w in ws_sorted:
# #         y = float(w[1])
# #         if cur_y is None or abs(y - cur_y) <= dyn_y_tol:
# #             cur.append(w)
# #             cur_y = y if cur_y is None else (cur_y + y) / 2
# #         else:
# #             lines.append((cur_y, sorted(cur, key=lambda x: float(x[0]))))
# #             cur, cur_y = [w], y
# #     if cur:
# #         lines.append((cur_y if cur_y is not None else 0.0, sorted(cur, key=lambda x: float(x[0]))))
# #     return lines


# # def _find_unit_test_header(lines: List[Tuple[float, List[Tuple]]]) -> Optional[Tuple[float, List[Tuple]]]:
# #     best = None
# #     best_score = 0
# #     for y, ws in lines:
# #         toks = [_norm(w[4]).lower() for w in ws]
# #         score = 0
# #         if "unit" in toks:
# #             score += 3
# #         if "test" in toks:
# #             score += 2
# #         if "method" in toks:
# #             score += 2
# #         if score > best_score:
# #             best_score = score
# #             best = (y, ws)
# #     return best if best_score >= 3 else None


# # def _infer_label_end_guess(words: List[Tuple], header_y: Optional[float], unit_x0: Optional[float]) -> float:
# #     if header_y is None:
# #         return 200.0
# #     xs: List[float] = []
# #     for w in words:
# #         x0, y0, txt = float(w[0]), float(w[1]), _norm(w[4])
# #         if not txt:
# #             continue
# #         low = txt.lower()
# #         if low in {"unit", "test", "method"}:
# #             continue
# #         if not (header_y - 45 <= y0 <= header_y + 18):
# #             continue
# #         if x0 <= 80:
# #             continue
# #         if unit_x0 is not None and x0 >= unit_x0 - 2:
# #             continue
# #         xs.append(x0)
# #     if xs:
# #         return max(160.0, min(xs) - 10.0)
# #     return 200.0


# # def _infer_value_cols_from_data(page, header_y: float, label_end: float, unit_x0: Optional[float]) -> List[Dict[str, float]]:
# #     words = page.get_text("words")
# #     right_limit = float(unit_x0) if unit_x0 is not None else float(page.rect.width) - 2
# #     xs: List[float] = []
# #     for w in words:
# #         x0, y0, x1, txt = float(w[0]), float(w[1]), float(w[2]), _norm(w[4])
# #         if not _is_value_like_token(txt):
# #             continue
# #         if not (header_y + 8 <= y0 <= header_y + 750):
# #             continue
# #         xc = (x0 + x1) / 2
# #         if xc <= label_end + 8:
# #             continue
# #         if xc >= right_limit - 5:
# #             continue
# #         xs.append(xc)

# #     clusters = _cluster(xs, gap=35.0)
# #     centers = [sum(c) / len(c) for c in clusters]
# #     centers.sort()

# #     if not centers:
# #         return [{"x0": label_end + 1, "x1": right_limit - 1}]

# #     mids = [(centers[i] + centers[i + 1]) / 2 for i in range(len(centers) - 1)]
# #     cols: List[Dict[str, float]] = []
# #     left = label_end + 1
# #     for i in range(len(centers)):
# #         right = mids[i] if i < len(mids) else right_limit - 1
# #         cols.append({"x0": left, "x1": right})
# #         left = right
# #     return cols


# # def _compute_header_texts(page, value_cols: List[Dict[str, float]], header_y: float) -> List[str]:
# #     words = page.get_text("words")
# #     y_top = header_y - 110
# #     y_bot = header_y + 14
# #     out: List[str] = []
# #     for c in value_cols:
# #         toks = []
# #         for w in words:
# #             x0, y0, x1, txt = float(w[0]), float(w[1]), float(w[2]), _norm_header(w[4])
# #             if not txt or txt in _BULLET_TOKENS or txt in DASHES:
# #                 continue
# #             low = txt.lower()
# #             if low in {"unit", "test", "method"}:
# #                 continue
# #             if not (y_top <= y0 <= y_bot):
# #                 continue
# #             xc = (x0 + x1) / 2
# #             if c["x0"] <= xc <= c["x1"]:
# #                 toks.append((y0, x0, txt))
# #         toks.sort()
# #         out.append(_norm(" ".join(t[2] for t in toks)))
# #     return out


# # def _infer_general_bounds_from_bullets(
# #     words: List[Tuple],
# #     label_end: float,
# #     page_width: float,
# #     target_center: float,
# # ) -> Optional[Dict[str, float]]:
# #     bullet_xs: List[float] = []
# #     for w in words:
# #         tok = _norm(w[4])
# #         if tok not in _BULLET_TOKENS:
# #             continue
# #         x0 = float(w[0])
# #         y0 = float(w[1])
# #         if y0 > 560:
# #             continue
# #         if x0 <= label_end + 10:
# #             continue
# #         bullet_xs.append(x0)

# #     if not bullet_xs:
# #         return None

# #     clusters = _cluster(bullet_xs, gap=60.0)
# #     centers = sorted([sum(c) / len(c) for c in clusters if c])
# #     if not centers:
# #         return None

# #     best_i = 0
# #     best_d = abs(centers[0] - target_center)
# #     for i, cx in enumerate(centers[1:], start=1):
# #         d = abs(cx - target_center)
# #         if d < best_d:
# #             best_d = d
# #             best_i = i

# #     left_edge = label_end + 1.0
# #     right_edge = page_width - 2.0
# #     if len(centers) > 1:
# #         mids = [(centers[i] + centers[i + 1]) / 2.0 for i in range(len(centers) - 1)]
# #         if best_i > 0:
# #             left_edge = max(left_edge, mids[best_i - 1])
# #         if best_i < len(mids):
# #             right_edge = min(right_edge, mids[best_i])

# #     pad_l = 35.0
# #     pad_r = 35.0
# #     x0 = max(label_end + 1.0, left_edge - pad_l)
# #     x1 = min(page_width - 2.0, right_edge + pad_r)
# #     if x1 <= x0 + 10:
# #         return None
# #     return {"x0": x0, "x1": x1}


# # def _shrink_bounds_around_center(bounds: Dict[str, float], center: float, max_width: float, page_width: float) -> Dict[str, float]:
# #     bw = float(bounds["x1"]) - float(bounds["x0"])
# #     if bw <= max_width:
# #         return bounds
# #     half = max_width / 2.0
# #     x0 = max(0.0, center - half)
# #     x1 = min(page_width - 2.0, center + half)
# #     if x1 <= x0 + 10:
# #         return bounds
# #     return {"x0": x0, "x1": x1}


# # # ---------------- splitting: ONLY target material column + unit/method + condition ----------------
# # def _split_cols(
# #     *,
# #     label_end: float,
# #     target_bounds: Dict[str, float],
# #     unit_x0: Optional[float],
# #     test_x0: Optional[float],
# #     ws: List[Tuple],
# #     unit_pad: float = 12.0,
# #     test_pad: float = 12.0,
# # ) -> Tuple[str, str, str, str]:
# #     label_parts: List[str] = []
# #     value_parts: List[str] = []
# #     unit_parts: List[str] = []
# #     method_parts: List[str] = []

# #     tx0 = float(target_bounds["x0"])
# #     tx1 = float(target_bounds["x1"])

# #     for w in sorted(ws, key=lambda w: float(w[0])):
# #         txt = _norm(w[4])
# #         if not txt or txt in _BULLET_TOKENS:
# #             continue
# #         x0, x1 = float(w[0]), float(w[2])
# #         xc = (x0 + x1) / 2

# #         if xc < label_end:
# #             label_parts.append(txt)
# #             continue

# #         if unit_x0 is not None and xc >= float(unit_x0) - unit_pad:
# #             if test_x0 is not None and xc >= float(test_x0) - test_pad:
# #                 method_parts.append(txt)
# #             else:
# #                 unit_parts.append(txt)
# #             continue

# #         if tx0 <= xc <= tx1:
# #             value_parts.append(txt)

# #     return (
# #         _norm(" ".join(label_parts)),
# #         _norm(" ".join(value_parts)),
# #         _norm(" ".join(unit_parts)),
# #         _norm(" ".join(method_parts)),
# #     )


# # def _extract_condition_band(
# #     ws: List[Tuple],
# #     *,
# #     label_end: float,
# #     value_x0: float,
# #     unit_x0: Optional[float],
# #     unit_pad: float = 12.0,
# # ) -> str:
# #     """
# #     Capture text that appears between the label column and the target material value column.
# #     UL often uses this band as a "test condition" subcolumn (e.g., '250°C/2.16 kg').
# #     """
# #     parts: List[str] = []
# #     # Keep a small margin so we don't steal label/value tokens.
# #     left = float(label_end) + 1.0
# #     right = float(value_x0) - 2.0
# #     if right <= left + 2:
# #         return ""

# #     for w in sorted(ws, key=lambda w: float(w[0])):
# #         txt = _norm(w[4])
# #         if not txt or txt in _BULLET_TOKENS or txt in DASHES:
# #             continue
# #         x0, x1 = float(w[0]), float(w[2])
# #         xc = (x0 + x1) / 2.0

# #         # exclude unit/method zone
# #         if unit_x0 is not None and xc >= float(unit_x0) - unit_pad:
# #             continue

# #         if left <= xc <= right:
# #             parts.append(txt)

# #     return _norm(" ".join(parts))


# # # ---------------- parsing helpers ----------------
# # def _split_label_and_method(label_s: str, method_s: str) -> Tuple[str, str]:
# #     label_s = _norm(label_s)
# #     method_s = _norm(method_s)
# #     default_method = method_s

# #     m = re.search(r"\(([^)]+)\)", label_s)
# #     if m:
# #         inside = _norm(m.group(1))
# #         if STD_RE.search(inside) or METHOD_HINT_RE.search(inside):
# #             prop = _norm(label_s[:m.start()]).strip(" -:")
# #             if prop:
# #                 return prop, default_method or inside

# #     m2 = re.search(r"^(.*?)(\b(?:ISO|ASTM|DIN|IEC|EN|UL|SAE|JIS|VDA)\b.*)$", label_s, flags=re.I)
# #     if m2:
# #         prop = _norm(m2.group(1)).strip(" -:")
# #         meth = _norm(m2.group(2))
# #         if prop:
# #             return prop, default_method or meth

# #     return label_s, default_method


# # def _split_inline_unit_and_method(value_s: str, unit_s: str, method_s: str) -> Tuple[str, str, str]:
# #     value_s = _norm(value_s)
# #     unit_s = _norm(unit_s)
# #     method_s = _norm(method_s)

# #     if not value_s:
# #         return value_s, unit_s, method_s
# #     if unit_s and method_s:
# #         return value_s, unit_s, method_s

# #     pat = re.compile(
# #         r"^(?P<val>[<>]=?\s*[-+]?\d+(?:\.\d+)?(?:E[+-]?\d+)?(?:\s*(?:to|-)\s*[-+]?\d+(?:\.\d+)?(?:E[+-]?\d+)?)?)\s+"
# #         r"(?P<unit>[A-Za-z°%μΩ/·²³0-9\.\-]+(?:\s*/\s*[A-Za-z0-9°%μΩ]+)?)"
# #         r"(?:\s+(?P<rest>.+))?$",
# #         re.I
# #     )
# #     m = pat.match(value_s)
# #     if m and (not unit_s):
# #         val = _norm(m.group("val"))
# #         unit = _norm(m.group("unit")).replace(" ", "")
# #         unit = unit.replace("cm3", "cm3").replace("cm³", "cm3")
# #         rest = _norm(m.group("rest") or "")
# #         if UNIT_HINT_RE.search(unit) or unit.lower() in {"ppm", "ppb", "%", "j/m"} or "g/10" in unit.lower():
# #             unit_s = unit
# #             value_s = val
# #             if rest and not method_s:
# #                 method_s = rest

# #     if unit_s.lower() == "min" and ("g/10" in value_s.lower() or "/10" in value_s):
# #         unit_s = "g/10 min"

# #     return value_s, unit_s, method_s


# # # ---------------- condition-like heuristics ----------------
# # # IMPORTANT: keeps processing-table property labels OUT of condition-like tokens.
# # _CONDITION_LIKE_TOKENS = {
# #     "break", "yield", "elongation",
# #     "flow", "across flow", "transverse", "md", "td",
# #     "unannealed", "annealed",
# #     "m-scale",
# #     "shore", "shore a", "shore d", "shorea", "shored",
# # }

# # # Very small, generic "condition words" that are not numeric but are usually conditions
# # # (kept short to avoid overfitting).
# # _CONDITION_TEXT_RE = re.compile(r"^(as received|dry|wet|conditioned|initial|aged|after .+|before .+)$", re.I)

# # # Generic property-ish vocabulary (NOT product-specific; used only as a hint).
# # _PROPERTY_WORD_RE = re.compile(
# #     r"\b(temp|temperature|time|moisture|dew|humidity|pressure|strength|modulus|density|content|rate|viscosity|"
# #     r"shrinkage|hardness|impact|elongation|resistance|conductivity|permittivity|index|tracking|flammability|oxygen|"
# #     r"dryer|cooling|mold|melt|processing)\b",
# #     re.I
# # )

# # def _is_condition_like_label(label: str) -> bool:
# #     s = _norm(label)
# #     if not s:
# #         return False
# #     sl = s.lower()

# #     if sl in _CONDITION_LIKE_TOKENS:
# #         return True

# #     if _CONDITION_TEXT_RE.match(s):
# #         return True

# #     if re.search(r"\b-?\d+(\.\d+)?\s*°\s*c\b", sl):
# #         return True
# #     if re.search(r"\b-?\d+(\.\d+)?\s*(mhz|khz|hz)\b", sl):
# #         return True
# #     if re.search(r"\b-?\d+(\.\d+)?\s*(mpa|gpa|kpa|pa|bar)\b", sl):
# #         return True
# #     if re.search(r"°\s*c.*\b(hr|h|min|sec|s)\b", sl):
# #         return True
# #     if re.fullmatch(r"--\s*\d+", sl):
# #         return True

# #     if re.search(r"°\s*c\s*/\s*[-+]?\d", sl) and ("kg" in sl or "g" in sl):
# #         return True

# #     return False


# # # NEW (v2.2): detect "PROPERTY NAME + (inline condition)" and split it.
# # _PAREN_TAIL_RE = re.compile(r"\(([^()]*)\)\s*$")

# # def _looks_like_inline_condition(text: str) -> bool:
# #     t = _norm(text)
# #     if not t:
# #         return False
# #     tl = t.lower()
# #     if STD_RE.search(t):
# #         return False
# #     if "°" in t:
# #         return True
# #     if "/" in t and re.search(r"\d", t):
# #         return True
# #     if re.search(r"\b(mhz|khz|hz|mpa|gpa|kpa|bar|kg|g|n|hr|h|min|sec|s)\b", tl):
# #         return True
# #     if re.fullmatch(r"[<>]=?\s*[-+]?\d+(\.\d+)?", t):
# #         return True
# #     return False

# # def _split_property_label_with_inline_condition(label: str) -> Tuple[str, str]:
# #     s = _norm(label)
# #     if not s:
# #         return "", ""

# #     conds: List[str] = []
# #     cur = s
# #     while True:
# #         m = _PAREN_TAIL_RE.search(cur)
# #         if not m:
# #             break
# #         inside = _norm(m.group(1))
# #         if _looks_like_inline_condition(inside) or _is_condition_like_label(inside):
# #             conds.insert(0, inside)
# #             cur = _norm(cur[:m.start()]).rstrip()
# #             continue
# #         break

# #     base = _norm(cur)
# #     cond = _norm(" ".join(conds))
# #     if base and cond:
# #         return base, cond
# #     return s, ""


# # def _looks_like_peer_property_label(label: str) -> bool:
# #     """
# #     Holistic "property-likeness" heuristic used ONLY for subheader reset.
# #     Must be conservative: return True only when it strongly resembles a property label.
# #     """
# #     s = _norm(label)
# #     if not s:
# #         return False
# #     if _is_condition_like_label(s):
# #         return False
# #     if re.search(r"\d", s) or "°" in s:
# #         return False

# #     words = [w for w in re.split(r"\s+", s) if w]
# #     if len(words) <= 1:
# #         return False

# #     # strong hint words (general property vocabulary)
# #     if _PROPERTY_WORD_RE.search(s):
# #         return True

# #     # fallback: long multiword phrase with decent average word length
# #     if len(words) >= 3:
# #         avg_len = sum(len(w) for w in words) / max(1, len(words))
# #         if avg_len >= 4.0:
# #             return True

# #     return False


# # def _is_measurement_row(value_s: str, unit_s: str, method_s: str, method_default: str) -> bool:
# #     value_s = _norm(value_s)
# #     unit_s = _norm(unit_s)
# #     method_s = _norm(method_s)
# #     method_default = _norm(method_default)

# #     if not value_s or value_s in DASHES:
# #         return False
# #     if not (_has_numeric(value_s) or re.search(r"\b(V-\d|5VA|HB|PLC)\b", value_s, flags=re.I)):
# #         return False

# #     if unit_s and UNIT_HINT_RE.search(unit_s):
# #         return True
# #     if method_s and (STD_RE.search(method_s) or METHOD_HINT_RE.search(method_s) or len(method_s) >= 3):
# #         return True
# #     if method_default:
# #         return True
# #     return False


# # def _append_method_to_last(out_lines: List[str], last_idx: Optional[int], more_method: str) -> None:
# #     if last_idx is None:
# #         return
# #     more_method = _norm(more_method)
# #     if not more_method:
# #         return
# #     line = out_lines[last_idx]
# #     if "TEST_METHOD=" not in line:
# #         return
# #     prefix, old = line.rsplit("TEST_METHOD=", 1)
# #     old_m = _norm(old)
# #     if not old_m:
# #         new_m = more_method
# #     else:
# #         if more_method.lower() in old_m.lower():
# #             new_m = old_m
# #         else:
# #             new_m = f"{old_m}; {more_method}"
# #     out_lines[last_idx] = prefix + "TEST_METHOD=" + new_m


# # # ---------------- page-text helpers ----------------
# # def _infer_product_name_and_description(page_text: str) -> Dict[str, str]:
# #     out = {"name": "", "description": ""}
# #     if not page_text:
# #         return out
# #     lines = [ln.strip() for ln in page_text.splitlines() if ln.strip()]

# #     grade = ""
# #     for ln in lines:
# #         if re.fullmatch(r"[A-Za-z]{0,8}\d{3,8}[A-Za-z0-9\-\(\)\/]*", ln) or re.fullmatch(r"\d{3,8}[A-Za-z0-9\-\(\)\/]*", ln):
# #             grade = ln
# #             break
# #     out["name"] = grade

# #     if grade:
# #         try:
# #             idx = lines.index(grade)
# #             for nxt in lines[idx + 1: idx + 10]:
# #                 if nxt in SECTION_NAMES or _is_noise(nxt):
# #                     break
# #                 if len(nxt) >= 12:
# #                     out["description"] = _norm(nxt)
# #                     break
# #         except ValueError:
# #             pass
# #     return out

# # def _extract_availability_from_page_text(page_text: str) -> str:
# #     if not page_text:
# #         return ""
# #     lines = [_norm(ln) for ln in page_text.splitlines() if _norm(ln)]
# #     idx = None
# #     for i, ln in enumerate(lines):
# #         if ln.lower() == "availability":
# #             idx = i
# #             break
# #     if idx is None:
# #         return ""

# #     items: List[str] = []
# #     seen = set()
# #     for ln in lines[idx + 1:]:
# #         if ln in SECTION_NAMES:
# #             break
# #         cleaned = _strip_bullet(ln)
# #         if not cleaned or cleaned.lower() == "availability":
# #             continue
# #         if cleaned in seen:
# #             break
# #         seen.add(cleaned)
# #         items.append(cleaned)
# #     return "; ".join(items)


# # # ---------------- General post-processing ----------------
# # _REGION_TOKENS = {"africa", "middle", "east", "asia", "pacific", "europe", "latin", "america", "north", "south"}

# # def _clean_general_candidate(field: str, value: str) -> str:
# #     v = _norm(value)
# #     if not v:
# #         return ""
# #     if " --" in v:
# #         v = v.split(" --", 1)[0].strip()
# #     if "•" in v:
# #         v = v.split("•", 1)[0].strip()
# #     v = re.sub(r"\bGeneric\b", "", v, flags=re.I).strip()
# #     parts = [p.strip() for p in re.split(r"[;|]+", v) if p.strip()]
# #     seen = set()
# #     out = []
# #     for p in parts:
# #         pl = p.lower()
# #         if pl in seen:
# #             continue
# #         seen.add(pl)
# #         out.append(p)
# #     return _norm("; ".join(out))

# # def _general_value_suspicious(field: str, value: str) -> bool:
# #     f = _norm(field).lower()
# #     v = _norm(value)
# #     vl = v.lower()
# #     if not v:
# #         return True
# #     if ";" in v and sum(1 for t in _REGION_TOKENS if t in vl) >= 2:
# #         return True
# #     if f == "generic symbol" and (len(v) > 18 or ";" in v or "," in v):
# #         return True
# #     return False

# # def _postprocess_general_lines(lines: List[str]) -> List[str]:
# #     gen_re = re.compile(r"^SECTION=General \| FIELD=(.*?) \| VALUE=(.*)$")
# #     kept_meta_fields = {"name", "description", "availability"}

# #     meta_lines: List[str] = []
# #     meta_seen = set()

# #     order: List[str] = []
# #     candidates: Dict[str, List[str]] = {}

# #     for ln in lines:
# #         m = gen_re.match(ln)
# #         if not m:
# #             continue
# #         field = _norm(m.group(1))
# #         val = _clean_general_candidate(field, m.group(2))
# #         fl = field.lower()

# #         if fl in kept_meta_fields:
# #             if fl not in meta_seen:
# #                 meta_seen.add(fl)
# #                 meta_lines.append(ln)
# #             continue

# #         if field not in candidates:
# #             candidates[field] = []
# #             order.append(field)
# #         candidates[field].append(val)

# #     best: Dict[str, str] = {}
# #     for field in order:
# #         vals = candidates.get(field, [])
# #         chosen = ""
# #         for v in vals:
# #             if not _general_value_suspicious(field, v):
# #                 chosen = v
# #                 break
# #         if not chosen and vals:
# #             chosen = vals[0]
# #         if chosen:
# #             best[field] = chosen

# #     new_lines: List[str] = []
# #     insertion_idx = 0
# #     for ln in lines:
# #         m = gen_re.match(ln)
# #         if m:
# #             field_l = _norm(m.group(1)).lower()
# #             if field_l in kept_meta_fields:
# #                 new_lines.append(ln)
# #                 insertion_idx = len(new_lines)
# #         else:
# #             new_lines.append(ln)

# #     recon: List[str] = []
# #     for field in order:
# #         if field in best:
# #             recon.append(f"SECTION=General | FIELD={field} | VALUE={best[field]}")

# #     return new_lines[:insertion_idx] + recon + new_lines[insertion_idx:]


# # # ---------------- target column selection ----------------
# # def _choose_target_header_from_doc(doc, filename_hint: Optional[str]) -> str:
# #     toks = _filename_tokens(filename_hint)
# #     seen: Dict[str, int] = {}
# #     for pi in range(len(doc)):
# #         page = doc[pi]
# #         words = page.get_text("words")
# #         if not words:
# #             continue
# #         lines = _group_lines(words)
# #         header = _find_unit_test_header(lines)
# #         if not header:
# #             continue

# #         header_y, header_ws = header
# #         unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
# #         unit_x0 = float(unit_word[0]) if unit_word else None

# #         label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
# #         value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
# #         label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
# #         value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)
# #         header_texts = _compute_header_texts(page, value_cols, header_y)
# #         if not header_texts:
# #             continue

# #         counts = []
# #         for h in header_texts:
# #             hl = _norm_header(h).lower()
# #             c = sum(1 for t in toks if t in hl) if toks else 0
# #             counts.append(c)

# #         best = max(counts) if counts else 0
# #         cand = [i for i, c in enumerate(counts) if c == best] if counts else [0]
# #         cand2 = [i for i in cand if "generic" not in (_norm_header(header_texts[i]).lower())]
# #         if cand2:
# #             cand = cand2

# #         alpha = [t for t in toks if not t.isdigit()]
# #         if alpha and len(cand) > 1:
# #             best2 = -1
# #             besti = cand[0]
# #             for i in cand:
# #                 hl = _norm_header(header_texts[i]).lower()
# #                 c2 = sum(1 for t in alpha if t in hl)
# #                 if c2 > best2:
# #                     best2 = c2
# #                     besti = i
# #             if best2 > 0:
# #                 cand = [besti]

# #         chosen_header = _norm_header(header_texts[cand[0]]).lower()
# #         if chosen_header:
# #             seen[chosen_header] = seen.get(chosen_header, 0) + 1

# #     if not seen:
# #         return ""
# #     return max(seen.items(), key=lambda kv: kv[1])[0]

# # def _infer_locked_target_bounds(doc, target_header_norm: str, filename_hint: Optional[str]) -> Optional[Dict[str, float]]:
# #     toks = _filename_tokens(filename_hint)
# #     for pi in range(len(doc)):
# #         page = doc[pi]
# #         words = page.get_text("words")
# #         if not words:
# #             continue
# #         lines = _group_lines(words)
# #         header = _find_unit_test_header(lines)
# #         if not header:
# #             continue

# #         header_y, header_ws = header
# #         unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
# #         unit_x0 = float(unit_word[0]) if unit_word else None

# #         label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
# #         value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
# #         label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
# #         value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)
# #         header_texts = _compute_header_texts(page, value_cols, header_y)
# #         if not header_texts:
# #             continue

# #         if target_header_norm:
# #             for i, h in enumerate(header_texts):
# #                 if target_header_norm in _norm_header(h).lower():
# #                     return value_cols[i]

# #         if toks:
# #             counts = []
# #             for h in header_texts:
# #                 hl = _norm_header(h).lower()
# #                 counts.append(sum(1 for t in toks if t in hl))
# #             best = max(counts)
# #             cand = [i for i, c in enumerate(counts) if c == best]
# #             cand2 = [i for i in cand if "generic" not in (_norm_header(header_texts[i]).lower())]
# #             if cand2:
# #                 cand = cand2
# #             return value_cols[cand[0]]

# #     return None


# # # ---------------- main extraction ----------------
# # def extract_ul_product_only_text(pdf_path: str, filename_hint: Optional[str] = None) -> str:
# #     doc = fitz.open(pdf_path)
# #     out_lines: List[str] = []

# #     try:
# #         page0_text = doc[0].get_text("text") if len(doc) > 0 else ""
# #         meta = _infer_product_name_and_description(page0_text)
# #         if meta.get("name"):
# #             out_lines.append(f"SECTION=General | FIELD=Name | VALUE={meta['name']}")
# #         if meta.get("description"):
# #             out_lines.append(f"SECTION=General | FIELD=Description | VALUE={meta['description']}")
# #         avail = _extract_availability_from_page_text(page0_text)
# #         if avail:
# #             out_lines.append(f"SECTION=General | FIELD=Availability | VALUE={avail}")

# #         target_header_norm = _choose_target_header_from_doc(doc, filename_hint)
# #         locked_bounds = _infer_locked_target_bounds(doc, target_header_norm, filename_hint)
# #         if locked_bounds is None:
# #             locked_bounds = {"x0": 220.0, "x1": float(doc[0].rect.width) - 2}

# #         for pi in range(len(doc)):
# #             page = doc[pi]
# #             page_text_l = (page.get_text("text") or "").lower()
# #             if "where to buy" in page_text_l:
# #                 continue

# #             words = page.get_text("words")
# #             if not words:
# #                 continue

# #             lines = _group_lines(words)
# #             header = _find_unit_test_header(lines)

# #             unit_x0: Optional[float] = None
# #             test_x0: Optional[float] = None
# #             label_end: float = 200.0
# #             target_bounds = locked_bounds

# #             if header:
# #                 header_y, header_ws = header
# #                 unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
# #                 test_word = next((w for w in header_ws if _norm(w[4]).lower() == "test"), None)
# #                 method_word = next((w for w in header_ws if _norm(w[4]).lower() == "method"), None)

# #                 unit_x0 = float(unit_word[0]) if unit_word else None
# #                 if test_word:
# #                     test_x0 = float(test_word[0])
# #                 elif method_word:
# #                     test_x0 = float(method_word[0])

# #                 label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
# #                 value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
# #                 label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
# #                 value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)

# #                 header_texts = _compute_header_texts(page, value_cols, header_y)
# #                 if target_header_norm and header_texts:
# #                     for i, htxt in enumerate(header_texts):
# #                         if target_header_norm in _norm_header(htxt).lower():
# #                             target_bounds = value_cols[i]
# #                             break

# #             page_w = float(page.rect.width)
# #             target_center = (float(target_bounds["x0"]) + float(target_bounds["x1"])) / 2.0
# #             general_bounds = _infer_general_bounds_from_bullets(words, 200.0, page_w, target_center)
# #             if general_bounds is None:
# #                 general_bounds = _shrink_bounds_around_center(target_bounds, target_center, 420.0, page_w)

# #             # -------- Pre-pass: learn indentation per SECTION for THIS PAGE --------
# #             page_indent_samples: Dict[str, List[float]] = {}
# #             tmp_section: Optional[str] = None
# #             for _, ws in lines:
# #                 label_s, val_s, unit_s, method_s = _split_cols(
# #                     label_end=(200.0 if tmp_section == "General" else label_end),
# #                     target_bounds=(general_bounds if tmp_section == "General" else target_bounds),
# #                     unit_x0=(None if tmp_section == "General" else unit_x0),
# #                     test_x0=(None if tmp_section == "General" else test_x0),
# #                     ws=ws,
# #                 )
# #                 label_s = _norm(label_s)
# #                 if label_s in SECTION_NAMES:
# #                     tmp_section = label_s
# #                     continue
# #                 if tmp_section is None or tmp_section in {"General", "Notes"}:
# #                     continue
# #                 row_l = f"{label_s} {val_s} {unit_s} {method_s}".lower()
# #                 if "unit" in row_l and ("test" in row_l or "method" in row_l):
# #                     continue
# #                 lx = _row_label_left_x(ws, float(label_end))
# #                 if lx is not None and label_s and label_s not in DASHES:
# #                     page_indent_samples.setdefault(tmp_section, []).append(float(lx))

# #             page_indent_model: Dict[str, Dict[str, Optional[float]]] = {
# #                 sec: _infer_indent_model(xs) for sec, xs in page_indent_samples.items()
# #             }

# #             # -------- Actual extraction pass --------
# #             current_section: Optional[str] = None

# #             current_general_field: Optional[str] = None
# #             general_accum: List[str] = []

# #             current_property: Optional[str] = None
# #             current_method_default: str = ""
# #             last_prop_idx: Optional[int] = None

# #             # Track origin and condition-count for sticky-header reset
# #             current_property_set_by_header = False
# #             current_property_condition_seen = 0

# #             last_row_was_property_header = False
# #             last_header_label_x: Optional[float] = None

# #             def flush_general():
# #                 nonlocal current_general_field, general_accum
# #                 if current_general_field and general_accum:
# #                     v = "; ".join([x for x in general_accum if x])
# #                     if v:
# #                         out_lines.append(f"SECTION=General | FIELD={current_general_field} | VALUE={v}")
# #                 current_general_field = None
# #                 general_accum = []

# #             def reset_property_state():
# #                 nonlocal current_property, current_method_default, last_prop_idx
# #                 nonlocal last_row_was_property_header, last_header_label_x
# #                 nonlocal current_property_set_by_header, current_property_condition_seen
# #                 current_property = None
# #                 current_method_default = ""
# #                 last_prop_idx = None
# #                 last_row_was_property_header = False
# #                 last_header_label_x = None
# #                 current_property_set_by_header = False
# #                 current_property_condition_seen = 0

# #             for _, ws in lines:
# #                 if current_section == "General":
# #                     label_end_for_split = 200.0
# #                     bounds_for_split = general_bounds
# #                     unit_x0_for_split = None
# #                     test_x0_for_split = None
# #                 else:
# #                     label_end_for_split = label_end
# #                     bounds_for_split = target_bounds
# #                     unit_x0_for_split = unit_x0
# #                     test_x0_for_split = test_x0

# #                 row_label_x = _row_label_left_x(ws, float(label_end_for_split))

# #                 label_s, val_s, unit_s, method_s = _split_cols(
# #                     label_end=label_end_for_split,
# #                     target_bounds=bounds_for_split,
# #                     unit_x0=unit_x0_for_split,
# #                     test_x0=test_x0_for_split,
# #                     ws=ws,
# #                 )

# #                 label_s = _norm(label_s)
# #                 val_s = _norm(val_s)
# #                 unit_s = _norm(unit_s)
# #                 method_s = _norm(method_s)

# #                 if not (label_s or val_s or unit_s or method_s):
# #                     continue
# #                 if _is_noise(f"{label_s} {val_s} {unit_s} {method_s}"):
# #                     continue
# #                 if val_s and _is_brand_only_value(val_s, filename_hint):
# #                     continue

# #                 if label_s in SECTION_NAMES:
# #                     flush_general()
# #                     reset_property_state()
# #                     current_section = label_s
# #                     continue

# #                 if current_section is None or current_section == "Notes":
# #                     continue

# #                 row_l = f"{label_s} {val_s} {unit_s} {method_s}".lower()
# #                 if "unit" in row_l and ("test" in row_l or "method" in row_l):
# #                     flush_general()
# #                     reset_property_state()
# #                     continue

# #                 # ---------------- General handling ----------------
# #                 if current_section == "General":
# #                     if label_s and GENERAL_FIELD_SKIP_RE.match(label_s):
# #                         flush_general()
# #                         continue

# #                     if (not label_s) and (val_s or unit_s or method_s):
# #                         if current_general_field:
# #                             v = _strip_bullet(" ".join([val_s, unit_s, method_s]).strip())
# #                             if v and v not in DASHES:
# #                                 general_accum.append(v)
# #                         continue

# #                     if not label_s:
# #                         continue

# #                     if current_general_field and label_s != current_general_field:
# #                         flush_general()
# #                     current_general_field = label_s

# #                     if val_s and val_s not in DASHES:
# #                         v = _strip_bullet(val_s)
# #                         if v and v not in DASHES:
# #                             general_accum.append(v)
# #                     continue

# #                 # ---------------- method-only continuation ----------------
# #                 if (not label_s) and (not val_s) and (not unit_s) and method_s:
# #                     _append_method_to_last(out_lines, last_prop_idx, method_s)
# #                     continue

# #                 # ---------------- property header row detection ----------------
# #                 label_clean = "" if label_s in DASHES else label_s

# #                 header_like = False
# #                 if label_clean and (not val_s or val_s in DASHES) and (not unit_s) and (not method_s) and (not _is_condition_like_label(label_clean)):
# #                     header_like = True

# #                 if label_clean and (not val_s or val_s in DASHES) and (
# #                     STD_RE.search(label_clean) or METHOD_HINT_RE.search(label_clean) or STD_RE.search(method_s) or METHOD_HINT_RE.search(method_s)
# #                 ) and (not _is_condition_like_label(label_clean)):
# #                     header_like = True

# #                 if header_like:
# #                     prop, meth_default = _split_label_and_method(label_clean, method_s)
# #                     if current_section == "Flammability" and re.search(r"\bmm\b", prop, flags=re.I):
# #                         continue
# #                     current_property = prop
# #                     current_method_default = meth_default or current_method_default
# #                     last_row_was_property_header = True
# #                     last_header_label_x = row_label_x
# #                     current_property_set_by_header = True
# #                     current_property_condition_seen = 0
# #                     continue

# #                 # ---------------- data rows ----------------
# #                 if not method_s and current_method_default:
# #                     method_s = current_method_default

# #                 val_s, unit_s, method_s = _split_inline_unit_and_method(val_s, unit_s, method_s)

# #                 # MFR heuristic
# #                 if current_property and ("melt mass-flow rate" in current_property.lower() or "mfr" in current_property.lower()):
# #                     if unit_s.lower() == "min" and ("1133" in method_s or "iso 1133" in method_s.lower()):
# #                         unit_s = "g/10 min"

# #                 # --- PROPERTY vs CONDITION decision (v2.2) ---
# #                 model = page_indent_model.get(current_section, {"prop_x": None, "thr": None, "ready": False})
# #                 prop_x = model.get("prop_x")
# #                 thr = model.get("thr")
# #                 ready = bool(model.get("ready"))

# #                 def at_property_indent(x: Optional[float]) -> bool:
# #                     if x is None:
# #                         return False
# #                     if ready and thr is not None:
# #                         return float(x) <= float(thr)
# #                     if prop_x is not None and float(x) <= float(prop_x) + 4.0:
# #                         return True
# #                     return False

# #                 # Capture condition-band between label and value column (important for MFR/MVR)
# #                 band_cond = ""
# #                 if current_section != "General":
# #                     band_cond = _extract_condition_band(
# #                         ws,
# #                         label_end=float(label_end_for_split),
# #                         value_x0=float(target_bounds["x0"]),
# #                         unit_x0=unit_x0_for_split,
# #                     )
# #                 band_cond = _norm(band_cond)

# #                 # Split "PROPERTY + (inline condition)" labels
# #                 base_label, inline_cond = _split_property_label_with_inline_condition(label_clean)
# #                 base_label = _norm(base_label)
# #                 inline_cond = _norm(inline_cond)

# #                 # choose the best condition for a new property row
# #                 cond_for_new_prop = inline_cond
# #                 if (not cond_for_new_prop) and band_cond and _looks_like_inline_condition(band_cond):
# #                     cond_for_new_prop = band_cond

# #                 prop = current_property or (base_label or label_clean or label_s)
# #                 cond = ""

# #                 if current_property and base_label and base_label != current_property and val_s:
# #                     # 1) If this row has a real condition-band or inline condition, it's almost certainly a NEW property row
# #                     if cond_for_new_prop and (not _is_condition_like_label(base_label)):
# #                         current_property = None
# #                         current_method_default = ""
# #                         current_property_set_by_header = False
# #                         current_property_condition_seen = 0

# #                     # 2) Sticky-header reset:
# #                     # If current_property came from a label-only header, and we've already consumed at least one condition row,
# #                     # then a subsequent indented label that looks like a property should be promoted to a NEW property.
# #                     if current_property and current_property_set_by_header and current_property_condition_seen >= 1:
# #                         if _looks_like_peer_property_label(base_label):
# #                             current_property = None
# #                             current_method_default = ""
# #                             current_property_set_by_header = False
# #                             current_property_condition_seen = 0

# #                     # 3) Existing header-lifespan guard
# #                     cond_like = _is_condition_like_label(base_label)
# #                     if current_property and last_row_was_property_header and (not cond_like):
# #                         if (last_header_label_x is not None and row_label_x is not None and abs(float(row_label_x) - float(last_header_label_x)) <= 4.0) or at_property_indent(row_label_x):
# #                             current_property = None
# #                             current_method_default = ""
# #                             current_property_set_by_header = False
# #                             current_property_condition_seen = 0

# #                     # 4) Existing indentation-based override
# #                     if current_property and (not cond_like) and at_property_indent(row_label_x):
# #                         current_property = None
# #                         current_method_default = ""
# #                         current_property_set_by_header = False
# #                         current_property_condition_seen = 0

# #                     if current_property:
# #                         # stays as a condition under the existing property
# #                         prop = current_property
# #                         # Prefer the base label as condition; if empty, use band_cond.
# #                         cond = base_label or band_cond
# #                         current_property_condition_seen += 1
# #                     else:
# #                         # becomes a new property row
# #                         prop = base_label
# #                         cond = cond_for_new_prop
# #                         current_property = prop
# #                         if method_s:
# #                             current_method_default = method_s
# #                         current_property_set_by_header = False
# #                         current_property_condition_seen = 0

# #                 elif not current_property and base_label and val_s and (not _is_condition_like_label(base_label)):
# #                     if at_property_indent(row_label_x) or prop_x is None:
# #                         current_property = base_label
# #                         if method_s:
# #                             current_method_default = method_s
# #                         prop = base_label
# #                         cond = cond_for_new_prop
# #                         current_property_set_by_header = False
# #                         current_property_condition_seen = 0

# #                 last_row_was_property_header = False
# #                 last_header_label_x = None

# #                 if (not base_label) and current_property:
# #                     prop = current_property
# #                     cond = band_cond if _looks_like_inline_condition(band_cond) else ""

# #                 if val_s and _is_measurement_row(val_s, unit_s, method_s, current_method_default):
# #                     out_lines.append(
# #                         f"SECTION={current_section} | PROPERTY={prop} | CONDITION={cond} | "
# #                         f"VALUE={val_s} | UNIT={unit_s} | TEST_METHOD={method_s}"
# #                     )
# #                     last_prop_idx = len(out_lines) - 1
# #                     continue

# #                 if val_s and val_s not in DASHES:
# #                     field_name = (base_label or label_clean or label_s) or current_property
# #                     if not field_name:
# #                         continue
# #                     if STD_RE.search(val_s) and not _has_numeric(val_s.replace("ISO", "").replace("ASTM", "").replace("IEC", "").replace("DIN", "").replace("EN", "").replace("UL", "")):
# #                         continue
# #                     out_lines.append(f"SECTION={current_section} | FIELD={field_name} | VALUE={_strip_bullet(val_s)}")

# #             flush_general()

# #     finally:
# #         doc.close()

# #     out_lines = _postprocess_general_lines(out_lines)

# #     cleaned: List[str] = []
# #     seen = set()
# #     for ln in out_lines:
# #         ln = _norm(ln)
# #         if not ln or ln in seen:
# #             continue
# #         seen.add(ln)
# #         cleaned.append(ln)

# #     return "\n".join(cleaned).strip()


# # def iter_ul_pages(pdf_path: str, filename_hint: Optional[str] = None) -> Iterator[Dict[str, Any]]:
# #     p = Path(pdf_path)
# #     if not p.exists():
# #         raise FileNotFoundError(f"PDF not found: {pdf_path}")

# #     doc = fitz.open(pdf_path)
# #     try:
# #         yield {"event": "meta", "pages": len(doc), "mode": "ul_product_only"}

# #         text_once = extract_ul_product_only_text(pdf_path, filename_hint=filename_hint)

# #         for i in range(len(doc)):
# #             page_no = i + 1
# #             yield {"event": "page_start", "page": page_no}
# #             if page_no == 1:
# #                 yield {"event": "page", "page": page_no, "text": text_once}
# #             else:
# #                 yield {"event": "page", "page": page_no, "text": ""}

# #     finally:
# #         doc.close()



# # ul_service.py  (DROP-IN REPLACEMENT) — Row-merging v2.3 (your current code + peer-property reset)
# #
# # What’s added vs your pasted “current code”:
# # ✅ Adds a true “subheader/property reset” detector that promotes peer-property-looking labels
# #    to NEW properties even when they appear indented (fixes CELANEX Injection sticky behavior).
# # ✅ Uses BOTH the inline-condition splitter and the “condition band” between label/value columns
# #    so MFR/MVR get the correct CONDITION=250°C/2.16 kg instead of merging MVR as a condition.
# # ✅ Keeps your existing behaviors: method inheritance, method-only continuation, no hardcoding.

# import os
# import re
# import unicodedata
# import statistics
# from pathlib import Path
# from typing import Any, Dict, Iterator, List, Optional, Tuple

# try:
#     import fitz  # PyMuPDF
# except ImportError:
#     fitz = None

# if fitz is None:
#     raise ImportError("PyMuPDF not found. Please install it with 'pip install pymupdf'.")


# # ---------------- constants / regex ----------------
# DASHES = {"", "--", "-", "—", "––", "–"}

# SECTION_NAMES = {
#     "General", "Physical", "Mechanical", "Thermal", "Electrical",
#     "Processing", "Chemical", "Rheological", "Environmental", "Optical", "Other",
#     "Hardness", "Impact", "Injection", "Extrusion", "Aging", "Notes",
#     "Flammability", "Fill Analysis", "Additional Information", "Films", "Elastomers",
# }

# STD_RE = re.compile(r"\b(ISO|ASTM|DIN|IEC|EN|UL|SAE|JIS|VDA)\b", re.I)

# UNIT_HINT_RE = re.compile(
#     r"("
#     r"%|°C|°F|K|"
#     r"g/10\s*min|g/10min|g/10\s*min\.?|"
#     r"g/cm3|g/cm³|g/cm|"
#     r"kg/m3|kg/m³|"
#     r"MPa|GPa|kPa|Pa|bar|"
#     r"ohms·m|ohms·cm|ohm|ohms|Ω|"
#     r"cm3/10min|cm³/10min|cm3|cm³|"
#     r"kV/mm|kV|V|"
#     r"J/m|kJ/m2|kJ/m²|"
#     r"μgC/g|ugC/g|"
#     r"sec|s|min|hr|h|"
#     r"ppm|ppb|"
#     r"m/min|mm/min|"
#     r"W/m/K|W/mK|"
#     r"J/kg/°C|J/kg°C|J/kg/K|"
#     r"cm/cm/°C|cm/cm°C|"
#     r")\b|[/·²³]",
#     re.I,
# )

# METHOD_HINT_RE = re.compile(
#     r"\b(DSC|DMA|TGA|Karl\s*Fisher|Karl\s*Fischer|K-Fischer|FTIR)\b",
#     re.I
# )

# GENERAL_FIELD_SKIP_RE = re.compile(
#     r"^(Search for UL Yellow Card|UL Yellow Card(\s*\d+)?|Literature\s*\d+|Multi-Point Data)$",
#     re.I
# )

# NOISE_SUBSTRINGS = [
#     "the information presented here was acquired by ul",
#     "the information presented here",
#     "assumes no responsibility",
#     "cannot and will not take responsibility",
#     "validated with the manufacturer",
#     "strongly encourages",
#     "upon final product",
#     "final product or material selection",
#     "this website provides links",
#     "links to other websites",
#     "owned by third",
#     "third party",
#     "producer of the product",
#     "www.ulprospector.com",
#     "ul prospector |",
#     "all rights reserved",
#     "form no.",
#     "document created:",
#     "comparative purposes only",
#     "this information is provided for comparative",
#     "typical values",
# ]

# _STOP_TOKENS = {
#     "ul", "yellow", "card", "prospector", "pdf", "datasheet", "data", "sheet", "material",
#     "copy", "final"
# }

# _BULLET_TOKENS = {"•", "·", "▪", "◦", "●"}


# # ---------------- text helpers ----------------
# def _norm(s: str) -> str:
#     if s is None:
#         return ""
#     s = str(s).replace("\u00A0", " ")
#     s = unicodedata.normalize("NFKC", s)
#     s = re.sub(r"\s+", " ", s).strip()
#     return s

# def _norm_header(s: str) -> str:
#     s = _norm(s)
#     return s.replace("®", "").replace("™", "")

# def _strip_bullet(s: str) -> str:
#     s = _norm(s)
#     return re.sub(r"^\s*[•\-\u2022·]\s*", "", s).strip()

# def _is_noise(text: str) -> bool:
#     t = _norm(text).lower()
#     return any(x in t for x in NOISE_SUBSTRINGS)

# def _has_numeric(s: str) -> bool:
#     if not s:
#         return False
#     if re.search(r"[<>]=?\s*\d", s):
#         return True
#     return any(ch.isdigit() for ch in s)

# def _is_value_like_token(txt: str) -> bool:
#     if not txt:
#         return False
#     if txt in DASHES:
#         return True
#     if _has_numeric(txt):
#         return True
#     if re.search(r"\b(V-\d|5VA|HB|PLC)\b", txt, flags=re.I):
#         return True
#     return False

# def _filename_tokens(filename_hint: Optional[str]) -> List[str]:
#     if not filename_hint:
#         return []
#     name = os.path.basename(filename_hint)
#     name = re.sub(r"\.pdf$", "", name, flags=re.I)
#     name = unicodedata.normalize("NFKC", name)
#     name = name.replace("®", "").replace("™", "")
#     raw = re.split(r"[\s\-\_\(\)\[\]\{\}\/\\,]+", name.lower())
#     toks: List[str] = []
#     for t in raw:
#         t = t.strip()
#         if not t or t in _STOP_TOKENS:
#             continue
#         if len(t) >= 2:
#             toks.append(t)
#     return toks

# def _is_brand_only_value(val: str, filename_hint: Optional[str]) -> bool:
#     v = _norm_header(val).lower()
#     if not v or any(ch.isdigit() for ch in v):
#         return False
#     v = v.replace("tm", "").strip()
#     if not v:
#         return False
#     toks = [t for t in _filename_tokens(filename_hint) if not t.isdigit()]
#     if not toks:
#         return False
#     if any(v == t for t in toks) and len(v) <= 12:
#         return True
#     if len(v) <= 14 and " " not in v and any(t in v for t in toks):
#         return True
#     return False


# # ---------------- geometry + indentation model ----------------
# def _median_word_height(words: List[Tuple]) -> float:
#     hs: List[float] = []
#     for w in words:
#         try:
#             y0, y1 = float(w[1]), float(w[3])
#             if y1 > y0:
#                 hs.append(y1 - y0)
#         except Exception:
#             pass
#     return float(statistics.median(hs)) if hs else 10.0

# def _cluster(xs: List[float], gap: float) -> List[List[float]]:
#     if not xs:
#         return []
#     xs = sorted(xs)
#     clusters = [[xs[0]]]
#     for x in xs[1:]:
#         if x - clusters[-1][-1] > gap:
#             clusters.append([x])
#         else:
#             clusters[-1].append(x)
#     return clusters

# def _row_label_left_x(ws: List[Tuple], label_end: float) -> Optional[float]:
#     xs: List[float] = []
#     for w in ws:
#         txt = _norm(w[4])
#         if not txt or txt in _BULLET_TOKENS:
#             continue
#         x0, x1 = float(w[0]), float(w[2])
#         xc = (x0 + x1) / 2.0
#         if xc < label_end:
#             xs.append(x0)
#     return min(xs) if xs else None

# def _infer_indent_model(xs: List[float]) -> Dict[str, Optional[float]]:
#     if not xs:
#         return {"prop_x": None, "thr": None, "ready": False}

#     cl = _cluster(xs, gap=4.0)
#     stats = [(sum(c) / len(c), len(c)) for c in cl if c]
#     stats.sort(key=lambda t: t[0])

#     prop_x = stats[0][0]
#     cond_x = None
#     for cx, cn in stats[1:]:
#         if (cx - prop_x) >= 7.0 and cn >= 2:
#             cond_x = cx
#             break

#     if cond_x is None:
#         return {"prop_x": prop_x, "thr": None, "ready": False}

#     return {"prop_x": prop_x, "thr": (prop_x + cond_x) / 2.0, "ready": True}


# # ---------------- row grouping (safer merge) ----------------
# def _group_lines(words: List[Tuple], y_tol: float = 2.0) -> List[Tuple[float, List[Tuple]]]:
#     if not words:
#         return []

#     with_bl = 0
#     for w in words:
#         if len(w) >= 7 and w[5] is not None and w[6] is not None:
#             with_bl += 1
#     use_bl = (with_bl / max(1, len(words))) >= 0.30

#     h = _median_word_height(words)
#     dyn_y_tol = max(float(y_tol), 0.35 * h, 1.5)

#     if use_bl:
#         groups: Dict[Tuple[int, int], List[Tuple]] = {}
#         for w in words:
#             if len(w) >= 7 and w[5] is not None and w[6] is not None:
#                 key = (int(w[5]), int(w[6]))
#             else:
#                 key = (-1, -1)
#             groups.setdefault(key, []).append(w)

#         chunks: List[Dict[str, Any]] = []
#         for ws in groups.values():
#             ys = [float(x[1]) for x in ws]
#             yc = sum(ys) / max(1, len(ys))
#             x0 = min(float(w[0]) for w in ws)
#             x1 = max(float(w[2]) for w in ws)
#             y0 = min(float(w[1]) for w in ws)
#             y1 = max(float(w[3]) for w in ws)
#             chunks.append({"yc": yc, "ws": ws, "x0": x0, "x1": x1, "y0": y0, "y1": y1})

#         chunks.sort(key=lambda c: (c["yc"], c["x0"]))

#         merged: List[Dict[str, Any]] = []
#         for c in chunks:
#             if not merged:
#                 merged.append(c)
#                 continue

#             p = merged[-1]
#             if abs(c["yc"] - p["yc"]) > dyn_y_tol:
#                 merged.append(c)
#                 continue

#             inter_y = min(c["y1"], p["y1"]) - max(c["y0"], p["y0"])
#             y_ov = 0.0
#             if inter_y > 0:
#                 y_ov = inter_y / max(min(c["y1"] - c["y0"], p["y1"] - p["y0"]), 1e-6)

#             inter_x = min(c["x1"], p["x1"]) - max(c["x0"], p["x0"])
#             x_ov = 0.0
#             if inter_x > 0:
#                 x_ov = inter_x / max(min(c["x1"] - c["x0"], p["x1"] - p["x0"]), 1e-6)

#             if y_ov >= 0.60 or x_ov <= 0.25:
#                 new_ws = p["ws"] + c["ws"]
#                 ys2 = [float(x[1]) for x in new_ws]
#                 p["yc"] = sum(ys2) / max(1, len(ys2))
#                 p["ws"] = new_ws
#                 p["x0"] = min(p["x0"], c["x0"])
#                 p["x1"] = max(p["x1"], c["x1"])
#                 p["y0"] = min(p["y0"], c["y0"])
#                 p["y1"] = max(p["y1"], c["y1"])
#             else:
#                 merged.append(c)

#         out: List[Tuple[float, List[Tuple]]] = []
#         for c in merged:
#             out.append((float(c["yc"]), sorted(c["ws"], key=lambda w: float(w[0]))))
#         return out

#     ws_sorted = sorted(words, key=lambda w: (float(w[1]), float(w[0])))
#     lines: List[Tuple[float, List[Tuple]]] = []
#     cur: List[Tuple] = []
#     cur_y: Optional[float] = None
#     for w in ws_sorted:
#         y = float(w[1])
#         if cur_y is None or abs(y - cur_y) <= dyn_y_tol:
#             cur.append(w)
#             cur_y = y if cur_y is None else (cur_y + y) / 2
#         else:
#             lines.append((cur_y, sorted(cur, key=lambda x: float(x[0]))))
#             cur, cur_y = [w], y
#     if cur:
#         lines.append((cur_y if cur_y is not None else 0.0, sorted(cur, key=lambda x: float(x[0]))))
#     return lines


# def _find_unit_test_header(lines: List[Tuple[float, List[Tuple]]]) -> Optional[Tuple[float, List[Tuple]]]:
#     best = None
#     best_score = 0
#     for y, ws in lines:
#         toks = [_norm(w[4]).lower() for w in ws]
#         score = 0
#         if "unit" in toks:
#             score += 3
#         if "test" in toks:
#             score += 2
#         if "method" in toks:
#             score += 2
#         if score > best_score:
#             best_score = score
#             best = (y, ws)
#     return best if best_score >= 3 else None


# def _infer_label_end_guess(words: List[Tuple], header_y: Optional[float], unit_x0: Optional[float]) -> float:
#     if header_y is None:
#         return 200.0
#     xs: List[float] = []
#     for w in words:
#         x0, y0, txt = float(w[0]), float(w[1]), _norm(w[4])
#         if not txt:
#             continue
#         low = txt.lower()
#         if low in {"unit", "test", "method"}:
#             continue
#         if not (header_y - 45 <= y0 <= header_y + 18):
#             continue
#         if x0 <= 80:
#             continue
#         if unit_x0 is not None and x0 >= unit_x0 - 2:
#             continue
#         xs.append(x0)
#     if xs:
#         return max(160.0, min(xs) - 10.0)
#     return 200.0


# def _infer_value_cols_from_data(page, header_y: float, label_end: float, unit_x0: Optional[float]) -> List[Dict[str, float]]:
#     words = page.get_text("words")
#     right_limit = float(unit_x0) if unit_x0 is not None else float(page.rect.width) - 2
#     xs: List[float] = []
#     for w in words:
#         x0, y0, x1, txt = float(w[0]), float(w[1]), float(w[2]), _norm(w[4])
#         if not _is_value_like_token(txt):
#             continue
#         if not (header_y + 8 <= y0 <= header_y + 750):
#             continue
#         xc = (x0 + x1) / 2
#         if xc <= label_end + 8:
#             continue
#         if xc >= right_limit - 5:
#             continue
#         xs.append(xc)

#     clusters = _cluster(xs, gap=35.0)
#     centers = [sum(c) / len(c) for c in clusters]
#     centers.sort()

#     if not centers:
#         return [{"x0": label_end + 1, "x1": right_limit - 1}]

#     mids = [(centers[i] + centers[i + 1]) / 2 for i in range(len(centers) - 1)]
#     cols: List[Dict[str, float]] = []
#     left = label_end + 1
#     for i in range(len(centers)):
#         right = mids[i] if i < len(mids) else right_limit - 1
#         cols.append({"x0": left, "x1": right})
#         left = right
#     return cols


# def _compute_header_texts(page, value_cols: List[Dict[str, float]], header_y: float) -> List[str]:
#     words = page.get_text("words")
#     y_top = header_y - 110
#     y_bot = header_y + 14
#     out: List[str] = []
#     for c in value_cols:
#         toks = []
#         for w in words:
#             x0, y0, x1, txt = float(w[0]), float(w[1]), float(w[2]), _norm_header(w[4])
#             if not txt or txt in _BULLET_TOKENS or txt in DASHES:
#                 continue
#             low = txt.lower()
#             if low in {"unit", "test", "method"}:
#                 continue
#             if not (y_top <= y0 <= y_bot):
#                 continue
#             xc = (x0 + x1) / 2
#             if c["x0"] <= xc <= c["x1"]:
#                 toks.append((y0, x0, txt))
#         toks.sort()
#         out.append(_norm(" ".join(t[2] for t in toks)))
#     return out


# def _infer_general_bounds_from_bullets(
#     words: List[Tuple],
#     label_end: float,
#     page_width: float,
#     target_center: float,
# ) -> Optional[Dict[str, float]]:
#     bullet_xs: List[float] = []
#     for w in words:
#         tok = _norm(w[4])
#         if tok not in _BULLET_TOKENS:
#             continue
#         x0 = float(w[0])
#         y0 = float(w[1])
#         if y0 > 560:
#             continue
#         if x0 <= label_end + 10:
#             continue
#         bullet_xs.append(x0)

#     if not bullet_xs:
#         return None

#     clusters = _cluster(bullet_xs, gap=60.0)
#     centers = sorted([sum(c) / len(c) for c in clusters if c])
#     if not centers:
#         return None

#     best_i = 0
#     best_d = abs(centers[0] - target_center)
#     for i, cx in enumerate(centers[1:], start=1):
#         d = abs(cx - target_center)
#         if d < best_d:
#             best_d = d
#             best_i = i

#     left_edge = label_end + 1.0
#     right_edge = page_width - 2.0
#     if len(centers) > 1:
#         mids = [(centers[i] + centers[i + 1]) / 2.0 for i in range(len(centers) - 1)]
#         if best_i > 0:
#             left_edge = max(left_edge, mids[best_i - 1])
#         if best_i < len(mids):
#             right_edge = min(right_edge, mids[best_i])

#     pad_l = 35.0
#     pad_r = 35.0
#     x0 = max(label_end + 1.0, left_edge - pad_l)
#     x1 = min(page_width - 2.0, right_edge + pad_r)
#     if x1 <= x0 + 10:
#         return None
#     return {"x0": x0, "x1": x1}


# def _shrink_bounds_around_center(bounds: Dict[str, float], center: float, max_width: float, page_width: float) -> Dict[str, float]:
#     bw = float(bounds["x1"]) - float(bounds["x0"])
#     if bw <= max_width:
#         return bounds
#     half = max_width / 2.0
#     x0 = max(0.0, center - half)
#     x1 = min(page_width - 2.0, center + half)
#     if x1 <= x0 + 10:
#         return bounds
#     return {"x0": x0, "x1": x1}


# # ---------------- splitting: ONLY target material column + unit/method + condition ----------------
# def _split_cols(
#     *,
#     label_end: float,
#     target_bounds: Dict[str, float],
#     unit_x0: Optional[float],
#     test_x0: Optional[float],
#     ws: List[Tuple],
#     unit_pad: float = 12.0,
#     test_pad: float = 12.0,
# ) -> Tuple[str, str, str, str]:
#     label_parts: List[str] = []
#     value_parts: List[str] = []
#     unit_parts: List[str] = []
#     method_parts: List[str] = []

#     tx0 = float(target_bounds["x0"])
#     tx1 = float(target_bounds["x1"])

#     for w in sorted(ws, key=lambda w: float(w[0])):
#         txt = _norm(w[4])
#         if not txt or txt in _BULLET_TOKENS:
#             continue
#         x0, x1 = float(w[0]), float(w[2])
#         xc = (x0 + x1) / 2

#         if xc < label_end:
#             label_parts.append(txt)
#             continue

#         if unit_x0 is not None and xc >= float(unit_x0) - unit_pad:
#             if test_x0 is not None and xc >= float(test_x0) - test_pad:
#                 method_parts.append(txt)
#             else:
#                 unit_parts.append(txt)
#             continue

#         if tx0 <= xc <= tx1:
#             value_parts.append(txt)

#     return (
#         _norm(" ".join(label_parts)),
#         _norm(" ".join(value_parts)),
#         _norm(" ".join(unit_parts)),
#         _norm(" ".join(method_parts)),
#     )


# def _extract_condition_band(
#     ws: List[Tuple],
#     *,
#     label_end: float,
#     value_x0: float,
#     unit_x0: Optional[float],
#     unit_pad: float = 12.0,
# ) -> str:
#     """
#     Capture text that appears between the label column and the target material value column.
#     UL often uses this band as a "test condition" subcolumn (e.g., '250°C/2.16 kg').
#     """
#     parts: List[str] = []
#     left = float(label_end) + 1.0
#     right = float(value_x0) - 2.0
#     if right <= left + 2:
#         return ""

#     for w in sorted(ws, key=lambda w: float(w[0])):
#         txt = _norm(w[4])
#         if not txt or txt in _BULLET_TOKENS or txt in DASHES:
#             continue
#         xc = (float(w[0]) + float(w[2])) / 2.0

#         if unit_x0 is not None and xc >= float(unit_x0) - unit_pad:
#             continue
#         if left <= xc <= right:
#             parts.append(txt)

#     return _norm(" ".join(parts))


# # ---------------- parsing helpers ----------------
# def _split_label_and_method(label_s: str, method_s: str) -> Tuple[str, str]:
#     label_s = _norm(label_s)
#     method_s = _norm(method_s)
#     default_method = method_s

#     m = re.search(r"\(([^)]+)\)", label_s)
#     if m:
#         inside = _norm(m.group(1))
#         if STD_RE.search(inside) or METHOD_HINT_RE.search(inside):
#             prop = _norm(label_s[:m.start()]).strip(" -:")
#             if prop:
#                 return prop, default_method or inside

#     m2 = re.search(r"^(.*?)(\b(?:ISO|ASTM|DIN|IEC|EN|UL|SAE|JIS|VDA)\b.*)$", label_s, flags=re.I)
#     if m2:
#         prop = _norm(m2.group(1)).strip(" -:")
#         meth = _norm(m2.group(2))
#         if prop:
#             return prop, default_method or meth

#     return label_s, default_method


# def _split_inline_unit_and_method(value_s: str, unit_s: str, method_s: str) -> Tuple[str, str, str]:
#     value_s = _norm(value_s)
#     unit_s = _norm(unit_s)
#     method_s = _norm(method_s)

#     if not value_s:
#         return value_s, unit_s, method_s
#     if unit_s and method_s:
#         return value_s, unit_s, method_s

#     pat = re.compile(
#         r"^(?P<val>[<>]=?\s*[-+]?\d+(?:\.\d+)?(?:E[+-]?\d+)?(?:\s*(?:to|-)\s*[-+]?\d+(?:\.\d+)?(?:E[+-]?\d+)?)?)\s+"
#         r"(?P<unit>[A-Za-z°%μΩ/·²³0-9\.\-]+(?:\s*/\s*[A-Za-z0-9°%μΩ]+)?)"
#         r"(?:\s+(?P<rest>.+))?$",
#         re.I
#     )
#     m = pat.match(value_s)
#     if m and (not unit_s):
#         val = _norm(m.group("val"))
#         unit = _norm(m.group("unit")).replace(" ", "")
#         unit = unit.replace("cm3", "cm3").replace("cm³", "cm3")
#         rest = _norm(m.group("rest") or "")
#         if UNIT_HINT_RE.search(unit) or unit.lower() in {"ppm", "ppb", "%", "j/m"} or "g/10" in unit.lower():
#             unit_s = unit
#             value_s = val
#             if rest and not method_s:
#                 method_s = rest

#     if unit_s.lower() == "min" and ("g/10" in value_s.lower() or "/10" in value_s):
#         unit_s = "g/10 min"

#     return value_s, unit_s, method_s


# # ---------------- condition-like heuristics ----------------
# _CONDITION_LIKE_TOKENS = {
#     "break", "yield", "elongation",
#     "flow", "across flow", "transverse", "md", "td",
#     "unannealed", "annealed",
#     "m-scale",
#     "shore", "shore a", "shore d", "shorea", "shored",
# }

# _CONDITION_TEXT_RE = re.compile(r"^(as received|dry|wet|conditioned|initial|aged|after .+|before .+)$", re.I)

# _PROPERTY_WORD_RE = re.compile(
#     r"\b(temp|temperature|time|moisture|dew|humidity|pressure|strength|modulus|density|content|rate|viscosity|"
#     r"shrinkage|hardness|impact|elongation|resistance|conductivity|permittivity|index|tracking|flammability|oxygen|"
#     r"dryer|cooling|mold|melt|processing|speed)\b",
#     re.I
# )

# def _is_condition_like_label(label: str) -> bool:
#     s = _norm(label)
#     if not s:
#         return False
#     sl = s.lower()

#     if sl in _CONDITION_LIKE_TOKENS:
#         return True
#     if _CONDITION_TEXT_RE.match(s):
#         return True

#     if re.search(r"\b-?\d+(\.\d+)?\s*°\s*c\b", sl):
#         return True
#     if re.search(r"\b-?\d+(\.\d+)?\s*(mhz|khz|hz)\b", sl):
#         return True
#     if re.search(r"\b-?\d+(\.\d+)?\s*(mpa|gpa|kpa|pa|bar)\b", sl):
#         return True
#     if re.search(r"°\s*c.*\b(hr|h|min|sec|s)\b", sl):
#         return True
#     if re.fullmatch(r"--\s*\d+", sl):
#         return True
#     if re.search(r"°\s*c\s*/\s*[-+]?\d", sl) and ("kg" in sl or "g" in sl):
#         return True

#     return False


# _PAREN_TAIL_RE = re.compile(r"\(([^()]*)\)\s*$")

# def _looks_like_inline_condition(text: str) -> bool:
#     t = _norm(text)
#     if not t:
#         return False
#     if STD_RE.search(t):
#         return False
#     tl = t.lower()
#     if "°" in t:
#         return True
#     if "/" in t and re.search(r"\d", t):
#         return True
#     if re.search(r"\b(mhz|khz|hz|mpa|gpa|kpa|bar|kg|g|n|hr|h|min|sec|s)\b", tl):
#         return True
#     if re.fullmatch(r"[<>]=?\s*[-+]?\d+(\.\d+)?", t):
#         return True
#     return False

# def _split_property_label_with_inline_condition(label: str) -> Tuple[str, str]:
#     s = _norm(label)
#     if not s:
#         return "", ""

#     conds: List[str] = []
#     cur = s
#     while True:
#         m = _PAREN_TAIL_RE.search(cur)
#         if not m:
#             break
#         inside = _norm(m.group(1))
#         if _looks_like_inline_condition(inside) or _is_condition_like_label(inside):
#             conds.insert(0, inside)
#             cur = _norm(cur[:m.start()]).rstrip()
#             continue
#         break

#     base = _norm(cur)
#     cond = _norm(" ".join(conds))
#     if base and cond:
#         return base, cond
#     return s, ""


# def _looks_like_peer_property_label(label: str) -> bool:
#     """
#     Conservative: True only when label looks like a real peer property (not a condition token).
#     Used to reset sticky header behavior.
#     """
#     s = _norm(label)
#     if not s:
#         return False
#     if _is_condition_like_label(s):
#         return False
#     if re.search(r"\d", s) or "°" in s:
#         return False

#     words = [w for w in re.split(r"\s+", s) if w]
#     if len(words) <= 1:
#         # allow "(MVR)" style labels only if property words appear
#         return bool(_PROPERTY_WORD_RE.search(s))

#     if _PROPERTY_WORD_RE.search(s):
#         return True

#     # fallback: multiword phrase looks like a label
#     if len(words) >= 2:
#         return True

#     return False


# def _is_measurement_row(value_s: str, unit_s: str, method_s: str, method_default: str) -> bool:
#     value_s = _norm(value_s)
#     unit_s = _norm(unit_s)
#     method_s = _norm(method_s)
#     method_default = _norm(method_default)

#     if not value_s or value_s in DASHES:
#         return False
#     if not (_has_numeric(value_s) or re.search(r"\b(V-\d|5VA|HB|PLC)\b", value_s, flags=re.I)):
#         return False

#     if unit_s and UNIT_HINT_RE.search(unit_s):
#         return True
#     if method_s and (STD_RE.search(method_s) or METHOD_HINT_RE.search(method_s) or len(method_s) >= 3):
#         return True
#     if method_default:
#         return True
#     return False


# def _append_method_to_last(out_lines: List[str], last_idx: Optional[int], more_method: str) -> None:
#     if last_idx is None:
#         return
#     more_method = _norm(more_method)
#     if not more_method:
#         return
#     line = out_lines[last_idx]
#     if "TEST_METHOD=" not in line:
#         return
#     prefix, old = line.rsplit("TEST_METHOD=", 1)
#     old_m = _norm(old)
#     if not old_m:
#         new_m = more_method
#     else:
#         if more_method.lower() in old_m.lower():
#             new_m = old_m
#         else:
#             new_m = f"{old_m}; {more_method}"
#     out_lines[last_idx] = prefix + "TEST_METHOD=" + new_m


# # ---------------- page-text helpers ----------------
# def _infer_product_name_and_description(page_text: str) -> Dict[str, str]:
#     out = {"name": "", "description": ""}
#     if not page_text:
#         return out
#     lines = [ln.strip() for ln in page_text.splitlines() if ln.strip()]

#     grade = ""
#     for ln in lines:
#         if re.fullmatch(r"[A-Za-z]{0,8}\d{3,8}[A-Za-z0-9\-\(\)\/]*", ln) or re.fullmatch(r"\d{3,8}[A-Za-z0-9\-\(\)\/]*", ln):
#             grade = ln
#             break
#     out["name"] = grade

#     if grade:
#         try:
#             idx = lines.index(grade)
#             for nxt in lines[idx + 1: idx + 10]:
#                 if nxt in SECTION_NAMES or _is_noise(nxt):
#                     break
#                 if len(nxt) >= 12:
#                     out["description"] = _norm(nxt)
#                     break
#         except ValueError:
#             pass
#     return out

# def _extract_availability_from_page_text(page_text: str) -> str:
#     if not page_text:
#         return ""
#     lines = [_norm(ln) for ln in page_text.splitlines() if _norm(ln)]
#     idx = None
#     for i, ln in enumerate(lines):
#         if ln.lower() == "availability":
#             idx = i
#             break
#     if idx is None:
#         return ""

#     items: List[str] = []
#     seen = set()
#     for ln in lines[idx + 1:]:
#         if ln in SECTION_NAMES:
#             break
#         cleaned = _strip_bullet(ln)
#         if not cleaned or cleaned.lower() == "availability":
#             continue
#         if cleaned in seen:
#             break
#         seen.add(cleaned)
#         items.append(cleaned)
#     return "; ".join(items)



# # ---------------- General deterministic table parsing (layout-aware) ----------------

# _BULLET_CHARS = {"•", "·", "\u2022", "\u00b7", "o"}

# def _group_lines_strict(words: List[Tuple[float, float, float, float, str, int, int]], y_tol: Optional[float] = None):
#     """
#     Strict line grouping for layout parsing:
#     - Groups by y0 proximity only (no cross-line merging heuristics)
#     - Returns a list of dicts: {y0,y1,words_sorted,text,min_x0}
#     """
#     if not words:
#         return []
#     # Use median word height to set tolerance
#     hs = [float(w[3]) - float(w[1]) for w in words if (float(w[3]) - float(w[1])) > 0]
#     med_h = statistics.median(hs) if hs else 10.0
#     tol = float(y_tol) if y_tol is not None else max(1.0, 0.35 * med_h)

#     ws = sorted(words, key=lambda w: (float(w[1]), float(w[0])))
#     lines = []
#     cur = [ws[0]]
#     cur_y = float(ws[0][1])
#     for w in ws[1:]:
#         y = float(w[1])
#         if abs(y - cur_y) <= tol:
#             cur.append(w)
#             # keep running average y to be robust to slight drift
#             cur_y = (cur_y * (len(cur) - 1) + y) / float(len(cur))
#         else:
#             lines.append(cur)
#             cur = [w]
#             cur_y = y
#     lines.append(cur)

#     out = []
#     for line_ws in lines:
#         line_ws_sorted = sorted(line_ws, key=lambda w: float(w[0]))
#         text = " ".join([_norm(w[4]) for w in line_ws_sorted if _norm(w[4])])
#         min_x0 = min(float(w[0]) for w in line_ws_sorted) if line_ws_sorted else 0.0
#         y0 = min(float(w[1]) for w in line_ws_sorted) if line_ws_sorted else 0.0
#         y1 = max(float(w[3]) for w in line_ws_sorted) if line_ws_sorted else 0.0
#         out.append({"y0": y0, "y1": y1, "words": line_ws_sorted, "text": _norm(text), "min_x0": min_x0})
#     return sorted(out, key=lambda d: (d["y0"], d["min_x0"]))


# def _cluster_x_positions(xs: List[float], gap: float = 35.0) -> List[Dict[str, float]]:
#     """Greedy 1D clustering for column inference (no hardcoding).

#     Refinement: supports an adaptive gap chosen by the caller; also returns cluster size (n),
#     which can be useful for downstream heuristics.
#     """
#     xs = [float(x) for x in xs if x is not None]
#     if not xs:
#         return []
#     xs_sorted = sorted(xs)
#     clusters = [[xs_sorted[0]]]
#     for x in xs_sorted[1:]:
#         if abs(x - clusters[-1][-1]) <= float(gap):
#             clusters[-1].append(x)
#         else:
#             clusters.append([x])
#     out = []
#     for c in clusters:
#         out.append({
#             "min": min(c),
#             "max": max(c),
#             "center": statistics.median(c),
#             "n": len(c),
#         })
#     return sorted(out, key=lambda d: d["center"])


# def _line_slice_text(line_words: List[Tuple[float, float, float, float, str, int, int]],
#                      x0: float, x1: float) -> str:
#     toks = []
#     for w in line_words:
#         wx0 = float(w[0]); wx1 = float(w[2])
#         if wx1 <= x0 or wx0 >= x1:
#             continue
#         t = _norm(w[4])
#         if t:
#             toks.append(t)
#     return _norm(" ".join(toks))


# def _extract_general_words(doc) -> List[Tuple[float, float, float, float, str, int, int]]:
#     """
#     Stage A1: Find the General section boundaries and collect words inside.
#     Works across UL PDFs by using section headers, not product names.

#     Refinement:
#     - More robust section stop condition: detects the next SECTION_NAMES header using
#       left-margin position + short, header-like line text (prevents premature end).
#     """
#     def _is_header_line(ln: Dict[str, Any]) -> Optional[str]:
#         txt = _norm(ln.get("text", ""))
#         if not txt:
#             return None
#         # strip common punctuation
#         txt_stripped = re.sub(r"[\-–—:]+$", "", txt).strip()
#         if not txt_stripped:
#             return None
#         # ignore bullet-like lines
#         if txt_stripped[:1] in _BULLET_CHARS:
#             return None
#         toks = txt_stripped.split()
#         if len(toks) > 3:
#             return None
#         first_tok = toks[0]
#         if ln.get("min_x0", 9999) is None or float(ln["min_x0"]) >= 150:
#             return None

#         # accept exact section name or section name with short suffix (e.g. "Physical Properties")
#         for s in SECTION_NAMES:
#             if s == "General":
#                 continue
#             if first_tok == s:
#                 return s
#             if txt_stripped == s:
#                 return s
#             if txt_stripped.startswith(s + " "):
#                 return s
#         return None

#     in_general = False
#     collected: List[Tuple[float, float, float, float, str, int, int]] = []
#     for pi in range(len(doc)):
#         page = doc[pi]
#         words = page.get_text("words") or []
#         if not words:
#             continue
#         lines = _group_lines_strict(words)

#         # find General start (if not already)
#         start_y = None
#         if not in_general:
#             for ln in lines:
#                 txt = _norm(ln.get("text", ""))
#                 if not txt:
#                     continue
#                 txt_stripped = re.sub(r"[\-–—:]+$", "", txt).strip()
#                 toks = txt_stripped.split()
#                 if (toks and toks[0] == "General") and len(toks) <= 3 and float(ln["min_x0"]) < 150:
#                     in_general = True
#                     start_y = float(ln["y1"])  # start after header line
#                     break
#             if not in_general:
#                 continue
#         else:
#             start_y = 0.0

#         # find next section header after start_y
#         end_y = None
#         for ln in lines:
#             if float(ln["y0"]) <= float(start_y) + 0.5:
#                 continue
#             nxt = _is_header_line(ln)
#             if nxt is not None:
#                 end_y = float(ln["y0"])
#                 break

#         # collect words within [start_y, end_y)
#         for w in words:
#             y0 = float(w[1])
#             if y0 < float(start_y) - 0.5:
#                 continue
#             if end_y is not None and y0 >= float(end_y) - 0.5:
#                 continue
#             collected.append(w)

#         if end_y is not None:
#             break

#     return collected


# def _parse_general_table_kv(general_words: List[Tuple[float, float, float, float, str, int, int]],
#                             page_width_guess: float = 700.0) -> Dict[str, List[str]]:
#     """
#     Stage A2-A4: Parse the General section table into {field_label -> bullet_items}.
#     Layout-aware: infers columns, reconstructs rows, and handles bullets/wraps.

#     Hybrid refinement (stability + no-bleed):
#     - Adaptive column clustering gap (scale-aware)
#     - Robust label extraction (uses a boundary between label/product columns, plus fallback inference)
#     - Monotonic row scan (no tolerance intervals) with label-continuation merge
#     - Label-in-value recovery when UL layout shifts label text into the product column
#     """
#     kv: Dict[str, List[str]] = {}
#     if not general_words:
#         return kv

#     lines = _group_lines_strict(general_words)
#     if not lines:
#         return kv

#     # --- Column inference (adaptive) ---
#     min_xs = [float(ln["min_x0"]) for ln in lines if ln.get("text")]
#     ww = [float(w[2]) - float(w[0]) for w in general_words if (float(w[2]) - float(w[0])) > 0]
#     med_w = statistics.median(ww) if ww else 12.0
#     col_gap = max(25.0, 4.0 * float(med_w))

#     clusters = _cluster_x_positions(min_xs, gap=col_gap)
#     if len(clusters) < 2:
#         return kv

#     label_col = clusters[0]
#     product_col = clusters[1]

#     # Merge nearby clusters after the product column that are bullet/wrap indents (NOT true table columns).
#     merge_gap = min(120.0, max(32.0, 5.0 * float(med_w)))
#     j = 2
#     pmin = float(product_col["min"])
#     pmax = float(product_col["max"])
#     pcenter = float(product_col["center"])
#     while j < len(clusters) and (float(clusters[j]["center"]) - pcenter) <= merge_gap:
#         pmin = min(pmin, float(clusters[j]["min"]))
#         pmax = max(pmax, float(clusters[j]["max"]))
#         j += 1
#     product_col = {"min": pmin, "max": pmax, "center": statistics.median([pmin, pmax])}

#     next_col = clusters[j] if j < len(clusters) else None

#     # Define label/product boundaries using BOTH columns (more robust than product_left heuristics alone)
#     product_left = max(0.0, float(product_col["min"]) - 6.0)
#     # boundary between label and product columns
#     label_boundary = max(float(label_col["max"]) + 4.0, (float(label_col["max"]) + float(product_col["min"])) / 2.0)

#     product_right = ((float(product_col["center"]) + float(next_col["center"])) / 2.0) if next_col else float(page_width_guess)

#     # --- Helpers ---
#     def clean_label(lbl: str) -> str:
#         lbl = _norm(lbl)
#         lbl = re.sub(r"\s{2,}", " ", lbl).strip()
#         return lbl

#     def clean_value(v: str) -> str:
#         v = _norm(v)
#         v = re.sub(r"^[\s•·\u2022\u00b7o]+\s*", "", v).strip()
#         return v

#     def starts_bullet(raw_val: str) -> bool:
#         rv = (raw_val or "").lstrip()
#         return bool(re.match(r"^[\s]*[•·\u2022\u00b7]\s*", rv)) or rv.lower().startswith("o ")

#     def slice_by_x0(line_words, x_min: float, x_max: float) -> str:
#         toks = []
#         for w in line_words:
#             wx0 = float(w[0]); wx1 = float(w[2])
#             if wx1 <= x_min or wx0 >= x_max:
#                 continue
#             t = _norm(w[4])
#             if t:
#                 toks.append(t)
#         return _norm(" ".join(toks))

#     def looks_like_label(txt: str) -> bool:
#         """
#         Heuristic: labels are short, mostly alphabetic, usually no digits, and not bullet-led.
#         Avoid hardcoding material/property names.
#         """
#         t = _norm(txt)
#         if not t:
#             return False
#         if t[:1] in _BULLET_CHARS:
#             return False
#         if any(ch.isdigit() for ch in t):
#             return False
#         if len(t) > 40:
#             return False
#         toks = t.split()
#         if len(toks) > 5:
#             return False
#         # should have a decent amount of letters
#         letters = sum(ch.isalpha() for ch in t)
#         if letters / max(1, len(t)) < 0.55:
#             return False
#         # allow punctuation common in labels
#         if re.search(r"[;=]", t):
#             return False
#         return True

#     # Median height for continuation merge
#     hs = [float(w[3]) - float(w[1]) for w in general_words if (float(w[3]) - float(w[1])) > 0]
#     med_h = statistics.median(hs) if hs else 10.0
#     cont_y = max(8.0, 1.4 * float(med_h))

#     # --- Build structured lines with robust label slice ---
#     structured = []
#     for ln in lines:
#         if _is_noise(ln.get("text", "")):
#             continue
#         lw = ln["words"]

#         # label text: anything left of label_boundary
#         label_txt = clean_label(slice_by_x0(lw, 0.0, label_boundary))

#         # fallback label: anything left of product_left
#         if not label_txt:
#             label_txt = clean_label(slice_by_x0(lw, 0.0, max(0.0, product_left - 2.0)))

#         value_raw = slice_by_x0(lw, product_left, product_right)
#         value_txt = clean_value(value_raw)

#         structured.append({
#             "y0": float(ln["y0"]),
#             "min_x0": float(ln.get("min_x0", 0.0)),
#             "label": label_txt,
#             "value_raw": value_raw,
#             "value": value_txt,
#             "raw_text": _norm(ln.get("text", "")),
#         })

#     structured_sorted = sorted(structured, key=lambda d: (d["y0"], d["min_x0"]))

#     # --- Recovery: sometimes the label appears in the product column as a non-bullet single line
#     # If so, convert that value into a label when the following line(s) start with bullets.
#     for i in range(len(structured_sorted) - 1):
#         cur = structured_sorted[i]
#         nxt = structured_sorted[i + 1]
#         if (not cur.get("label")) and cur.get("value") and (not starts_bullet(cur.get("value_raw", ""))) and looks_like_label(cur.get("value", "")):
#             if (not nxt.get("label")) and starts_bullet(nxt.get("value_raw", "")):
#                 cur["label"] = clean_label(cur["value"])
#                 cur["value"] = ""
#                 cur["value_raw"] = ""

#     # --- Merge label-only continuation lines (e.g., "Manufacturer /" + "Supplier")
#     merged = []
#     i = 0
#     while i < len(structured_sorted):
#         cur = structured_sorted[i]
#         lbl = _norm(cur.get("label", ""))
#         val = _norm(cur.get("value", ""))
#         if lbl and (not val):
#             merged_label = lbl
#             j = i + 1
#             while j < len(structured_sorted):
#                 nxt = structured_sorted[j]
#                 lbl2 = _norm(nxt.get("label", ""))
#                 val2 = _norm(nxt.get("value", ""))
#                 if not lbl2 or val2:
#                     break
#                 if (float(nxt["y0"]) - float(cur["y0"])) > cont_y:
#                     break
#                 # merge if prior label looks incomplete/short (avoid over-merging)
#                 if merged_label.endswith("/") or len(merged_label.split()) <= 2:
#                     merged_label = _norm(f"{merged_label} {lbl2}")
#                     j += 1
#                     continue
#                 break
#             cur2 = dict(cur)
#             cur2["label"] = merged_label
#             merged.append(cur2)
#             i = j
#             continue
#         merged.append(cur)
#         i += 1

#     # --- Stage A3/A4: monotonic label scan (no tolerance bleeding) ---
#     current_label: Optional[str] = None
#     items: List[str] = []

#     def flush_current():
#         nonlocal current_label, items
#         if not current_label:
#             items = []
#             return
#         if GENERAL_FIELD_SKIP_RE.match(current_label or ""):
#             current_label = None
#             items = []
#             return
#         # Dedup while preserving order
#         seen = set()
#         uniq: List[str] = []
#         for it in items:
#             itn = _norm(it)
#             if not itn or itn in DASHES:
#                 continue
#             key = itn.lower()
#             if key in seen:
#                 continue
#             seen.add(key)
#             uniq.append(itn)
#         if uniq:
#             kv.setdefault(current_label, []).extend(uniq)
#         current_label = None
#         items = []

#     for ln in merged:
#         lbl = _norm(ln.get("label", ""))
#         val = _norm(ln.get("value", ""))
#         if lbl and lbl not in DASHES and lbl not in SECTION_NAMES:
#             flush_current()
#             if GENERAL_FIELD_SKIP_RE.match(lbl):
#                 current_label = None
#                 items = []
#                 continue
#             current_label = lbl
#             items = []

#             # Handle same-line value after label
#             if val and val not in DASHES:
#                 bullet = starts_bullet(ln.get("value_raw", ""))
#                 if bullet or (not items):
#                     items.append(val)
#                 else:
#                     items[-1] = _norm(f"{items[-1]} {val}")
#             continue

#         if not current_label:
#             continue

#         if not val or val in DASHES:
#             continue

#         bullet = starts_bullet(ln.get("value_raw", ""))
#         if bullet or (not items):
#             items.append(val)
#         else:
#             items[-1] = _norm(f"{items[-1]} {val}")

#     flush_current()
#     return kv

# def _norm_general_key(k: str) -> str:
#     k = _norm(k).lower()
#     k = re.sub(r"[^a-z0-9]+", " ", k)
#     k = re.sub(r"\s{2,}", " ", k).strip()
#     return k

# def _canonicalize_general_kv(kv: Dict[str, List[str]]) -> Dict[str, str]:
#     """
#     Stage B: map UL General table row labels to stable canonical fields.
#     - Does NOT hardcode product/material names.
#     - Preserves unknown fields (emits them using original label).
#     - Merges Additive + Features into "Other Additives" (deduped).
#     """
#     out: Dict[str, List[str]] = {}

#     # canonical label map (normalized)
#     key_map = {
#         "manufacturer supplier": "Supplier",
#         "manufacturer": "Supplier",
#         "supplier": "Supplier",
#         "generic symbol": "Generic Type",
#         "generic": "Generic Type",
#         "filler reinforcement": "Filler / Reinforcement",
#         "filler": "Filler / Reinforcement",
#         "reinforcement": "Filler / Reinforcement",
#         "processing method": "Processing Method",
#         "processing": "Processing Method",
#         "forms": "Forms",
#         "form": "Forms",
#         "uses": "Uses",
#         "use": "Uses",
#         "agency ratings": "Agency Ratings",
#         "agency rating": "Agency Ratings",
#         "availability": "Availability",
#         "color": "Color",
#     }

#     additives: List[str] = []

#     for raw_k, raw_vals in kv.items():
#         nk = _norm_general_key(raw_k)
#         canon = key_map.get(nk)
#         vals = [_norm(v) for v in (raw_vals or []) if _norm(v)]
#         if not vals:
#             continue

#         if nk in {"additive", "features"}:
#             additives.extend(vals)
#             continue

#         if canon is None:
#             # preserve unknown keys as-is (cleaned)
#             canon = _norm(raw_k)
#             if not canon:
#                 continue

#         out.setdefault(canon, []).extend(vals)

#     if additives:
#         # Dedup additives/features
#         seen = set()
#         merged = []
#         for v in additives:
#             key = v.lower()
#             if key in seen:
#                 continue
#             seen.add(key)
#             merged.append(v)
#         out.setdefault("Other Additives", []).extend(merged)

#     # Render to strings
#     rendered: Dict[str, str] = {}
#     for k, vals in out.items():
#         # Dedup while preserving order
#         seen = set()
#         uniq = []
#         for v in vals:
#             vv = _norm(v)
#             if not vv:
#                 continue
#             key = vv.lower()
#             if key in seen:
#                 continue
#             seen.add(key)
#             uniq.append(vv)
#         if uniq:
#             rendered[k] = "; ".join(uniq)

#     return rendered


# # ---------------- General post-processing ----------------
# _REGION_TOKENS = {"africa", "middle", "east", "asia", "pacific", "europe", "latin", "america", "north", "south"}

# def _clean_general_candidate(field: str, value: str) -> str:
#     v = _norm(value)
#     if not v:
#         return ""
#     if " --" in v:
#         v = v.split(" --", 1)[0].strip()
#     if "•" in v:
#         v = v.split("•", 1)[0].strip()
#     v = re.sub(r"\bGeneric\b", "", v, flags=re.I).strip()
#     parts = [p.strip() for p in re.split(r"[;|]+", v) if p.strip()]
#     seen = set()
#     out = []
#     for p in parts:
#         pl = p.lower()
#         if pl in seen:
#             continue
#         seen.add(pl)
#         out.append(p)
#     return _norm("; ".join(out))

# def _general_value_suspicious(field: str, value: str) -> bool:
#     f = _norm(field).lower()
#     v = _norm(value)
#     vl = v.lower()
#     if not v:
#         return True
#     if ";" in v and sum(1 for t in _REGION_TOKENS if t in vl) >= 2:
#         return True
#     if f == "generic symbol" and (len(v) > 18 or ";" in v or "," in v):
#         return True
#     return False

# def _postprocess_general_lines(lines: List[str]) -> List[str]:
#     gen_re = re.compile(r"^SECTION=General \| FIELD=(.*?) \| VALUE=(.*)$")
#     kept_meta_fields = {"name", "description", "availability"}

#     meta_lines: List[str] = []
#     meta_seen = set()

#     order: List[str] = []
#     candidates: Dict[str, List[str]] = {}

#     for ln in lines:
#         m = gen_re.match(ln)
#         if not m:
#             continue
#         field = _norm(m.group(1))
#         val = _clean_general_candidate(field, m.group(2))
#         fl = field.lower()

#         if fl in kept_meta_fields:
#             if fl not in meta_seen:
#                 meta_seen.add(fl)
#                 meta_lines.append(ln)
#             continue

#         if field not in candidates:
#             candidates[field] = []
#             order.append(field)
#         candidates[field].append(val)

#     best: Dict[str, str] = {}
#     for field in order:
#         vals = candidates.get(field, [])
#         chosen = ""
#         for v in vals:
#             if not _general_value_suspicious(field, v):
#                 chosen = v
#                 break
#         if not chosen and vals:
#             chosen = vals[0]
#         if chosen:
#             best[field] = chosen

#     new_lines: List[str] = []
#     insertion_idx = 0
#     for ln in lines:
#         m = gen_re.match(ln)
#         if m:
#             field_l = _norm(m.group(1)).lower()
#             if field_l in kept_meta_fields:
#                 new_lines.append(ln)
#                 insertion_idx = len(new_lines)
#         else:
#             new_lines.append(ln)

#     recon: List[str] = []
#     for field in order:
#         if field in best:
#             recon.append(f"SECTION=General | FIELD={field} | VALUE={best[field]}")

#     return new_lines[:insertion_idx] + recon + new_lines[insertion_idx:]


# # ---------------- target column selection ----------------
# def _choose_target_header_from_doc(doc, filename_hint: Optional[str]) -> str:
#     toks = _filename_tokens(filename_hint)
#     seen: Dict[str, int] = {}
#     for pi in range(len(doc)):
#         page = doc[pi]
#         words = page.get_text("words")
#         if not words:
#             continue
#         lines = _group_lines(words)
#         header = _find_unit_test_header(lines)
#         if not header:
#             continue

#         header_y, header_ws = header
#         unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
#         unit_x0 = float(unit_word[0]) if unit_word else None

#         label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
#         value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
#         label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
#         value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)
#         header_texts = _compute_header_texts(page, value_cols, header_y)
#         if not header_texts:
#             continue

#         counts = []
#         for h in header_texts:
#             hl = _norm_header(h).lower()
#             c = sum(1 for t in toks if t in hl) if toks else 0
#             counts.append(c)

#         best = max(counts) if counts else 0
#         cand = [i for i, c in enumerate(counts) if c == best] if counts else [0]
#         cand2 = [i for i in cand if "generic" not in (_norm_header(header_texts[i]).lower())]
#         if cand2:
#             cand = cand2

#         alpha = [t for t in toks if not t.isdigit()]
#         if alpha and len(cand) > 1:
#             best2 = -1
#             besti = cand[0]
#             for i in cand:
#                 hl = _norm_header(header_texts[i]).lower()
#                 c2 = sum(1 for t in alpha if t in hl)
#                 if c2 > best2:
#                     best2 = c2
#                     besti = i
#             if best2 > 0:
#                 cand = [besti]

#         chosen_header = _norm_header(header_texts[cand[0]]).lower()
#         if chosen_header:
#             seen[chosen_header] = seen.get(chosen_header, 0) + 1

#     if not seen:
#         return ""
#     return max(seen.items(), key=lambda kv: kv[1])[0]

# def _infer_locked_target_bounds(doc, target_header_norm: str, filename_hint: Optional[str]) -> Optional[Dict[str, float]]:
#     toks = _filename_tokens(filename_hint)
#     for pi in range(len(doc)):
#         page = doc[pi]
#         words = page.get_text("words")
#         if not words:
#             continue
#         lines = _group_lines(words)
#         header = _find_unit_test_header(lines)
#         if not header:
#             continue

#         header_y, header_ws = header
#         unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
#         unit_x0 = float(unit_word[0]) if unit_word else None

#         label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
#         value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
#         label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
#         value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)
#         header_texts = _compute_header_texts(page, value_cols, header_y)
#         if not header_texts:
#             continue

#         if target_header_norm:
#             for i, h in enumerate(header_texts):
#                 if target_header_norm in _norm_header(h).lower():
#                     return value_cols[i]

#         if toks:
#             counts = []
#             for h in header_texts:
#                 hl = _norm_header(h).lower()
#                 counts.append(sum(1 for t in toks if t in hl))
#             best = max(counts)
#             cand = [i for i, c in enumerate(counts) if c == best]
#             cand2 = [i for i in cand if "generic" not in (_norm_header(header_texts[i]).lower())]
#             if cand2:
#                 cand = cand2
#             return value_cols[cand[0]]

#     return None


# # ---------------- main extraction ----------------
# def extract_ul_product_only_text(pdf_path: str, filename_hint: Optional[str] = None) -> str:
#     doc = fitz.open(pdf_path)
#     out_lines: List[str] = []

#     try:
#         page0_text = doc[0].get_text("text") if len(doc) > 0 else ""
#         meta = _infer_product_name_and_description(page0_text)
#         if meta.get("name"):
#             out_lines.append(f"SECTION=General | FIELD=Name | VALUE={meta['name']}")
#         if meta.get("description"):
#             out_lines.append(f"SECTION=General | FIELD=Description | VALUE={meta['description']}")
#         avail = _extract_availability_from_page_text(page0_text)
#         if avail:
#             out_lines.append(f"SECTION=General | FIELD=Availability | VALUE={avail}")

#         # --- Deterministic General table extraction (layout-aware) ---
#         try:
#             page_w0 = float(doc[0].rect.width) if len(doc) > 0 else 700.0
#         except Exception:
#             page_w0 = 700.0

#         general_words = _extract_general_words(doc)
#         if general_words:
#             general_kv = _parse_general_table_kv(general_words, page_width_guess=page_w0)
#             general_canon = _canonicalize_general_kv(general_kv)
#             if general_canon:
#                 existing = set(out_lines)
#                 for field, value in general_canon.items():
#                     # Name/Description/Availability are already extracted from page0 text
#                     if field in {"Name", "Description", "Availability"}:
#                         continue
#                     if not value:
#                         continue
#                     ln = f"SECTION=General | FIELD={field} | VALUE={value}"
#                     if ln not in existing:
#                         out_lines.append(ln)
#                         existing.add(ln)

#         target_header_norm = _choose_target_header_from_doc(doc, filename_hint)
#         locked_bounds = _infer_locked_target_bounds(doc, target_header_norm, filename_hint)
#         if locked_bounds is None:
#             locked_bounds = {"x0": 220.0, "x1": float(doc[0].rect.width) - 2}

#         for pi in range(len(doc)):
#             page = doc[pi]
#             page_text_l = (page.get_text("text") or "").lower()
#             if "where to buy" in page_text_l:
#                 continue

#             words = page.get_text("words")
#             if not words:
#                 continue

#             lines = _group_lines(words)
#             header = _find_unit_test_header(lines)

#             unit_x0: Optional[float] = None
#             test_x0: Optional[float] = None
#             label_end: float = 200.0
#             target_bounds = locked_bounds

#             if header:
#                 header_y, header_ws = header
#                 unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
#                 test_word = next((w for w in header_ws if _norm(w[4]).lower() == "test"), None)
#                 method_word = next((w for w in header_ws if _norm(w[4]).lower() == "method"), None)

#                 unit_x0 = float(unit_word[0]) if unit_word else None
#                 if test_word:
#                     test_x0 = float(test_word[0])
#                 elif method_word:
#                     test_x0 = float(method_word[0])

#                 label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
#                 value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
#                 label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
#                 value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)

#                 header_texts = _compute_header_texts(page, value_cols, header_y)
#                 if target_header_norm and header_texts:
#                     for i, htxt in enumerate(header_texts):
#                         if target_header_norm in _norm_header(htxt).lower():
#                             target_bounds = value_cols[i]
#                             break

#             page_w = float(page.rect.width)
#             target_center = (float(target_bounds["x0"]) + float(target_bounds["x1"])) / 2.0
#             general_bounds = _infer_general_bounds_from_bullets(words, 200.0, page_w, target_center)
#             if general_bounds is None:
#                 general_bounds = _shrink_bounds_around_center(target_bounds, target_center, 420.0, page_w)

#             # -------- Pre-pass: learn indentation per SECTION for THIS PAGE --------
#             page_indent_samples: Dict[str, List[float]] = {}
#             tmp_section: Optional[str] = None
#             for _, ws in lines:
#                 label_s, val_s, unit_s, method_s = _split_cols(
#                     label_end=(200.0 if tmp_section == "General" else label_end),
#                     target_bounds=(general_bounds if tmp_section == "General" else target_bounds),
#                     unit_x0=(None if tmp_section == "General" else unit_x0),
#                     test_x0=(None if tmp_section == "General" else test_x0),
#                     ws=ws,
#                 )
#                 label_s = _norm(label_s)
#                 if label_s in SECTION_NAMES:
#                     tmp_section = label_s
#                     continue
#                 if tmp_section is None or tmp_section in {"General", "Notes"}:
#                     continue
#                 row_l = f"{label_s} {val_s} {unit_s} {method_s}".lower()
#                 if "unit" in row_l and ("test" in row_l or "method" in row_l):
#                     continue
#                 lx = _row_label_left_x(ws, float(label_end))
#                 if lx is not None and label_s and label_s not in DASHES:
#                     page_indent_samples.setdefault(tmp_section, []).append(float(lx))

#             page_indent_model: Dict[str, Dict[str, Optional[float]]] = {
#                 sec: _infer_indent_model(xs) for sec, xs in page_indent_samples.items()
#             }

#             # -------- Actual extraction pass --------
#             current_section: Optional[str] = None

#             current_general_field: Optional[str] = None
#             general_accum: List[str] = []

#             current_property: Optional[str] = None
#             current_method_default: str = ""
#             last_prop_idx: Optional[int] = None

#             current_property_set_by_header = False
#             current_property_condition_seen = 0

#             last_row_was_property_header = False
#             last_header_label_x: Optional[float] = None

#             def flush_general():
#                 nonlocal current_general_field, general_accum
#                 if current_general_field and general_accum:
#                     v = "; ".join([x for x in general_accum if x])
#                     if v:
#                         out_lines.append(f"SECTION=General | FIELD={current_general_field} | VALUE={v}")
#                 current_general_field = None
#                 general_accum = []

#             def reset_property_state():
#                 nonlocal current_property, current_method_default, last_prop_idx
#                 nonlocal last_row_was_property_header, last_header_label_x
#                 nonlocal current_property_set_by_header, current_property_condition_seen
#                 current_property = None
#                 current_method_default = ""
#                 last_prop_idx = None
#                 last_row_was_property_header = False
#                 last_header_label_x = None
#                 current_property_set_by_header = False
#                 current_property_condition_seen = 0

#             for _, ws in lines:
#                 if current_section == "General":
#                     label_end_for_split = 200.0
#                     bounds_for_split = general_bounds
#                     unit_x0_for_split = None
#                     test_x0_for_split = None
#                 else:
#                     label_end_for_split = label_end
#                     bounds_for_split = target_bounds
#                     unit_x0_for_split = unit_x0
#                     test_x0_for_split = test_x0

#                 row_label_x = _row_label_left_x(ws, float(label_end_for_split))

#                 label_s, val_s, unit_s, method_s = _split_cols(
#                     label_end=label_end_for_split,
#                     target_bounds=bounds_for_split,
#                     unit_x0=unit_x0_for_split,
#                     test_x0=test_x0_for_split,
#                     ws=ws,
#                 )

#                 label_s = _norm(label_s)
#                 val_s = _norm(val_s)
#                 unit_s = _norm(unit_s)
#                 method_s = _norm(method_s)

#                 if not (label_s or val_s or unit_s or method_s):
#                     continue
#                 if _is_noise(f"{label_s} {val_s} {unit_s} {method_s}"):
#                     continue
#                 if val_s and _is_brand_only_value(val_s, filename_hint):
#                     continue

#                 if label_s in SECTION_NAMES:
#                     flush_general()
#                     reset_property_state()
#                     current_section = label_s
#                     continue

#                 if current_section is None or current_section == "Notes":
#                     continue

#                 row_l = f"{label_s} {val_s} {unit_s} {method_s}".lower()
#                 if "unit" in row_l and ("test" in row_l or "method" in row_l):
#                     flush_general()
#                     reset_property_state()
#                     continue

#                 # ---------------- General handling ----------------
#                 if current_section == "General":
#                     # General is parsed deterministically via _extract_general_words/_parse_general_table_kv.
#                     # Skip line-based General extraction here to avoid cross-row/column bleed.
#                     continue

#                 # ---------------- method-only continuation ----------------
#                 if (not label_s) and (not val_s) and (not unit_s) and method_s:
#                     _append_method_to_last(out_lines, last_prop_idx, method_s)
#                     continue

#                 # ---------------- property header row detection ----------------
#                 label_clean = "" if label_s in DASHES else label_s

#                 header_like = False
#                 if label_clean and (not val_s or val_s in DASHES) and (not unit_s) and (not method_s) and (not _is_condition_like_label(label_clean)):
#                     header_like = True

#                 if label_clean and (not val_s or val_s in DASHES) and (
#                     STD_RE.search(label_clean) or METHOD_HINT_RE.search(label_clean) or STD_RE.search(method_s) or METHOD_HINT_RE.search(method_s)
#                 ) and (not _is_condition_like_label(label_clean)):
#                     header_like = True

#                 if header_like:
#                     prop, meth_default = _split_label_and_method(label_clean, method_s)
#                     if current_section == "Flammability" and re.search(r"\bmm\b", prop, flags=re.I):
#                         continue
#                     current_property = prop
#                     current_method_default = meth_default or current_method_default
#                     last_row_was_property_header = True
#                     last_header_label_x = row_label_x
#                     current_property_set_by_header = True
#                     current_property_condition_seen = 0
#                     continue

#                 # ---------------- data rows ----------------
#                 if not method_s and current_method_default:
#                     method_s = current_method_default

#                 val_s, unit_s, method_s = _split_inline_unit_and_method(val_s, unit_s, method_s)

#                 if current_property and ("melt mass-flow rate" in current_property.lower() or "mfr" in current_property.lower()):
#                     if unit_s.lower() == "min" and ("1133" in method_s or "iso 1133" in method_s.lower()):
#                         unit_s = "g/10 min"

#                 model = page_indent_model.get(current_section, {"prop_x": None, "thr": None, "ready": False})
#                 prop_x = model.get("prop_x")
#                 thr = model.get("thr")
#                 ready = bool(model.get("ready"))

#                 def at_property_indent(x: Optional[float]) -> bool:
#                     if x is None:
#                         return False
#                     if ready and thr is not None:
#                         return float(x) <= float(thr)
#                     if prop_x is not None and float(x) <= float(prop_x) + 4.0:
#                         return True
#                     return False

#                 # condition band between label and value
#                 band_cond = ""
#                 if current_section != "General":
#                     band_cond = _extract_condition_band(
#                         ws,
#                         label_end=float(label_end_for_split),
#                         value_x0=float(target_bounds["x0"]),
#                         unit_x0=unit_x0_for_split,
#                     )
#                 band_cond = _norm(band_cond)

#                 base_label, inline_cond = _split_property_label_with_inline_condition(label_clean)
#                 base_label = _norm(base_label)
#                 inline_cond = _norm(inline_cond)

#                 cond_for_new_prop = inline_cond
#                 if (not cond_for_new_prop) and band_cond and _looks_like_inline_condition(band_cond):
#                     cond_for_new_prop = band_cond

#                 prop = current_property or (base_label or label_clean or label_s)
#                 cond = ""

#                 if current_property and base_label and base_label != current_property and val_s:
#                     cond_like = _is_condition_like_label(base_label)
#                     peerish = _looks_like_peer_property_label(base_label)

#                     # NEW: promote peer-property-looking labels to NEW property even if indented
#                     if peerish and not cond_like:
#                         current_property = None
#                         current_method_default = ""
#                         current_property_set_by_header = False
#                         current_property_condition_seen = 0

#                     # If this row has a real band/inline condition, it's likely a new property (MFR/MVR fix)
#                     if current_property and cond_for_new_prop and (not cond_like):
#                         current_property = None
#                         current_method_default = ""
#                         current_property_set_by_header = False
#                         current_property_condition_seen = 0

#                     # Sticky-header reset (after at least one condition row)
#                     if current_property and current_property_set_by_header and current_property_condition_seen >= 1 and peerish:
#                         current_property = None
#                         current_method_default = ""
#                         current_property_set_by_header = False
#                         current_property_condition_seen = 0

#                     # Existing header-lifespan guard
#                     if current_property and last_row_was_property_header and (not cond_like):
#                         if (last_header_label_x is not None and row_label_x is not None and abs(float(row_label_x) - float(last_header_label_x)) <= 4.0) or at_property_indent(row_label_x):
#                             current_property = None
#                             current_method_default = ""
#                             current_property_set_by_header = False
#                             current_property_condition_seen = 0

#                     # Existing indentation-based override
#                     if current_property and (not cond_like) and at_property_indent(row_label_x):
#                         current_property = None
#                         current_method_default = ""
#                         current_property_set_by_header = False
#                         current_property_condition_seen = 0

#                     if current_property:
#                         prop = current_property
#                         cond = base_label or band_cond
#                         current_property_condition_seen += 1
#                     else:
#                         prop = base_label
#                         cond = cond_for_new_prop
#                         current_property = prop
#                         if method_s:
#                             current_method_default = method_s
#                         current_property_set_by_header = False
#                         current_property_condition_seen = 0

#                 elif not current_property and base_label and val_s and (not _is_condition_like_label(base_label)):
#                     if at_property_indent(row_label_x) or prop_x is None:
#                         current_property = base_label
#                         if method_s:
#                             current_method_default = method_s
#                         prop = base_label
#                         cond = cond_for_new_prop
#                         current_property_set_by_header = False
#                         current_property_condition_seen = 0

#                 last_row_was_property_header = False
#                 last_header_label_x = None

#                 if (not base_label) and current_property:
#                     prop = current_property
#                     cond = band_cond if _looks_like_inline_condition(band_cond) else ""

#                 if val_s and _is_measurement_row(val_s, unit_s, method_s, current_method_default):
#                     out_lines.append(
#                         f"SECTION={current_section} | PROPERTY={prop} | CONDITION={cond} | "
#                         f"VALUE={val_s} | UNIT={unit_s} | TEST_METHOD={method_s}"
#                     )
#                     last_prop_idx = len(out_lines) - 1
#                     continue

#                 if val_s and val_s not in DASHES:
#                     field_name = (base_label or label_clean or label_s) or current_property
#                     if not field_name:
#                         continue
#                     if STD_RE.search(val_s) and not _has_numeric(val_s.replace("ISO", "").replace("ASTM", "").replace("IEC", "").replace("DIN", "").replace("EN", "").replace("UL", "")):
#                         continue
#                     out_lines.append(f"SECTION={current_section} | FIELD={field_name} | VALUE={_strip_bullet(val_s)}")

#             flush_general()

#     finally:
#         doc.close()

#     out_lines = _postprocess_general_lines(out_lines)

#     cleaned: List[str] = []
#     seen = set()
#     for ln in out_lines:
#         ln = _norm(ln)
#         if not ln or ln in seen:
#             continue
#         seen.add(ln)
#         cleaned.append(ln)

#     return "\n".join(cleaned).strip()


# def iter_ul_pages(pdf_path: str, filename_hint: Optional[str] = None) -> Iterator[Dict[str, Any]]:
#     p = Path(pdf_path)
#     if not p.exists():
#         raise FileNotFoundError(f"PDF not found: {pdf_path}")

#     doc = fitz.open(pdf_path)
#     try:
#         yield {"event": "meta", "pages": len(doc), "mode": "ul_product_only"}

#         text_once = extract_ul_product_only_text(pdf_path, filename_hint=filename_hint)

#         for i in range(len(doc)):
#             page_no = i + 1
#             yield {"event": "page_start", "page": page_no}
#             if page_no == 1:
#                 yield {"event": "page", "page": page_no, "text": text_once}
#             else:
#                 yield {"event": "page", "page": page_no, "text": ""}

#     finally:
#         doc.close()






import os
import re
import unicodedata
import statistics
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

if fitz is None:
    raise ImportError("PyMuPDF not found. Please install it with 'pip install pymupdf'.")


# ---------------- constants / regex ----------------
DASHES = {"", "--", "-", "—", "––", "–"}

SECTION_NAMES = {
    "General", "Physical", "Mechanical", "Thermal", "Electrical",
    "Processing", "Chemical", "Rheological", "Environmental", "Optical", "Other",
    "Hardness", "Impact", "Injection", "Extrusion", "Aging", "Notes",
    "Flammability", "Fill Analysis", "Additional Information", "Films", "Elastomers",
}

STD_RE = re.compile(r"\b(ISO|ASTM|DIN|IEC|EN|UL|SAE|JIS|VDA)\b", re.I)

UNIT_HINT_RE = re.compile(
    r"("
    r"%|°C|°F|K|"
    r"g/10\s*min|g/10min|g/10\s*min\.?|"
    r"g/cm3|g/cm³|g/cm|"
    r"kg/m3|kg/m³|"
    r"MPa|GPa|kPa|Pa|bar|"
    r"ohms·m|ohms·cm|ohm|ohms|Ω|"
    r"cm3/10min|cm³/10min|cm3|cm³|"
    r"kV/mm|kV|V|"
    r"J/m|kJ/m2|kJ/m²|"
    r"μgC/g|ugC/g|"
    r"sec|s|min|hr|h|"
    r"ppm|ppb|"
    r"m/min|mm/min|"
    r"W/m/K|W/mK|"
    r"J/kg/°C|J/kg°C|J/kg/K|"
    r"cm/cm/°C|cm/cm°C|"
    r")\b|[/·²³]",
    re.I,
)

METHOD_HINT_RE = re.compile(
    r"\b(DSC|DMA|TGA|Karl\s*Fisher|Karl\s*Fischer|K-Fischer|FTIR)\b",
    re.I
)

GENERAL_FIELD_SKIP_RE = re.compile(
    r"^(Search for UL Yellow Card|UL Yellow Card(\s*\d+)?|Literature\s*\d+|Multi-Point Data)$",
    re.I
)

NOISE_SUBSTRINGS = [
    "the information presented here was acquired by ul",
    "the information presented here",
    "assumes no responsibility",
    "cannot and will not take responsibility",
    "validated with the manufacturer",
    "strongly encourages",
    "upon final product",
    "final product or material selection",
    "this website provides links",
    "links to other websites",
    "owned by third",
    "third party",
    "producer of the product",
    "www.ulprospector.com",
    "ul prospector |",
    "all rights reserved",
    "form no.",
    "document created:",
    "comparative purposes only",
    "this information is provided for comparative",
    "typical values",
]

_STOP_TOKENS = {
    "ul", "yellow", "card", "prospector", "pdf", "datasheet", "data", "sheet", "material",
    "copy", "final"
}

_BULLET_TOKENS = {"•", "·", "▪", "◦", "●"}


# ---------------- text helpers ----------------
def _norm(s: str) -> str:
    if s is None:
        return ""
    s = str(s).replace("\u00A0", " ")
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def _norm_header(s: str) -> str:
    s = _norm(s)
    return s.replace("®", "").replace("™", "")

def _strip_bullet(s: str) -> str:
    s = _norm(s)
    return re.sub(r"^\s*[•\-\u2022·]\s*", "", s).strip()

def _is_noise(text: str) -> bool:
    t = _norm(text).lower()
    return any(x in t for x in NOISE_SUBSTRINGS)

def _has_numeric(s: str) -> bool:
    if not s:
        return False
    if re.search(r"[<>]=?\s*\d", s):
        return True
    return any(ch.isdigit() for ch in s)

def _is_value_like_token(txt: str) -> bool:
    if not txt:
        return False
    if txt in DASHES:
        return True
    if _has_numeric(txt):
        return True
    if re.search(r"\b(V-\d|5VA|HB|PLC)\b", txt, flags=re.I):
        return True
    return False

def _filename_tokens(filename_hint: Optional[str]) -> List[str]:
    if not filename_hint:
        return []
    name = os.path.basename(filename_hint)
    name = re.sub(r"\.pdf$", "", name, flags=re.I)
    name = unicodedata.normalize("NFKC", name)
    name = name.replace("®", "").replace("™", "")
    raw = re.split(r"[\s\-\_\(\)\[\]\{\}\/\\,]+", name.lower())
    toks: List[str] = []
    for t in raw:
        t = t.strip()
        if not t or t in _STOP_TOKENS:
            continue
        if len(t) >= 2:
            toks.append(t)
    return toks

def _is_brand_only_value(val: str, filename_hint: Optional[str]) -> bool:
    v = _norm_header(val).lower()
    if not v or any(ch.isdigit() for ch in v):
        return False
    v = v.replace("tm", "").strip()
    if not v:
        return False
    toks = [t for t in _filename_tokens(filename_hint) if not t.isdigit()]
    if not toks:
        return False
    if any(v == t for t in toks) and len(v) <= 12:
        return True
    if len(v) <= 14 and " " not in v and any(t in v for t in toks):
        return True
    return False


# ---------------- geometry + indentation model ----------------
def _median_word_height(words: List[Tuple]) -> float:
    hs: List[float] = []
    for w in words:
        try:
            y0, y1 = float(w[1]), float(w[3])
            if y1 > y0:
                hs.append(y1 - y0)
        except Exception:
            pass
    return float(statistics.median(hs)) if hs else 10.0

def _cluster(xs: List[float], gap: float) -> List[List[float]]:
    if not xs:
        return []
    xs = sorted(xs)
    clusters = [[xs[0]]]
    for x in xs[1:]:
        if x - clusters[-1][-1] > gap:
            clusters.append([x])
        else:
            clusters[-1].append(x)
    return clusters

def _row_label_left_x(ws: List[Tuple], label_end: float) -> Optional[float]:
    xs: List[float] = []
    for w in ws:
        txt = _norm(w[4])
        if not txt or txt in _BULLET_TOKENS:
            continue
        x0, x1 = float(w[0]), float(w[2])
        xc = (x0 + x1) / 2.0
        if xc < label_end:
            xs.append(x0)
    return min(xs) if xs else None

def _infer_indent_model(xs: List[float]) -> Dict[str, Optional[float]]:
    if not xs:
        return {"prop_x": None, "thr": None, "ready": False}

    cl = _cluster(xs, gap=4.0)
    stats = [(sum(c) / len(c), len(c)) for c in cl if c]
    stats.sort(key=lambda t: t[0])

    prop_x = stats[0][0]
    cond_x = None
    for cx, cn in stats[1:]:
        if (cx - prop_x) >= 7.0 and cn >= 2:
            cond_x = cx
            break

    if cond_x is None:
        return {"prop_x": prop_x, "thr": None, "ready": False}

    return {"prop_x": prop_x, "thr": (prop_x + cond_x) / 2.0, "ready": True}


# ---------------- row grouping (safer merge) ----------------
def _group_lines(words: List[Tuple], y_tol: float = 2.0) -> List[Tuple[float, List[Tuple]]]:
    if not words:
        return []

    with_bl = 0
    for w in words:
        if len(w) >= 7 and w[5] is not None and w[6] is not None:
            with_bl += 1
    use_bl = (with_bl / max(1, len(words))) >= 0.30

    h = _median_word_height(words)
    dyn_y_tol = max(float(y_tol), 0.35 * h, 1.5)

    if use_bl:
        groups: Dict[Tuple[int, int], List[Tuple]] = {}
        for w in words:
            if len(w) >= 7 and w[5] is not None and w[6] is not None:
                key = (int(w[5]), int(w[6]))
            else:
                key = (-1, -1)
            groups.setdefault(key, []).append(w)

        chunks: List[Dict[str, Any]] = []
        for ws in groups.values():
            ys = [float(x[1]) for x in ws]
            yc = sum(ys) / max(1, len(ys))
            x0 = min(float(w[0]) for w in ws)
            x1 = max(float(w[2]) for w in ws)
            y0 = min(float(w[1]) for w in ws)
            y1 = max(float(w[3]) for w in ws)
            chunks.append({"yc": yc, "ws": ws, "x0": x0, "x1": x1, "y0": y0, "y1": y1})

        chunks.sort(key=lambda c: (c["yc"], c["x0"]))

        merged: List[Dict[str, Any]] = []
        for c in chunks:
            if not merged:
                merged.append(c)
                continue

            p = merged[-1]
            if abs(c["yc"] - p["yc"]) > dyn_y_tol:
                merged.append(c)
                continue

            inter_y = min(c["y1"], p["y1"]) - max(c["y0"], p["y0"])
            y_ov = 0.0
            if inter_y > 0:
                y_ov = inter_y / max(min(c["y1"] - c["y0"], p["y1"] - p["y0"]), 1e-6)

            inter_x = min(c["x1"], p["x1"]) - max(c["x0"], p["x0"])
            x_ov = 0.0
            if inter_x > 0:
                x_ov = inter_x / max(min(c["x1"] - c["x0"], p["x1"] - p["x0"]), 1e-6)

            if y_ov >= 0.60 or x_ov <= 0.25:
                new_ws = p["ws"] + c["ws"]
                ys2 = [float(x[1]) for x in new_ws]
                p["yc"] = sum(ys2) / max(1, len(ys2))
                p["ws"] = new_ws
                p["x0"] = min(p["x0"], c["x0"])
                p["x1"] = max(p["x1"], c["x1"])
                p["y0"] = min(p["y0"], c["y0"])
                p["y1"] = max(p["y1"], c["y1"])
            else:
                merged.append(c)

        out: List[Tuple[float, List[Tuple]]] = []
        for c in merged:
            out.append((float(c["yc"]), sorted(c["ws"], key=lambda w: float(w[0]))))
        return out

    ws_sorted = sorted(words, key=lambda w: (float(w[1]), float(w[0])))
    lines: List[Tuple[float, List[Tuple]]] = []
    cur: List[Tuple] = []
    cur_y: Optional[float] = None
    for w in ws_sorted:
        y = float(w[1])
        if cur_y is None or abs(y - cur_y) <= dyn_y_tol:
            cur.append(w)
            cur_y = y if cur_y is None else (cur_y + y) / 2
        else:
            lines.append((cur_y, sorted(cur, key=lambda x: float(x[0]))))
            cur, cur_y = [w], y
    if cur:
        lines.append((cur_y if cur_y is not None else 0.0, sorted(cur, key=lambda x: float(x[0]))))
    return lines


def _find_unit_test_header(lines: List[Tuple[float, List[Tuple]]]) -> Optional[Tuple[float, List[Tuple]]]:
    best = None
    best_score = 0
    for y, ws in lines:
        toks = [_norm(w[4]).lower() for w in ws]
        score = 0
        if "unit" in toks:
            score += 3
        if "test" in toks:
            score += 2
        if "method" in toks:
            score += 2
        if score > best_score:
            best_score = score
            best = (y, ws)
    return best if best_score >= 3 else None


def _infer_label_end_guess(words: List[Tuple], header_y: Optional[float], unit_x0: Optional[float]) -> float:
    if header_y is None:
        return 200.0
    xs: List[float] = []
    for w in words:
        x0, y0, txt = float(w[0]), float(w[1]), _norm(w[4])
        if not txt:
            continue
        low = txt.lower()
        if low in {"unit", "test", "method"}:
            continue
        if not (header_y - 45 <= y0 <= header_y + 18):
            continue
        if x0 <= 80:
            continue
        if unit_x0 is not None and x0 >= unit_x0 - 2:
            continue
        xs.append(x0)
    if xs:
        return max(160.0, min(xs) - 10.0)
    return 200.0


def _infer_value_cols_from_data(page, header_y: float, label_end: float, unit_x0: Optional[float]) -> List[Dict[str, float]]:
    words = page.get_text("words")
    right_limit = float(unit_x0) if unit_x0 is not None else float(page.rect.width) - 2
    xs: List[float] = []
    for w in words:
        x0, y0, x1, txt = float(w[0]), float(w[1]), float(w[2]), _norm(w[4])
        if not _is_value_like_token(txt):
            continue
        if not (header_y + 8 <= y0 <= header_y + 750):
            continue
        xc = (x0 + x1) / 2
        if xc <= label_end + 8:
            continue
        if xc >= right_limit - 5:
            continue
        xs.append(xc)

    clusters = _cluster(xs, gap=35.0)
    centers = [sum(c) / len(c) for c in clusters]
    centers.sort()

    if not centers:
        return [{"x0": label_end + 1, "x1": right_limit - 1}]

    mids = [(centers[i] + centers[i + 1]) / 2 for i in range(len(centers) - 1)]
    cols: List[Dict[str, float]] = []
    left = label_end + 1
    for i in range(len(centers)):
        right = mids[i] if i < len(mids) else right_limit - 1
        cols.append({"x0": left, "x1": right})
        left = right
    return cols


def _compute_header_texts(page, value_cols: List[Dict[str, float]], header_y: float) -> List[str]:
    words = page.get_text("words")
    y_top = header_y - 110
    y_bot = header_y + 14
    out: List[str] = []
    for c in value_cols:
        toks = []
        for w in words:
            x0, y0, x1, txt = float(w[0]), float(w[1]), float(w[2]), _norm_header(w[4])
            if not txt or txt in _BULLET_TOKENS or txt in DASHES:
                continue
            low = txt.lower()
            if low in {"unit", "test", "method"}:
                continue
            if not (y_top <= y0 <= y_bot):
                continue
            xc = (x0 + x1) / 2
            if c["x0"] <= xc <= c["x1"]:
                toks.append((y0, x0, txt))
        toks.sort()
        out.append(_norm(" ".join(t[2] for t in toks)))
    return out


def _infer_general_bounds_from_bullets(
    words: List[Tuple],
    label_end: float,
    page_width: float,
    target_center: float,
) -> Optional[Dict[str, float]]:
    bullet_xs: List[float] = []
    for w in words:
        tok = _norm(w[4])
        if tok not in _BULLET_TOKENS:
            continue
        x0 = float(w[0])
        y0 = float(w[1])
        if y0 > 560:
            continue
        if x0 <= label_end + 10:
            continue
        bullet_xs.append(x0)

    if not bullet_xs:
        return None

    clusters = _cluster(bullet_xs, gap=60.0)
    centers = sorted([sum(c) / len(c) for c in clusters if c])
    if not centers:
        return None

    best_i = 0
    best_d = abs(centers[0] - target_center)
    for i, cx in enumerate(centers[1:], start=1):
        d = abs(cx - target_center)
        if d < best_d:
            best_d = d
            best_i = i

    left_edge = label_end + 1.0
    right_edge = page_width - 2.0
    if len(centers) > 1:
        mids = [(centers[i] + centers[i + 1]) / 2.0 for i in range(len(centers) - 1)]
        if best_i > 0:
            left_edge = max(left_edge, mids[best_i - 1])
        if best_i < len(mids):
            right_edge = min(right_edge, mids[best_i])

    pad_l = 35.0
    pad_r = 35.0
    x0 = max(label_end + 1.0, left_edge - pad_l)
    x1 = min(page_width - 2.0, right_edge + pad_r)
    if x1 <= x0 + 10:
        return None
    return {"x0": x0, "x1": x1}


def _shrink_bounds_around_center(bounds: Dict[str, float], center: float, max_width: float, page_width: float) -> Dict[str, float]:
    bw = float(bounds["x1"]) - float(bounds["x0"])
    if bw <= max_width:
        return bounds
    half = max_width / 2.0
    x0 = max(0.0, center - half)
    x1 = min(page_width - 2.0, center + half)
    if x1 <= x0 + 10:
        return bounds
    return {"x0": x0, "x1": x1}


# ---------------- splitting: ONLY target material column + unit/method + condition ----------------
def _split_cols(
    *,
    label_end: float,
    target_bounds: Dict[str, float],
    unit_x0: Optional[float],
    test_x0: Optional[float],
    ws: List[Tuple],
    unit_pad: float = 12.0,
    test_pad: float = 12.0,
) -> Tuple[str, str, str, str]:
    label_parts: List[str] = []
    value_parts: List[str] = []
    unit_parts: List[str] = []
    method_parts: List[str] = []

    tx0 = float(target_bounds["x0"])
    tx1 = float(target_bounds["x1"])

    for w in sorted(ws, key=lambda w: float(w[0])):
        txt = _norm(w[4])
        if not txt or txt in _BULLET_TOKENS:
            continue
        x0, x1 = float(w[0]), float(w[2])
        xc = (x0 + x1) / 2

        if xc < label_end:
            label_parts.append(txt)
            continue

        if unit_x0 is not None and xc >= float(unit_x0) - unit_pad:
            if test_x0 is not None and xc >= float(test_x0) - test_pad:
                method_parts.append(txt)
            else:
                unit_parts.append(txt)
            continue

        if tx0 <= xc <= tx1:
            value_parts.append(txt)

    return (
        _norm(" ".join(label_parts)),
        _norm(" ".join(value_parts)),
        _norm(" ".join(unit_parts)),
        _norm(" ".join(method_parts)),
    )


def _extract_condition_band(
    ws: List[Tuple],
    *,
    label_end: float,
    value_x0: float,
    unit_x0: Optional[float],
    unit_pad: float = 12.0,
) -> str:
    """
    Capture text that appears between the label column and the target material value column.
    UL often uses this band as a "test condition" subcolumn (e.g., '250°C/2.16 kg').
    """
    parts: List[str] = []
    left = float(label_end) + 1.0
    right = float(value_x0) - 2.0
    if right <= left + 2:
        return ""

    for w in sorted(ws, key=lambda w: float(w[0])):
        txt = _norm(w[4])
        if not txt or txt in _BULLET_TOKENS or txt in DASHES:
            continue
        xc = (float(w[0]) + float(w[2])) / 2.0

        if unit_x0 is not None and xc >= float(unit_x0) - unit_pad:
            continue
        if left <= xc <= right:
            parts.append(txt)

    return _norm(" ".join(parts))


# ---------------- parsing helpers ----------------
def _split_label_and_method(label_s: str, method_s: str) -> Tuple[str, str]:
    label_s = _norm(label_s)
    method_s = _norm(method_s)
    default_method = method_s

    m = re.search(r"\(([^)]+)\)", label_s)
    if m:
        inside = _norm(m.group(1))
        if STD_RE.search(inside) or METHOD_HINT_RE.search(inside):
            prop = _norm(label_s[:m.start()]).strip(" -:")
            if prop:
                return prop, default_method or inside

    m2 = re.search(r"^(.*?)(\b(?:ISO|ASTM|DIN|IEC|EN|UL|SAE|JIS|VDA)\b.*)$", label_s, flags=re.I)
    if m2:
        prop = _norm(m2.group(1)).strip(" -:")
        meth = _norm(m2.group(2))
        if prop:
            return prop, default_method or meth

    return label_s, default_method


def _split_inline_unit_and_method(value_s: str, unit_s: str, method_s: str) -> Tuple[str, str, str]:
    value_s = _norm(value_s)
    unit_s = _norm(unit_s)
    method_s = _norm(method_s)

    if not value_s:
        return value_s, unit_s, method_s
    if unit_s and method_s:
        return value_s, unit_s, method_s

    pat = re.compile(
        r"^(?P<val>[<>]=?\s*[-+]?\d+(?:\.\d+)?(?:E[+-]?\d+)?(?:\s*(?:to|-)\s*[-+]?\d+(?:\.\d+)?(?:E[+-]?\d+)?)?)\s+"
        r"(?P<unit>[A-Za-z°%μΩ/·²³0-9\.\-]+(?:\s*/\s*[A-Za-z0-9°%μΩ]+)?)"
        r"(?:\s+(?P<rest>.+))?$",
        re.I
    )
    m = pat.match(value_s)
    if m and (not unit_s):
        val = _norm(m.group("val"))
        unit = _norm(m.group("unit")).replace(" ", "")
        unit = unit.replace("cm3", "cm3").replace("cm³", "cm3")
        rest = _norm(m.group("rest") or "")
        if UNIT_HINT_RE.search(unit) or unit.lower() in {"ppm", "ppb", "%", "j/m"} or "g/10" in unit.lower():
            unit_s = unit
            value_s = val
            if rest and not method_s:
                method_s = rest

    if unit_s.lower() == "min" and ("g/10" in value_s.lower() or "/10" in value_s):
        unit_s = "g/10 min"

    return value_s, unit_s, method_s


# ---------------- condition-like heuristics ----------------
_CONDITION_LIKE_TOKENS = {
    "break", "yield", "elongation",
    "flow", "across flow", "transverse", "md", "td",
    "unannealed", "annealed",
    "m-scale",
    "shore", "shore a", "shore d", "shorea", "shored",
}

_CONDITION_TEXT_RE = re.compile(r"^(as received|dry|wet|conditioned|initial|aged|after .+|before .+)$", re.I)

_PROPERTY_WORD_RE = re.compile(
    r"\b(temp|temperature|time|moisture|dew|humidity|pressure|strength|modulus|density|content|rate|viscosity|"
    r"shrinkage|hardness|impact|elongation|resistance|conductivity|permittivity|index|tracking|flammability|oxygen|"
    r"dryer|cooling|mold|melt|processing|speed)\b",
    re.I
)

def _is_condition_like_label(label: str) -> bool:
    s = _norm(label)
    if not s:
        return False
    sl = s.lower()

    if sl in _CONDITION_LIKE_TOKENS:
        return True
    if _CONDITION_TEXT_RE.match(s):
        return True

    if re.search(r"\b-?\d+(\.\d+)?\s*°\s*c\b", sl):
        return True
    if re.search(r"\b-?\d+(\.\d+)?\s*(mhz|khz|hz)\b", sl):
        return True
    if re.search(r"\b-?\d+(\.\d+)?\s*(mpa|gpa|kpa|pa|bar)\b", sl):
        return True
    if re.search(r"°\s*c.*\b(hr|h|min|sec|s)\b", sl):
        return True
    if re.fullmatch(r"--\s*\d+", sl):
        return True
    if re.search(r"°\s*c\s*/\s*[-+]?\d", sl) and ("kg" in sl or "g" in sl):
        return True

    return False


_PAREN_TAIL_RE = re.compile(r"\(([^()]*)\)\s*$")

def _looks_like_inline_condition(text: str) -> bool:
    t = _norm(text)
    if not t:
        return False
    if STD_RE.search(t):
        return False
    tl = t.lower()
    if "°" in t:
        return True
    if "/" in t and re.search(r"\d", t):
        return True
    if re.search(r"\b(mhz|khz|hz|mpa|gpa|kpa|bar|kg|g|n|hr|h|min|sec|s)\b", tl):
        return True
    if re.fullmatch(r"[<>]=?\s*[-+]?\d+(\.\d+)?", t):
        return True
    return False

def _split_property_label_with_inline_condition(label: str) -> Tuple[str, str]:
    s = _norm(label)
    if not s:
        return "", ""

    conds: List[str] = []
    cur = s
    while True:
        m = _PAREN_TAIL_RE.search(cur)
        if not m:
            break
        inside = _norm(m.group(1))
        if _looks_like_inline_condition(inside) or _is_condition_like_label(inside):
            conds.insert(0, inside)
            cur = _norm(cur[:m.start()]).rstrip()
            continue
        break

    base = _norm(cur)
    cond = _norm(" ".join(conds))
    if base and cond:
        return base, cond
    return s, ""


def _looks_like_peer_property_label(label: str) -> bool:
    """
    Conservative: True only when label looks like a real peer property (not a condition token).
    Used to reset sticky header behavior.
    """
    s = _norm(label)
    if not s:
        return False
    if _is_condition_like_label(s):
        return False
    if re.search(r"\d", s) or "°" in s:
        return False

    words = [w for w in re.split(r"\s+", s) if w]
    if len(words) <= 1:
        # allow "(MVR)" style labels only if property words appear
        return bool(_PROPERTY_WORD_RE.search(s))

    if _PROPERTY_WORD_RE.search(s):
        return True

    # fallback: multiword phrase looks like a label
    if len(words) >= 2:
        return True

    return False


def _is_measurement_row(value_s: str, unit_s: str, method_s: str, method_default: str) -> bool:
    value_s = _norm(value_s)
    unit_s = _norm(unit_s)
    method_s = _norm(method_s)
    method_default = _norm(method_default)

    if not value_s or value_s in DASHES:
        return False
    if not (_has_numeric(value_s) or re.search(r"\b(V-\d|5VA|HB|PLC)\b", value_s, flags=re.I)):
        return False

    if unit_s and UNIT_HINT_RE.search(unit_s):
        return True
    if method_s and (STD_RE.search(method_s) or METHOD_HINT_RE.search(method_s) or len(method_s) >= 3):
        return True
    if method_default:
        return True
    return False


def _append_method_to_last(out_lines: List[str], last_idx: Optional[int], more_method: str) -> None:
    if last_idx is None:
        return
    more_method = _norm(more_method)
    if not more_method:
        return
    line = out_lines[last_idx]
    if "TEST_METHOD=" not in line:
        return
    prefix, old = line.rsplit("TEST_METHOD=", 1)
    old_m = _norm(old)
    if not old_m:
        new_m = more_method
    else:
        if more_method.lower() in old_m.lower():
            new_m = old_m
        else:
            new_m = f"{old_m}; {more_method}"
    out_lines[last_idx] = prefix + "TEST_METHOD=" + new_m


# ---------------- page-text helpers ----------------
def _infer_product_name_and_description(page_text: str) -> Dict[str, str]:
    out = {"name": "", "description": ""}
    if not page_text:
        return out
    lines = [ln.strip() for ln in page_text.splitlines() if ln.strip()]

    grade = ""
    for ln in lines:
        if re.fullmatch(r"[A-Za-z]{0,8}\d{3,8}[A-Za-z0-9\-\(\)\/]*", ln) or re.fullmatch(r"\d{3,8}[A-Za-z0-9\-\(\)\/]*", ln):
            grade = ln
            break
    out["name"] = grade

    if grade:
        try:
            idx = lines.index(grade)
            for nxt in lines[idx + 1: idx + 10]:
                if nxt in SECTION_NAMES or _is_noise(nxt):
                    break
                if len(nxt) >= 12:
                    out["description"] = _norm(nxt)
                    break
        except ValueError:
            pass
    return out

def _extract_availability_from_page_text(page_text: str) -> str:
    if not page_text:
        return ""
    lines = [_norm(ln) for ln in page_text.splitlines() if _norm(ln)]
    idx = None
    for i, ln in enumerate(lines):
        if ln.lower() == "availability":
            idx = i
            break
    if idx is None:
        return ""

    items: List[str] = []
    seen = set()
    for ln in lines[idx + 1:]:
        if ln in SECTION_NAMES:
            break
        cleaned = _strip_bullet(ln)
        if not cleaned or cleaned.lower() == "availability":
            continue
        if cleaned in seen:
            break
        seen.add(cleaned)
        items.append(cleaned)
    return "; ".join(items)



# ---------------- General deterministic table parsing (layout-aware) ----------------

_BULLET_CHARS = {"•", "·", "\u2022", "\u00b7", "o"}

def _group_lines_strict(words: List[Tuple[float, float, float, float, str, int, int]], y_tol: Optional[float] = None):
    """
    Strict line grouping for layout parsing:
    - Groups by y0 proximity only (no cross-line merging heuristics)
    - Returns a list of dicts: {y0,y1,words_sorted,text,min_x0}
    """
    if not words:
        return []
    # Use median word height to set tolerance
    hs = [float(w[3]) - float(w[1]) for w in words if (float(w[3]) - float(w[1])) > 0]
    med_h = statistics.median(hs) if hs else 10.0
    tol = float(y_tol) if y_tol is not None else max(1.0, 0.35 * med_h)

    ws = sorted(words, key=lambda w: (float(w[1]), float(w[0])))
    lines = []
    cur = [ws[0]]
    cur_y = float(ws[0][1])
    for w in ws[1:]:
        y = float(w[1])
        if abs(y - cur_y) <= tol:
            cur.append(w)
            # keep running average y to be robust to slight drift
            cur_y = (cur_y * (len(cur) - 1) + y) / float(len(cur))
        else:
            lines.append(cur)
            cur = [w]
            cur_y = y
    lines.append(cur)

    out = []
    for line_ws in lines:
        line_ws_sorted = sorted(line_ws, key=lambda w: float(w[0]))
        text = " ".join([_norm(w[4]) for w in line_ws_sorted if _norm(w[4])])
        min_x0 = min(float(w[0]) for w in line_ws_sorted) if line_ws_sorted else 0.0
        y0 = min(float(w[1]) for w in line_ws_sorted) if line_ws_sorted else 0.0
        y1 = max(float(w[3]) for w in line_ws_sorted) if line_ws_sorted else 0.0
        out.append({"y0": y0, "y1": y1, "words": line_ws_sorted, "text": _norm(text), "min_x0": min_x0})
    return sorted(out, key=lambda d: (d["y0"], d["min_x0"]))


def _cluster_x_positions(xs: List[float], gap: float = 35.0) -> List[Dict[str, float]]:
    """Greedy 1D clustering for column inference (no hardcoding)."""
    xs = [float(x) for x in xs if x is not None]
    if not xs:
        return []
    xs_sorted = sorted(xs)
    clusters = [[xs_sorted[0]]]
    for x in xs_sorted[1:]:
        if abs(x - clusters[-1][-1]) <= gap:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    out = []
    for c in clusters:
        out.append({"min": min(c), "max": max(c), "center": statistics.median(c)})
    return sorted(out, key=lambda d: d["center"])


def _line_slice_text(line_words: List[Tuple[float, float, float, float, str, int, int]],
                     x0: float, x1: float) -> str:
    toks = []
    for w in line_words:
        wx0 = float(w[0]); wx1 = float(w[2])
        if wx1 <= x0 or wx0 >= x1:
            continue
        t = _norm(w[4])
        if t:
            toks.append(t)
    return _norm(" ".join(toks))


def _extract_general_words(doc) -> List[Tuple[float, float, float, float, str, int, int]]:
    """
    Stage A1: Find the General section boundaries and collect words inside.
    Works across UL PDFs by using section headers, not product names.
    """
    in_general = False
    collected: List[Tuple[float, float, float, float, str, int, int]] = []
    for pi in range(len(doc)):
        page = doc[pi]
        words = page.get_text("words") or []
        if not words:
            continue
        lines = _group_lines_strict(words)

        # find General start (if not already)
        start_y = None
        if not in_general:
            for ln in lines:
                first_tok = (ln["text"].split(" ", 1)[0] if ln["text"] else "")
                if first_tok == "General" and ln["min_x0"] < 150:
                    in_general = True
                    start_y = ln["y1"]  # start after header line
                    break
            if not in_general:
                continue
        else:
            start_y = 0.0

        # find next section header after start_y
        end_y = None
        for ln in lines:
            if ln["y0"] <= float(start_y) + 0.5:
                continue
            first_tok = (ln["text"].split(" ", 1)[0] if ln["text"] else "")
            tl = (ln["text"] or "").lower()
            looks_like_header = ("unit" in tl and ("test" in tl or "method" in tl)) or (ln["text"] == first_tok)
            if first_tok in SECTION_NAMES and first_tok != "General" and looks_like_header and ln["min_x0"] < 150:
                end_y = ln["y0"]
                break

        # collect words within [start_y, end_y)
        for w in words:
            y0 = float(w[1])
            if y0 < float(start_y) - 0.5:
                continue
            if end_y is not None and y0 >= float(end_y) - 0.5:
                continue
            collected.append(w)

        if end_y is not None:
            break

    return collected


def _parse_general_table_kv(general_words: List[Tuple[float, float, float, float, str, int, int]],
                            page_width_guess: float = 700.0) -> Dict[str, List[str]]:
    """
    Stage A2-A4: Parse the General section table into {field_label -> bullet_items}.
    Layout-aware: infers columns, reconstructs rows, and handles bullets/wraps.
    """
    kv: Dict[str, List[str]] = {}
    if not general_words:
        return kv

    lines = _group_lines_strict(general_words)

    # Infer columns from per-line left x (robust to bullet indent)
    min_xs = [float(ln["min_x0"]) for ln in lines if ln["text"]]
    clusters = _cluster_x_positions(min_xs, gap=40.0)
    if len(clusters) < 2:
        return kv

    label_col = clusters[0]
    product_col = clusters[1]

    # Merge "nearby" clusters after the product column that are usually just bullet/wrap indents,
    # not true table columns (prevents truncation like "Lead Free" vs "Lead Free Soldering").
    ww = [float(w[2]) - float(w[0]) for w in general_words if (float(w[2]) - float(w[0])) > 0]
    med_w = statistics.median(ww) if ww else 12.0
    merge_gap = max(60.0, 8.0 * float(med_w))

    j = 2
    pmin = float(product_col["min"])
    pmax = float(product_col["max"])
    pcenter = float(product_col["center"])
    while j < len(clusters) and (float(clusters[j]["center"]) - pcenter) <= merge_gap:
        pmin = min(pmin, float(clusters[j]["min"]))
        pmax = max(pmax, float(clusters[j]["max"]))
        j += 1
    product_col = {"min": pmin, "max": pmax, "center": statistics.median([pmin, pmax])}

    next_col = clusters[j] if j < len(clusters) else None

    product_left = max(0.0, product_col["min"] - 8.0)
    label_right = max(0.0, product_left - 12.0)
    product_right = ((product_col["center"] + next_col["center"]) / 2.0) if next_col else float(page_width_guess)

    def clean_label(lbl: str) -> str:
        lbl = _norm(lbl)
        lbl = re.sub(r"\s{2,}", " ", lbl).strip()
        return lbl

    def clean_value(v: str) -> str:
        v = _norm(v)
        # Remove leading bullet-like tokens
        v = re.sub(r"^[\s•·\u2022\u00b7o]+\s*", "", v).strip()
        return v

    # Build structured lines with label/value slices
    structured = []
    for ln in lines:
        if _is_noise(ln["text"]):
            continue
        lw = ln["words"]
        label_txt = clean_label(_line_slice_text(lw, 0.0, label_right))
        value_raw = _line_slice_text(lw, product_left, product_right)
        value_txt = clean_value(value_raw)
        structured.append({
            "y0": ln["y0"], "label": label_txt, "value": value_txt,
            "value_raw": value_raw, "raw_text": ln["text"], "min_x0": ln["min_x0"]
        })

    # Stage A3: reconstruct rows safely (row-interval assignment)
    hs = [float(w[3]) - float(w[1]) for w in general_words if (float(w[3]) - float(w[1])) > 0]
    med_h = statistics.median(hs) if hs else 10.0
    attach_tol = max(4.0, 0.9 * float(med_h))

    def starts_bullet(raw_val: str) -> bool:
        rv = (raw_val or "").lstrip()
        return bool(re.match(r"^[\s]*[•·\u2022\u00b7]\s*", rv)) or rv.lower().startswith("o ")

    # Identify label rows (left column text present)
    label_rows: List[Dict[str, Any]] = []
    for i, ln in enumerate(structured):
        lbl = _norm(ln.get("label", ""))
        if not lbl or lbl in DASHES or lbl in SECTION_NAMES:
            continue
        label_rows.append({"i": i, "y0": float(ln["y0"]), "label": lbl})

    if not label_rows:
        return kv

    # Assign value-only lines into the y-interval of each label row.
    for r_i, row in enumerate(label_rows):
        lbl = row["label"]
        y0 = float(row["y0"])
        start_y = y0 - attach_tol
        end_y = (float(label_rows[r_i + 1]["y0"]) - attach_tol) if (r_i + 1) < len(label_rows) else float("inf")

        # Skip non-fields but still consume their interval so bullets don't bleed into neighbors
        is_skip = bool(GENERAL_FIELD_SKIP_RE.match(lbl))

        items: List[str] = []
        for ln in structured:
            ly = float(ln["y0"])
            if ly < start_y or ly >= end_y:
                continue
            # Don't steal from other label rows inside the interval
            other_lbl = _norm(ln.get("label", ""))
            if other_lbl and other_lbl != lbl:
                continue

            val = _norm(ln.get("value", ""))
            if not val or val in DASHES:
                continue

            bullet = starts_bullet(ln.get("value_raw") or "")
            if bullet or (not items):
                items.append(val)
            else:
                items[-1] = _norm(f"{items[-1]} {val}")

        if is_skip:
            continue

        # De-dupe while preserving order
        seen = set()
        uniq: List[str] = []
        for it in items:
            itn = _norm(it)
            if not itn or itn in DASHES:
                continue
            key = itn.lower()
            if key in seen:
                continue
            seen.add(key)
            uniq.append(itn)
        if uniq:
            kv.setdefault(lbl, []).extend(uniq)

    return kv


# ---------------- General canonicalization (schema mapping, no material hardcoding) ----------------
def _norm_general_key(k: str) -> str:
    k = _norm(k).lower()
    k = re.sub(r"[^a-z0-9]+", " ", k)
    k = re.sub(r"\s{2,}", " ", k).strip()
    return k

def _canonicalize_general_kv(kv: Dict[str, List[str]]) -> Dict[str, str]:
    """
    Stage B: map UL General table row labels to stable canonical fields.
    - Does NOT hardcode product/material names.
    - Preserves unknown fields (emits them using original label).
    - Merges Additive + Features into "Other Additives" (deduped).
    """
    out: Dict[str, List[str]] = {}

    # canonical label map (normalized)
    key_map = {
        "manufacturer supplier": "Supplier",
        "manufacturer": "Supplier",
        "supplier": "Supplier",
        "generic symbol": "Generic Type",
        "generic": "Generic Type",
        "filler reinforcement": "Filler / Reinforcement",
        "filler": "Filler / Reinforcement",
        "reinforcement": "Filler / Reinforcement",
        "processing method": "Processing Method",
        "processing": "Processing Method",
        "forms": "Forms",
        "form": "Forms",
        "uses": "Uses",
        "use": "Uses",
        "agency ratings": "Agency Ratings",
        "agency rating": "Agency Ratings",
        "availability": "Availability",
        "color": "Color",
    }

    additives: List[str] = []

    for raw_k, raw_vals in kv.items():
        nk = _norm_general_key(raw_k)
        canon = key_map.get(nk)
        vals = [_norm(v) for v in (raw_vals or []) if _norm(v)]
        if not vals:
            continue

        if nk in {"additive", "features"}:
            additives.extend(vals)
            continue

        if canon is None:
            # preserve unknown keys as-is (cleaned)
            canon = _norm(raw_k)
            if not canon:
                continue

        out.setdefault(canon, []).extend(vals)

    if additives:
        # Dedup additives/features
        seen = set()
        merged = []
        for v in additives:
            key = v.lower()
            if key in seen:
                continue
            seen.add(key)
            merged.append(v)
        out.setdefault("Other Additives", []).extend(merged)

    # Render to strings
    rendered: Dict[str, str] = {}
    for k, vals in out.items():
        # Dedup while preserving order
        seen = set()
        uniq = []
        for v in vals:
            vv = _norm(v)
            if not vv:
                continue
            key = vv.lower()
            if key in seen:
                continue
            seen.add(key)
            uniq.append(vv)
        if uniq:
            rendered[k] = "; ".join(uniq)

    return rendered


# ---------------- General post-processing ----------------
_REGION_TOKENS = {"africa", "middle", "east", "asia", "pacific", "europe", "latin", "america", "north", "south"}

def _clean_general_candidate(field: str, value: str) -> str:
    v = _norm(value)
    if not v:
        return ""
    if " --" in v:
        v = v.split(" --", 1)[0].strip()
    if "•" in v:
        v = v.split("•", 1)[0].strip()
    v = re.sub(r"\bGeneric\b", "", v, flags=re.I).strip()
    parts = [p.strip() for p in re.split(r"[;|]+", v) if p.strip()]
    seen = set()
    out = []
    for p in parts:
        pl = p.lower()
        if pl in seen:
            continue
        seen.add(pl)
        out.append(p)
    return _norm("; ".join(out))

def _general_value_suspicious(field: str, value: str) -> bool:
    f = _norm(field).lower()
    v = _norm(value)
    vl = v.lower()
    if not v:
        return True
    if ";" in v and sum(1 for t in _REGION_TOKENS if t in vl) >= 2:
        return True
    if f == "generic symbol" and (len(v) > 18 or ";" in v or "," in v):
        return True
    return False

def _postprocess_general_lines(lines: List[str]) -> List[str]:
    gen_re = re.compile(r"^SECTION=General \| FIELD=(.*?) \| VALUE=(.*)$")
    kept_meta_fields = {"name", "description", "availability"}

    meta_lines: List[str] = []
    meta_seen = set()

    order: List[str] = []
    candidates: Dict[str, List[str]] = {}

    for ln in lines:
        m = gen_re.match(ln)
        if not m:
            continue
        field = _norm(m.group(1))
        val = _clean_general_candidate(field, m.group(2))
        fl = field.lower()

        if fl in kept_meta_fields:
            if fl not in meta_seen:
                meta_seen.add(fl)
                meta_lines.append(ln)
            continue

        if field not in candidates:
            candidates[field] = []
            order.append(field)
        candidates[field].append(val)

    best: Dict[str, str] = {}
    for field in order:
        vals = candidates.get(field, [])
        chosen = ""
        for v in vals:
            if not _general_value_suspicious(field, v):
                chosen = v
                break
        if not chosen and vals:
            chosen = vals[0]
        if chosen:
            best[field] = chosen

    new_lines: List[str] = []
    insertion_idx = 0
    for ln in lines:
        m = gen_re.match(ln)
        if m:
            field_l = _norm(m.group(1)).lower()
            if field_l in kept_meta_fields:
                new_lines.append(ln)
                insertion_idx = len(new_lines)
        else:
            new_lines.append(ln)

    recon: List[str] = []
    for field in order:
        if field in best:
            recon.append(f"SECTION=General | FIELD={field} | VALUE={best[field]}")

    return new_lines[:insertion_idx] + recon + new_lines[insertion_idx:]


# ---------------- target column selection ----------------
def _choose_target_header_from_doc(doc, filename_hint: Optional[str]) -> str:
    toks = _filename_tokens(filename_hint)
    seen: Dict[str, int] = {}
    for pi in range(len(doc)):
        page = doc[pi]
        words = page.get_text("words")
        if not words:
            continue
        lines = _group_lines(words)
        header = _find_unit_test_header(lines)
        if not header:
            continue

        header_y, header_ws = header
        unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
        unit_x0 = float(unit_word[0]) if unit_word else None

        label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
        value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
        label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
        value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)
        header_texts = _compute_header_texts(page, value_cols, header_y)
        if not header_texts:
            continue

        counts = []
        for h in header_texts:
            hl = _norm_header(h).lower()
            c = sum(1 for t in toks if t in hl) if toks else 0
            counts.append(c)

        best = max(counts) if counts else 0
        cand = [i for i, c in enumerate(counts) if c == best] if counts else [0]
        cand2 = [i for i in cand if "generic" not in (_norm_header(header_texts[i]).lower())]
        if cand2:
            cand = cand2

        alpha = [t for t in toks if not t.isdigit()]
        if alpha and len(cand) > 1:
            best2 = -1
            besti = cand[0]
            for i in cand:
                hl = _norm_header(header_texts[i]).lower()
                c2 = sum(1 for t in alpha if t in hl)
                if c2 > best2:
                    best2 = c2
                    besti = i
            if best2 > 0:
                cand = [besti]

        chosen_header = _norm_header(header_texts[cand[0]]).lower()
        if chosen_header:
            seen[chosen_header] = seen.get(chosen_header, 0) + 1

    if not seen:
        return ""
    return max(seen.items(), key=lambda kv: kv[1])[0]

def _infer_locked_target_bounds(doc, target_header_norm: str, filename_hint: Optional[str]) -> Optional[Dict[str, float]]:
    toks = _filename_tokens(filename_hint)
    for pi in range(len(doc)):
        page = doc[pi]
        words = page.get_text("words")
        if not words:
            continue
        lines = _group_lines(words)
        header = _find_unit_test_header(lines)
        if not header:
            continue

        header_y, header_ws = header
        unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
        unit_x0 = float(unit_word[0]) if unit_word else None

        label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
        value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
        label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
        value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)
        header_texts = _compute_header_texts(page, value_cols, header_y)
        if not header_texts:
            continue

        if target_header_norm:
            for i, h in enumerate(header_texts):
                if target_header_norm in _norm_header(h).lower():
                    return value_cols[i]

        if toks:
            counts = []
            for h in header_texts:
                hl = _norm_header(h).lower()
                counts.append(sum(1 for t in toks if t in hl))
            best = max(counts)
            cand = [i for i, c in enumerate(counts) if c == best]
            cand2 = [i for i in cand if "generic" not in (_norm_header(header_texts[i]).lower())]
            if cand2:
                cand = cand2
            return value_cols[cand[0]]

    return None


# ---------------- main extraction ----------------
def extract_ul_product_only_text(pdf_path: str, filename_hint: Optional[str] = None) -> str:
    doc = fitz.open(pdf_path)
    out_lines: List[str] = []

    try:
        page0_text = doc[0].get_text("text") if len(doc) > 0 else ""
        meta = _infer_product_name_and_description(page0_text)
        if meta.get("name"):
            out_lines.append(f"SECTION=General | FIELD=Name | VALUE={meta['name']}")
        if meta.get("description"):
            out_lines.append(f"SECTION=General | FIELD=Description | VALUE={meta['description']}")
        avail = _extract_availability_from_page_text(page0_text)
        if avail:
            out_lines.append(f"SECTION=General | FIELD=Availability | VALUE={avail}")

        # --- Deterministic General table extraction (layout-aware) ---
        try:
            page_w0 = float(doc[0].rect.width) if len(doc) > 0 else 700.0
        except Exception:
            page_w0 = 700.0

        general_words = _extract_general_words(doc)
        if general_words:
            general_kv = _parse_general_table_kv(general_words, page_width_guess=page_w0)
            general_canon = _canonicalize_general_kv(general_kv)
            if general_canon:
                existing = set(out_lines)
                for field, value in general_canon.items():
                    # Name/Description/Availability are already extracted from page0 text
                    if field in {"Name", "Description", "Availability"}:
                        continue
                    if not value:
                        continue
                    ln = f"SECTION=General | FIELD={field} | VALUE={value}"
                    if ln not in existing:
                        out_lines.append(ln)
                        existing.add(ln)

        target_header_norm = _choose_target_header_from_doc(doc, filename_hint)
        locked_bounds = _infer_locked_target_bounds(doc, target_header_norm, filename_hint)
        if locked_bounds is None:
            locked_bounds = {"x0": 220.0, "x1": float(doc[0].rect.width) - 2}

        for pi in range(len(doc)):
            page = doc[pi]
            page_text_l = (page.get_text("text") or "").lower()
            if "where to buy" in page_text_l:
                continue

            words = page.get_text("words")
            if not words:
                continue

            lines = _group_lines(words)
            header = _find_unit_test_header(lines)

            unit_x0: Optional[float] = None
            test_x0: Optional[float] = None
            label_end: float = 200.0
            target_bounds = locked_bounds

            if header:
                header_y, header_ws = header
                unit_word = next((w for w in header_ws if _norm(w[4]).lower() == "unit"), None)
                test_word = next((w for w in header_ws if _norm(w[4]).lower() == "test"), None)
                method_word = next((w for w in header_ws if _norm(w[4]).lower() == "method"), None)

                unit_x0 = float(unit_word[0]) if unit_word else None
                if test_word:
                    test_x0 = float(test_word[0])
                elif method_word:
                    test_x0 = float(method_word[0])

                label_end_guess = _infer_label_end_guess(words, header_y, unit_x0)
                value_cols_tmp = _infer_value_cols_from_data(page, header_y, label_end_guess, unit_x0)
                label_end = max(label_end_guess, float(value_cols_tmp[0]["x0"]) - 8.0)
                value_cols = _infer_value_cols_from_data(page, header_y, label_end, unit_x0)

                header_texts = _compute_header_texts(page, value_cols, header_y)
                if target_header_norm and header_texts:
                    for i, htxt in enumerate(header_texts):
                        if target_header_norm in _norm_header(htxt).lower():
                            target_bounds = value_cols[i]
                            break

            page_w = float(page.rect.width)
            target_center = (float(target_bounds["x0"]) + float(target_bounds["x1"])) / 2.0
            general_bounds = _infer_general_bounds_from_bullets(words, 200.0, page_w, target_center)
            if general_bounds is None:
                general_bounds = _shrink_bounds_around_center(target_bounds, target_center, 420.0, page_w)

            # -------- Pre-pass: learn indentation per SECTION for THIS PAGE --------
            page_indent_samples: Dict[str, List[float]] = {}
            tmp_section: Optional[str] = None
            for _, ws in lines:
                label_s, val_s, unit_s, method_s = _split_cols(
                    label_end=(200.0 if tmp_section == "General" else label_end),
                    target_bounds=(general_bounds if tmp_section == "General" else target_bounds),
                    unit_x0=(None if tmp_section == "General" else unit_x0),
                    test_x0=(None if tmp_section == "General" else test_x0),
                    ws=ws,
                )
                label_s = _norm(label_s)
                if label_s in SECTION_NAMES:
                    tmp_section = label_s
                    continue
                if tmp_section is None or tmp_section in {"General", "Notes"}:
                    continue
                row_l = f"{label_s} {val_s} {unit_s} {method_s}".lower()
                if "unit" in row_l and ("test" in row_l or "method" in row_l):
                    continue
                lx = _row_label_left_x(ws, float(label_end))
                if lx is not None and label_s and label_s not in DASHES:
                    page_indent_samples.setdefault(tmp_section, []).append(float(lx))

            page_indent_model: Dict[str, Dict[str, Optional[float]]] = {
                sec: _infer_indent_model(xs) for sec, xs in page_indent_samples.items()
            }

            # -------- Actual extraction pass --------
            current_section: Optional[str] = None

            current_general_field: Optional[str] = None
            general_accum: List[str] = []

            current_property: Optional[str] = None
            current_method_default: str = ""
            last_prop_idx: Optional[int] = None

            current_property_set_by_header = False
            current_property_condition_seen = 0

            last_row_was_property_header = False
            last_header_label_x: Optional[float] = None

            def flush_general():
                nonlocal current_general_field, general_accum
                if current_general_field and general_accum:
                    v = "; ".join([x for x in general_accum if x])
                    if v:
                        out_lines.append(f"SECTION=General | FIELD={current_general_field} | VALUE={v}")
                current_general_field = None
                general_accum = []

            def reset_property_state():
                nonlocal current_property, current_method_default, last_prop_idx
                nonlocal last_row_was_property_header, last_header_label_x
                nonlocal current_property_set_by_header, current_property_condition_seen
                current_property = None
                current_method_default = ""
                last_prop_idx = None
                last_row_was_property_header = False
                last_header_label_x = None
                current_property_set_by_header = False
                current_property_condition_seen = 0

            for _, ws in lines:
                if current_section == "General":
                    label_end_for_split = 200.0
                    bounds_for_split = general_bounds
                    unit_x0_for_split = None
                    test_x0_for_split = None
                else:
                    label_end_for_split = label_end
                    bounds_for_split = target_bounds
                    unit_x0_for_split = unit_x0
                    test_x0_for_split = test_x0

                row_label_x = _row_label_left_x(ws, float(label_end_for_split))

                label_s, val_s, unit_s, method_s = _split_cols(
                    label_end=label_end_for_split,
                    target_bounds=bounds_for_split,
                    unit_x0=unit_x0_for_split,
                    test_x0=test_x0_for_split,
                    ws=ws,
                )

                label_s = _norm(label_s)
                val_s = _norm(val_s)
                unit_s = _norm(unit_s)
                method_s = _norm(method_s)

                if not (label_s or val_s or unit_s or method_s):
                    continue
                if _is_noise(f"{label_s} {val_s} {unit_s} {method_s}"):
                    continue
                if val_s and _is_brand_only_value(val_s, filename_hint):
                    continue

                if label_s in SECTION_NAMES:
                    flush_general()
                    reset_property_state()
                    current_section = label_s
                    continue

                if current_section is None or current_section == "Notes":
                    continue

                row_l = f"{label_s} {val_s} {unit_s} {method_s}".lower()
                if "unit" in row_l and ("test" in row_l or "method" in row_l):
                    flush_general()
                    reset_property_state()
                    continue

                # ---------------- General handling ----------------
                if current_section == "General":
                    # General is parsed deterministically via _extract_general_words/_parse_general_table_kv.
                    # Skip line-based General extraction here to avoid cross-row/column bleed.
                    continue

                # ---------------- method-only continuation ----------------
                if (not label_s) and (not val_s) and (not unit_s) and method_s:
                    _append_method_to_last(out_lines, last_prop_idx, method_s)
                    continue

                # ---------------- property header row detection ----------------
                label_clean = "" if label_s in DASHES else label_s

                header_like = False
                if label_clean and (not val_s or val_s in DASHES) and (not unit_s) and (not method_s) and (not _is_condition_like_label(label_clean)):
                    header_like = True

                if label_clean and (not val_s or val_s in DASHES) and (
                    STD_RE.search(label_clean) or METHOD_HINT_RE.search(label_clean) or STD_RE.search(method_s) or METHOD_HINT_RE.search(method_s)
                ) and (not _is_condition_like_label(label_clean)):
                    header_like = True

                if header_like:
                    prop, meth_default = _split_label_and_method(label_clean, method_s)
                    if current_section == "Flammability" and re.search(r"\bmm\b", prop, flags=re.I):
                        continue
                    current_property = prop
                    current_method_default = meth_default or current_method_default
                    last_row_was_property_header = True
                    last_header_label_x = row_label_x
                    current_property_set_by_header = True
                    current_property_condition_seen = 0
                    continue

                # ---------------- data rows ----------------
                if not method_s and current_method_default:
                    method_s = current_method_default

                val_s, unit_s, method_s = _split_inline_unit_and_method(val_s, unit_s, method_s)

                if current_property and ("melt mass-flow rate" in current_property.lower() or "mfr" in current_property.lower()):
                    if unit_s.lower() == "min" and ("1133" in method_s or "iso 1133" in method_s.lower()):
                        unit_s = "g/10 min"

                model = page_indent_model.get(current_section, {"prop_x": None, "thr": None, "ready": False})
                prop_x = model.get("prop_x")
                thr = model.get("thr")
                ready = bool(model.get("ready"))

                def at_property_indent(x: Optional[float]) -> bool:
                    if x is None:
                        return False
                    if ready and thr is not None:
                        return float(x) <= float(thr)
                    if prop_x is not None and float(x) <= float(prop_x) + 4.0:
                        return True
                    return False

                # condition band between label and value
                band_cond = ""
                if current_section != "General":
                    band_cond = _extract_condition_band(
                        ws,
                        label_end=float(label_end_for_split),
                        value_x0=float(target_bounds["x0"]),
                        unit_x0=unit_x0_for_split,
                    )
                band_cond = _norm(band_cond)

                base_label, inline_cond = _split_property_label_with_inline_condition(label_clean)
                base_label = _norm(base_label)
                inline_cond = _norm(inline_cond)

                cond_for_new_prop = inline_cond
                if (not cond_for_new_prop) and band_cond and _looks_like_inline_condition(band_cond):
                    cond_for_new_prop = band_cond

                prop = current_property or (base_label or label_clean or label_s)
                cond = ""

                if current_property and base_label and base_label != current_property and val_s:
                    cond_like = _is_condition_like_label(base_label)
                    peerish = _looks_like_peer_property_label(base_label)

                    # NEW: promote peer-property-looking labels to NEW property even if indented
                    if peerish and not cond_like:
                        current_property = None
                        current_method_default = ""
                        current_property_set_by_header = False
                        current_property_condition_seen = 0

                    # If this row has a real band/inline condition, it's likely a new property (MFR/MVR fix)
                    if current_property and cond_for_new_prop and (not cond_like):
                        current_property = None
                        current_method_default = ""
                        current_property_set_by_header = False
                        current_property_condition_seen = 0

                    # Sticky-header reset (after at least one condition row)
                    if current_property and current_property_set_by_header and current_property_condition_seen >= 1 and peerish:
                        current_property = None
                        current_method_default = ""
                        current_property_set_by_header = False
                        current_property_condition_seen = 0

                    # Existing header-lifespan guard
                    if current_property and last_row_was_property_header and (not cond_like):
                        if (last_header_label_x is not None and row_label_x is not None and abs(float(row_label_x) - float(last_header_label_x)) <= 4.0) or at_property_indent(row_label_x):
                            current_property = None
                            current_method_default = ""
                            current_property_set_by_header = False
                            current_property_condition_seen = 0

                    # Existing indentation-based override
                    if current_property and (not cond_like) and at_property_indent(row_label_x):
                        current_property = None
                        current_method_default = ""
                        current_property_set_by_header = False
                        current_property_condition_seen = 0

                    if current_property:
                        prop = current_property
                        cond = base_label or band_cond
                        current_property_condition_seen += 1
                    else:
                        prop = base_label
                        cond = cond_for_new_prop
                        current_property = prop
                        if method_s:
                            current_method_default = method_s
                        current_property_set_by_header = False
                        current_property_condition_seen = 0

                elif not current_property and base_label and val_s and (not _is_condition_like_label(base_label)):
                    if at_property_indent(row_label_x) or prop_x is None:
                        current_property = base_label
                        if method_s:
                            current_method_default = method_s
                        prop = base_label
                        cond = cond_for_new_prop
                        current_property_set_by_header = False
                        current_property_condition_seen = 0

                last_row_was_property_header = False
                last_header_label_x = None

                if (not base_label) and current_property:
                    prop = current_property
                    cond = band_cond if _looks_like_inline_condition(band_cond) else ""

                if val_s and _is_measurement_row(val_s, unit_s, method_s, current_method_default):
                    out_lines.append(
                        f"SECTION={current_section} | PROPERTY={prop} | CONDITION={cond} | "
                        f"VALUE={val_s} | UNIT={unit_s} | TEST_METHOD={method_s}"
                    )
                    last_prop_idx = len(out_lines) - 1
                    continue

                if val_s and val_s not in DASHES:
                    field_name = (base_label or label_clean or label_s) or current_property
                    if not field_name:
                        continue
                    if STD_RE.search(val_s) and not _has_numeric(val_s.replace("ISO", "").replace("ASTM", "").replace("IEC", "").replace("DIN", "").replace("EN", "").replace("UL", "")):
                        continue
                    out_lines.append(f"SECTION={current_section} | FIELD={field_name} | VALUE={_strip_bullet(val_s)}")

            flush_general()

    finally:
        doc.close()

    out_lines = _postprocess_general_lines(out_lines)

    cleaned: List[str] = []
    seen = set()
    for ln in out_lines:
        ln = _norm(ln)
        if not ln or ln in seen:
            continue
        seen.add(ln)
        cleaned.append(ln)

    return "\n".join(cleaned).strip()


def iter_ul_pages(pdf_path: str, filename_hint: Optional[str] = None) -> Iterator[Dict[str, Any]]:
    p = Path(pdf_path)
    if not p.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    doc = fitz.open(pdf_path)
    try:
        yield {"event": "meta", "pages": len(doc), "mode": "ul_product_only"}

        text_once = extract_ul_product_only_text(pdf_path, filename_hint=filename_hint)

        for i in range(len(doc)):
            page_no = i + 1
            yield {"event": "page_start", "page": page_no}
            if page_no == 1:
                yield {"event": "page", "page": page_no, "text": text_once}
            else:
                yield {"event": "page", "page": page_no, "text": ""}

    finally:
        doc.close()
