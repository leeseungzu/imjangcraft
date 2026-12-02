"""임장크래프트 월간 실거래 갱신.

GitHub Actions에서 매달 실행된다.
- 국토부 아파트 매매·전월세 실거래(최근 6개월)를 받아
- map.json에 연결된 단지의 '최근' 매매·전세 중앙값과 분기 시세를 다시 계산하고
- data.json과 index.html(template.html + data.json)을 새로 쓴다.
환경변수 MOLIT_KEY: 공공데이터포털 일반 인증키(Decoding).
환경변수 REB_KEY: 한국부동산원 R-ONE 인증키 (없거나 실패하면 지수는 기존 값 유지).
"""
import json, os, sys, time, statistics as st, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

KEY = os.environ.get('MOLIT_KEY', '').strip()
TRADE = 'https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev'
RENT = 'https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent'
WIN = 6  # 최근 몇 개월을 '최근'으로 볼지


def months_back(n, today=None):
    """지난달부터 거꾸로 n개월 (YYYYMM, 오래된 순)."""
    t = today or datetime.now(timezone(timedelta(hours=9)))
    y, m = t.year, t.month
    out = []
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f'{y}{m:02d}')
    return out[::-1]


def fetch(url, lawd, ym):
    rows, page = [], 1
    while True:
        q = urllib.parse.urlencode({'serviceKey': KEY, 'LAWD_CD': lawd, 'DEAL_YMD': ym, 'numOfRows': 1000, 'pageNo': page})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(f'{url}?{q}', timeout=60) as r:
                    root = ET.fromstring(r.read())
                break
            except Exception as e:  # 네트워크 일시 오류는 다시 시도
                if attempt == 3:
                    raise
                time.sleep(3 * (attempt + 1))
        code = (root.findtext('.//resultCode') or '').strip()
        if code not in ('000', '00'):
            raise RuntimeError(f'API 오류 {code} {root.findtext(".//resultMsg")} ({lawd} {ym})')
        items = root.findall('.//item')
        for it in items:
            rows.append({c.tag: (c.text or '').strip() for c in it})
        total = int(root.findtext('.//totalCount') or 0)
        if page * 1000 >= total or not items:
            return rows
        page += 1


# ===== 한국부동산원(R-ONE) 구별 아파트 매매·전세 가격지수 =====
REB_KEY = os.environ.get('REB_KEY', '').strip()
REB = 'https://www.reb.or.kr/r-one/openapi/SttsApiTblData.do'
REB_TBL = {'sale': 'A_2024_00045', 'jeon': 'A_2024_00050'}
REB_MAP = {'dj': {'서구': '대전>서구', '유성구': '대전>유성구'},
           'se': {'관악구': '서울>강남지역>서남권>관악구', '동대문구': '동대문구', '강서구': '서울>강남지역>서남권>강서구', '노원구': '서울>강북지역>동북권>노원구'},
           'bd': {'수지구': '수지구'}, 'bs': {'부산진구': '부산진구', '동래구': '동래구'},
           'ca': {'서북구': '천안시>서북구', '동남구': '천안시>동남구'}, 'dg': {'중구': '대구>중구', '달서구': '대구>달서구'},
           'ic': {'부평구': '인천>부평구', '계양구': '인천>계양구', '원미구': '부천시>원미구'},
           'jj': {'덕진구': '전주시>덕진구', '완산구': '전주시>완산구'}, 'us': {'남구': '울산>남구', '중구': '울산>중구'}}


def reb_month(tbl, ym):
    q = urllib.parse.urlencode({'KEY': REB_KEY, 'Type': 'json', 'pIndex': 1, 'pSize': 1000, 'STATBL_ID': tbl,
                                'DTACYCLE_CD': 'MM', 'WRTTIME_IDTFR_ID': ym})
    for attempt in range(4):
        try:
            req = urllib.request.Request(f'{REB}?{q}', headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read())
            return [row for blk in j.get('SttsApiTblData', []) for row in (blk.get('row') or [])]
        except Exception:
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))


