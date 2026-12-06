"""Screen source-bound gallery images locally on the hosted CPU runner."""
from io import BytesIO
from discover import fetch

_model=None
_processor=None
LABELS=[
    'a real photograph of a house, cabin or other building',
    'a real photograph of land, trees, a river, a lake or coastline',
    'a real aerial photograph of a property',
    'a map or cadastral plot diagram',
    'a company logo, icon or placeholder image',
    'a floor plan or drawing',
    'a computer generated rendering or artist impression',
    'a screenshot with text and advertising',
]


def classify(image):
    global _model,_processor
    import torch
    from transformers import CLIPModel, CLIPProcessor
    if _model is None:
        torch.set_num_threads(2)
        _processor=CLIPProcessor.from_pretrained('openai/clip-vit-base-patch32')
        _model=CLIPModel.from_pretrained('openai/clip-vit-base-patch32').eval()
    inputs=_processor(text=LABELS,images=image.convert('RGB'),return_tensors='pt',padding=True)
    with torch.inference_mode():
        scores=_model(**inputs).logits_per_image.softmax(dim=1)[0].tolist()
    photo_score=sum(scores[:3])
    return dict(photoType='photograph' if photo_score>=0.95 else 'unverified',
                photographScore=photo_score,labels=dict(zip(LABELS,scores)),
                model='openai/clip-vit-base-patch32',
                limitation='Visual screening cannot prove provenance or detect every generated image; source-gallery identity is checked separately.')


def check_photo(task):
    from PIL import Image
    final,mime,body=fetch(task['url'],True)
    if not mime.startswith('image/'):raise ValueError('photo URL did not return an image')
    image=Image.open(BytesIO(body))
    image.load()
    if min(image.size)<200:raise ValueError('photo too small to verify')
    result=classify(image)
    result.update(status='decoded',pixels=list(image.size),final=final,mime=mime)
    return result


if __name__=='__main__':
    import json
    from PIL import Image,ImageDraw
    photo=check_photo(dict(url='https://cdn.listingphotos.sierrastatic.com/large/v1790213611/487/487_6128085_01.jpg'))
    schematic=Image.new('RGB',(600,400),'#e9e5d5')
    draw=ImageDraw.Draw(schematic)
    for x in range(0,600,60):draw.line((x,0,x,400),fill='gray',width=2)
    for y in range(0,400,50):draw.line((0,y,600,y),fill='gray',width=2)
    draw.rectangle((150,100,350,260),outline='red',width=5)
    draw.text((160,120),'PARCEL MAP - LOT 12',fill='black')
    mapped=classify(schematic)
    print(json.dumps(dict(realPropertyPhoto=photo,syntheticMap=mapped)))
    if photo['photoType']!='photograph' or mapped['photoType']=='photograph':
        raise SystemExit('Visual gate failed its photograph/map smoke test')
