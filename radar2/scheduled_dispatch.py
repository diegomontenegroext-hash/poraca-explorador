"""Validate a scheduled dispatch before any acquisition. No I/O or database access."""
from datetime import datetime, timedelta

def resolve_vercel_slot(inputs, slots, zone, now, dispatch):
    if set(inputs) != {'origin','slot_date','slot_label','mode'} or inputs['origin'] != 'vercel_primary':
        raise ValueError('INVALID_VERCEL_DISPATCH_ORIGIN')
    label, mode, day = inputs['slot_label'], inputs['mode'], inputs['slot_date']
    if label not in slots or slots[label][0] != mode:
        raise ValueError('INVALID_VERCEL_SLOT_MODE')
    try:
        date = datetime.strptime(day, '%Y-%m-%d')
    except (TypeError, ValueError) as exc:
        raise ValueError('INVALID_VERCEL_SLOT_DATE') from exc
    if date.date().isoformat() != day:
        raise ValueError('INVALID_VERCEL_SLOT_DATE')
    if now.tzinfo is None or dispatch.tzinfo is None:
        raise ValueError('UNZONED_VERCEL_DISPATCH')
    nominal = datetime(date.year,date.month,date.day,slots[label][1],27,tzinfo=zone)
    lag = dispatch - nominal
    if not timedelta(0) <= lag <= timedelta(minutes=90) or dispatch > now + timedelta(minutes=2) or now - nominal >= timedelta(hours=18):
        raise ValueError('VERCEL_DISPATCH_OUTSIDE_WINDOW')
    return dict(slot=f'{day}/{label}',mode=mode,origin='vercel_primary',
                nominal_at=nominal.isoformat(),dispatch_created_at=dispatch.astimezone(zone).isoformat())
