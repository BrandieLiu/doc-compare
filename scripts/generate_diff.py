#!/usr/bin/env python3
"""
DocCompare v5 - Chapter-based DOCX diff comparison.
Usage: python generate_diff.py <base_docx> <compare_docx> [-o output.html]

Features:
- First-level outline only (Style 3/4/1) for chapter splitting
- Synonym normalization (投标人↔供应商, 投标↔响应, etc.)
- Chinese number support (一=1, 二=2, etc.)
- Per-section independent scroll sync
- Row locking via section-specific IDs
"""

import sys
import zipfile
import xml.etree.ElementTree as ET
import re
import os
import argparse
import difflib
from typing import List, Dict, Tuple, Optional

# ============================================================================
# CONFIGURATION
# ============================================================================

# First-level outline styles (used for chapter splitting)
LEVEL1_STYLE_IDS = {'3', '4', '1'}

# Second-level outline styles (detected but NOT used for splitting)
LEVEL2_STYLE_IDS = {'20', '21', '31', '32', '2'}

# Standard heading names
HEADING_STYLE_NAMES = {
    'heading1', 'heading2', 'heading3', 'heading4', 'heading5', 'heading6',
    'heading7', 'heading8', 'heading9', '标题1', '标题2', '标题3',
    '标题 1', '标题 2', '标题 3', 'title', 'caption',
}

# Synonym replacement for core title matching
# Key: variants, Value: canonical form
# Order matters - longer phrases first
SYNONYMS = [
    # Bidder vs Supplier (投标人 vs 供应商)
    ('投标人须知', '供应商须知'),
    ('投标文件格式', '响应文件格式'),
    ('投标邀请书', '采购邀请书'),
    ('投标人', '供应商'),
    ('投标方', '供应商'),
    # Tender vs Procurement (招标 vs 采购/响应)
    ('招标邀请书', '采购邀请书'),
    ('招标文件', '采购文件'),
    ('招标人', '采购人'),
    ('招标方', '采购方'),
    ('投标', '响应'),
    # Project
    ('项目', '采购'),
]

def normalize_title_for_match(title: str) -> str:
    """Normalize title for matching: remove chapter number + apply synonyms."""
    # Remove chapter number prefix
    title = re.sub(r'^第[一二三四五六七八九十百千\d]+[章节篇部分部]\s*', '', title)
    title = re.sub(r'^[0-9]+(\.[0-9]+)*[．.、)\s]+', '', title)
    title = re.sub(r'^[A-Z][．.、)\s]+', '', title)

    # Apply synonym replacement (in order, longer phrases first)
    for variant, canonical in SYNONYMS:
        if variant in title:
            title = title.replace(variant, canonical)

    # Normalize whitespace
    title = ' '.join(title.split())
    return title

# Chinese number to Arabic number mapping
CN_TO_NUM = {
    '一': '1', '二': '2', '三': '3', '四': '4', '五': '5',
    '六': '6', '七': '7', '八': '8', '九': '9', '十': '10',
    '百': '100', '千': '1000',
}

# ============================================================================
# DATA STRUCTURES
# ============================================================================

class Chapter:
    """Represents a document chapter/section."""
    def __init__(self, title: str, level: int, content: List[str]):
        self.title = title.strip() if title else ""
        self.level = level
        self.content = content
        self.raw_lines = []
        self.chapter_num = None  # Extracted chapter number for matching
        self.core_title = None    # Normalized core title for matching

    def __repr__(self):
        return f"Chapter(title={self.title!r}, level={self.level}, lines={len(self.content)})"


# ============================================================================
# CHAPTER MATCHING
# ============================================================================

def extract_chapter_number(title: str) -> Optional[str]:
    """Extract chapter number from title and normalize to Arabic number."""
    # Pattern 1: 第X章/节/篇/部分 (Chinese)
    m = re.match(r'^第([一二三四五六七八九十百千\d]+)[章节篇部分]', title)
    if m:
        num_str = m.group(1)
        # Convert Chinese numbers to Arabic
        result = ''
        for c in num_str:
            if c in CN_TO_NUM:
                result += CN_TO_NUM[c]
            else:
                result += c
        return result

    # Pattern 2: 1. 2.1 3.2.1 (numeric with dots)
    m = re.match(r'^([0-9]+(?:\.[0-9]+)*)[．.、\s]', title)
    if m:
        return m.group(1)

    # Pattern 3: A．B．C (letter sequence)
    m = re.match(r'^([A-Z]+)[．.、]', title)
    if m:
        return m.group(1)

    return None


def normalize_title_for_match(title: str) -> str:
    """Normalize title for matching: remove chapter number + apply synonyms."""
    # Remove chapter number prefix
    title = re.sub(r'^第[一二三四五六七八九十百千\d]+[章节篇部分部]\s*', '', title)
    title = re.sub(r'^[0-9]+(\.[0-9]+)*[．.、)\s]+', '', title)
    title = re.sub(r'^[A-Z][．.、)\s]+', '', title)

    # Apply synonym replacement (in order, longer phrases first)
    for variant, canonical in SYNONYMS:
        if variant in title:
            title = title.replace(variant, canonical)

    # Normalize whitespace
    title = ' '.join(title.split())
    return title


