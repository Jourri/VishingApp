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
    AutoModelForTokenClassification,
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

SAUDI_INITIAL_PROMPT = (
    "مكالمة هاتفية باللهجة السعودية العامية. "
    "المتصل والمستقبل يتحدثان باللهجة السعودية. "
    "مصطلحات مهمة: البنك، الحساب البنكي، البطاقة، "
    "التحويل، تحويل الأموال، ريال، ألف ريال، "
    "رمز التحقق، الرقم السري، كلمة المرور، "
    "تأمين السيارة، التغطية، الموقع، تمام، أشيك، "
    "الإيجار، متاح، الجائزة، الاحتيال."
)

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

TACTIC_WEIGHTS = {
    "Impersonation": 28,
    "Threat": 28,
    "Urgency": 22,
    "OTP_Request": 36,
    "Payment_Request": 36,
}

LABEL_THRESHOLD = float(os.getenv("LABEL_THRESHOLD", "0.16"))

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print(f"Loading AraBERT classifier from: {ARABERT_MODEL_DIR} on {device}...")
arabert_tokenizer = AutoTokenizer.from_pretrained(ARABERT_MODEL_DIR, local_files_only=True)
arabert_model = AutoModelForSequenceClassification.from_pretrained(
    ARABERT_MODEL_DIR, local_files_only=True
).to(device)
arabert_model.eval()

# 3) إعداد نموذج المصحح اللغوي من Hugging Face
SPELL_MODEL_NAME = os.getenv("SPELL_MODEL_NAME", "mahmoudalrefaey/AraSpellX")
spell_tokenizer = None
spell_model = None

try:
    print(f"Loading spelling correction model: {SPELL_MODEL_NAME}...")
    spell_tokenizer = AutoTokenizer.from_pretrained(SPELL_MODEL_NAME)
    spell_model = AutoModelForTokenClassification.from_pretrained(SPELL_MODEL_NAME).to(device)
    spell_model.eval()
except Exception as e:
    print(f"Warning: Could not load spelling model '{SPELL_MODEL_NAME}': {e}")
    spell_tokenizer = None
    spell_model = None


def has_excessive_repetition(text: str) -> bool:
    """كشف التكرار غير الطبيعي للكلمات المتتالية"""
    words = text.split()
    if len(words) < 4:
        return False
    for i in range(len(words) - 1):
        if words[i] == words[i + 1]:
            return True
    return False


def apply_character_edits(text: str, pred_ids, id2label: dict) -> str:
    """تطبيق تعديلات المحارف بحذر لتجنب التكرار أو تشويه النص"""
    if not text:
        return ""

    non_space_indices = [i for i, ch in enumerate(text) if not ch.isspace()]
    if not non_space_indices or not pred_ids:
        return text

    edit_map = {}
    usable_len = min(len(pred_ids), len(non_space_indices))

    for idx in range(usable_len):
        label = str(id2label.get(int(pred_ids[idx]), id2label.get(str(pred_ids[idx]), "KEEP")))
        # تجنب الإضافات التي قد تسبب تكراراً في الكلمات أو الحروف
        if label.startswith("INSERT_BEFORE_") or label.startswith("INSERT_AFTER_"):
            continue
        edit_map[non_space_indices[idx]] = label

    result_chars = []
    for i, ch in enumerate(text):
        edit = edit_map.get(i, "KEEP")
        if edit == "DEL" or edit.startswith("DEL"):
            continue
        elif edit.startswith("REPLACE_"):
            replacement = edit.replace("REPLACE_", "", 1).strip()
            result_chars.append(replacement if replacement else ch)
        else:
            result_chars.append(ch)

    rebuilt = "".join(result_chars).strip()
    if not rebuilt or has_excessive_repetition(rebuilt):
        return text
    return rebuilt


def correct_arabic_spelling(text: str) -> str:
    """تصحيح الأخطاء الإملائية العربية بشكل عام عبر نموذج Hugging Face"""
    if not text or not text.strip() or spell_model is None or spell_tokenizer is None:
        return text

    try:
        inputs = spell_tokenizer(
            text,
            return_tensors="pt",
            truncation=True,
            max_length=512,
        ).to(device)

        with torch.no_grad():
            outputs = spell_model(**inputs)
            pred_ids = torch.argmax(outputs.logits, dim=-1).squeeze(0).detach().cpu().tolist()

        id2label = getattr(spell_model.config, "id2label", None) or {}
        if id2label:
            corrected = apply_character_edits(text, pred_ids, id2label)
            return corrected.strip() or text

        return text
    except Exception as e:
        print(f"Spelling correction fallback due to: {e}")
        return text


def get_label_name(index: int) -> str:
    cfg_label = arabert_model.config.id2label.get(index) or arabert_model.config.id2label.get(str(index))
    if cfg_label and not str(cfg_label).startswith("LABEL_"):
        return str(cfg_label)
    return DEFAULT_LABEL_NAMES.get(index, f"LABEL_{index}")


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
    cleaned = re.sub(r"[^\u0600-\u06FF0-9\s؟?!.,،؛:()\-]", " ", cleaned)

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


