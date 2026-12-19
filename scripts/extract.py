"""Read mihealth-api archives without loading credentials or writing to SQLite."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
import json
import math
from pathlib import Path
import sqlite3
from statistics import fmean, median
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from metrics import describe, rhythm, trend, paired


FIELDS = {'steps': ('steps',), 'calories': ('calories',), 'heart_rate': ('bpm', 'heart_rate'),
          'spo2': ('spo2',), 'stress': ('stress', 'stress_value'), 'weight': ('weight',)}
STAGES = {2: 'deep', 3: 'light', 4: 'rem', 5: 'awake'}
GOALS = {1: 'steps', 2: 'calories', 4: 'active_minutes'}


def number(x, low=0, high=math.inf):
    if type(x) not in (int, float):
        return False
    try:
        if not math.isfinite(x):
            return False
    except (OverflowError, TypeError):
        return False
    return low <= x <= high


def timestamp(x):
    return number(x, 1, 32503680000)  # Unix seconds, not milliseconds


def night(v, local):
    items = v.get('items')
    if not isinstance(items, list) or not items or v.get('is_uncomplete'):
        return None, 'empty_or_incomplete'
    parts = []
    for item in items:
        if not isinstance(item, dict):
            return None, 'bad_interval'
        a, b, state = (item.get(k) for k in ('start_time', 'end_time', 'state'))
        if not timestamp(a) or not timestamp(b) or b <= a or type(state) is not int or state not in STAGES:
            return None, 'bad_interval_or_state'
        parts.append((a, b, state))
    parts.sort()
    secs = Counter()
    end = parts[0][0]
    for a, b, state in parts:
        if a < end:
            return None, 'overlap'
        secs[STAGES[state]] += b - a
        end = b
    asleep = secs['deep'] + secs['light'] + secs['rem']
    if asleep < 3600:
        return None, 'short_episode'
    start = parts[0][0]
    bed, wake = v.get('bedtime'), v.get('device_wake_up_time')
    fallback = not (timestamp(bed) and timestamp(wake) and bed <= start and end <= wake)
    if fallback:
        bed, wake = start, end
    if wake - bed > 86400:
        return None, 'check_bounds'
    covered = asleep + secs['awake']
    out = {'bed': local(bed).isoformat(), 'wake': local(wake).isoformat(),
           'date': local(wake).date().isoformat(), 'bounds_from_items': fallback,
           'hours': asleep / 3600, 'awake_min': secs['awake'] / 60,
           'gap_min': (wake - bed - covered) / 60,
           'efficiency_pct': 100 * asleep / covered if covered == wake - bed else None}
    for stage in ('light', 'deep', 'rem'):
        out[stage + '_pct'] = 100 * secs[stage] / asleep
    for field in ('avg_hr', 'avg_hrv', 'avg_spo2', 'min_spo2', 'avg_breath'):
        x = v.get(field)
        out[field] = x if number(x, 0.001, 100 if 'spo2' in field else math.inf) else None
    return out, None


def archive(db, zone, height):
    def local(ts):
        return datetime.fromtimestamp(ts, zone)

    db.execute('PRAGMA query_only=ON')
    db.execute('PRAGMA trusted_schema=OFF')
    db.execute('BEGIN')
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if 'dedup' not in tables:
        raise ValueError('缺少 mihealth-api 的 dedup 表；请提供已完成同步的归档。')
    counts = {}
    for table in ('records', 'dedup'):
        if table in tables:
            counts[table] = {f'{f}/{k}': n for f, k, n in db.execute(
                f'SELECT family,key,count(*) FROM {table} GROUP BY family,key')}
    if not counts['dedup']:
        raise ValueError('dedup 为空；不能把无记录解释为零活动。')
    coverage = defaultdict(set)
    skipped = Counter()
    days = defaultdict(dict)
    values = defaultdict(lambda: defaultdict(list))
    hourly = defaultdict(list)
    stand = defaultdict(set)
    o2 = defaultdict(list)
    sessions, goals, sports = [], [], []
    query = """SELECT family,key,ts,value FROM dedup
               WHERE family IN ('fitness','sport','goal') ORDER BY family,key,ts"""
    for family, key, ts, raw in db.execute(query):
        label = f'{family}/{key}'
        if not timestamp(ts):
            skipped[label + ':timestamp'] += 1
            continue
        t = local(ts)
        day = t.date().isoformat()
        coverage[label].add(day)
        try:
            v = json.loads(raw)
        except (ValueError, TypeError):
            v = None
        if not isinstance(v, dict):
            skipped[label + ':json'] += 1
            continue
        if family == 'sport':
            workout = {'date': day, 'type': key}
            for field in ('duration', 'distance'):
                if number(v.get(field)):
                    workout[field] = v[field]
            sports.append(workout)
        elif key == 'goal':
            row = {'utc_date': datetime.fromtimestamp(ts, ZoneInfo('UTC')).date().isoformat(),
                   'source': family}
            items = v.get('goal_items')
            if isinstance(items, list):
                for it in items:
                    field = it.get('field') if isinstance(it, dict) else None
                    if type(field) is int and field in GOALS:
                        row[GOALS[field]] = it
            row['stand'] = v.get('stand_goal')
            goal = {'utc_date': row['utc_date'], 'source': family}
            for k in (*GOALS.values(), 'stand'):
                it = row.get(k)
                if not isinstance(it, dict):
                    continue
                a, target = it.get('achieved_value'), it.get('target_value')
                if number(a) and number(target) and target > 0:
                    goal[k] = {'actual': a, 'target': target, 'met': a >= target}
            goals.append(goal)
        elif family != 'fitness':
            continue
        elif key in FIELDS:
            x = next((v.get(k) for k in FIELDS[key] if number(v.get(k))), None)
            if (x is None or (key in ('heart_rate', 'weight', 'spo2') and x == 0)
                    or (key == 'spo2' and x > 100)):
                skipped[label + ':value'] += 1
                continue
            if key in ('steps', 'calories'):
                days[day][key] = days[day].get(key, 0) + x
            else:
                values[key][day].append(x)
                if key == 'heart_rate':
                    hourly[day, t.hour].append(x)
                elif key == 'spo2' and t.hour < 7:
                    o2[day].append(x)
        elif key == 'valid_stand':
            a, b = v.get('start_time'), v.get('end_time')
            if not timestamp(a) or not timestamp(b) or not 0 < b - a <= 86400:
                skipped[label + ':window'] += 1
                continue
            while a < b:
                at = local(a)
                stand[at.date().isoformat()].add((at.hour, at.fold))
                a = at.replace(minute=0, second=0, microsecond=0).timestamp() + 3600
        elif key == 'sleep':
            session, reason = night(v, local)
            if reason:
                skipped[label + ':' + reason] += 1
            else:
                sessions.append(session)
        elif key == 'intensity':
            days[day]['intensity_events'] = days[day].get('intensity_events', 0) + 1
        elif key == 'headset' and isinstance(v.get('high'), bool):
            days[day]['headset_high'] = days[day].get('headset_high', 0) + int(v['high'])
            days[day]['headset_n'] = days[day].get('headset_n', 0) + 1

    for k, by_date in values.items():
        for day, xs in by_date.items():
            days[day][k] = median(xs) if k == 'weight' else fmean(xs)
            days[day][k + '_n'] = len(xs)
            if k == 'weight' and height:
                days[day]['bmi'] = days[day][k] / (height / 100) ** 2
    for day, stand_hours in stand.items():
        days[day]['stand_hours'] = len(stand_hours)
    hr_hours = Counter(day for day, h in hourly)
    for day in days:
        days[day]['hr_hours'] = hr_hours[day]
        days[day]['coverage_proxy'] = hr_hours[day] >= 20
    for day, xs in o2.items():
        days[day]['night_spo2'] = oxygen(xs)
    primary = {}
    for s in sorted(sessions, key=lambda s: s['hours'], reverse=True):
        primary.setdefault(s['date'], s)
    nights = [primary[k] for k in sorted(primary)]
    if len(sessions) > len(nights):
        skipped['sleep:additional_episodes'] = len(sessions) - len(nights)
    # Keep rhythm on complete local days; partial first/last days bias the
    # fixed day and night windows and break 24 h circadian assumptions.
    hours = {k: fmean(v) for k, v in hourly.items()
             if days[k[0]].get('coverage_proxy')}
    series = {}
    for key in ('steps', 'calories', 'heart_rate', 'spo2', 'stress', 'stand_hours',
                'intensity_events', 'weight', 'bmi'):
        series[key] = {d: days[d][key] for d in sorted(days) if key in days[d]
                       and (key in ('weight', 'bmi') or days[d]['coverage_proxy'])}
    for key in ('hours', 'efficiency_pct', 'deep_pct', 'rem_pct', 'light_pct',
                'awake_min', 'avg_hr', 'avg_hrv', 'avg_breath', 'avg_spo2', 'min_spo2'):
        series[key] = {s['date']: s[key] for s in nights if s[key] is not None}
    steps = list(series['steps'].values())
    return {'timezone': str(zone), 'rows': counts,
            'coverage': {k: {'days': len(v), 'first': min(v), 'last': max(v)} for k, v in coverage.items()},
            'excluded': skipped, 'daily': days, 'nights': nights, 'goals': goals, 'sports': sports,
            'stand_conflict': bool(stand and any('stand' in g for g in goals)
                                   and not any(g['stand']['actual'] for g in goals if 'stand' in g)),
            'summary': {k: describe(list(v.values())) for k, v in series.items()},
            'steps_days_below_4000': sum(x < 4000 for x in steps) if steps else None,
            'hr_rhythm': rhythm(hours), 'night_spo2': oxygen([x for xs in o2.values() for x in xs]),
            'night_spo2_days_below_90': sum(min(xs) < 90 for xs in o2.values()) if o2 else None,
            'trends': {k: trend(list(v.values())) for k, v in series.items() if len(v) >= 10},
            'correlations': {a + '/' + b: paired(series[a], series[b]) for a, b in
                             [('steps', 'stress'), ('hours', 'steps'), ('avg_hr', 'avg_hrv')]}}


def oxygen(xs):
    if not xs:
        return None
    return {'n': len(xs), 'mean': fmean(xs), 'min': min(xs),
            'below_90': sum(x < 90 for x in xs), 'below_94': sum(x < 94 for x in xs)}


def main():
    parser = argparse.ArgumentParser(description='只读汇总小米运动健康 SQLite 数据，输出 JSON。')
    parser.add_argument('db', type=Path)
    parser.add_argument('--tz', required=True, help='IANA 时区，例如 Asia/Shanghai')
    parser.add_argument('--height-cm', type=float, help='经本人确认的身高（厘米）')
    args = parser.parse_args()
    if args.height_cm is not None and not number(args.height_cm, 30, 300):
        parser.error('请核实身高单位，使用厘米。')
    try:
        uri = args.db.resolve(strict=True).as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as db:
            data = archive(db, ZoneInfo(args.tz), args.height_cm)
        print(json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2))
    except (OSError, sqlite3.Error, ValueError, ZoneInfoNotFoundError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
