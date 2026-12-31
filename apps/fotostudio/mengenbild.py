"""Gleichartige Verkaufsartikel als zählbare Fotomontage anordnen."""
from math import ceil
from PIL import Image, ImageChops, ImageOps


def layout(image, count, size=2000):
    if not 1 <= count <= 100:
        raise ValueError('Bitte 1 bis 100 identische Artikel wählen.')
    if count == 1:
        return image
    image = image.convert('RGB')
    diff = ImageChops.difference(image, Image.new('RGB',image.size,'white')).convert('L')
    box = diff.point(lambda x: 255 if x > 32 else 0).getbbox()
    if not box:
        raise ValueError('Kein Produkt erkennbar.')
    image = image.crop(box)
    gap = size//100
    def cell(cols):
        rows = ceil(count/cols)
        return ((size-gap*(cols+1))//cols, (size-gap*(rows+1))//rows)
    def score(cols):
        w,h = cell(cols)
        return min(w/image.width,h/image.height), -(cols*ceil(count/cols)-count)
    cols = 5 if count == 20 else max(range(1,count+1),key=score)
    tile = ImageOps.contain(image,cell(cols),Image.Resampling.LANCZOS)
    canvas = Image.new('RGB',(size,size),'white')
    dx,dy = tile.width+gap,tile.height+gap
    for i in range(count):
        row,col = divmod(i,cols)
        length = min(count-row*cols,cols)
        x = (size-length*dx+gap)//2+col*dx
        y = (size-ceil(count/cols)*dy+gap)//2+row*dy
        canvas.paste(tile,(x,y))
    return canvas


def stack(image, count, size=2000):
    """Staffel mit vollständigem Vorderstück und gleich vielen Artikeln je Gruppe."""
    if not 2 <= count <= 100:
        raise ValueError('Bitte 2 bis 100 Artikel wählen.')
    image = image.convert('RGB')
    diff = ImageChops.difference(image, Image.new('RGB', image.size, 'white')).convert('L')
    box = diff.point(lambda x: 255 if x > 42 else 0).getbbox()
    if not box:
        raise ValueError('Kein Produkt erkennbar.')
    image = image.crop(box)
    landscape = image.width > image.height
    if landscape:
        image = image.transpose(Image.Transpose.ROTATE_90)
    groups = next((g for g in (5, 6, 4, 3, 2) if count >= 10 and count % g == 0), 1)
    per_group = count // groups
    span = min(0.86, 0.18 * (count - 1))
    scale = min(size / (image.width * (1 + span)), size / (image.height * 1.24)) * .96
    w, h = round(image.width * scale), round(image.height * scale)
    tile = image.resize((w, h), Image.Resampling.LANCZOS)
    canvas = Image.new('RGB', (size, size), 'white')
    for i in range(count):
        t = (i + (i // per_group) * 4) / (count - 1 + (groups - 1) * 4)
        x = round((size - w) / 2 + (t - .5) * w * span)
        y = round((size - h) / 2 + (t - .5) * h * .24)
        canvas.paste(tile, (x, y))
    return canvas.transpose(Image.Transpose.ROTATE_270) if landscape else canvas