def split_sentences_with_speaker(text: str, last_speaker: str = "المتصل"):
    """
    تقسيم النص عند انتهاء كل جملة وتحديد المتحدث (المتصل / المستقبل)
    """
    clean_text = text.strip()
    if not clean_text:
        return [], last_speaker

    raw_parts = re.split(r"(?<=[؟?!.،])\s+", clean_text)
    sentences = [p.strip() for p in raw_parts if len(p.strip()) >= 2]

    receiver_starters = (
        "ما", "لا", "نعم", "كيف", "لماذا", "متى", "أين", "اين", "من",
        "ماذا", "كم", "هل", "حسنا", "حسناً", "تمام", "صحيح", "بالتأكيد",
        "لا أعلم", "لا اعلم", "لم أفهم", "لم افهم", "كيف أحول", "كيف احول"
    )

    question_words = ("كيف", "لماذا", "متى", "أين", "اين", "من", "ماذا", "كم", "هل")

    turns = []
    current_speaker = last_speaker

    for idx, sentence in enumerate(sentences):
        words = sentence.split()
        has_question_word = sentence.startswith(receiver_starters) or any(
            q in words for q in question_words
        )
        is_short_receiver_turn = len(words) <= 9 and (
            sentence.endswith(("؟", "?", "!")) or has_question_word
        )

        if idx == 0:
            if is_short_receiver_turn and last_speaker == "المتصل":
                current_speaker = "المستقبل"
            elif not is_short_receiver_turn and len(words) > 6 and last_speaker == "المستقبل":
                current_speaker = "المتصل"
            else:
                current_speaker = last_speaker if idx > 0 else "المتصل"
        else:
            prev_sentence = sentences[idx - 1]
            if prev_sentence.endswith(("؟", "?")) or is_short_receiver_turn:
                current_speaker = "المستقبل" if current_speaker == "المتصل" else "المتصل"
            elif current_speaker == "المستقبل" and len(words) > 8:
                current_speaker = "المتصل"

        turns.append({
            "speaker": current_speaker,
            "text": sentence
        })

    return turns, current_speaker


def predict_with_arabert(text: str):
    """تشغيل نموذج AraBERT متعدد التسميات وإرجاع احتمالات الفئات"""
    if not text.strip():
        return {}

    max_len = min(int(getattr(arabert_model.config, "max_position_embeddings", 512) or 512), 512)
    encoded = arabert_tokenizer(
        text,
        truncation=True,
        max_length=max_len,
        padding=True,
        return_tensors="pt"
    ).to(device)

    with torch.no_grad():
        outputs = arabert_model(**encoded)
        probs = torch.sigmoid(outputs.logits).squeeze(0).detach().cpu().numpy()

    scores_by_label = {}
    for idx, prob in enumerate(probs):
        label_name = get_label_name(idx)
        scores_by_label[label_name] = float(prob)

    return scores_by_label


def evaluate_segment_risk(cumulative_text: str):
    """
    تقييم نسبة الخطر والتكتيكات بالاعتماد على نموذج AraBERT المدرب
    """
    if not cumulative_text.strip():
        return 0, "safe", "آمِنة", "لا توجد مؤشرات احتيال واضحة حتى هذه اللحظة.", [], {}

    label_probs = predict_with_arabert(cumulative_text)

    detected_tactics = []
    weighted_score = 12.0

    for label_name, prob in label_probs.items():
        if label_name.lower() in NON_RISK_LABELS:
            continue
        if prob >= LABEL_THRESHOLD:
            detected_tactics.append(label_name)
            weight = TACTIC_WEIGHTS.get(label_name, 25)
            normalized_conf = min(1.0, max(prob / max(LABEL_THRESHOLD * 1.6, 0.25), 0.65))
            weighted_score += weight * normalized_conf

    if detected_tactics:
        weighted_score = max(weighted_score, 36.0)
    else:
        risk_tactic_probs = [
            prob for name, prob in label_probs.items() if name.lower() not in NON_RISK_LABELS
        ]
        max_risk_prob = max(risk_tactic_probs) if risk_tactic_probs else 0.0
        if max_risk_prob >= 0.10:
            weighted_score = 15.0 + (max_risk_prob * 115.0)
        else:
            weighted_score = 15.0

    risk_percentage = int(min(round(weighted_score), 98))

    if risk_percentage >= 65:
        status = "danger"
        label = "خطرة"
        threat = "تحذير عالي الخطورة: رصد محاولة احتيال مالي أو انتحال صفة."
    elif risk_percentage >= 35:
        status = "warning"
        label = "مشبوهة"
        threat = "تنبيه: توجد مؤشرات احتيال أو طلبات مالية تستدعي الحذر."
    else:
        status = "safe"
        label = "آمِنة"
        threat = "لا توجد مؤشرات احتيال واضحة حتى هذه اللحظة."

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
                    clean_arabic_text(cumulative_text, normalize_letters=True)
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
            corrected_raw = correct_arabic_spelling(raw_text)
            segment_text = clean_arabic_text(corrected_raw, normalize_letters=False)

        turns, updated_last_speaker = split_sentences_with_speaker(segment_text, last_speaker)

        # منع تكرار نفس الجملة المتتالية في المخرج
        deduped_turns = []
        for t in turns:
            if not deduped_turns or deduped_turns[-1]["text"] != t["text"]:
                deduped_turns.append(t)
        turns = deduped_turns

        arabert_input = clean_arabic_text(
            f"{cumulative_text} {segment_text}".strip(),
            normalize_letters=True,
        )

        risk_percentage, status, label, threat, tactics, label_probs = evaluate_segment_risk(
            arabert_input
        )
        has_more = end_sec < total_duration

        rounded_probs = {k: round(v, 3) for k, v in label_probs.items()}
        print(
            f"[Chunk {chunk_index}] Text: {repr(segment_text)} | "
            f"Tactics: {tactics} | Risk: {risk_percentage}% | Probs: {rounded_probs}"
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