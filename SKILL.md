---
name: doc-compare
description: Compare two DOCX files chapter by chapter and generate an interactive HTML diff viewer. Triggers on: "compare documents", "diff two files", "对比两个文档", "生成文档对比", "document comparison", "文件对比工具", "文档章节对比"
---

# DocCompare Skill v6

Compare two DOCX files **chapter by chapter** (first-level outline only) and generate an interactive HTML diff viewer with independent section scrolling and precise row locking.

## Version History

| Version | Key Features |
|---------|-------------|
| v2 | Initial chapter-based diff, all headings, global scroll sync |
| v3 | First-level outline only, per-section scroll sync |
| v4 | Synonym normalization, Chinese number support, row locking fix |
| v5 | Stable release - matches v4 feature set with polished documentation |
| **v6** | **Replace rows now show side-by-side with character-level highlighting** - Uses edit distance (Levenshtein) to pair similar lines in replace blocks, then highlights differing characters on the same row. This eliminates the previous issue where replace operations showed as two separate rows. |

## Core Features

| Feature | Description |
|---------|-------------|
| **Chapter Splitting** | First-level outline only (Style 3/4/1 in Chinese docs) |
| **Smart Matching** | Chapter number + synonym normalization + fuzzy similarity |
| **Row Locking** | Click stays within same section using `sec-{idx}-row-{seq}` IDs |
| **Per-section Sync** | Each chapter has independent synchronized scrolling |
| **Side-by-side Replace** | Modified lines show on same row with character-level highlighting |
| **Diff Statistics** | Per-chapter: +X added, -X deleted, =X unchanged |
| **Color Coding** | 🟢新增 🔴删除 🟡修改 ⬛相同 |
| **Chapter TOC** | Navigation bar for quick section jumping |

## Quick Start

```bash
python3 scripts/generate_diff.py <base_docx> <compare_docx> -o output.html
```

## Usage

```bash
# Basic comparison
python3 scripts/generate_diff.py document1.docx document2.docx -o diff.html

# Custom names
python3 scripts/generate_diff.py base.docx compare.docx \
    --base-name "招标文件（终版）" \
    --compare-name "预算编制系统项目" \
    -o diff.html

# With similarity threshold (0.0-1.0)
python3 scripts/generate_diff.py doc_a.docx doc_b.docx \
    --threshold 0.5 \
    -o diff.html
```

## Output

Generates a single HTML file with:
- **Chapter-based layout**: Documents split into chapters by headings
- **Section-by-section comparison**: Matching chapters shown in paired blocks
- **Side-by-side diff panes**: Left (base) and Right (compare) with file name as title
- **Synchronized scrolling**: Scroll either pane, both scroll together
- **Click-to-jump navigation**: Click a row to highlight and scroll both panes
- **Color coding**: 🟢add 🟢new | 🔴delete | 🟡modify | ⬛same
- **Line numbers**: Each row has a sequence number for reference
- **Chapter navigation**: Quick jump to any section
- **Diff statistics**: Per-chapter change summary (add/delete/modify count)

## Features

| Feature | Description |
|---------|-------------|
| Chapter extraction | Auto-detect headings (Heading1-9, 标题1-3, numbered chapters) |
| Smart matching | Match chapters by exact title or similarity (fuzzy match) |
| Empty line filtering | Remove blank lines and pure whitespace lines before diff |
| Section blocks | Each matched chapter pair = one independent diff block |
| Synchronized scroll | Scroll either pane, both scroll together |
| Click-to-jump | Click a row, both panes scroll to corresponding position |
| Side-by-side replace | Modified lines shown on same row with diff-highlighted characters |
| Color coding | Green=add, Red=delete, Yellow=modify, Gray=same |
| Chapter TOC | Navigation bar for quick section switching |
| Diff stats | Per-section summary: X added, X deleted, X modified |

## How It Works

1. **Extract chapters**: Parse both DOCX files, identify headings, split into chapters
2. **Match chapters**: Compare chapter titles (exact match + fuzzy similarity)
3. **Compute diff**: For each matched pair, strip empty lines, run SequenceMatcher
4. **Smart replace pairing**: For replace operations, use edit distance (Levenshtein) to pair deleted lines with inserted lines, then compute character-level diff for highlighting
5. **Generate HTML**: Build section-by-section layout with paired diff panes
6. **Add interactivity**: Synchronized scrolling, click navigation, TOC

## Chapter Detection Rules

A paragraph is considered a **heading** if it matches any of:

1. **Style name**: `Heading1` ~ `Heading9`, `标题 1` ~ `标题 3`, `title`, `caption`
2. **Font weight**: Bold + font size ≥ 14pt (larger than body text)
3. **Regex patterns**:
   - `^第[一二三四五六七八九十\d]+[章节篇部分]`
   - `^[0-9]+[．.、][\u4e00-\u9fa5]`
   - `^[0-9]+\.[0-9]+` (e.g., "1.2", "3.1.5")
   - `^[A-Z][．.、][\u4e00-\u9fa5]` (e.g., "A．概述")

## Similarity Matching

- **Exact match**: Chapter titles are identical (after whitespace normalization)
- **Fuzzy match**: Similarity score ≥ threshold (default: 0.6)
  - Remove common prefixes (chapter numbers like "第1章", "1.1", "1.")
  - Compare core text using SequenceMatcher
  - Score = normalized similarity ratio

## Example Triggers

- "Compare these two documents"
- "Generate a diff report for these files"
- "对比两个Word文档"
- "制作文档对比HTML"
- "Show me the differences between these files"
- "章节对比"
- "按章节对比两个文档"

## File Structure

```
doc-compare/
├── SKILL.md              # This file
├── scripts/
│   └── generate_diff.py  # Main diff generator
└── assets/
    └── (reserved for future use)
```

## Technical Notes

- Pure Python stdlib (no external dependencies)
- Handles .docx (ZIP + XML) format via `zipfile` and `xml.etree.ElementTree`
- Output is a self-contained single HTML file
- Memory efficient: processes large documents in streaming fashion
