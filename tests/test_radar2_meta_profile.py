"""No network, no database: profile contract and compatibility tests."""
import io
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "radar2"))
from meta_profile import PROFILE_FIELDS, profile_fields, record_observation, merge_observation
from instagram import discover
from instagram_official_pilot import acquire

AT = "2026-12-11T12:00:00Z"
RECENT = "2026-12-10T12:00:00Z"
CONTEXT = {"account_verified": True, "venue_name": "Teatro Estudio", "venue_entity_id": "teatro-estudio"}
CREDS = {"META_IG_USER_ID":"id", "META_ACCESS_TOKEN":"dummy", "META_GRAPH_VERSION":"v27.0"}

class ProfileTest(unittest.TestCase):
    def test_all_fields_single_request_preserve_media_limit(self):
        fixture = dict(id="123", name="Teatro Estudio", biography="Calle 7", website="https://example.org",
                       followers_count=0, follows_count=2, media_count=3,
                       profile_picture_url="https://s.cdninstagram.com/a", media={"data":[]})
        response = io.BytesIO(json.dumps({"business_discovery":fixture}).encode())
        response.status = 200
        with patch.dict(os.environ, CREDS), patch("instagram.urlopen", return_value=response) as call:
            out = discover("example")
        call.assert_called_once()
        from urllib.parse import parse_qs, urlsplit
        fields = parse_qs(urlsplit(call.call_args.args[0].full_url).query)["fields"][0]
        for field in PROFILE_FIELDS:
            self.assertIn(field, fields)
        self.assertIn("media.limit(12)",fields)
        self.assertIn("children.limit(3)",fields)
        self.assertEqual(out["status"],"NO_MEDIA_RETURNED")
        self.assertEqual(out["profile"]["followers_count"],0)

    def test_missing_and_invalid_are_not_zero(self):
        self.assertEqual(profile_fields({"followers_count":False,"follows_count":-1,
            "profile_picture_url":"https://example.org/a?access_token=x","biography":""}),{"biography":""})

    def test_states_and_identity_are_not_popularity(self):
        for followers in (0, 1000000):
            p={"id":"1","name":"Teatro Estudio","followers_count":followers}
            self.assertEqual(record_observation(p,CONTEXT,RECENT,AT)["signal"]["state"],"active")
            self.assertEqual(record_observation(p,{},RECENT,AT)["signal"]["state"],"monitor_review")
            self.assertEqual(record_observation(p,CONTEXT,"2026-01-01T12:00:00Z",AT)["signal"]["state"],"low_activity_review")
            self.assertEqual(record_observation(p,CONTEXT,None,AT)["signal"]["state"],"ND")

    def test_change_and_id_conflict(self):
        old=record_observation({"id":"1","name":"Teatro Estudio","biography":"A"},CONTEXT,RECENT,AT)
        cur=record_observation({"id":"2","name":"Teatro Estudio","biography":"B"},CONTEXT,RECENT,AT)
        merged=merge_observation(old,cur)
        self.assertEqual(merged["changed_fields"],["id","biography"])
        self.assertEqual(merged["last_observed_profile_change_at"],AT)
        self.assertTrue(merged["profile_identity_conflict"])
        self.assertEqual(merged["signal"]["state"],"monitor_review")
        self.assertTrue(merge_observation(merged,cur)["profile_identity_conflict"])

    def test_field_error_falls_back_without_extra_requests(self):
        fake=SimpleNamespace(docs={},proposals={})
        responses=[{"status":"OFFICIAL_API_ERROR","meta_error_code":100,"posts":[]},
                   {"status":"NO_MEDIA_RETURNED","posts":[]}]
        with patch.dict(os.environ,CREDS),patch("instagram_official_pilot.discover",side_effect=responses) as d:
            report=acquire(fake,set(),["a","b"],include_controls=False)
        self.assertEqual(report["queries_sent"],2)
        self.assertEqual(d.call_count,2)
        self.assertEqual(d.call_args_list[1].kwargs,{"include_profile":False})
        self.assertTrue(report["profile_field_fallback"])

if __name__=="__main__":
    unittest.main()
