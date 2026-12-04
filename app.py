import os
import re
import shutil
import tempfile
import numpy as np
import soundfile as sf
import torch
import whisper
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from transformers import (
    AutoModelForSequenceClassification,
    AutoTokenizer,
)

app = FastAPI(title="Vishing Real-Time Chunk Analyzer")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 1) إعدادات Whisper (يمكن تعيين WHISPER_MODEL=large-v3 أو medium أو small)
WHISPER_MODEL_NAME = os.getenv("WHISPER_MODEL", "medium")
TARGET_SAMPLE_RATE = 16000
CHUNK_DURATION_SEC = float(os.getenv("CHUNK_DURATION_SEC", "10.0"))
MIN_CHUNK_DURATION_SEC = float(os.getenv("MIN_CHUNK_DURATION_SEC", "1.0"))

SAUDI_INITIAL_PROMPT = "محادثة هاتفية باللغة العربية باللهجة السعودية العامية."

print(f"Loading Whisper model: {WHISPER_MODEL_NAME}...")
whisper_model = whisper.load_model(WHISPER_MODEL_NAME)

# 2) إعدادات نموذج AraBERT المدرب (Multi-Label)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ARABERT_MODEL_DIR = os.path.abspath(
    os.getenv("ARABERT_MODEL_DIR", os.path.join(BASE_DIR, "AraBERT_Model"))
)

if not os.path.isfile(os.path.join(ARABERT_MODEL_DIR, "config.json")):
    raise FileNotFoundError(
        f"لم يتم العثور على config.json داخل المسار: {ARABERT_MODEL_DIR}. "
        "تأكدي من وجود مجلد AraBERT_Model بجانب app.py."
    )

# الترتيب الصحيح للفئات الست (0 إلى 5)
DEFAULT_LABEL_NAMES = {
    0: "Normal",
    1: "Impersonation",
    2: "Threat",
    3: "Urgency",
    4: "OTP_Request",
    5: "Payment_Request",
}

NON_RISK_LABELS = {"normal", "عادي", "طبيعي", "safe"}

LABEL_THRESHOLD = float(os.getenv("LABEL_THRESHOLD", "0.50"))
if not 0.40 <= LABEL_THRESHOLD <= 0.70:
    raise ValueError("LABEL_THRESHOLD must be between 0.40 and 0.70")

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print(f"Loading AraBERT classifier from: {ARABERT_MODEL_DIR} on {device}...")
arabert_tokenizer = AutoTokenizer.from_pretrained(ARABERT_MODEL_DIR, local_files_only=True)
arabert_model = AutoModelForSequenceClassification.from_pretrained(
    ARABERT_MODEL_DIR, local_files_only=True
).to(device)
arabert_model.eval()

# The label order matches the Stage 2 training columns.
if arabert_model.config.num_labels != len(DEFAULT_LABEL_NAMES):
    raise ValueError("Expected six AraBERT output labels")

for idx, expected in DEFAULT_LABEL_NAMES.items():
    actual = arabert_model.config.id2label.get(idx, f"LABEL_{idx}")
    if actual not in (expected, f"LABEL_{idx}"):
        raise ValueError(f"Unexpected AraBERT label order: {idx}: {actual}")


def get_label_name(index: int) -> str:
    return DEFAULT_LABEL_NAMES[index]


