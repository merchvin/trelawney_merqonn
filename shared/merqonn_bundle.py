"""Merkmale eines Sets vor dem eBay-Export prüfen. Bildinhalt zuvor visuell prüfen."""
from merqonn_listing import render_listing
from ebay_carousel_sync import render_description


def bundle_content(sku, copy, main_url, detail_urls, *, pictured, components):
    """pictured und components ordnen jeder Artikelnummer die Stückzahl zu."""
    if not components or pictured != components or any(
        type(q) is not int or q < 1 for q in components.values()
    ):
        raise ValueError('Hauptfoto und Stückliste stimmen nicht überein.')
    if not main_url or main_url in detail_urls:
        raise ValueError('Eigenes Hauptfoto für das gesamte Set fehlt.')
    description = render_description(render_listing(copy), sku)
    if 'TQ_CAROUSEL_START' not in description or 'class="mq-specs"' not in description:
        raise ValueError('MerQonn-Vorlage unvollständig.')
    return {'*Description': description, 'PicURL': '|'.join([main_url, *detail_urls])}
