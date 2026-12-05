import json
from pathlib import Path

from flask import current_app


def _local_response(message, language):
    text = message.lower()
    if any(term in text for term in ("chest pain", "difficulty breathing", "can't breathe", "unconscious", "severe bleeding")):
        return {
            "en": "This may be a medical emergency. Contact local emergency services or go to the nearest emergency department now. Do not wait for an online response.",
            "hi": "यह चिकित्सा आपातकाल हो सकता है। स्थानीय आपातकालीन सेवाओं से संपर्क करें या तुरंत नजदीकी अस्पताल जाएँ। ऑनलाइन उत्तर की प्रतीक्षा न करें।",
            "kn": "ಇದು ವೈದ್ಯಕೀಯ ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಾಗಿರಬಹುದು. ಸ್ಥಳೀಯ ತುರ್ತು ಸೇವೆಗಳಿಗೆ ಕರೆ ಮಾಡಿ ಅಥವಾ ತಕ್ಷಣ ಹತ್ತಿರದ ಆಸ್ಪತ್ರೆಗೆ ಹೋಗಿ. ಆನ್‌ಲೈನ್ ಉತ್ತರಕ್ಕಾಗಿ ಕಾಯಬೇಡಿ.",
        }.get(language, "This may be a medical emergency. Contact local emergency services or go to the nearest emergency department now.")
    data_path = Path(current_app.root_path) / "disease_data.json"
    with data_path.open(encoding="utf-8") as data_file:
        diseases = json.load(data_file)
    for disease in diseases:
        if any(keyword.lower() in text for keyword in disease.get("keywords", [])):
            return (
                f"{disease['name']}: {disease['description']} "
                f"Common symptoms include {', '.join(disease['symptoms'])}. "
                f"Prevention: {', '.join(disease['prevention'])}. "
                f"{disease['medical_help']} Source: {disease['source']}. "
                "This is general education, not a diagnosis."
            )
    return "I can share general health education, but I do not have enough verified information to answer that reliably. Please consult a qualified healthcare professional for personal medical advice."


def answer_question(message, language="en"):
    language = language if language in {"en", "hi", "kn"} else "en"
    api_key = current_app.config["OPENROUTER_API_KEY"]
    if not api_key:
        return _local_response(message, language)
    try:
        from openai import OpenAI

        client = OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=api_key,
            timeout=18,
            max_retries=0,
        )
        result = client.chat.completions.create(
            model=current_app.config["OPENROUTER_MODEL"],
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a public-health education assistant. Reply in "
                        f"{ {'en': 'English', 'hi': 'Hindi', 'kn': 'Kannada'}[language] }. "
                        "Do not diagnose or prescribe, state uncertainty, recommend "
                        "professional care when appropriate, and identify emergencies."
                    ),
                },
                {"role": "user", "content": message},
            ],
        )
        answer = result.choices[0].message.content
        return answer.strip() if answer else _local_response(message, language)
    except Exception as error:
        current_app.logger.warning("AI provider unavailable; using local health information: %s", error)
        return _local_response(message, language)