def compute_chapter_similarity(ch_a, ch_b) -> Tuple[float, bool]:
    """
    Compute similarity between two chapters.
    Returns (similarity_score, number_match).
    Chapter number match is a strong signal (like exact match).
    """
    if ch_a is None or ch_b is None:
        return 0.0, False

    # Extract and compare chapter numbers
    num_a = extract_chapter_number(ch_a.title)
    num_b = extract_chapter_number(ch_b.title)

    # If both have chapter numbers and they match (after normalization) -> high similarity
    if num_a and num_b:
        # Normalize numbers for comparison (e.g., "1" vs "01" vs "001")
        # For Chinese numbers like "二" vs "2", already normalized in extract_chapter_number
        if num_a == num_b:
            # Chapter numbers match exactly -> this is a strong signal
            # Compute core title similarity as secondary
            core_a = normalize_title_for_match(ch_a.title)
            core_b = normalize_title_for_match(ch_b.title)
            if core_a == core_b:
                return 1.0, True
            else:
                # Same chapter number, different core title
                core_sim = difflib.SequenceMatcher(None, core_a, core_b).ratio()
                # Weight chapter number match heavily
                return 0.6 + (core_sim * 0.4), True

    # No chapter number match, fall back to title similarity
    core_a = normalize_title_for_match(ch_a.title)
    core_b = normalize_title_for_match(ch_b.title)

    if not core_a or not core_b:
        return 0.0, False

    if core_a == core_b:
        return 1.0, False

    return difflib.SequenceMatcher(None, core_a, core_b).ratio(), False


# Keywords for cross-reference chapter matching
# These are key terms that indicate important chapters
CHAPTER_KEYWORDS = [
    '服务要求', '服务', '技术规范', '技术', '商务', '合同条款', '合同',
    '投标文件', '响应文件', '文件格式', '投标邀请', '采购邀请', '投标人',
    '供应商', '评标', '评审', '价格', '报价', '主要条款', '附录',
    '评分', '资质', '业绩', '项目', '实施', '开发', '培训', '运维',
    '验收', '交付', '维护', '售后', '人员', '团队', '进度', '计划',
]

# Patterns that indicate a section heading within content
# These are used to split large chapters into sub-chapters
CONTENT_HEADING_PATTERNS = [
    (r'^第[一二三四五六七八九十百千\d]+[章节篇部分]\\s*', 'chapter_num'),
    (r'^[一二三四五六七八九十百千\\d]+[、.．](?!.*[一二三四五六七八九十百千\\d]+[、.．])', 'section_num'),
    (r'^(?:第[一二三四五六七八九十百千\\d]+章)?\\s*([^\s不满]+要求)', 'keyword_heading'),
]

def extract_keywords_from_title(title: str) -> List[str]:
    """Extract meaningful keywords from chapter title."""
    # Remove chapter number prefix
    title = re.sub(r'^第[一二三四五六七八九十百千\d]+[章节篇部分部\s:：、。.]+', '', title)
    # Normalize synonyms
    for variant, canonical in SYNONYMS:
        if variant in title:
            title = title.replace(variant, canonical)
    # Split by common delimiters and filter
    keywords = []
    for kw in CHAPTER_KEYWORDS:
        if kw in title:
            keywords.append(kw)
    return keywords

def find_chapter_by_keywords(ch_a: Chapter, chapters_b: List[Chapter], 
                             used_b: set, threshold: float = 0.3) -> Tuple[int, float, bool]:
    """
    Find matching chapter in B using keyword matching from A.
    Returns (best_idx, similarity, keyword_matched).
    """
    keywords_a = extract_keywords_from_title(ch_a.title)
    if not keywords_a:
        return -1, 0.0, False
    
    best_idx = -1
    best_score = 0
    
    for i, ch_b in enumerate(chapters_b):
        if i in used_b:
            continue
        
        keywords_b = extract_keywords_from_title(ch_b.title)
        
        # Count keyword overlap
        common = set(keywords_a) & set(keywords_b)
        if common:
            score = len(common) / max(len(keywords_a), len(keywords_b))
            if score > best_score:
                best_score = score
                best_idx = i
    
    if best_idx >= 0 and best_score >= threshold:
        return best_idx, best_score, True
    return -1, 0.0, False

def find_chapter_by_content_keywords(ch_a: Chapter, chapters_b: List[Chapter],
                                    used_b: set, threshold: float = 0.2) -> Tuple[int, float]:
    """
    Find matching chapter in B by searching keywords in chapter content.
    Returns (best_idx, similarity).
    """
    keywords_a = extract_keywords_from_title(ch_a.title)
    if not keywords_a:
        return -1, 0.0
    
    best_idx = -1
    best_score = 0
    
    for i, ch_b in enumerate(chapters_b):
        if i in used_b:
            continue
        
        # Search for A's keywords in B's content
        content_text_b = ' '.join(ch_b.content[:100] if len(ch_b.content) > 100 else ch_b.content)
        
        # Count how many keywords from A appear in B's content
        matches = sum(1 for kw in keywords_a if kw in content_text_b)
        if matches > 0:
            score = matches / len(keywords_a)
            if score > best_score:
                best_score = score
                best_idx = i
    
    if best_idx >= 0 and best_score >= threshold:
        return best_idx, best_score
    return -1, 0.0


