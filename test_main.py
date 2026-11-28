from page_transformer import transform_page_html
html = transform_page_html("Main_Page")
with open("test_main.html", "w") as f:
    f.write(html)
