from page_transformer import transform_page_html
from filter_database import should_remove_page, prune_deleted_references

agumon_html = transform_page_html("Agumon")
assert "Create account" in agumon_html
assert "Log in" in agumon_html
assert "Personal tools" in agumon_html
assert "google-aiuf" not in agumon_html
assert "Discover more" not in agumon_html

assert should_remove_page("Amplification Booster", ["Item"]) is True
assert should_remove_page("Chaosdramon X", ["Digimon Rank S"]) is True
assert should_remove_page("WarGreymon X", ["Digimon Rank S"]) is True
assert should_remove_page("Omegamon X", ["Digimon Rank SSS+"]) is False

pruned_images, pruned_links = prune_deleted_references(
    [{"name": "WarGreymon X Icon.png", "url": "/images/wargreymon.png"}, {"name": "Omegamon X Icon.png", "url": "/images/omegamon.png"}],
    [{"title": "WarGreymon X", "url": "https://dmowiki.com/WarGreymon_X"}, {"title": "Omegamon X", "url": "https://dmowiki.com/Omegamon_X"}],
)
assert len(pruned_images) == 1 and pruned_images[0]["name"] == "Omegamon X Icon.png"
assert len(pruned_links) == 1 and pruned_links[0]["title"] == "Omegamon X"

html = transform_page_html("Renamon")
print("Hatching in HTML:", "id=\"Hatching\"" in html)
print("Known drops in HTML:", "id=\"Known_drops\"" in html)

main_page_html = transform_page_html("Main Page")
assert "Welcome to" in main_page_html
assert "Pages that need finishing touches" in main_page_html
print("Main page content preserved.")