def find_chapter_by_reverse_content(ch_b: Chapter, chapters_a: List[Chapter],
                                    used_a: set, threshold: float = 0.15) -> Tuple[int, float]:
    """
    Find matching chapter in A by searching B's keywords in A's content.
    This is the reverse of find_chapter_by_content_keywords.
    Returns (best_idx, similarity).
    """
    keywords_b = extract_keywords_from_title(ch_b.title)
    if not keywords_b:
        return -1, 0.0
    
    best_idx = -1
    best_score = 0
    
    for i, ch_a in enumerate(chapters_a):
        if i in used_a:
            continue
        
        # Search for B's keywords in A's content
        content_text_a = ' '.join(ch_a.content[:100] if len(ch_a.content) > 100 else ch_a.content)
        
        # Count how many keywords from B appear in A's content
        matches = sum(1 for kw in keywords_b if kw in content_text_a)
        if matches > 0:
            score = matches / len(keywords_b)
            if score > best_score:
                best_score = score
                best_idx = i
    
    if best_idx >= 0 and best_score >= threshold:
        return best_idx, best_score
    return -1, 0.0


def match_chapters(chapters_a: List[Chapter], chapters_b: List[Chapter],
                   threshold: float = 0.5) -> List[Tuple[Optional[Chapter], Optional[Chapter], float, bool]]:
    """
    Match chapters between two documents using bidirectional cross-reference.
    """
    n_a = len(chapters_a)
    n_b = len(chapters_b)

    used_a = set()
    used_b = set()
    all_matches = []
    
    # ========== PASS 1: Standard title matching ==========
    for i, ch_a in enumerate(chapters_a):
        best_idx = -1
        best_sim = 0
        best_num_match = False

        for j, ch_b in enumerate(chapters_b):
            if j in used_b:
                continue
            sim, num_match = compute_chapter_similarity(ch_a, ch_b)
            if sim > best_sim:
                best_sim = sim
                best_idx = j
                best_num_match = num_match

        if best_idx >= 0 and best_sim >= threshold:
            used_a.add(i)
            used_b.add(best_idx)
            all_matches.append((ch_a, chapters_b[best_idx], best_sim, best_num_match))

    # ========== Build final results maintaining A order ==========
    results = []
    matched_b = set()
    
    for i, ch_a in enumerate(chapters_a):
        found = False
        for match in all_matches:
            if match[0] is ch_a and match[1] is not None:
                results.append((match[0], match[1], match[2], match[3]))
                matched_b.add(id(match[1]))
                found = True
                break
        if not found:
            results.append((ch_a, None, 0.0, False))
    
    # Add unmatched B chapters
    for j, ch_b in enumerate(chapters_b):
        already_added = False
        for r in results:
            if r[1] is ch_b:
                already_added = True
                break
        if not already_added:
            results.append((None, ch_b, 0.0, False))

    return results


# ============================================================================
# CHAPTER EXTRACTION
# ============================================================================

def is_first_level_heading(para, ns) -> Tuple[bool, str]:
    """Check if paragraph is a first-level heading."""
    style_elem = para.find(f'.//{{{ns}}}pStyle')
    if style_elem is None:
        return False, ""

    style_val = style_elem.get(f'{{{ns}}}val')
    if not style_val:
        return False, ""

    style_name = style_val.strip().lower()

    if style_name not in LEVEL1_STYLE_IDS:
        return False, ""

    text = ''.join(t.text or '' for t in para.iter(f'{{{ns}}}t')).strip()
    if text:
        return True, text

    return False, ""


def extract_chapters_from_docx(path: str) -> List[Chapter]:
    """Extract chapters from a DOCX file. Only first-level headings split chapters."""
    try:
        with zipfile.ZipFile(path) as z:
            with z.open('word/document.xml') as f:
                tree = ET.parse(f)
                root = tree.getroot()
    except Exception as e:
        print(f"Error opening {path}: {e}", file=sys.stderr)
        return []

    ns = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
    chapters = []
    current_chapter = None
    current_lines = []
    raw_lines = []

    for para in root.iter(f'{{{ns}}}p'):
        para_text = ''.join(t.text or '' for t in para.iter(f'{{{ns}}}t'))

        is_l1, heading_text = is_first_level_heading(para, ns)

        if is_l1 and heading_text:
            if current_chapter is not None or current_lines:
                if current_chapter is None:
                    current_chapter = Chapter("文档开头", 0, [])
                current_chapter.content = [l for l in current_lines if l.strip()]
                current_chapter.raw_lines = raw_lines.copy()
                chapters.append(current_chapter)

            current_chapter = Chapter(heading_text, 1, [])
            current_lines = []
            raw_lines = []
        else:
            current_lines.append(para_text)
            raw_lines.append(para_text)

    if current_chapter is not None or current_lines:
        if current_chapter is None:
            current_chapter = Chapter("文档开头", 0, [])
        current_chapter.content = [l for l in current_lines if l.strip()]
        current_chapter.raw_lines = raw_lines.copy()
        chapters.append(current_chapter)

    return chapters


