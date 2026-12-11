"""Read-only profile signals; never an eligibility or publication gate."""
import re
import unicodedata
from datetime import datetime
from urllib.parse import urlsplit, parse_qsl

PROFILE_FIELDS = ("id", "name", "biography", "website", "followers_count",
                  "follows_count", "media_count", "profile_picture_url")


def safe_url(value, image=False):
    if not isinstance(value, str) or len(value) > 4096:
        return None
    if value == "":
        return ""
    try:
        p = urlsplit(value)
        if p.scheme not in ("https", "http") or not p.hostname or p.username or p.password:
            return None
        if any(k.lower() in ("access_token", "appsecret_proof") for k, _ in parse_qsl(p.query)):
            return None
        if image and (p.scheme != "https" or not p.hostname.endswith((".cdninstagram.com", ".fbcdn.net"))):
            return None
        return value
    except ValueError:
        return None


def profile_fields(discovery):
    if not isinstance(discovery, dict):
        return {}
    out = {}
    for key in PROFILE_FIELDS:
        val = discovery.get(key)
        if key.endswith("_count"):
            if type(val) is int and val >= 0:
                out[key] = val
        elif key in ("website", "profile_picture_url"):
            url = safe_url(val, image=key == "profile_picture_url")
            if url is not None:
                out[key] = url
        elif key == "id":
            if isinstance(val, str) and re.fullmatch(r"[0-9]{1,40}", val):
                out[key] = val
        elif isinstance(val, str):
            out[key] = val[:4000]
    return out


def normalized(value):
    return "".join(c for c in unicodedata.normalize("NFKD", str(value or "").casefold())
                   if c.isalnum() and not unicodedata.combining(c))


def signal(profile, preflight, latest, checked_at):
    """A conservative editorial hint; followers are context, not a popularity gate."""
    days = None
    try:
        observed = datetime.fromisoformat(str(checked_at).replace("Z", "+00:00"))
        posted = datetime.fromisoformat(str(latest).replace("Z", "+00:00"))
        if observed.tzinfo and posted.tzinfo and observed >= posted:
            days = (observed - posted).days
    except (ValueError, TypeError, OverflowError):
        pass
    name = normalized(profile.get("name"))
    known = {normalized(preflight.get(k)) for k in ("name", "venue_name")} - {""}
    name_match = "match" if name and name in known else "not_exact" if name and known else "unknown"
    linked = preflight.get("account_verified") is True
    if not profile:
        state = "ND"
    elif days is None:
        state = "ND"
    elif days > 90:
        state = "low_activity_review"
    elif days > 30 or not linked or name_match != "match":
        state = "monitor_review"
    else:
        state = "active"
    return {"schema": "radar2-profile-signal-v1", "state": state,
            "days_since_latest_post": days, "accepted_crosswalk": linked,
            "name_match": name_match, "followers_count": profile.get("followers_count"),
            "bio_present": bool(profile.get("biography")) if "biography" in profile else None,
            "profile_fields_returned": len(profile),
            "recommendation": ("continue_monitoring" if state == "active" else
                               "review_monitoring" if state == "low_activity_review" else
                               "continue_pending_review"),
            "entity_id": preflight.get("venue_entity_id")}


def record_observation(profile, preflight, latest, checked_at):
    return {"schema": "radar2-meta-profile-v1", "observed_at": checked_at,
            "fields": profile, "missing_fields": [k for k in PROFILE_FIELDS if k not in profile],
            "signal": signal(profile, preflight, latest, checked_at)}


def merge_observation(previous, current):
    """Keep latest successful snapshot; compare stable text only, not temporary URLs."""
    fields = current["fields"]
    old = (previous or {}).get("fields", {})
    keys = ("id", "name", "biography", "website")
    changed = [k for k in keys if k in old and k in fields and old[k] != fields[k]]
    out = dict(current, last_observed_profile_change_at=(current["observed_at"] if changed
               else (previous or {}).get("last_observed_profile_change_at")),
               changed_fields=changed)
    # Missing fields remain unknown; the historical run retains earlier observations.
    reference_id = (previous or {}).get("first_observed_id") or old.get("id") or fields.get("id")
    out["first_observed_id"] = reference_id
    out["profile_identity_conflict"] = bool((previous or {}).get("profile_identity_conflict") or
        (reference_id and fields.get("id") and reference_id != fields["id"]))
    if out["profile_identity_conflict"]:
        out["signal"] = dict(out["signal"], state="monitor_review", recommendation="continue_pending_review")
    return out