def preprocess_for_arabert(text: str) -> str:
    text = re.sub(r"[\u064B-\u065F\u0670]", "", str(text))
    text = text.replace("ـ", "")
    text = re.sub(r"[أإآ]", "ا", text)
    text = text.replace("ى", "ي")
    text = re.sub(r"[^\u0600-\u06FFa-zA-Z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def collapse_repeated_words(text: str, max_repeats: int = 2) -> str:
    """منع تكرار نفس الكلمة بشكل متتالي نتيجة هلوسة Whisper"""
    if not text.strip():
        return ""

    words = text.split()
    cleaned_words = []
    repeat_count = 0
    prev_norm = ""

    for word in words:
        norm_word = re.sub(r"[،,.؟?!؛:]+$", "", word).strip()
        if norm_word and norm_word == prev_norm:
            repeat_count += 1
            if repeat_count < max_repeats:
                cleaned_words.append(word)
        else:
            prev_norm = norm_word
            repeat_count = 0
            cleaned_words.append(word)

    return re.sub(r"\s+", " ", " ".join(cleaned_words)).strip()


def normalize_arabic_letters(text: str) -> str:
    """توحيد بعض الحروف العربية لترتيب النص وتقليل التشتت"""
    text = re.sub(r"[إأآا]", "ا", text)
    text = re.sub(r"ى", "ي", text)
    text = re.sub(r"ة", "ه", text)
    return text


def clean_arabic_text(text: str, normalize_letters: bool = False) -> str:
    """تنظيف النص وتنسيقه بشكل مرتب وفصيح"""
    if not text or not text.strip():
        return ""

    cleaned = text.strip()
    # إزالة التشكيل الزائد لضمان نظافة الحروف في العرض والتصنيف
    cleaned = re.sub(r"[\u064B-\u065F\u0670]", "", cleaned)
    # إزالة الرموز غير المرغوبة
    cleaned = re.sub(r"[^\u0600-\u06FFa-zA-Z0-9\s؟?!.,،؛:()\-]", " ", cleaned)

    if normalize_letters:
        cleaned = normalize_arabic_letters(cleaned)

    # ضبط علامات الترقيم والمسافات
    cleaned = re.sub(r"\s+([؟?!.,،؛:])", r"\1", cleaned)
    cleaned = re.sub(r"([؟?!.])([^\s\d])", r"\1 \2", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # وضع نقطة في نهاية الجملة إذا لم تنتهِ بعلامة ترقيم
    if cleaned and cleaned[-1] not in "؟?!.,،؛:":
        cleaned += "."

    cleaned = collapse_repeated_words(cleaned, max_repeats=2)
    return cleaned


def resample_to_16k(audio: np.ndarray, orig_sr: int) -> np.ndarray:
    """إعادة تحجيم المصفوفة الصوتية إلى 16000 Hz لتوافق Whisper بدقة"""
    audio = audio.astype(np.float32)
    if audio.size == 0 or orig_sr <= 0 or orig_sr == TARGET_SAMPLE_RATE:
        return audio

    duration = audio.shape[0] / float(orig_sr)
    target_length = max(1, int(round(duration * TARGET_SAMPLE_RATE)))
    old_indices = np.linspace(0, audio.shape[0] - 1, num=audio.shape[0], dtype=np.float64)
    new_indices = np.linspace(0, audio.shape[0] - 1, num=target_length, dtype=np.float64)
    return np.interp(new_indices, old_indices, audio).astype(np.float32)


def detect_voice_change_points(audio: np.ndarray, sr: int = TARGET_SAMPLE_RATE):
    """
    تحليل مبسط لطبقات وخصائص الصوت (الطاقة، معدل العبور الصفري، والمركز الطيفي)
    لاكتشاف مواضع التغير الملحوظ في الصوت داخل المقطع.
    """
    if audio is None or audio.size < sr * 2 or sr <= 0:
        return []

    win_sec = 1.2
    win_len = max(1, int(round(win_sec * sr)))
    num_windows = audio.shape[0] // win_len
    if num_windows < 2:
        return []

    features = []
    freqs = np.fft.rfftfreq(win_len, d=1.0 / sr)

    for i in range(num_windows):
        seg = audio[i * win_len : (i + 1) * win_len].astype(np.float32)
        rms = float(np.sqrt(np.mean(seg ** 2) + 1e-10))

        signs = np.sign(seg)
        zcr = float(np.mean(np.abs(np.diff(signs)) > 0))

        spectrum = np.abs(np.fft.rfft(seg * np.hanning(win_len))) + 1e-10
        spec_centroid = float(np.sum(freqs * spectrum) / np.sum(spectrum))

        features.append((rms, zcr, spec_centroid))

    feat_arr = np.array(features, dtype=np.float64)
    stds = np.std(feat_arr, axis=0)
    stds = np.where(stds < 1e-6, 1.0, stds)
    norm_feat = (feat_arr - np.mean(feat_arr, axis=0)) / stds

    change_times = []
    for i in range(1, num_windows):
        # نركز على تغير طبقة/طيف الصوت والطاقة معاً
        diff_score = float(np.linalg.norm(norm_feat[i] - norm_feat[i - 1]))
        if diff_score >= 1.65:
            change_times.append(round(i * win_sec, 2))

    return change_times


def has_voice_shift_between_sentences(
    sentence_idx: int,
    total_sentences: int,
    chunk_duration: float,
    voice_change_times: list,
) -> bool:
    """التحقق من وجود نقطة تغير صوتي قريبة من انتقال الجملة"""
    if not voice_change_times or total_sentences <= 1 or chunk_duration <= 0:
        return False

    approx_time = (sentence_idx / float(total_sentences)) * chunk_duration
    tolerance = max(1.5, chunk_duration / float(total_sentences))
    return any(abs(t - approx_time) <= tolerance for t in voice_change_times)


def split_sentences_with_speaker(
    text: str,
    last_speaker: str = "المتصل",
    voice_change_times: list = None,
    chunk_duration: float = CHUNK_DURATION_SEC,
):
    """
    تقسيم النص عند انتهاء كل جملة وتحديد المتحدث (المتصل / المستقبل)
    بالجمع بين السياق النصي ومؤشرات تغير الصوت
    """
    clean_text = text.strip()
    if not clean_text:
        return [], last_speaker

    raw_parts = re.split(r"(?<=[؟?!.،])\s+", clean_text)
    sentences = [p.strip() for p in raw_parts if len(p.strip()) >= 2]
    voice_change_times = voice_change_times or []

    receiver_starters = (
        "ما", "لا", "نعم", "إيه", "ايه", "أيوه", "ايوه", "طيب", "تمام",
        "حسنا", "حسناً", "صحيح", "بالتأكيد", "أبشر", "ابشر", "شكراً", "شكرا",
        "يعطيك", "الله يعطيك", "لحظة", "ثواني", "كيف", "ليش", "وش",
        "لماذا", "متى", "أين", "اين", "وين", "من", "ماذا", "كم", "هل",
        "لا أعلم", "لا اعلم", "ما أدري", "ما ادري", "لم أفهم", "لم افهم",
        "كيف أحول", "كيف احول"
    )

    caller_starters = (
        "معك", "أنا معك", "انا معك", "نحن من", "احنا من", "إحنا من",
        "بخصوص", "نتصل بك", "نتواصل معك", "نطلب منك", "المطلوب منك",
        "يجب عليك", "لازم تحول", "أرسل لي", "ارسل لي", "عطني", "اعطني"
    )

    question_words = ("كيف", "ليش", "وش", "لماذا", "متى", "أين", "اين", "وين", "من", "ماذا", "كم", "هل")

    turns = []
    current_speaker = last_speaker if last_speaker in ("المتصل", "المستقبل") else "المتصل"

    for idx, sentence in enumerate(sentences):
        words = sentence.split()
        norm_first_two = " ".join(re.sub(r"[،,.؟?!؛:]+$", "", w) for w in words[:2])
        norm_first_one = re.sub(r"[،,.؟?!؛:]+$", "", words[0]) if words else ""

        starts_like_receiver = (
            norm_first_two in receiver_starters
            or norm_first_one in receiver_starters
            or sentence.startswith(receiver_starters)
        )
        starts_like_caller = (
            norm_first_two in caller_starters
            or sentence.startswith(caller_starters)
        )
        has_question = sentence.endswith(("؟", "?")) or any(q in words for q in question_words)
        is_receiver_reply = starts_like_receiver or (len(words) <= 7 and has_question)

        voice_shifted = has_voice_shift_between_sentences(
            sentence_idx=idx,
            total_sentences=len(sentences),
            chunk_duration=chunk_duration,
            voice_change_times=voice_change_times,
        )

        if idx == 0:
            if starts_like_caller:
                current_speaker = "المتصل"
            elif is_receiver_reply and current_speaker == "المتصل":
                current_speaker = "المستقبل"
            elif voice_shifted and not starts_like_receiver and not starts_like_caller:
                current_speaker = "المستقبل" if current_speaker == "المتصل" else "المتصل"
        else:
            prev_sentence = sentences[idx - 1]
            prev_ended_with_question = prev_sentence.endswith(("؟", "?"))

            if starts_like_caller:
                current_speaker = "المتصل"
            elif is_receiver_reply:
                current_speaker = "المستقبل"
            elif prev_ended_with_question and len(words) <= 12:
                current_speaker = "المستقبل" if current_speaker == "المتصل" else "المتصل"
            elif voice_shifted:
                current_speaker = "المستقبل" if current_speaker == "المتصل" else "المتصل"
            elif current_speaker == "المستقبل" and len(words) > 12 and not starts_like_receiver:
                current_speaker = "المتصل"

        turns.append({
            "speaker": current_speaker,
            "text": sentence
        })

    return turns, current_speaker


def predict_with_arabert(text: str):
    """Use the same preprocessing and token length as Stage 2."""
    text = preprocess_for_arabert(text)
    if not text:
        return {}

    encoded = arabert_tokenizer(
        text,
        truncation=True,
        max_length=128,
        padding="max_length",
        return_tensors="pt",
    ).to(device)

    with torch.inference_mode():
        outputs = arabert_model(**encoded)
        probs = torch.sigmoid(outputs.logits).squeeze(0).cpu().tolist()

    return {get_label_name(i): float(p) for i, p in enumerate(probs)}


def evaluate_segment_risk(cumulative_text: str):
    """Classify distinct sentences separately and retain strongest evidence."""
    parts = re.split(r"[.!؟?؛،]+|\n+", cumulative_text)
    sentences = list(dict.fromkeys(
        cleaned for part in parts
        if (cleaned := preprocess_for_arabert(part))
    ))
    label_probs = {}
    for sentence in sentences:
        scores = predict_with_arabert(sentence)
        for name, probability in scores.items():
            label_probs[name] = max(label_probs.get(name, 0.0), probability)

    risk_probs = {
        name: probability for name, probability in label_probs.items()
        if name.lower() not in NON_RISK_LABELS
    }
    detected_tactics = [
        name for name, probability in risk_probs.items()
        if probability >= LABEL_THRESHOLD
    ]
    risk_percentage = round(100 * max(risk_probs.values(), default=0.0))

    # Match the existing frontend boundaries (40 / 70).
    if not label_probs:
        status, label = "safe", "آمِنة"
        threat = "لا يوجد نص واضح كافٍ لتقييم الخطر."
    elif risk_percentage >= 70:
        status, label = "danger", "خطرة"
        threat = "تم رصد مؤشرات قوية تستدعي الحذر والتحقق من هوية المتصل."
    elif risk_percentage >= 40:
        status, label = "warning", "مشبوهة"
        threat = "توجد مؤشرات محتملة تستدعي التحقق."
    else:
        status, label = "safe", "آمِنة"
        threat = "لم يرصد النموذج مؤشرات احتيال قوية في النص المتاح."

    return risk_percentage, status, label, threat, detected_tactics, label_probs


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
                    "start_sec": round(min(start_sec, total_duration), 1),
                    "end_sec": round(total_duration, 1),
                    "total_duration": round(total_duration, 1),
                    "text": "",
                    "turns": [],
                    "last_speaker": last_speaker,
                }

            if (end_sec - start_sec) < MIN_CHUNK_DURATION_SEC:
                risk_percentage, status, label, threat, tactics, label_probs = evaluate_segment_risk(
                    cumulative_text
                )
                return {
                    "done": True,
                    "has_more": False,
                    "chunk_index": chunk_index,
                    "start_sec": round(start_sec, 1),
                    "end_sec": round(end_sec, 1),
                    "total_duration": round(total_duration, 1),
                    "text": "",
                    "turns": [],
                    "last_speaker": last_speaker,
                    "risk_percentage": risk_percentage,
                    "status": status,
                    "label": label,
                    "threat": threat,
                    "tactics": tactics,
                    "tactic_probabilities": {k: round(v, 3) for k, v in label_probs.items()},
                }

            start_sample = int(start_sec * samplerate)
            frames_to_read = int((end_sec - start_sec) * samplerate)

            audio_file.seek(start_sample)
            segment_audio = audio_file.read(frames=frames_to_read, dtype="float32")

        if segment_audio.ndim > 1:
            segment_audio = np.mean(segment_audio, axis=1)

        segment_audio = resample_to_16k(segment_audio, samplerate)
        voice_change_times = detect_voice_change_points(segment_audio, TARGET_SAMPLE_RATE)

        segment_text = ""
        if segment_audio.size > 0:
            result = whisper_model.transcribe(
                segment_audio,
                language="ar",
                fp16=False,
                initial_prompt=SAUDI_INITIAL_PROMPT,
                condition_on_previous_text=False,
                temperature=0.0,
                no_speech_threshold=0.6,
                compression_ratio_threshold=2.2
            )
            raw_text = (result.get("text") or "").strip()
            segment_text = clean_arabic_text(raw_text, normalize_letters=False)

        actual_chunk_duration = max(0.1, end_sec - start_sec)
        turns, updated_last_speaker = split_sentences_with_speaker(
            segment_text,
            last_speaker=last_speaker,
            voice_change_times=voice_change_times,
            chunk_duration=actual_chunk_duration,
        )

        # منع تكرار نفس الجملة المتتالية في المخرج
        deduped_turns = []
        for t in turns:
            if not deduped_turns or deduped_turns[-1]["text"] != t["text"]:
                deduped_turns.append(t)
        turns = deduped_turns

        arabert_input = f"{cumulative_text}\n{segment_text}".strip()

        risk_percentage, status, label, threat, tactics, label_probs = evaluate_segment_risk(
            arabert_input
        )
        has_more = end_sec < total_duration

        rounded_probs = {k: round(v, 3) for k, v in label_probs.items()}
        print(
            f"[Chunk {chunk_index}] VoiceShifts: {voice_change_times} | "
            f"Text: {repr(segment_text)} | Tactics: {tactics} | "
            f"Risk: {risk_percentage}% | Probs: {rounded_probs}"
        )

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
            "tactics": tactics,
            "tactic_probabilities": rounded_probs
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"خطأ في تحليل المقطع: {str(e)}")
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)
