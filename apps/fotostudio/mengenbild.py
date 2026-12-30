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