def reb_index(today=None):
    """2022.01부터 지난달까지 구별 지수. 실패하면 None (기존 값 유지)."""
    if not REB_KEY:
        print('REB_KEY 없음: 부동산원 지수는 기존 값 유지')
        return None
    from concurrent.futures import ThreadPoolExecutor
    t = today or datetime.now(timezone(timedelta(hours=9)))
    n = (t.year - 2022) * 12 + t.month - 1
    ms = months_back(n, t)
    keys = sorted({k for m in REB_MAP.values() for k in m.values()})
    out = {'m0': ms[0], 'months': len(ms), 'map': REB_MAP}
    try:
        with ThreadPoolExecutor(8) as ex:
            for kind, tbl in REB_TBL.items():
                res = list(ex.map(lambda ym: reb_month(tbl, ym), ms))
                ser = {k: [None] * len(ms) for k in keys}
                for i, rows in enumerate(res):
                    for k in keys:
                        for r in rows:
                            f = r.get('CLS_FULLNM') or ''
                            if f == k or f.endswith('>' + k):
                                ser[k][i] = round(float(r['DTA_VAL']), 2)
                                break
                out[kind] = ser
    except Exception as e:
        print('부동산원 지수 실패, 기존 값 유지:', e)
        return None
    while out['months'] and all(out['sale'][k][-1] is None for k in keys):  # 아직 발표 전인 달은 뺀다
        out['months'] -= 1
        for kind in REB_TBL:
            for k in keys:
                out[kind][k].pop()
    if not out['months'] or any(all(v is None for v in out['sale'][k]) for k in keys):
        print('부동산원 지수 비어 있음, 기존 값 유지')
        return None
    print(f"부동산원 지수 {out['m0']}부터 {out['months']}개월")
    return out


def num(s):
    try:
        return float(str(s).replace(',', ''))
    except ValueError:
        return None


def qidx(ym):
    y, m = int(ym[:4]), int(ym[4:])
    return (y - 2022) * 4 + (m - 1) // 3


def med(v):
    return st.median(v) if v else None


def bootstrap():
    """처음 한 번: index.html에서 template.html과 data.json을 떼어 낸다."""
    if os.path.exists('template.html') and os.path.exists('data.json'):
        return
    h = open('index.html', encoding='utf-8').read()
    i = h.index('const DATA=') + len('const DATA=')
    j = h.index(';\nconst REGS', i)
    open('data.json', 'w', encoding='utf-8').write(h[i:j].replace('<\\/', '</'))
    open('template.html', 'w', encoding='utf-8').write(h[:i] + '__DATA__' + h[j:])


