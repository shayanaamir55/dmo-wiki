from bs4 import BeautifulSoup

html = """
<body>
<h2><span id="Hatching">Hatching</span></h2>
<p>Some hatching text</p>
<h2><span id="Known_drops">Known drops</span></h2>
<h3>Yokohama</h3>
<p>Drops here</p>
<h2>Another h2</h2>
</body>
"""

soup = BeautifulSoup(html, "lxml")

for section_id in ["Hatching", "Known_drops"]:
    header_span = soup.find("span", id=section_id)
    if header_span and header_span.parent and header_span.parent.name == "h2":
        header = header_span.parent
        curr = header.find_next_sibling()
        while curr and curr.name != "h2":
            nxt = curr.find_next_sibling()
            curr.decompose()
            curr = nxt
        header.decompose()

print(str(soup.body))
