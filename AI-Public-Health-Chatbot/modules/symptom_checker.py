import json
import re
from pathlib import Path

from flask import current_app

EMERGENCY_PATTERNS = (
    r"\b(chest pain|pressure in (my )?chest)\b",
    r"\b(can't|cannot|unable to) breathe\b",
    r"\b(difficulty breathing|shortness of breath|severe bleeding|unconscious|not waking)\b",
    r"\b(signs of stroke|face drooping|sudden weakness|suicidal)\b",
)


def assess_symptoms(symptoms, language="en", duration="not-sure", severity="mild", age_group="adult"):
    text = symptoms.strip().lower()
    emergency = severity == "severe" or any(re.search(pattern, text) for pattern in EMERGENCY_PATTERNS)
    urgent_same_day = (
        duration in {"4-7-days", "over-week"}
        or severity == "moderate"
        or age_group in {"child", "older-adult", "pregnant"}
    )
    with (Path(current_app.root_path) / "disease_data.json").open(encoding="utf-8") as data_file:
        diseases = json.load(data_file)
    related = []
    for disease in diseases:
        terms = [*disease.get("keywords", []), *disease.get("symptoms", [])]
        if any(term.lower() in text for term in terms):
            related.append(
                {
                    "name": disease["name"],
                    "information": disease["description"],
                    "source": disease["source"],
                }
            )
    if language == "hi":
        urgent = "आपातकालीन चेतावनी संकेत हो सकते हैं। अभी स्थानीय आपातकालीन सेवाओं से संपर्क करें या तुरंत नजदीकी अस्पताल जाएँ।"
        urgent_guidance = "आज ही योग्य स्वास्थ्य पेशेवर से संपर्क करें।"
        home_guidance = "स्थिति पर ध्यान दें, आराम करें, तरल पदार्थ लें और लक्षण बढ़ने या बदलने पर ध्यान दें।"
        disclaimer = "यह केवल सामान्य जानकारी है, निदान नहीं।"
    elif language == "kn":
        urgent = "ಇದು ತುರ್ತು ಎಚ್ಚರಿಕೆಯ ಲಕ್ಷಣವಾಗಿರಬಹುದು. ತಕ್ಷಣ ಸ್ಥಳೀಯ ತುರ್ತು ಸೇವೆಗಳಿಗೆ ಕರೆ ಮಾಡಿ ಅಥವಾ ಹತ್ತಿರದ ಆಸ್ಪತ್ರೆಗೆ ಹೋಗಿ."
        urgent_guidance = "ಇಂದೇ ಅರ್ಹ ಆರೋಗ್ಯ ವೃತ್ತಿಪರರನ್ನು ಸಂಪರ್ಕಿಸಿ."
        home_guidance = "ಆರೋಗ್ಯದ ಸ್ಥಿತಿಯನ್ನು ಗಮನಿಸಿ, ವಿಶ್ರಾಂತಿ ತೆಗೆದುಕೊಳ್ಳಿ, ದ್ರವಗಳು ಬೇಕಾದರೆ ಕುಡಿಯಿರಿ ಮತ್ತು ಲಕ್ಷಣಗಳಲ್ಲಿ ಏರಿಕೆ ಅಥವಾ ಬದಲಾವಣೆಗೆ ಗಮನಿಸಿ."
        disclaimer = "ಇದು ಸಾಮಾನ್ಯ ಮಾಹಿತಿ ಮಾತ್ರ; ರೋಗನಿರ್ಣಯವಲ್ಲ."
    else:
        urgent = "These may be emergency warning signs. Contact local emergency services or go to the nearest emergency department now."
        urgent_guidance = "Contact a qualified healthcare professional today."
        home_guidance = "Monitor your condition, rest, keep fluids up if appropriate, and watch for worsening symptoms."
        disclaimer = "This is general information, not a diagnosis. A qualified healthcare professional can assess your symptoms."
    if emergency:
        level = "emergency"
        guidance = urgent
        next_step = "Call emergency services now"
    elif urgent_same_day:
        level = "prompt"
        guidance = urgent_guidance
        next_step = "Arrange prompt professional assessment"
    else:
        level = "self-care"
        guidance = home_guidance
        next_step = "Monitor and seek care if symptoms worsen or persist"
    return {
        "emergency": emergency,
        "level": level,
        "guidance": guidance,
        "next_step": next_step,
        "duration": duration,
        "severity": severity,
        "age_group": age_group,
        "related_information": related[:4],
        "disclaimer": disclaimer,
    }
