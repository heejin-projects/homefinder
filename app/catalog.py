"""Search names for COCO 80 classes."""
import re

COCO_NAMES = ('person,bicycle,car,motorcycle,airplane,bus,train,truck,boat,traffic light,fire hydrant,stop sign,parking meter,bench,bird,cat,dog,horse,sheep,cow,elephant,bear,zebra,giraffe,backpack,umbrella,handbag,tie,suitcase,frisbee,skis,snowboard,sports ball,kite,baseball bat,baseball glove,skateboard,surfboard,tennis racket,bottle,wine glass,cup,fork,knife,spoon,bowl,banana,apple,sandwich,orange,broccoli,carrot,hot dog,pizza,donut,cake,chair,couch,potted plant,bed,dining table,toilet,tv,laptop,mouse,remote,keyboard,cell phone,microwave,oven,toaster,sink,refrigerator,book,clock,vase,scissors,teddy bear,hair drier,toothbrush').split(',')
KOREAN_NAMES = ('사람,자전거,자동차,오토바이,비행기,버스,기차,트럭,배,신호등,소화전,정지 표지판,주차 미터기,벤치,새,고양이,개,말,양,소,코끼리,곰,얼룩말,기린,배낭,우산,핸드백,넥타이,여행 가방,원반,스키,스노보드,공,연,야구 방망이,야구 글러브,스케이트보드,서핑보드,테니스 라켓,병,와인잔,컵,포크,칼,숟가락,그릇,바나나,사과,샌드위치,오렌지,브로콜리,당근,핫도그,피자,도넛,케이크,의자,소파,화분,침대,식탁,변기,TV,노트북,마우스,리모컨,키보드,휴대폰,전자레인지,오븐,토스터,싱크대,냉장고,책,시계,꽃병,가위,곰 인형,헤어드라이어,칫솔').split(',')
LABELS = dict(zip(COCO_NAMES, KOREAN_NAMES, strict=True))
ALIASES = {}
EXTRA = { 'cell phone':['핸드폰','스마트폰','휴대전화'], 'remote':['리모콘'],
         'couch':['쇼파'], 'handbag':['가방'], 'backpack':['가방','백팩'], 'suitcase':['가방','캐리어'],
         'tv':['텔레비전','티비'], 'cup':['머그컵'], 'dog':['강아지'], 'hair drier':['드라이기'],
         'sports ball':['스포츠 공'], 'teddy bear':['인형']}

def canonical(name):
    name = name.strip().lower()
    return next((key for key, aliases in ALIASES.items() if name in aliases), name)

def candidates(text):
    # Match whole Korean nouns with common particles; do not match 키 in 키보드 or 책 in 책상.
    text = text.strip().lower()
    hits = []
    for name, label in LABELS.items():
        terms = {name, label.lower(), *ALIASES.get(name, ()), *EXTRA.get(name, ())}
        for term in terms:
            tail = r'(?=$|[^\w])' if term.isascii() else r'(?:은|는|이|가|을|를|도|만|에|에서|과|와|랑|하고)?(?=$|[^\w])'
            for match in re.finditer(r'(?<!\w)' + re.escape(term) + tail, text):
                hits.append((name, match.start(), match.end()))
    return sorted({name for name, start, end in hits
                   if not any(a <= start and b >= end and (a < start or b > end) for _, a, b in hits)})

# All classes supported by the detector are searchable and recordable.
HOME_TARGETS = frozenset(COCO_NAMES)
