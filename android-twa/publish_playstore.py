#!/usr/bin/env python3
"""
Official Google Play Developer Publishing API (androidpublisher v3) uploader for Dream Team.

Usage:
    python android-twa/publish_playstore.py \
        --aab play-store-release/dreamteam-2027-v1.4.0-vc12.aab \
        --track alpha \
        --release-name "1.4.0 (12) - Activity Rings, Heatmap & Duels"
"""
import argparse
import json
import os
import sys

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/androidpublisher"]
DEFAULT_PACKAGE = "dream.team"
DEFAULT_KEY = os.path.join("play-store-release", "play-service-account.json")
DEFAULT_NOTES = os.path.join("android-twa", "release-notes.json")


def load_release_notes(notes_path: str):
    """Load en-US and th release notes from release-notes.json (capped at 500 chars each)."""
    notes = []
    if os.path.exists(notes_path):
        with open(notes_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            # Supports {"en-US": "...", "th": "..."} or {"releases": [...]}
            if "en-US" in data or "th" in data:
                for lang in ("th", "en-US"):
                    txt = str(data.get(lang) or "").strip()
                    if txt:
                        notes.append({"language": lang, "text": txt[:500]})
            elif isinstance(data.get("notes"), dict):
                for lang in ("th", "en-US"):
                    txt = str(data["notes"].get(lang) or "").strip()
                    if txt:
                        notes.append({"language": lang, "text": txt[:500]})
    if not notes:
        notes = [
            {
                "language": "th",
                "text": (
                    "• ใหม่! Activity Rings 3 วงแหวนประจำวัน (ออกกำลังกาย / ก้าวเดิน / ดื่มน้ำ)\n"
                    "• ตาราง Heatmap 365 วัน, 80% Risk Radar + สะกิดเพื่อน และดวล 1v1 รายสัปดาห์\n"
                    "• การ์ดแชร์ Weekly Wrapped 9:16 และ AI Weekly Health Coach\n"
                    "• รองรับ Offline Queue, Haptic Feedback และ Quick Log Bottom Sheet"
                )[:500],
            },
            {
                "language": "en-US",
                "text": (
                    "• New iOS-style 3 Activity Rings (Workout, Steps, Hydration)\n"
                    "• 365-Day Activity Heatmap, 80% Risk Radar & Buddy Nudge, and 1v1 Weekly Duels\n"
                    "• Shareable 9:16 Weekly Wrapped card & AI Weekly Health Coach\n"
                    "• Offline Workout Queue, Haptic Feedback, and Quick Log Bottom Sheet"
                )[:500],
            },
        ]
    return notes


def publish_aab(
    aab_path: str,
    package_name: str = DEFAULT_PACKAGE,
    track: str = "alpha",
    key_path: str = DEFAULT_KEY,
    release_name: str = "",
    status: str = "completed",
    notes_path: str = DEFAULT_NOTES,
):
    if not os.path.exists(key_path):
        raise FileNotFoundError(f"Service account key not found: {key_path}")
    if not os.path.exists(aab_path):
        raise FileNotFoundError(f"AAB file not found: {aab_path}")

    creds = service_account.Credentials.from_service_account_file(key_path, scopes=SCOPES)
    service = build("androidpublisher", "v3", credentials=creds, cache_discovery=False)

    print(f"[1/4] Creating Play Store edit for {package_name}...")
    edit = service.edits().insert(body={}, packageName=package_name).execute()
    edit_id = edit["id"]
    print(f"      edit_id = {edit_id}")

    print(f"[2/4] Uploading AAB: {aab_path} ({os.path.getsize(aab_path):,} bytes)...")
    media = MediaFileUpload(aab_path, mimetype="application/octet-stream", resumable=True)
    bundle = service.edits().bundles().upload(
        packageName=package_name,
        editId=edit_id,
        media_body=media,
    ).execute()
    version_code = bundle["versionCode"]
    print(f"      Uploaded versionCode = {version_code} (sha256={bundle.get('sha256', '')[:16]}...)")

    release_body = {
        "name": (release_name or f"Release vc{version_code}")[:50],
        "versionCodes": [str(version_code)],
        "status": status,
        "releaseNotes": load_release_notes(notes_path),
    }

    print(f"[3/4] Updating track '{track}' with status='{status}'...")
    track_res = service.edits().tracks().update(
        packageName=package_name,
        editId=edit_id,
        track=track,
        body={"track": track, "releases": [release_body]},
    ).execute()
    print(f"      Track updated: {track_res.get('track')} -> {release_body['name']}")

    print(f"[4/4] Committing edit {edit_id} to Google Play...")
    commit_res = service.edits().commit(
        packageName=package_name,
        editId=edit_id,
        changesNotSentForReview=False,
    ).execute()
    print(f"SUCCESS! Committed edit {commit_res.get('id')} to Google Play ({package_name}, track={track}, vc={version_code}).")
    return commit_res


def main():
    p = argparse.ArgumentParser(description="Upload signed AAB to Google Play via official Publishing API")
    p.add_argument("--aab", required=True, help="Path to signed .aab file")
    p.add_argument("--package", default=DEFAULT_PACKAGE)
    p.add_argument("--track", default="alpha", help="internal | alpha | beta | production")
    p.add_argument("--key", default=DEFAULT_KEY)
    p.add_argument("--release-name", default="")
    p.add_argument("--status", default="completed", help="completed | draft | halted | inProgress")
    p.add_argument("--notes", default=DEFAULT_NOTES)
    args = p.parse_args()
    publish_aab(
        aab_path=args.aab,
        package_name=args.package,
        track=args.track,
        key_path=args.key,
        release_name=args.release_name,
        status=args.status,
        notes_path=args.notes,
    )


if __name__ == "__main__":
    main()