def split_chapters_by_pattern(chapters: List[Chapter]) -> List[Chapter]:
    """
    Split chapters if they contain '第X章' patterns at content boundaries.
    This handles cases where the document uses None-style headings for major sections.
    Only split when the pattern appears at the START of content (not as a reference).
    """
    import re
    
    # Pattern to detect chapter headings within content
    CHAPTER_PATTERN = re.compile(r'^第([一二三四五六七八九十百千\d]+)章\s*')
    
    result = []
    
    for ch in chapters:
        if len(ch.content) < 30:
            # Small chapter, no need to split
            result.append(ch)
            continue
        
        # Search for chapter patterns at the START of content lines
        # (not in the middle of a sentence, which would indicate a reference)
        split_points = []
        for i, line in enumerate(ch.content):
            line_stripped = line.strip()
            # Only match if it looks like a standalone heading (starts with 第X章)
            # AND is followed by substantial content (not another immediate heading)
            if CHAPTER_PATTERN.match(line_stripped):
                # Check if next line exists and is NOT another chapter heading
                if i+1 < len(ch.content):
                    next_line = ch.content[i+1].strip()
                    if next_line and not CHAPTER_PATTERN.match(next_line):
                        split_points.append(i)
        
        if len(split_points) < 1:
            result.append(ch)
            continue
        
        # Split the chapter at detected points
        split_points = [0] + split_points
        for k in range(len(split_points)):
            start = split_points[k]
            end = split_points[k+1] if k+1 < len(split_points) else len(ch.content)
            
            sub_content = ch.content[start:end]
            if not sub_content or len(sub_content) < 5:
                continue
            
            # Use the first line as the chapter title
            first_line = sub_content[0].strip()
            new_ch = Chapter(first_line, 1, sub_content)
            new_ch.raw_lines = ch.raw_lines[start:end] if start < len(ch.raw_lines) else sub_content
            result.append(new_ch)
    
    return result


# ============================================================================
# DIFF COMPUTATION
# ============================================================================

def strip_empty_lines(lines: List[str]) -> List[str]:
    """Remove empty lines and lines with only whitespace."""
    return [line for line in lines if line.strip()]


def compute_diff(lines_a: List[str], lines_b: List[str]) -> List[Dict]:
    """Compute line-by-line diff between two lists of strings."""
    clean_a = strip_empty_lines(lines_a)
    clean_b = strip_empty_lines(lines_b)

    m = difflib.SequenceMatcher(None, clean_a, clean_b)
    rows = []
    seq_id = 0

    for tag, i1, i2, j1, j2 in m.get_opcodes():
        if tag == 'equal':
            len_a = len(clean_a)
            len_b = len(clean_b)
            for k in range(i1, i2):
                seq_id += 1
                rows.append({
                    'seq': seq_id,
                    'type': 'equal',
                    'left': clean_a[k] if k < len_a else '',
                    'right': clean_b[k] if k < len_b else '',
                    'left_class': 'equal',
                    'right_class': 'equal',
                })
        elif tag == 'delete':
            for k in range(i1, i2):
                seq_id += 1
                rows.append({
                    'seq': seq_id,
                    'type': 'delete',
                    'left': clean_a[k],
                    'right': '',
                    'left_class': 'del',
                    'right_class': 'ph',
                })
        elif tag == 'insert':
            for k in range(j1, j2):
                seq_id += 1
                rows.append({
                    'seq': seq_id,
                    'type': 'insert',
                    'left': '',
                    'right': clean_b[k],
                    'left_class': 'ph',
                    'right_class': 'add',
                })
        elif tag == 'replace':
            # Handle replace block: pair deleted lines with inserted lines using edit distance
            deleted_lines = [clean_a[k] if k < len(clean_a) else '' for k in range(i1, i2)]
            inserted_lines = [clean_b[k] if k < len(clean_b) else '' for k in range(j1, j2)]
            
            # Find best pairs using edit distance
            pairs = find_best_match_pairs(deleted_lines, inserted_lines)
            
            # Generate rows for each pair
            for del_line, ins_line in pairs:
                seq_id += 1
                if del_line is not None and ins_line is not None:
                    # Both lines exist - show side by side with char diff
                    char_diff = compute_char_diff(del_line, ins_line)
                    rows.append({
                        'seq': seq_id,
                        'type': 'replace',
                        'left': del_line,
                        'right': ins_line,
                        'left_class': 'mod',
                        'right_class': 'mod',
                        'char_diff': char_diff,
                    })
                elif del_line is not None:
                    # Only deleted (no matching insert)
                    rows.append({
                        'seq': seq_id,
                        'type': 'replace_del',
                        'left': del_line,
                        'right': '',
                        'left_class': 'del',
                        'right_class': 'ph',
                    })
                elif ins_line is not None:
                    # Only inserted (no matching delete)
                    rows.append({
                        'seq': seq_id,
                        'type': 'replace_add',
                        'left': '',
                        'right': ins_line,
                        'left_class': 'ph',
                        'right_class': 'mod',
                    })

    return rows


def edit_distance(s1: str, s2: str) -> int:
    """Compute the Levenshtein edit distance between two strings."""
    if len(s1) < len(s2):
        return edit_distance(s2, s1)
    if len(s2) == 0:
        return len(s1)
    
    previous_row = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        current_row = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = previous_row[j + 1] + 1
            deletions = current_row[j] + 1
            substitutions = previous_row[j] + (c1 != c2)
            current_row.append(min(insertions, deletions, substitutions))
        previous_row = current_row
    
    return previous_row[-1]


def similarity(s1: str, s2: str) -> float:
    """Compute similarity score between two strings (0 to 1, higher is more similar)."""
    if not s1 and not s2:
        return 1.0
    if not s1 or not s2:
        return 0.0
    max_len = max(len(s1), len(s2))
    dist = edit_distance(s1, s2)
    return 1.0 - (dist / max_len)


