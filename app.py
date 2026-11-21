import os
import re
import shutil
import tempfile
import numpy as np
import soundfile as sf
import whisper
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Vishing Real-Time Chunk Analyzer")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# تحميل نموذج Whisper مرة واحدة عند تشغيل السيرفر
whisper_model = whisper.load_model("base")
CHUNK_DURATION_SEC = 5.0


def split_sentences_with_speaker(text: str, last_speaker: str = "المتصل"):
    """
    تقسيم النص عند انتهاء كل جملة (؟ . !) وتحديد المتحدث (المتصل / المستقبل)
    """
    clean_text = text.strip()
    if not clean_text:
        return [], last_speaker

    raw_parts = re.split(r'(?<=[؟?!.])\s+', clean_text)
    sentences = [p.strip() for p in raw_parts if p.strip()]

    receiver_starters = (
        "وش", "ايش", "إيش", "ليش", "كيف", "مين", "من معي", "ما فهمت",
        "ألو", "الو", "نعم", "لا", "طيب", "تمام", "صحيح", "متأكد", "يعني", "شلون"
    )

    turns = []
    current_speaker = last_speaker

    for idx, sentence in enumerate(sentences):
        words = sentence.split()
        is_short_reply = len(words) <= 7 and (
            sentence.endswith("؟") or sentence.endswith("?") or sentence.startswith(receiver_starters)
        )

        if idx == 0:
            if is_short_reply and last_speaker == "المتصل":
                current_speaker = "المستقبل"
            else:
                current_speaker = "المتصل"
        else:
            prev_sentence = sentences[idx - 1]
            if prev_sentence.endswith(("؟", "?")) or is_short_reply:
                current_speaker = "المستقبل" if current_speaker == "المتصل" else "المتصل"
            elif current_speaker == "المستقبل":
                current_speaker = "المتصل"

        turns.append({
            "speaker": current_speaker,
            "text": sentence
        })

    return turns, current_speaker


def evaluate_segment_risk(cumulative_text: str):
    """
    تقييم نسبة الخطر والتكتيكات بناءً على النص المستخرج فعلياً
    """
    tactics = []
    score = 10
    text = cumulative_text.lower()

    impersonation_terms = [
        "بنك", "البنك", "مصرف", "الراجحي", "الأهلي", "الاهلي", "الإنماء",
        "المركزي", "أبشر", "ابشر", "نفاذ", "مؤسسة النقد", "خدمة العملاء", "موظف"
    ]
    if any(term in text for term in impersonation_terms):
        score += 28
        tactics.append("انتحال صفة")

    financial_otp_terms = [
        "رمز", "كود", "تحقق", "otp", "الرقم السري", "كلمة المرور",
        "تحول", "تحويل", "حساب", "بطاقة", "رسوم", "رسون", "مبلغ", "دينار", "ريال", "دولار"
    ]
    if any(term in text for term in financial_otp_terms):
        score += 32
        tactics.append("طلب تحويل / بيانات")

    urgency_lure_terms = [
        "الحين", "فوراً", "فورا", "الان", "الآن", "بكرة", "بكره", "اليوم",
        "إيقاف", "ايقاف", "تجميد", "مبروك", "ربحت", "السحب", "جائزة", "اوتماتيكي", "أوتوماتيكي"
    ]
    if any(term in text for term in urgency_lure_terms):
        score += 22
        tactics.append("استعجال / إغراء")

    if text.strip() and score == 10:
        score = 15

    risk_percentage = min(score, 98)

    if risk_percentage >= 70:
        status = "danger"
        label = "خطرة"
        threat = "تحذير عالي الخطورة: رصد محاولة احتيال مالي أو انتحال صفة."
    elif risk_percentage >= 40:
        status = "warning"
        label = "مشبوهة"
        threat = "تنبيه: توجد مؤشرات احتيال أو طلبات مالية تستدعي الحذر."
    else:
        status = "safe"
        label = "آمِنة"
        threat = "لا توجد مؤشرات احتيال واضحة حتى هذه اللحظة."

    return risk_percentage, status, label, threat, tactics


@app.post("/api/analyze-chunk")
async def analyze_chunk(
    file: UploadFile = File(...),
    chunk_index: int = Form(0),
    cumulative_text: str = Form(""),
    last_speaker: str = Form("المتصل")
):
    temp_path = None
    try:
        suffix = os.path.splitext(file.filename or "audio.wav")[1] or ".wav"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            shutil.copyfileobj(file.file, tmp)
            temp_path = tmp.name

        # قراءة الجزء المطلوب فقط من الملف الصوتي لتسريع الاستجابة الفورية
        with sf.SoundFile(temp_path) as audio_file:
            samplerate = audio_file.samplerate
            total_samples = len(audio_file)
            total_duration = total_samples / float(samplerate) if samplerate > 0 else 0.0

            start_sec = chunk_index * CHUNK_DURATION_SEC
            end_sec = min(start_sec + CHUNK_DURATION_SEC, total_duration)

            if start_sec >= total_duration or total_samples == 0:
                return {
                    "done": True,
                    "has_more": False,
                    "chunk_index": chunk_index,
                    "text": "",
                    "turns": [],
                    "last_speaker": last_speaker,
                    "total_duration": round(total_duration, 1)
                }

            start_sample = int(start_sec * samplerate)
            frames_to_read = int((end_sec - start_sec) * samplerate)

            audio_file.seek(start_sample)
            segment_audio = audio_file.read(frames=frames_to_read, dtype="float32")

        if len(segment_audio.shape) > 1:
            segment_audio = np.mean(segment_audio, axis=1)
        segment_audio = segment_audio.astype(np.float32)

        segment_text = ""
        if len(segment_audio) > 0:
            result = whisper_model.transcribe(segment_audio, language="ar", fp16=False)
            segment_text = (result.get("text") or "").strip()

        turns, updated_last_speaker = split_sentences_with_speaker(segment_text, last_speaker)
        updated_cumulative = f"{cumulative_text} {segment_text}".strip()

        risk_percentage, status, label, threat, tactics = evaluate_segment_risk(updated_cumulative)
        has_more = end_sec < total_duration

        return {
            "done": not has_more,
            "has_more": has_more,
            "chunk_index": chunk_index,
            "start_sec": round(start_sec, 1),
            "end_sec": round(end_sec, 1),
            "total_duration": round(total_duration, 1),
            "text": segment_text,
            "turns": turns,
            "last_speaker": updated_last_speaker,
            "risk_percentage": risk_percentage,
            "status": status,
            "label": label,
            "threat": threat,
            "tactics": tactics
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"خطأ في تحليل المقطع: {str(e)}")
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)