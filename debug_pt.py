import sys
from page_transformer import transform_page_html

try:
    res = transform_page_html("Main Page")
    print("Length of result:", len(res))
    if len(res) == 0:
        print("Result is empty string!")
except Exception as e:
    import traceback
    traceback.print_exc()