def find_best_match_pairs(deleted_lines: List[str], inserted_lines: List[str]) -> List[Tuple[Optional[str], Optional[str]]]:
    """
    Pair deleted lines with inserted lines to minimize edit distance.
    Returns list of (deleted_line, inserted_line) tuples.
    Lines that can't be paired have None in that position.
    """
    n_del = len(deleted_lines)
    n_ins = len(inserted_lines)
    
    if n_del == 0:
        return [(None, ins) for ins in inserted_lines]
    if n_ins == 0:
        return [(del_, None) for del_ in deleted_lines]
    
    # Build similarity matrix
    sim_matrix = [[0.0] * n_ins for _ in range(n_del)]
    for i, del_ in enumerate(deleted_lines):
        for j, ins in enumerate(inserted_lines):
            sim_matrix[i][j] = similarity(del_, ins)
    
    # Use greedy matching: for each deleted line, find best matching inserted line
    # that hasn't been used yet, but prefer to match in order when similarity is close
    pairs = []
    used_ins = set()
    
    for i, del_ in enumerate(deleted_lines):
        best_j = -1
        best_sim = 0.3  # Minimum similarity threshold (30%)
        
        # Prefer matches near the same relative position
        expected_j = int(i * n_ins / n_del) if n_del > 0 else 0
        
        # Search in order: expected position first, then expand outward
        max_offset = max(n_del, n_ins)
        for offset in range(max_offset):
            for sign in [1, -1] if offset > 0 else [0]:
                j = expected_j + sign * offset
                if 0 <= j < n_ins and j not in used_ins:
                    if sim_matrix[i][j] > best_sim:
                        best_sim = sim_matrix[i][j]
                        best_j = j
                        if best_sim > 0.8:  # Good enough match, stop searching
                            break
            if best_j >= 0 and best_sim > 0.8:
                break
        
        if best_j >= 0:
            used_ins.add(best_j)
            pairs.append((del_, inserted_lines[best_j]))
        else:
            pairs.append((del_, None))
    
    # Add remaining inserted lines that weren't matched
    for j, ins in enumerate(inserted_lines):
        if j not in used_ins:
            pairs.append((None, ins))
    
    return pairs


def compute_char_diff(old_str: str, new_str: str) -> Dict[str, List[Tuple[int, int]]]:
    """
    Compute character-level differences between two strings.
    Returns dict with 'left' and 'right' lists of (start, end) tuples for differing positions.
    """
    if not old_str and not new_str:
        return {'left': [], 'right': []}
    if not old_str:
        return {'left': [], 'right': [(0, len(new_str))]}
    if not new_str:
        return {'left': [(0, len(old_str))], 'right': []}
    
    m = difflib.SequenceMatcher(None, old_str, new_str)
    left_ranges = []
    right_ranges = []
    
    for tag, i1, i2, j1, j2 in m.get_opcodes():
        if tag == 'equal':
            continue
        elif tag == 'replace':
            left_ranges.append((i1, i2))
            right_ranges.append((j1, j2))
        elif tag == 'delete':
            left_ranges.append((i1, i2))
        elif tag == 'insert':
            right_ranges.append((j1, j2))
    
    return {'left': left_ranges, 'right': right_ranges}


def apply_char_diff_highlight(text: str, ranges: List[Tuple[int, int]], cls: str) -> str:
    """Apply character-level highlighting to text based on ranges."""
    if not ranges:
        return escape_html(text)
    
    # Sort ranges by start position
    ranges = sorted(ranges, key=lambda x: x[0])
    result = []
    last_end = 0
    
    for start, end in ranges:
        if start > last_end:
            result.append(escape_html(text[last_end:start]))
        result.append(f'<span class="{cls}">{escape_html(text[start:end])}</span>')
        last_end = end
    
    if last_end < len(text):
        result.append(escape_html(text[last_end:]))
    
    return ''.join(result) if result else escape_html(text)


# ============================================================================
# HTML GENERATION
# ============================================================================

def escape_html(s: str) -> str:
    """Escape HTML special characters."""
    if s is None:
        return ''
    return (s
            .replace('&', '&amp;')
            .replace('<', '&lt;')
            .replace('>', '&gt;')
            .replace('"', '&quot;')
            .replace("'", '&#39;'))


def generate_diff_row_html(row: Dict, pane: str, sec_idx: int) -> str:
    """Generate HTML for a single diff row with section-isolated targeting."""
    seq = row['seq']
    row_id = f"sec-{sec_idx}-row-{seq}"  # Unique within section

    if pane == 'left':
        text = row.get('left', '') or ''
        cls = row.get('left_class', 'equal')
        if row.get('type') == 'replace' and 'char_diff' in row:
            # Apply character-level highlighting
            content = apply_char_diff_highlight(text, row['char_diff'].get('left', []), 'diff-highlight')
        else:
            content = escape_html(text)
        if content:
            content = f'<span class="ln">{seq}</span>{content}'
        else:
            content = '<span class="ln"></span>'
    else:
        text = row.get('right', '') or ''
        cls = row.get('right_class', 'equal')
        if row.get('type') == 'replace' and 'char_diff' in row:
            # Apply character-level highlighting
            content = apply_char_diff_highlight(text, row['char_diff'].get('right', []), 'diff-highlight')
        else:
            content = escape_html(text)
        if content:
            prefix = '➕ ' if row.get('type') == 'insert' else ''
            content = f'<span class="ln">{seq}</span>{prefix}{content}'
        else:
            content = '<span class="ln"></span>'

    return f'<div class="r" id="{row_id}" data-seq="{seq}"><div class="c {cls}">{content}</div></div>'


