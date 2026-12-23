import os
import json
import time
import random
import asyncio
import textwrap
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import edge_tts
from gtts import gTTS
from google import genai
from google.genai import types
from moviepy.editor import VideoFileClip, AudioFileClip, ImageClip, CompositeVideoClip

# Tương thích moviepy==1.0.3 nếu môi trường cài Pillow >= 10.0.0
if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.Resampling.LANCZOS

B_ROLL_DIR = "b_roll_videos"
OUTPUT_DIR = "output"
FONT_PATH = "fonts/Montserrat-Bold.ttf"
VOICE = "vi-VN-NamMinhNeural"  # Đổi sang "vi-VN-HoaiMyNeural" nếu muốn dùng giọng nữ

os.makedirs(OUTPUT_DIR, exist_ok=True)


def generate_content_package(topic: str) -> dict:
    """Dùng Gemini sinh kịch bản voice-over và caption tối ưu riêng cho Facebook Reels và Instagram Reels"""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Thiếu GEMINI_API_KEY trong biến môi trường.")

    client = genai.Client(api_key=api_key)
    prompt = f"""
    Bạn là sinh viên ngành Kỹ thuật phần mềm xây dựng kênh 'Học và làm'.
    Chủ đề hôm nay: '{topic}'.
    Trả về một đối tượng JSON hợp lệ gồm đúng 3 trường:
- "voiceover_script": Đoạn văn bản 40-55 từ (khoảng 18-22 giây đọc) để chuyển thành giọng nói tiếng Việt. Văn phong chân thành, sâu lắng, truyền cảm hứng thực tế, không chứa emoji hay ký tự đặc biệt.
- "fb_caption": Bài viết ngắn chia sẻ giá trị sâu hơn cho Facebook Reels kèm lời kêu gọi bình luận và 4 hashtag.
- "ig_caption": Caption súc tích cho Instagram Reels kèm 8 hashtag chuyên ngành học tập & IT.
    """

   models = ["gemini-3.5-flash-lite"]
    wait_times = [10, 20, 30, 45, 60]
    last_error = None

    for model_name in models:
        for attempt, wait_sec in enumerate(wait_times, start=1):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json"),
                )
                return json.loads(response.text)
            except Exception as e:
                last_error = e
                print(f"Model {model_name} lần {attempt} lỗi: {e}. Đợi {wait_sec} giây rồi thử lại...")
                time.sleep(wait_sec)

    raise RuntimeError(f"Không thể gọi Gemini sau nhiều lần thử: {last_error}")


async def _generate_tts(text: str, output_audio: str):
    """Tạo file giọng nói: ưu tiên edge-tts (tự thử lại 2 giọng), lỗi thì tự chuyển sang gTTS."""
    voices = [VOICE, "vi-VN-HoaiMyNeural"]
    for attempt in range(2):
        voice = voices[attempt % len(voices)]
        try:
            communicate = edge_tts.Communicate(text, voice, rate="+4%")
            await communicate.save(output_audio)
            print(f"Đã tạo audio thành công bằng edge-tts ({voice}).")
            return
        except Exception as e:
            print(f"edge-tts lỗi ({voice}): {e}. Đang thử lại...")
            await asyncio.sleep(2)

    print("Microsoft chặn edge-tts trên IP này, tự động chuyển sang dùng gTTS (Google)...")
    tts = gTTS(text=text, lang="vi")
    tts.save(output_audio)
    print("Đã tạo audio thành công bằng gTTS!")


def _create_subtitle_frame(text: str, width=1080, height=1920) -> np.ndarray:
    """Vẽ khung chữ căn giữa màn hình dọc 9:16 bằng Pillow"""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    try:
        font = ImageFont.truetype(FONT_PATH, size=54)
    except IOError:
        font = ImageFont.load_default()

    lines = textwrap.wrap(text, width=28)
    line_height = 72
    total_height = len(lines) * line_height
    y_start = (height - total_height) // 2

    # Nền bo góc bán trong suốt giúp chữ rõ nét trên mọi cảnh nền
    pad = 45
    draw.rounded_rectangle(
        [75, y_start - pad, width - 75, y_start + total_height + pad],
        radius=28,
        fill=(15, 23, 42, 160),
    )

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font)
        text_w = bbox[2] - bbox[0]
        x = (width - text_w) // 2
        y = y_start + i * line_height
        draw.text((x, y), line, font=font, fill=(255, 255, 255, 255))

    return np.array(img)


def render_reel(topic: str, output_filename="final_reel.mp4") -> dict:
    content = generate_content_package(topic)
    script = content["voiceover_script"]

    audio_path = os.path.join(OUTPUT_DIR, "voice.mp3")
    asyncio.run(_generate_tts(script, audio_path))

    videos = [
        f for f in os.listdir(B_ROLL_DIR) if f.lower().endswith((".mp4", ".mov"))
    ]
    if not videos:
        raise FileNotFoundError(
            "Thư mục b_roll_videos/ đang trống. Hãy thêm ít nhất 1 video nền (.mp4)!"
        )

    bg_path = os.path.join(B_ROLL_DIR, random.choice(videos))
    audio_clip = AudioFileClip(audio_path)
    video_clip = VideoFileClip(bg_path).without_audio()
    final_video = None

    try:
        duration = audio_clip.duration + 0.6

        if video_clip.duration < duration:
            video_clip = video_clip.loop(duration=duration)
        else:
            video_clip = video_clip.subclip(0, duration)

        # Chuẩn hóa chính xác tỷ lệ dọc 1080x1920
        video_clip = video_clip.resize(height=1920)
        if video_clip.w >= 1080:
            center_x = video_clip.w // 2
            video_clip = video_clip.crop(x1=center_x - 540, x2=center_x + 540)
        else:
            video_clip = video_clip.resize(width=1080)
            if video_clip.h > 1920:
                center_y = video_clip.h // 2
                video_clip = video_clip.crop(y1=center_y - 960, y2=center_y + 960)

        subtitle_clip = ImageClip(_create_subtitle_frame(script)).set_duration(duration)
        final_video = CompositeVideoClip([video_clip, subtitle_clip]).set_audio(audio_clip)

        output_path = os.path.join(OUTPUT_DIR, output_filename)
        final_video.write_videofile(
            output_path,
            fps=30,
            codec="libx264",
            audio_codec="aac",
            threads=4,
            logger=None,
        )
    finally:
        if final_video is not None:
            final_video.close()
        video_clip.close()
        audio_clip.close()

    content["video_path"] = output_path
    return content