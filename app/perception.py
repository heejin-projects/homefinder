"""Day 2 text contracts; generated descriptions never create sightings."""
import json
import re
from collections import Counter

VLM_PROMPT = '사진에서 보이는 물건과 주변을 한국어 한 문장, 60자 이내로 설명하세요. 불확실한 물건과 장소는 추측하지 마세요.'

def summarize(detections):
    counts = Counter(d['class'] for d in detections)
    return ', '.join(f'{name} {count}개' for name, count in sorted(counts.items(), key=lambda x: (-x[1], x[0]))) or '인식된 객체 없음'

def normalize_description(raw, finish_reason=None):
    text = re.sub(r'<think>.*?(?:</think>|$)', '', raw, flags=re.S)
    text = re.sub(r'\s+', ' ', text).strip()
    checks = {'nonempty': bool(text), 'korean': bool(re.search('[가-힣]', text)),
              'length': len(text) <= 60, 'single_sentence': len(re.findall(r'[.!?。](?:\s|$)', text)) <= 1,
              'complete': finish_reason != 'length'}
    return {'text': text, 'valid': all(checks.values()), 'checks': checks}

def parse_answer(raw):
    text = re.sub(r'<think>.*?(?:</think>|$)', '', raw, flags=re.S).strip()
    try:
        start = text.index('{')
        data, _ = json.JSONDecoder().raw_decode(text[start:])
        if not isinstance(data, dict): raise ValueError('object required')
        message = data.get('message')
        need = data.get('need_more_info')
        if isinstance(need, str) and need.lower() in ('true', 'false'): need = need.lower() == 'true'
        if not isinstance(message, str) or not message.strip() or len(message) > 500 or type(need) is not bool:
            raise ValueError('invalid fields')
        return {'ok': True, 'message': message.strip(), 'need_more_info': need}
    except (ValueError, TypeError):
        return {'ok': False, 'message': '통합 설명을 생성하지 못했습니다. 탐지 결과와 마지막 발견 기록을 확인해 주세요.', 'need_more_info': True}