def generate_section_html(section_idx: int, match_a, match_b,
                         rows: List[Dict], base_name: str, compare_name: str,
                         sim_score: float, num_match: bool) -> str:
    """Generate HTML for a single chapter comparison block with independent scroll sync."""

    # Count stats
    stats = {'add': 0, 'del': 0, 'mod': 0, 'equal': 0}
    for row in rows:
        if row['type'] == 'equal':
            stats['equal'] += 1
        elif row['type'] in ('delete', 'replace_del'):
            stats['del'] += 1
        elif row['type'] in ('insert', 'replace_add'):
            stats['add'] += 1

    # Section title with match indicator
    if match_a and match_b:
        title_a = match_a.title
        title_b = match_b.title
        num_badge = '<span class="num-match-badge">✓序号匹配</span>' if num_match else ''
        sim_badge = f'<span class="sim-badge">{sim_score:.0%}</span>' if sim_score < 1.0 else ''
        sec_title = f'<span class="sec-title-a">{escape_html(title_a)}</span> ⟷ <span class="sec-title-b">{escape_html(title_b)}</span> {num_badge}{sim_badge}'
    elif match_a:
        sec_title = f'<span class="sec-title-a">{escape_html(match_a.title)}</span> <span class="sec-missing">（仅在基础文档）</span>'
    else:
        sec_title = f'<span class="sec-missing">（仅在对比文档）</span> <span class="sec-title-b">{escape_html(match_b.title)}</span>'

    # Generate rows HTML with section-specific IDs
    left_rows = []
    right_rows = []
    for row in rows:
        left_rows.append(generate_diff_row_html(row, 'left', section_idx))
        right_rows.append(generate_diff_row_html(row, 'right', section_idx))

    left_html = '\n'.join(left_rows)
    right_html = '\n'.join(right_rows)

    stats_html = f'''<div class="sec-stats">
        <span class="stat-add">+{stats['add']}</span>
        <span class="stat-del">-{stats['del']}</span>
        <span class="stat-eq">={stats['equal']}</span>
    </div>'''

    # Each section has independent scroll sync using section-isolated IDs
    sync_script = f'''
    (function() {{
        var ls = document.getElementById("ls-{section_idx}");
        var rs = document.getElementById("rs-{section_idx}");
        if (!ls || !rs) return;

        // Synchronized scrolling within this section only
        var syn = document.getElementById("syn-{section_idx}");
        var sy = false;

        function syncScroll(source, target) {{
            if (sy) return;
            sy = true;
            target.scrollTop = source.scrollTop;
            if (syn) {{
                syn.style.opacity = "1";
                setTimeout(function() {{ syn.style.opacity = "0"; sy = false; }}, 50);
            }} else {{
                sy = false;
            }}
        }}

        ls.addEventListener("scroll", function() {{ syncScroll(ls, rs); }}, {{ passive: true }});
        rs.addEventListener("scroll", function() {{ syncScroll(rs, ls); }}, {{ passive: true }});

        // Click-to-jump: only within this section using section-specific selectors
        var sectionEl = document.getElementById("sec-{section_idx}");
        if (!sectionEl) return;

        sectionEl.querySelectorAll(".r").forEach(function(row) {{
            row.addEventListener("click", function(e) {{
                // Remove sel class only within this section
                sectionEl.querySelectorAll(".r.sel").forEach(function(e) {{ e.classList.remove("sel"); }});

                // Add sel class to clicked row and its counterpart in same section
                this.classList.add("sel");
                var seq = this.getAttribute("data-seq");
                var targetRow = sectionEl.querySelector(".r[data-seq='" + seq + "']");
                if (targetRow && targetRow !== this) {{
                    targetRow.classList.add("sel");
                }}

                // Scroll target row into view within its container
                if (targetRow) {{
                    targetRow.scrollIntoView({{ behavior: "smooth", block: "center" }});
                }}

                // Also scroll clicked row if different from target
                if (targetRow !== this) {{
                    this.scrollIntoView({{ behavior: "smooth", block: "center" }});
                }}
            }});
        }});
    }})();
    '''

    return f'''
    <div class="section" id="sec-{section_idx}">
        <div class="sec-header" onclick="toggleSection({section_idx})">
            <div class="sec-title">{sec_title}</div>
            {stats_html}
            <div class="sec-toggle">▼</div>
        </div>
        <div class="diff-block" id="block-{section_idx}">
            <div class="diff-row-container">
                <div class="diff-pane left">
                    <div class="pane-title" title="{escape_html(base_name)}">📄 {escape_html(base_name)}</div>
                    <div class="scroll" id="ls-{section_idx}">
                        {left_html}
                    </div>
                </div>
                <div class="diff-pane right">
                    <div class="pane-title" title="{escape_html(compare_name)}">📄 {escape_html(compare_name)}</div>
                    <div class="scroll" id="rs-{section_idx}">
                        {right_html}
                    </div>
                </div>
            </div>
            <div class="syn" id="syn-{section_idx}">同步</div>
        </div>
        <script>{sync_script}</script>
    </div>'''


def generate_toc_html(matches) -> str:
    """Generate table of contents navigation."""
    toc_items = []
    for i, (ch_a, ch_b, sim, num_match) in enumerate(matches):
        if ch_a:
            title = ch_a.title
        elif ch_b:
            title = ch_b.title
        else:
            title = "(empty)"

        match_indicator = '✓' if num_match else ('~' if sim > 0.3 else '')
        toc_items.append(
            f'<button class="toc-btn" onclick="showSection({i})">'
            f'第{i+1}章：{escape_html(title)} {match_indicator}</button>'
        )

    return '\n'.join(toc_items)


