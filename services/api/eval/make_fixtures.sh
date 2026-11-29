#!/bin/sh
# Regenerate the synthetic evaluation fixtures (macOS: needs `say`, ffmpeg, Pillow).
# The outputs are committed, so running the evaluation does not need these tools.
set -eu
cd "$(dirname "$0")/fixtures"
FONT_ZH=/System/Library/Fonts/Hiragino\ Sans\ GB.ttc
FONT_EN=/System/Library/Fonts/Helvetica.ttc

uv run --project ../.. python - "$FONT_EN" "$FONT_ZH" <<'PY'
import sys
from PIL import Image, ImageDraw, ImageFont
en, zh = sys.argv[1], sys.argv[2]
def font(path, size): return ImageFont.truetype(path, size)

# A market stall with a sign.
img = Image.new("RGB", (640, 480), (135, 190, 235)); d = ImageDraw.Draw(img)
d.rectangle([0, 330, 640, 480], fill=(110, 160, 80))
d.rectangle([80, 200, 560, 340], fill=(150, 100, 60))
for x in range(110, 540, 55): d.ellipse([x, 250, x + 45, 295], fill=(200, 30, 40))
d.rectangle([140, 60, 500, 170], fill=(250, 245, 230), outline=(60, 60, 60), width=4)
d.text((165, 75), "FARMERS MARKET", font=font(en, 40), fill=(20, 80, 30))
d.text((200, 125), "Apples $3 / lb", font=font(en, 30), fill=(150, 20, 20))
img.save("photo_market_en.jpg", quality=88)

# A birthday cake with a Chinese greeting.
img = Image.new("RGB", (640, 480), (255, 236, 240)); d = ImageDraw.Draw(img)
d.rectangle([170, 260, 470, 400], fill=(250, 250, 250), outline=(220, 120, 150), width=6)
for x in range(200, 460, 50):
    d.rectangle([x, 200, x + 10, 260], fill=(90, 160, 230)); d.ellipse([x - 4, 180, x + 14, 205], fill=(255, 180, 0))
d.text((150, 50), "生日快乐，米娅！", font=font(zh, 52), fill=(200, 40, 90))
d.text((250, 120), "6 岁", font=font(zh, 44), fill=(200, 40, 90))
img.save("photo_birthday_zh.jpg", quality=88)

# A café receipt.
img = Image.new("RGB", (420, 600), (252, 252, 248)); d = ImageDraw.Draw(img)
lines = ["CORNER CAFE", "2026-11-21  09:14", "", "COFFEE        4.50", "BAGEL         3.25", "", "TOTAL         7.75", "", "THANK YOU"]
for i, line in enumerate(lines): d.text((40, 40 + i * 55), line, font=font(en, 30), fill=(30, 30, 30))
img.save("photo_receipt.jpg", quality=88)
PY

say -v Samantha -o narration_en.aiff "Remind me that Mia's swimming lesson moved to Thursday at four thirty."
ffmpeg -loglevel error -y -i narration_en.aiff -c:a aac -b:a 64k audio_voice_memo_en.m4a
say -v Tingting -o narration_zh.aiff "今天下午我们带米娅去公园放风筝，她玩得很开心。"
ffmpeg -loglevel error -y -i narration_zh.aiff -c:a aac -b:a 64k audio_voice_memo_zh.m4a
say -v Samantha -o picnic.aiff "We are having a picnic in the park with Mia. She brought her red kite."
ffmpeg -loglevel error -y -f lavfi -i "color=c=0x6db35a:s=640x360:d=6" -i picnic.aiff \
  -vf "drawtext=fontfile=$FONT_EN:text='PARK PICNIC':fontsize=56:fontcolor=white:x=(w-tw)/2:y=80,drawtext=fontfile=$FONT_EN:text='Saturday':fontsize=36:fontcolor=white:x=(w-tw)/2:y=170" \
  -c:v libx264 -pix_fmt yuv420p -c:a aac -b:a 64k -shortest video_picnic.mp4
rm -f narration_en.aiff narration_zh.aiff picnic.aiff
ls -l
