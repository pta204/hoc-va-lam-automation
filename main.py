import os
import json
import time
import requests
import cloudinary
import cloudinary.uploader
from video_engine import render_reel

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True,
)

FB_PAGE_ID = os.getenv("FB_PAGE_ID")
FB_ACCESS_TOKEN = os.getenv("FB_ACCESS_TOKEN")
IG_USER_ID = os.getenv("IG_USER_ID")


def pop_next_topic(file_path="topics.json"):
    with open(file_path, "r", encoding="utf-8") as f:
        topics = json.load(f)
    if not topics:
        return None
    topic = topics.pop(0)
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(topics, f, ensure_ascii=False, indent=2)
    return topic


def upload_video(local_path: str) -> str:
    if not all([
        os.getenv("CLOUDINARY_CLOUD_NAME"),
        os.getenv("CLOUDINARY_API_KEY"),
        os.getenv("CLOUDINARY_API_SECRET"),
    ]):
        raise RuntimeError("Thiếu cấu hình Cloudinary trong biến môi trường.")

    res = cloudinary.uploader.upload(
        local_path, resource_type="video", folder="hoc_va_lam_auto"
    )
    return res["secure_url"]


def post_facebook(video_url: str, caption: str):
    if not (FB_PAGE_ID and FB_ACCESS_TOKEN):
        print("[Facebook]: Bỏ qua do thiếu FB_PAGE_ID hoặc FB_ACCESS_TOKEN.")
        return

    url = f"https://graph.facebook.com/v21.0/{FB_PAGE_ID}/videos"
    res = requests.post(
        url,
        data={
            "file_url": video_url,
            "description": caption,
            "access_token": FB_ACCESS_TOKEN,
        },
        timeout=60,
    ).json()
    print("[Facebook]:", res)


def _wait_ig_container(creation_id: str, max_attempts=12, interval=5) -> bool:
    url = f"https://graph.facebook.com/v21.0/{creation_id}"
    for _ in range(max_attempts):
        status_res = requests.get(
            url,
            params={
                "fields": "status_code,status",
                "access_token": FB_ACCESS_TOKEN,
            },
            timeout=30,
        ).json()

        status_code = status_res.get("status_code")
        if status_code == "FINISHED":
            return True
        if status_code in ("ERROR", "EXPIRED"):
            print("[Instagram Container Error]:", status_res)
            return False

        time.sleep(interval)

    print("[Instagram Error]: Quá thời gian chờ Meta xử lý video.")
    return False


def post_instagram(video_url: str, caption: str):
    if not (IG_USER_ID and FB_ACCESS_TOKEN):
        print("[Instagram]: Bỏ qua do thiếu IG_USER_ID hoặc FB_ACCESS_TOKEN.")
        return

    create_res = requests.post(
        f"https://graph.facebook.com/v21.0/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "access_token": FB_ACCESS_TOKEN,
        },
        timeout=60,
    ).json()

    creation_id = create_res.get("id")
    if not creation_id:
        print("[Instagram Error]:", create_res)
        return

    if _wait_ig_container(creation_id):
        pub_res = requests.post(
            f"https://graph.facebook.com/v21.0/{IG_USER_ID}/media_publish",
            data={
                "creation_id": creation_id,
                "access_token": FB_ACCESS_TOKEN,
            },
            timeout=60,
        ).json()
        print("[Instagram]:", pub_res)


if __name__ == "__main__":
    topic = pop_next_topic()
    if not topic:
        print("Danh sách topics.json đã trống.")
        exit(0)

    print(f"Đang xử lý chủ đề: {topic}")
    package = render_reel(topic)
    public_url = upload_video(package["video_path"])
    print(f"Video Public URL: {public_url}")

    post_facebook(public_url, package["fb_caption"])
    post_instagram(public_url, package["ig_caption"])