def generate_final_html(matches, base_name: str, compare_name: str,
                       base_path: str, compare_path: str) -> str:
    """Generate the complete HTML diff report."""

    # Generate sections
    sections_html = []
    for i, (ch_a, ch_b, sim, num_match) in enumerate(matches):
        if ch_a is None and ch_b is None:
            continue

        lines_a = ch_a.content if ch_a else []
        lines_b = ch_b.content if ch_b else []
        rows = compute_diff(lines_a, lines_b)

        section_html = generate_section_html(i, ch_a, ch_b, rows, base_name, compare_name, sim, num_match)
        sections_html.append(section_html)

    sections_html_str = '\n'.join(sections_html)
    toc_html = generate_toc_html(matches)

    # Stats summary
    total_stats = {'add': 0, 'del': 0, 'equal': 0}
    for i, (ch_a, ch_b, _, _) in enumerate(matches):
        lines_a = ch_a.content if ch_a else []
        lines_b = ch_b.content if ch_b else []
        rows = compute_diff(lines_a, lines_b)
        for row in rows:
            if row['type'] == 'equal':
                total_stats['equal'] += 1
            elif row['type'] in ('delete', 'replace_del'):
                total_stats['del'] += 1
            elif row['type'] in ('insert', 'replace_add'):
                total_stats['add'] += 1

    return f'''<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>📄 文档对比：{escape_html(base_name)} ⟷ {escape_html(compare_name)}</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{height:100%;overflow:hidden;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
body{{display:flex;flex-direction:column;background:#1e1e1e;color:#d4d4d4}}

/* Header */
.hdr{{background:#2d2d30;padding:12px 20px;border-bottom:1px solid #3e3e42;flex-shrink:0;display:flex;justify-content:space-between;align-items:center}}
.hdr-left{{display:flex;align-items:center;gap:20px}}
h1{{color:#fff;font-size:16px;font-weight:500}}
.legend{{display:flex;gap:15px;font-size:12px}}
.legend-item{{display:flex;align-items:center;gap:5px}}
.dot{{width:10px;height:10px;border-radius:2px}}
.d-add{{background:#4ec9b0}}.d-del{{background:#f14c4c}}.d-mod{{background:#cca700}}.d-eq{{background:#6a6a6a}}
.stats-summary{{font-size:12px;color:#9d9d9d}}
.stats-summary span{{margin-left:10px}}

/* TOC Navigation */
.toc-bar{{background:#252526;padding:8px 20px;border-bottom:1px solid #3e3e42;display:flex;gap:8px;flex-wrap:wrap;flex-shrink:0;overflow-y:auto;max-height:80px}}
.toc-btn{{background:#3c3c3c;border:1px solid #4c4c4c;color:#d4d4d4;padding:4px 12px;border-radius:4px;font-size:11px;cursor:pointer;white-space:nowrap}}
.toc-btn:hover{{background:#4c4c4c}}

/* Main content */
.main{{flex:1;overflow-y:auto;padding:20px}}

/* Section */
.section{{margin-bottom:24px;border:1px solid #3e3e42;border-radius:8px;overflow:hidden;background:#252526}}
.sec-header{{background:#2d2d30;padding:10px 15px;display:flex;justify-content:space-between;align-items:center;cursor:pointer;user-select:none}}
.sec-header:hover{{background:#333}}
.sec-title{{font-size:13px;color:#fff;flex:1}}
.sec-title-a{{color:#9fcafe}}
.sec-title-b{{color:#c6e670}}
.sec-missing{{color:#f14c4c;font-size:12px}}
.sim-badge{{background:#3a5a3a;color:#7f7;padding:2px 6px;border-radius:3px;margin-left:8px;font-size:10px}}
.num-match-badge{{background:#2d5a2d;color:#7f7;padding:2px 6px;border-radius:3px;margin-left:8px;font-size:10px}}
.sec-stats{{display:flex;gap:8px;font-size:11px}}
.stat-add{{color:#4ec9b0}}.stat-del{{color:#f14c4c}}.stat-eq{{color:#888}}
.sec-toggle{{color:#666;font-size:10px;margin-left:10px}}

/* Diff block */
.diff-block{{display:none;padding:12px;background:#1e1e1e;position:relative}}
.diff-block.open{{display:block}}
.diff-row-container{{display:flex;gap:0;border:1px solid #3e3e42;border-radius:6px;overflow:hidden}}

/* Diff panes */
.diff-pane{{flex:1;display:flex;flex-direction:column;max-height:450px;overflow:hidden}}
.diff-pane.left{{border-right:1px solid #3e3e42}}
.pane-title{{background:#2d2d30;padding:8px 12px;font-size:11px;font-weight:500;color:#ccc;border-bottom:1px solid #3e3e42;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex-shrink:0}}
.scroll{{flex:1;overflow-y:auto;overflow-x:hidden}}

/* Diff rows */
.r{{display:flex;cursor:pointer;border-bottom:1px solid #2d2d2d;min-height:24px}}
.r:hover{{background:rgba(255,255,255,0.04)}}
.r.sel{{background:rgba(78,201,176,0.18)!important;outline:2px solid #4ec9b0;outline-offset:-2px}}
.c{{flex:1;padding:3px 10px;font-size:12px;line-height:1.5;white-space:pre-wrap;word-break:break-all;display:flex;align-items:flex-start}}
.ln{{color:#5a5a5a;min-width:24px;margin-right:8px;text-align:right;font-size:10px;flex-shrink:0;user-select:none}}

/* Diff colors */
.equal{{color:#9d9d9d}}
.add{{color:#4ec9b0;background:rgba(78,201,176,0.1)}}
.del{{color:#f14c4c;background:rgba(241,76,76,0.1)}}
.mod{{color:#cca700;background:rgba(204,167,0,0.1)}}
.ph{{background:rgba(255,255,255,0.02)}}

/* Character-level diff highlighting */
.diff-highlight{{background:rgba(255,180,0,0.4);color:#fff;border-radius:2px;padding:0 1px}}

/* Sync indicator */
.syn{{position:absolute;bottom:10px;right:10px;background:rgba(78,201,176,0.9);color:#000;padding:6px 10px;border-radius:4px;font-size:11px;opacity:0;transition:opacity 0.2s;pointer-events:none}}

/* Scrollbar */
::-webkit-scrollbar{{width:8px;height:8px}}
::-webkit-scrollbar-track{{background:#1e1e1e}}
::-webkit-scrollbar-thumb{{background:#4a4a4a;border-radius:4px}}
::-webkit-scrollbar-thumb:hover{{background:#5a5a5a}}
</style>
</head>
<body>

<div class="hdr">
    <div class="hdr-left">
        <h1>📄 文档对比</h1>
        <div class="legend">
            <legend-item><div class="dot d-add"></div>新增</legend-item>
            <legend-item><div class="dot d-del"></div>删除</legend-item>
            <legend-item><div class="dot d-mod"></div>修改</legend-item>
            <legend-item><div class="dot d-eq"></div>相同</legend-item>
        </div>
    </div>
    <div class="stats-summary">
        文档A：<b>{escape_html(base_name)}</b>
        &nbsp;⟷&nbsp;
        文档B：<b>{escape_html(compare_name)}</b>
        &nbsp;|&nbsp;
        共 {len(matches)} 章
        <span class="stat-add">+{total_stats['add']}</span>
        <span class="stat-del">-{total_stats['del']}</span>
    </div>
</div>

<div class="toc-bar">
    {toc_html}
</div>

<div class="main" id="main">
    {sections_html_str}
</div>

<script>
function toggleSection(idx) {{
    var block = document.getElementById('block-' + idx);
    if (block) {{
        block.classList.toggle('open');
    }}
}}

function showSection(idx) {{
    var sec = document.getElementById('sec-' + idx);
    if (sec) {{
        var block = document.getElementById('block-' + idx);
        if (block && !block.classList.contains('open')) {{
            block.classList.add('open');
        }}
        sec.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
    }}
}}

window.addEventListener('DOMContentLoaded', function() {{
    var firstBlock = document.getElementById('block-0');
    if (firstBlock) firstBlock.classList.add('open');
}});
</script>
</body>
</html>'''


