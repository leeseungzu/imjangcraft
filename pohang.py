"""포항(남구 47111, 북구 47113) 아파트 매매·전월세·분양권 실거래를 받아 pohang.json으로 저장."""
import os, json, time, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
KEY = os.environ['MOLIT_KEY'].strip()
API = {'trade': 'https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev',
       'rent': 'https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent',
       'silv': 'https://apis.data.go.kr/1613000/RTMSDataSvcSilvTrade/getRTMSDataSvcSilvTrade'}
LAWD = ['47111', '47113']
def months(a, b):
    y, m = a; out = []
    while (y, m) <= b:
        out.append(f'{y}{m:02d}'); m += 1
        if m > 12: y, m = y + 1, 1
    return out
def get(kind, lawd, ym):
    rows, page = [], 1
    while True:
        q = urllib.parse.urlencode({'serviceKey': KEY, 'LAWD_CD': lawd, 'DEAL_YMD': ym, 'numOfRows': 1000, 'pageNo': page})
        for t in range(4):
            try:
                with urllib.request.urlopen(f'{API[kind]}?{q}', timeout=60) as r: x = r.read()
                break
            except Exception as e:
                if t == 3: print('fail', kind, lawd, ym, e); return rows
                time.sleep(2 * (t + 1))
        root = ET.fromstring(x)
        items = root.findall('.//item')
        for it in items:
            rows.append({c.tag: (c.text or '').strip() for c in it})
        tot = int((root.findtext('.//totalCount') or '0').strip() or 0)
        if page * 1000 >= tot or not items: return rows
        page += 1
jobs = [('trade', l, ym) for l in LAWD for ym in months((2019, 1), (2026, 11))]
jobs += [('rent', l, ym) for l in LAWD for ym in months((2025, 1), (2026, 11))]
jobs += [('silv', l, ym) for l in LAWD for ym in months((2020, 1), (2026, 11))]
with ThreadPoolExecutor(8) as ex:
    res = list(ex.map(lambda j: (j, get(*j)), jobs))
KEEP = {'trade': ['aptNm', 'umdNm', 'jibun', 'excluUseAr', 'dealAmount', 'dealYear', 'dealMonth', 'dealDay', 'floor', 'buildYear', 'cdealType', 'dealingGbn', 'aptSeq'],
        'rent': ['aptNm', 'umdNm', 'excluUseAr', 'deposit', 'monthlyRent', 'dealYear', 'dealMonth', 'dealDay', 'floor', 'buildYear', 'contractType'],
        'silv': ['aptNm', 'umdNm', 'excluUseAr', 'dealAmount', 'dealYear', 'dealMonth', 'dealDay', 'floor', 'ownershipGbn', 'cdealType']}
out = {k: [] for k in KEEP}
for (kind, lawd, ym), rows in res:
    for r in rows:
        try: a = float(r.get('excluUseAr', '0'))
        except ValueError: continue
        if 55 <= a <= 135:
            d = {k: r.get(k, '') for k in KEEP[kind]}; d['gu'] = lawd; out[kind].append(d)
print({k: len(v) for k, v in out.items()})
json.dump(out, open('pohang.json', 'w'), ensure_ascii=False, separators=(',', ':'))
