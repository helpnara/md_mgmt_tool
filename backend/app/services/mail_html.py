"""메일 HTML 본문 → 마크다운 (TODO 509).

글자만 뽑던 것(`html_to_text`)을 대신한다 — 표는 마크다운 표로, 본문 속 그림(`cid:`)은 그 자리에,
굵게 · 목록 · 링크 · 제목은 마크다운으로. 배치용 표(칸 하나짜리 · 표 속에 표)는 풀어서 글로.

안전: 스크립트 · 스타일 · 머리는 버린다. 바깥 그림(`http…`)은 넣지 않는다(불러오면 사내 밖으로 접속 · 열람 추적).
링크는 http · https · mailto 만. 결과는 마크다운 글자뿐이라 화면(`html: false`)에서 실행되는 것이 없다.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any

VOID = {"br", "img", "hr", "meta", "link", "input", "col", "area", "base", "wbr"}
DROP = {"style", "script", "head", "title", "noscript", "object", "embed", "iframe", "svg", "xml"}
BLOCK = {"p", "div", "section", "article", "header", "footer", "blockquote", "pre", "center", "address", "form",
         "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "table", "tr", "hr", "dl", "dt", "dd", "body", "html"}
MAX_TABLE_ROWS = 300      # 이보다 긴 표는 앞부분만 표로, 나머지는 알림 한 줄
MAX_TABLE_COLS = 30
MAX_DEPTH = 60            # 닫지 않은 <span> · <font> 가 수백 겹 쌓인 메일 — 이보다 깊은 줄 안 꾸밈은 걷는다(전에는 변환이 실패해 표가 한 칸씩 늘어짐)
TABLE_TAGS = {"table", "thead", "tbody", "tfoot", "tr", "td", "th"}


TIGHT = "\x00"            # 앞 줄에 바로 이어 붙는 블록 표시(join 이 걷는다)


def join(blocks: list[str]) -> str:
    """블록을 잇는다 — 붙는 줄끼리는 줄바꿈 하나, 나머지는 빈 줄. 빈 붙는 줄은 문단을 가른다."""
    out = ""
    prev = False
    for block in blocks:
        tight = block.startswith(TIGHT)
        text = block[1:] if tight else block
        if not text.strip():
            prev = False
            continue
        out += ("" if not out else "\n" if tight and prev else "\n\n") + text
        prev = tight
    return out


class Node:
    __slots__ = ("tag", "attrs", "children", "parent", "depth")

    def __init__(self, tag: str, attrs: dict[str, str] | None = None, parent: "Node | None" = None) -> None:
        self.tag, self.attrs, self.children, self.parent = tag, attrs or {}, [], parent
        self.depth = parent.depth + 1 if parent is not None else 0


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.cur = self.root
        self.skip = 0
        self.deep = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag.lower() == "o:p":                  # Outlook 의 빈 <o:p></o:p> — 문단이 아니다
            return
        tag = tag.split(":")[-1].lower()          # v:imagedata 같은 Office 이름공간
        if tag == "body":                          # </head> 를 빼먹은 메일 — 본문이 통째로 버려지던 것
            self.skip = 0
        if tag in DROP:
            self.skip += 1
            return
        if self.skip:
            return
        if self.cur.depth >= MAX_DEPTH and tag not in BLOCK and tag not in TABLE_TAGS and tag not in VOID:
            self.deep += 1                         # 너무 깊은 줄 안 꾸밈 — 태그는 걷고 글은 남긴다
            return
        if tag == "p":                             # 닫지 않은 <p> 가 이어지면 앞 것을 닫는다
            node = self.cur
            while node is not self.root and node.tag not in ("td", "th", "li", "div", "blockquote", "body"):
                if node.tag == "p":
                    self.cur = node.parent or self.root
                    break
                node = node.parent or self.root
        elif tag in ("tr", "td", "th", "li"):       # 닫지 않은 줄 · 칸 · 항목
            closes = {"tr": ("tr",), "td": ("td", "th"), "th": ("td", "th"), "li": ("li",)}[tag]
            stops = {"tr": ("table",), "td": ("tr", "table"), "th": ("tr", "table"), "li": ("ul", "ol")}[tag]
            node = self.cur
            while node is not self.root and node.tag not in stops:
                if node.tag in closes:
                    self.cur = node.parent or self.root
                    break
                node = node.parent or self.root
        node = Node(tag, {k.lower(): (v or "") for k, v in attrs}, self.cur)
        self.cur.children.append(node)
        if tag not in VOID:
            self.cur = node

    def handle_startendtag(self, tag: str, attrs: Any) -> None:
        self.handle_starttag(tag, attrs)
        tag = tag.split(":")[-1].lower()
        if tag not in VOID and tag not in DROP and not self.skip and self.cur.tag == tag:
            self.cur = self.cur.parent or self.root
        elif tag in DROP:
            self.skip = max(0, self.skip - 1)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "o:p":
            return
        tag = tag.split(":")[-1].lower()
        if tag in DROP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag in VOID:
            return
        node = self.cur
        while node is not self.root:
            if node.tag == tag:
                self.cur = node.parent or self.root
                return
            node = node.parent or self.root

    def handle_data(self, data: str) -> None:
        if not self.skip and data:
            self.cur.children.append(data)


def _hidden(node: Node) -> bool:
    style = node.attrs.get("style", "").replace(" ", "").lower()
    return "display:none" in style or "mso-hide:all" in style


def _has(node: Node, tag: str) -> bool:
    return any(isinstance(c, Node) and (c.tag == tag or _has(c, tag)) for c in node.children)


def _rows(table: Node) -> list[Node]:
    rows: list[Node] = []
    for child in table.children:
        if not isinstance(child, Node):
            continue
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in ("thead", "tbody", "tfoot"):
            rows.extend(c for c in child.children if isinstance(c, Node) and c.tag == "tr")
    return rows


def _cells(row: Node) -> list[Node]:
    return [c for c in row.children if isinstance(c, Node) and c.tag in ("td", "th")]


def _span(node: Node, name: str) -> int:
    try:
        return max(1, min(MAX_TABLE_COLS, int(node.attrs.get(name, "1") or 1)))
    except ValueError:
        return 1


class _Render:
    def __init__(self, images: dict[str, Any]) -> None:
        # 그림 찾기 — 키(소문자 cid · 파일 이름 · Content-Location) → (표지, 이름). 이름만 주면 표지 = 키
        self.images = {k.lower(): (v if isinstance(v, tuple) else (k, v)) for k, v in images.items()}
        self.used: list[str] = []       # 본문에 넣은 표지

    # ── 줄 안 글 ─────────────────────────────────────────────
    def inline(self, node: Node | str) -> str:
        if isinstance(node, str):
            return re.sub(r"\s+", " ", node.replace("\xa0", " "))
        if _hidden(node):
            return ""
        tag = node.tag
        if tag == "br":
            return "\n"
        if tag == "img":
            return self.image(node)
        if tag == "table":                # 줄 안에 표가 끼어 있으면 글로 풀어 넣는다
            return " ".join(self.inline(c) for row in _rows(node) for c in _cells(row))
        text = "".join(self.inline(c) for c in node.children)
        if tag in ("b", "strong") and text.strip() and "\n" not in text.strip() and "**" not in text:
            core = text.strip()
            # 굵게 표시는 글자 · 숫자로 시작하고 끝날 때만 — 아니면 마크다운이 별표를 그대로 보인다
            if re.match(r"^[0-9A-Za-z가-힣].*[0-9A-Za-z가-힣]$|^[0-9A-Za-z가-힣]$", core):
                lead = text[: len(text) - len(text.lstrip())]
                tail = text[len(text.rstrip()):]
                return f"{lead}**{core}**{tail}"
            return text
        if tag == "a":
            href = node.attrs.get("href", "").strip()
            label = text.strip()
            if not label:
                return ""
            if not re.match(r"^(https?://|mailto:)", href, re.IGNORECASE) or "![" in label:
                return text
            bare = href[7:] if href.lower().startswith("mailto:") else href
            if label.rstrip("/") == bare.rstrip("/") or label == href:
                return f" {bare} " if not href.lower().startswith("mailto:") else label
            if re.search(r"[\s<>()]", href):
                return text
            return f"[{label.replace('[', '(').replace(']', ')')}]({href})"
        if tag in BLOCK:                  # 줄 안으로 들어온 블록(칸 속 <p> 등)은 줄바꿈으로
            return f"\n{text}\n"
        return text

    def image(self, node: Node) -> str:
        src = node.attrs.get("src", "").strip()
        if src.lower().startswith("cid:"):
            key = src[4:].strip().strip("<>")
        elif re.match(r"^[a-z][a-z0-9+.-]*:|^//", src, re.IGNORECASE):
            return ""                     # 바깥 그림(http…) · data: 그림은 넣지 않는다
        else:
            key = src.rsplit("/", 1)[-1]  # 파일 이름으로 가리키는 본문 그림(Content-Location)
        found = self.images.get(key.lower())
        if not found:
            return ""
        token, name = found
        if token not in self.used:
            self.used.append(token)
        return f"![{name}](cid:{token})"

    @staticmethod
    def tidy(text: str) -> str:
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
        out: list[str] = []
        for line in lines:
            if line or (out and out[-1]):
                out.append(line)
        while out and not out[-1]:
            out.pop()
        return "\n".join(out)

    # ── 블록 ─────────────────────────────────────────────────
    def blocks(self, node: Node) -> list[str]:
        out: list[str] = []
        run: list[str] = []

        def flush() -> None:
            text = self.tidy("".join(run))
            run.clear()
            if text:
                out.append(text)

        for child in node.children:
            if isinstance(child, str):
                run.append(self.inline(child))
                continue
            if _hidden(child):
                continue
            tag = child.tag
            if tag not in BLOCK and not self._holds_block(child):
                run.append(self.inline(child))
                continue
            flush()
            if tag == "table":
                out.extend(self.table(child))
            elif tag in ("ul", "ol"):
                text = self.list(child, 0)
                if text:
                    out.append(text)
            elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                text = self.tidy("".join(self.inline(c) for c in child.children)).replace("\n", " ")
                if text:
                    out.append(f"{'#' * min(6, int(tag[1]) + 2)} {text.replace('**', '')}")   # 일지 안이라 두 단계 낮춘다
            elif tag == "hr":
                out.append("---")
            elif tag == "pre":
                text = "".join(c if isinstance(c, str) else self.inline(c) for c in child.children).strip("\n")
                if text.strip():
                    out.append("```\n" + text.replace("```", "'''") + "\n```")
            elif tag == "blockquote":
                inner = join(self.blocks(child))
                if inner:
                    out.append("\n".join(f"> {line}" if line else ">" for line in inner.split("\n")))
            elif tag in ("p", "div") and not self._holds_block(child):
                text = self.tidy("".join(self.inline(c) for c in child.children))
                if self._tight(child):
                    out.append(TIGHT + text)          # 빈 줄(<p>&nbsp;</p>)도 남긴다 — 문단을 가른다
                elif text:
                    out.append(text)
            else:
                out.extend(self.blocks(child))
        flush()
        return out

    @staticmethod
    def _tight(node: Node) -> bool:
        """줄 사이가 붙는 블록 — Outlook 의 `<p class=MsoNormal>` · 여백 0 인 <p> · 글만 든 <div>. 한 줄씩 이어 붙인다."""
        if node.tag == "div":
            return True
        style = node.attrs.get("style", "").replace(" ", "").lower()
        return node.attrs.get("class", "").lower().startswith("mso") or "margin:0" in style or "margin-bottom:0" in style

    def _holds_block(self, node: Node) -> bool:
        return any(isinstance(c, Node) and (c.tag in BLOCK or self._holds_block(c)) for c in node.children)

    def list(self, node: Node, depth: int) -> str:
        lines: list[str] = []
        number = 1
        for item in node.children:
            if not isinstance(item, Node) or _hidden(item):
                continue
            if item.tag in ("ul", "ol"):
                nested = self.list(item, depth + 1)
                if nested:
                    lines.append(nested)
                continue
            if item.tag != "li":
                continue
            own = Node("li", item.attrs)
            subs: list[Node] = []
            for c in item.children:
                if isinstance(c, Node) and c.tag in ("ul", "ol"):
                    subs.append(c)
                else:
                    own.children.append(c)
            text = " ".join(part for part in self.tidy("".join(self.inline(c) for c in own.children)).split("\n") if part)
            mark = f"{number}." if node.tag == "ol" else "-"
            if text:
                lines.append(f"{'  ' * depth}{mark} {text}")
                number += 1
            for sub in subs:
                nested = self.list(sub, depth + 1)
                if nested:
                    lines.append(nested)
        return "\n".join(lines)

    def cell(self, node: Node) -> str:
        if _has(node, "ul") or _has(node, "ol"):
            text = join(self.blocks(node))
        else:
            text = "".join(self.inline(c) for c in node.children)
        text = self.tidy(text)
        text = "<br>".join(line for line in text.split("\n") if line)
        return text.replace("|", "\\|")

    def table(self, node: Node) -> list[str]:
        rows = _rows(node)
        if not rows:
            return self.blocks(node)
        width = max((sum(_span(c, "colspan") for c in _cells(r)) for r in rows), default=0)
        nested = any(_has(c, "table") for r in rows for c in _cells(r))
        # 배치용 표 — 칸 하나짜리, 표 속에 표, 줄 하나에 긴 글. 풀어서 글로.
        if nested or width <= 1 or (len(rows) == 1 and any(len(self.cell(c)) > 200 for c in _cells(rows[0]))):
            out: list[str] = []
            for row in rows:
                for c in _cells(row):
                    out.extend(self.blocks(c))
            return out
        width = min(width, MAX_TABLE_COLS)
        grid: list[list[str]] = []
        carry: dict[int, tuple[int, str]] = {}      # 세로로 합친 칸 — 아래 줄에는 빈 칸
        for row in rows[:MAX_TABLE_ROWS]:
            line: list[str] = []
            cells = iter(_cells(row))
            col = 0
            while col < width:
                if col in carry:
                    left, _ = carry[col]
                    line.append("")
                    if left <= 1:
                        del carry[col]
                    else:
                        carry[col] = (left - 1, "")
                    col += 1
                    continue
                c = next(cells, None)
                if c is None:
                    line.append("")
                    col += 1
                    continue
                text = self.cell(c)
                wide, tall = _span(c, "colspan"), _span(c, "rowspan")
                for offset in range(wide):
                    if col + offset >= width:
                        break
                    line.append(text if offset == 0 else "")
                    if tall > 1:
                        carry[col + offset] = (tall - 1, "")
                col += wide
            if any(line):
                grid.append(line[:width])
        if not grid:
            return []
        if len(grid) == 1 and sum(1 for v in grid[0] if v) <= 1:
            return [v.replace("<br>", "\n").replace("\\|", "|") for v in grid[0] if v]
        out = ["| " + " | ".join(v or " " for v in grid[0]) + " |", "|" + " --- |" * width]
        out.extend("| " + " | ".join(v or " " for v in line) + " |" for line in grid[1:])
        result = ["\n".join(out)]
        if len(rows) > MAX_TABLE_ROWS:
            result.append(f"(표가 길어 앞 {MAX_TABLE_ROWS}줄만 옮겼습니다 — 전체 {len(rows)}줄)")
        return result


def html_to_markdown(value: str, images: dict[str, str] | None = None) -> tuple[str, list[str]]:
    """HTML 본문을 마크다운으로. images = {cid: 그림 이름}. (마크다운, 본문에 넣은 cid 목록)을 돌려준다.
    그림 자리는 `![이름](cid:…)` — 부르는 쪽이 실제 주소로 바꾼다."""
    tree = _Tree()
    tree.feed(value or "")
    tree.close()
    render = _Render(images or {})
    return re.sub(r"\n{3,}", "\n\n", join(render.blocks(tree.root))).strip(), render.used