# ============================================================================
# MAIN
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description='Compare two DOCX files chapter by chapter and generate HTML diff',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('base_docx', help='Base DOCX file (reference document)')
    parser.add_argument('compare_docx', help='Compare DOCX file')
    parser.add_argument('-o', '--output', help='Output HTML file (default: stdout)')
    parser.add_argument('--base-name', default=None,
                        help='Base document display name (default: filename)')
    parser.add_argument('--compare-name', default=None,
                        help='Compare document display name (default: filename)')
    parser.add_argument('--threshold', type=float, default=0.5,
                        help='Chapter similarity threshold 0.0-1.0 (default: 0.5)')

    args = parser.parse_args()

    if not os.path.exists(args.base_docx):
        print(f"Error: Base file not found: {args.base_docx}", file=sys.stderr)
        sys.exit(1)
    if not os.path.exists(args.compare_docx):
        print(f"Error: Compare file not found: {args.compare_docx}", file=sys.stderr)
        sys.exit(1)

    base_name = args.base_name or os.path.splitext(os.path.basename(args.base_docx))[0]
    compare_name = args.compare_name or os.path.splitext(os.path.basename(args.compare_docx))[0]

    print(f"Extracting chapters from: {args.base_docx}", file=sys.stderr)
    chapters_a = extract_chapters_from_docx(args.base_docx)
    print(f"  Found {len(chapters_a)} chapters", file=sys.stderr)

    print(f"Extracting chapters from: {args.compare_docx}", file=sys.stderr)
    chapters_b = extract_chapters_from_docx(args.compare_docx)
    print(f"  Found {len(chapters_b)} chapters", file=sys.stderr)

    if not chapters_a and not chapters_b:
        print("Warning: No content extracted from either document", file=sys.stderr)

    matches = match_chapters(chapters_a, chapters_b, threshold=args.threshold)
    print(f"Matched {len(matches)} chapter pairs/singles", file=sys.stderr)

    # Print matching details for debugging
    for i, (ch_a, ch_b, sim, num_match) in enumerate(matches):
        if ch_a and ch_b:
            print(f"  [{i}] {ch_a.title} ⟷ {ch_b.title} (sim={sim:.0%}, num_match={num_match})", file=sys.stderr)
        elif ch_a:
            print(f"  [{i}] {ch_a.title} (only in A)", file=sys.stderr)
        elif ch_b:
            print(f"  [{i}] {ch_b.title} (only in B)", file=sys.stderr)

    html = generate_final_html(matches, base_name, compare_name,
                               args.base_docx, args.compare_docx)

    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(html)
        print(f"Generated: {args.output}")
    else:
        print(html)


if __name__ == '__main__':
    main()
