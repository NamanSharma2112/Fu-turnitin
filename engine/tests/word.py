"""Writes small Word files, with citations the way each reference manager stores them."""

from __future__ import annotations

import base64
import io
import json
import zipfile
from collections.abc import Mapping
from html import escape

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml"

STYLES = f"""<w:styles {_W}>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="TOC1"><w:name w:val="toc 1"/></w:style>
<w:style w:type="paragraph" w:styleId="Numbered"><w:name w:val="List Number"/><w:pPr><w:numPr><w:numId w:val="3"/></w:numPr></w:pPr></w:style>
</w:styles>"""


def run(text: str, properties: str = "") -> str:
    return f'<w:r><w:rPr>{properties}</w:rPr><w:t xml:space="preserve">{escape(text, quote=False)}</w:t></w:r>'


def p(*content: str, style: str = "", properties: str = "") -> str:
    """A paragraph. Plain strings become text; anything starting with < is used as it is."""
    inner = "".join(c if c.startswith("<") else run(c) for c in content)
    style = f'<w:pStyle w:val="{style}"/>' if style else ""
    return f"<w:p><w:pPr>{style}{properties}</w:pPr>{inner}</w:p>"


def heading(text: str, level: int = 1) -> str:
    return p(text, style=f"Heading{level}")


def field(code: str, shown: str, data: str = "", inside: str = "") -> str:
    """A field: a hidden code, and the text Word shows for it."""
    data = f"<w:fldData>{data}</w:fldData>" if data else ""
    return (
        f'<w:r><w:fldChar w:fldCharType="begin">{data}</w:fldChar></w:r>'
        f'<w:r><w:instrText xml:space="preserve">{escape(code, quote=False)}</w:instrText></w:r>{inside}'
        f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{run(shown)}<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


def csl(title: str, *names: str, year: int, **more: object) -> dict[str, object]:
    authors = [{"family": n.split(", ")[0], "given": n.partition(", ")[2]} for n in names]
    return {
        "type": "article-journal",
        "title": title,
        "author": authors,
        "issued": {"date-parts": [[str(year)]]},
    } | more


def zotero(shown: str, *items: Mapping[str, object]) -> str:
    cited = [
        {"id": i, "uris": [f"http://zotero.org/users/1/items/{item['title']}"], "itemData": item}
        for i, item in enumerate(items)
    ]
    code = " ADDIN ZOTERO_ITEM CSL_CITATION " + json.dumps({"citationID": "x", "citationItems": cited}) + " "
    return field(code, shown)


def mendeley_desktop(shown: str, *items: Mapping[str, object]) -> str:
    cited = [{"id": f"ITEM-{i}", "itemData": item} for i, item in enumerate(items, 1)]
    return field("ADDIN CSL_CITATION " + json.dumps({"citationItems": cited}), shown)


def mendeley_cite(shown: str, *items: Mapping[str, object]) -> str:
    cited = [{"id": f"uuid-{item['title']}", "itemData": item} for item in items]
    tag = base64.b64encode(json.dumps({"citationID": "x", "citationItems": cited}).encode()).decode()
    return f'<w:sdt><w:sdtPr><w:tag w:val="MENDELEY_CITATION_v3_{tag}"/></w:sdtPr><w:sdtContent>{run(shown)}</w:sdtContent></w:sdt>'


def _endnote_xml(title: str, *names: str, year: int) -> str:
    authors = "".join(f"<author>{escape(n)}</author>" for n in names)
    return (
        f"<EndNote><Cite><Author>{escape(names[0].split(',')[0])}</Author><Year>{year}</Year><RecNum>{len(title)}</RecNum>"
        f'<record><rec-number>{len(title)}</rec-number><ref-type name="Journal Article">17</ref-type><contributors><authors>{authors}'
        f"</authors></contributors><titles><title>{escape(title)}</title><secondary-title>Some Journal</secondary-title></titles>"
        f"<dates><year>{year}</year></dates></record></Cite></EndNote>"
    )


def endnote(shown: str, title: str, *names: str, year: int) -> str:
    return field(f" ADDIN EN.CITE {_endnote_xml(title, *names, year=year)}", shown)


def endnote_hidden(shown: str, title: str, *names: str, year: int) -> str:
    """Longer citations keep their data in a second field inside the first."""
    data = base64.b64encode(_endnote_xml(title, *names, year=year).encode()).decode()
    inner = (
        f'<w:r><w:fldChar w:fldCharType="begin"><w:fldData>{data}</w:fldData></w:fldChar></w:r>'
        '<w:r><w:instrText xml:space="preserve"> ADDIN EN.CITE.DATA </w:instrText></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )
    return field(" ADDIN EN.CITE ", shown, data=data, inside=inner)


def word_source(tag: str, title: str, last: str, first: str, year: int) -> str:
    return (
        f"<b:Source><b:Tag>{tag}</b:Tag><b:SourceType>Book</b:SourceType><b:Author><b:Author><b:NameList><b:Person>"
        f"<b:Last>{last}</b:Last><b:First>{first}</b:First></b:Person></b:NameList></b:Author></b:Author>"
        f"<b:Title>{title}</b:Title><b:Year>{year}</b:Year></b:Source>"
    )


def docx(
    *paragraphs: str, footnotes: str = "", sources: str = "", links: Mapping[str, str] | None = None, **parts: bytes
) -> bytes:
    """Puts a document together. `parts` replaces whole files inside it, by name."""
    related = [("styles", "styles.xml", "")]
    files = {"word/styles.xml": STYLES}
    if footnotes:
        related.append(("footnotes", "footnotes.xml", ""))
        files["word/footnotes.xml"] = (
            f'<w:footnotes {_W} {_R}><w:footnote w:id="1">{footnotes}</w:footnote></w:footnotes>'
        )
    if sources:
        related.append(("customXml", "../customXml/item1.xml", ""))
        namespace = "http://schemas.openxmlformats.org/officeDocument/2006/bibliography"
        files["customXml/item1.xml"] = f'<b:Sources xmlns:b="{namespace}">{sources}</b:Sources>'
    related += [("hyperlink", target, id) for id, target in (links or {}).items()]
    entries = "".join(
        f'<Relationship Id="{id or f"rId{i}"}" Type="{_REL}/{kind}" Target="{escape(target)}"'
        f"{' TargetMode="External"' if kind == 'hyperlink' else ''}/>"
        for i, (kind, target, id) in enumerate(related)
    )
    package = "http://schemas.openxmlformats.org/package/2006"
    files |= {
        "[Content_Types].xml": f'<Types xmlns="{package}/content-types"><Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Override PartName="/word/document.xml" ContentType="{_TYPE}.document.main+xml"/>'
        f'<Override PartName="/word/styles.xml" ContentType="{_TYPE}.styles+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{package}/relationships">'
        f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels": f'<Relationships xmlns="{package}/relationships">{entries}</Relationships>',
        "word/document.xml": f"<w:document {_W} {_R}><w:body>{''.join(paragraphs)}</w:body></w:document>",
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, parts.get(name, content))
    return buffer.getvalue()