def main(fixture=None, today=None):
    bootstrap()
    data = json.load(open('data.json', encoding='utf-8'))
    amap = json.load(open('map.json', encoding='utf-8'))
    months_all = months_back(WIN + 1, today)  # 지난달 비교용으로 한 달 더
    months = months_all[1:]
    prev_months = months_all[:-1]
    codes = sorted({seq.split('-')[0] for R in amap.values() for v in R.values() for seq in v.split(',')})

    # (code, aptSeq) -> {'t': [(area, 억, ym)], 'r': [(area, 억, ym)]}
    deals = {}
    if fixture:
        deals = fixture
    else:
        if not KEY:
            sys.exit('MOLIT_KEY가 비어 있어요. 저장소 Settings > Secrets에 등록해 주세요.')
        from concurrent.futures import ThreadPoolExecutor
        jobs = [(k, c, ym) for c in codes for ym in months_all for k in ('t', 'r')]
        def run(job):
            k, c, ym = job
            return job, fetch(TRADE if k == 't' else RENT, c, ym)
        with ThreadPoolExecutor(max_workers=8) as ex:
            for n, ((k, c, ym), items) in enumerate(ex.map(run, jobs), 1):
                for it in items:
                    if k == 't':
                        if it.get('cdealType') == 'O':
                            continue  # 해제된 거래
                        a, p = num(it.get('excluUseAr')), num(it.get('dealAmount'))
                    else:
                        if (num(it.get('monthlyRent')) or 0) != 0:
                            continue  # 전세만
                        a, p = num(it.get('excluUseAr')), num(it.get('deposit'))
                    if a and p:
                        deals.setdefault((c, it.get('aptSeq')), {'t': [], 'r': []})[k].append((a, p / 1e4, ym))
                if n % 24 == 0:
                    print(f'{n}/{len(jobs)} 요청 완료', flush=True)

    old_nq = data.get('nq', 20)
    qs = [qidx(m) for m in months]
    nq = max(old_nq, max(qs) + 1)
    full_q = {q for q in set(qs) if qs.count(q) == 3}  # 3개월이 다 들어온 분기
    last_q = max(qs)  # 진행 중인 마지막 분기도 반영

    upd = stale = 0
    JSTD = {'se': 70, 'ic': 80, 'bd': 80}
    moves, newstd = [], []
    for rk, R in data['regions'].items():
        for i, a in enumerate(R['apts']):
            s = a['s'] + [None] * (nq - len(a['s']))
            a['s'] = s
            ent = amap.get(rk, {}).get(str(i))
            if not ent:
                stale += 1
                continue
            own, ar = ent.split(','), a['a']
            T, J = [], []
            for seq in own:
                c = seq.split('-')[0]
                d = deals.get((c, seq))
                if not d:
                    continue
                T += [x for x in d['t'] if abs(x[0] - ar) <= 1.5]
                J += [x for x in d['r'] if abs(x[0] - ar) <= 1.5]
            for q in full_q | {last_q}:
                v = [p for _, p, ym in T if qidx(ym) == q]
                if v:
                    s[q] = round(med(v), 2)
            cur_set, prev_set = set(months), set(prev_months)
            tp = [p for _, p, ym in T if ym in prev_set]
            jp = [p for _, p, ym in J if ym in prev_set]
            T = [x for x in T if x[2] in cur_set]
            J = [x for x in J if x[2] in cur_set]
            tv = [p for _, p, _ in T]
            if tv:
                a['c'], a['cn'] = round(med(tv), 2), len(tv)
            else:
                last = next((x for x in reversed(s) if x is not None), None)
                if last is not None:
                    a['c'] = last
                a['cn'] = 0
            jv = [p for _, p, _ in J]
            a['cj'], a['cjn'] = (round(med(jv), 2), len(jv)) if jv else (None, 0)
            if a['cj'] is not None and a.get('bj') and a['cj'] < 0.6 * a['bj']:
                a['cj'] = None  # 전세 대신 다른 임대 유형이 섞인 것으로 보고 제외
            if a.get('b') and a.get('c'):
                a['ch'] = round((a['c'] / a['b'] - 1) * 100, 1)
            if a.get('bj') and a.get('b') and a.get('c') and a['b'] - a['bj'] >= 0.3:
                a['roi'] = round((a['c'] - a['b']) / (a['b'] - a['bj']) * 100)
                a['gok'] = 1 if (a.get('bjn', 0) >= 3 and a['cjn'] >= 2 and a.get('cf') != 'low') else 0
            if len(tp) >= 3 and len(tv) >= 3:
                moves.append([rk, i, round(med(tp), 2), a['c'], round((a['c'] / med(tp) - 1) * 100, 1)])
            std = JSTD.get(rk, 85)
            if a['cj'] and a['cjn'] >= 2 and len(jp) >= 2 and tp:
                jr_now, jr_prev = round(a['cj'] / a['c'] * 100), round(med(jp) / med(tp) * 100)
                if jr_prev < std <= jr_now < 95:
                    newstd.append([rk, i, jr_prev, jr_now])
            upd += 1

    moves.sort(key=lambda x: -x[4])
    lab = lambda ms: f'{ms[0][:4]}.{ms[0][4:]}~{ms[-1][4:]}' if ms[0][:4] == ms[-1][:4] else f'{ms[0][:4]}.{ms[0][4:]}~{ms[-1][:4]}.{ms[-1][4:]}'
    data['changes'] = {'prev': lab(prev_months), 'cur': lab(months), 'up': [m for m in moves if m[4] > 0][:10],
                       'down': [m for m in reversed(moves) if m[4] < 0][:10], 'newstd': newstd[:15], 'n': len(moves)}
    first, last = months[0], months[-1]
    idx = reb_index(today)
    if idx:
        data['idx'] = idx
    data['nq'] = nq
    data['recent'] = f'{first[:4]}.{first[4:]}~{last[4:]}' if first[:4] == last[:4] else f'{first[:4]}.{first[4:]}~{last[:4]}.{last[4:]}'
    data['updated'] = datetime.now(timezone(timedelta(hours=9))).strftime('%Y-%m-%d')
    js = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    open('data.json', 'w', encoding='utf-8').write(js)
    tpl = open('template.html', encoding='utf-8').read()
    open('index.html', 'w', encoding='utf-8').write(tpl.replace('__DATA__', js.replace('</', '<\\/')))
    print(f'갱신 {upd}곳, 연결 안 된 단지 {stale}곳, 기간 {data["recent"]}, 분기 수 {nq}')


if __name__ == '__main__':
    main()
