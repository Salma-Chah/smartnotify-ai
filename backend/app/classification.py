"""Local, supervised classification trained on synthetic messages."""

import csv
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Literal

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, confusion_matrix
from sklearn.pipeline import FeatureUnion, make_pipeline

from app.history_schemas import Priority

Urgency = Literal["high", "normal", "low"]
ActionType = Literal["reply", "meeting", "deadline", "task", "none"]
LABELS = ("P1", "P2", "P3", "review")
DATASET = Path(__file__).with_name("classification_examples.tsv")
TEXT_LIMIT = 8000
RANDOM_SEED = 14
FEATURE_SCHEMA = "words(1,2)+char_wb(3,5)+canal+urgence+action+piece"
SAFE_MODEL_SCHEMA = "smartnotify-linear-json-v1"

QUOTE_START = re.compile(
    r"(?im)^\s*(?:--[ \t]*$|on .{1,180} wrote:\s*$|le .{1,180} a [ée]crit\s*:\s*$|[- ]*original message[- ]*$)"
)
NO_ACTION = re.compile(
    r"\b(?:aucune action|rien a faire|a titre informatif|no (?:further )?action|nothing to do|for (?:your information|your records)|للعلم|للمعلومات فقط|لا يلزم)\b"
)
URGENT = re.compile(
    r"\b(?:urgent(?:e|ly)?|urgence|immediatement|tout de suite|immediately|right away|en urgence|dans (?:\d+|cinq|dix|quinze) minutes|in (?:\d+|five|ten|fifteen) minutes|عاجل|فورا|حالاً?|الآن)\b"
)
DEADLINE = re.compile(
    r"\b(?:echeance|delai|date limite|dernier delai|avant (?:midi|\d+ h)|deadline|due by|before noon|by \d+ [ap]m|مهلة|اخر موعد|قبل الساعة|قبل الظهر)\b"
)
MEETING = re.compile(
    r"\b(?:reunion|entretien|rendez-vous|meeting|interview|appointment|اجتماع|مقابلة|موعد)\b"
)
REPLY = re.compile(
    r"\b(?:repond\w*|confirm\w*|rappelle|reply|respond\w*|call me|الرد|رد|ت[اأ]كيد|اكد|اتصل)\b"
)
TASK = re.compile(
    r"\b(?:merci de|peux-tu|pourrais-tu|prepare\w*|envoie\w*|verifi\w*|please|could you|send|submit|review|يرجى|هل يمكنك|ارسل|ارسال|راجع)\b"
)
FRENCH = {
    "le",
    "la",
    "les",
    "pour",
    "vous",
    "merci",
    "une",
    "avec",
    "des",
    "est",
    "je",
    "pas",
}
ENGLISH = {
    "the",
    "you",
    "for",
    "and",
    "please",
    "your",
    "to",
    "is",
    "of",
    "we",
    "will",
    "from",
}


def unquoted_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = QUOTE_START.split(text, maxsplit=1)[0]
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith(">")
    )


def normalize(text: str) -> str:
    text = "".join(
        char
        for char in unicodedata.normalize("NFKD", unquoted_text(text))
        if not unicodedata.combining(char)
    )
    return " ".join(text.casefold().split())[:TEXT_LIMIT]


def detect_language(text: str, hint: str | None) -> str | None:
    if hint in {"fr", "en", "ar"}:
        return hint
    if re.search(r"[\u0621-\u064a\u0671-\u06d3]", text):
        return "ar"
    words = set(re.findall(r"[a-z]+", text))
    french, english = len(words & FRENCH), len(words & ENGLISH)
    if french == english:
        return None
    return "fr" if french > english else "en"


def signals(text: str) -> tuple[Urgency, ActionType]:
    if NO_ACTION.search(text):
        return "low", "none"
    action: ActionType = "none"
    for pattern, label in (
        (DEADLINE, "deadline"),
        (MEETING, "meeting"),
        (REPLY, "reply"),
        (TASK, "task"),
    ):
        if pattern.search(text):
            action = label
            break
    return ("high" if URGENT.search(text) else "normal"), action


ATTACHMENT_HINT = re.compile(
    r"\b(?:piece jointe|ci-joint|attached|attachment|pdf|facture|rapport|dossier|ملف|مرفق)\b"
)


def features(text: str, source: str, has_attachment: bool) -> str:
    urgency, action = signals(text)
    return f"canal_{source} urgence_{urgency} action_{action} piece_{int(has_attachment)} {text}"


@dataclass(frozen=True)
class KeywordRule:
    keyword: str
    priority: Literal["P1", "P2", "P3"]


@dataclass(frozen=True)
class ClassifierInput:
    source: str
    content_state: str
    subject: str = ""
    content: str = ""
    language_hint: str | None = None
    notification: str | None = None
    has_attachment: bool = False
    vip: bool = False
    keyword_rules: tuple[KeywordRule, ...] = ()


@dataclass(frozen=True)
class Prediction:
    priority: Priority
    confidence: float
    urgency: Urgency
    action_type: ActionType
    reason: str
    language: str | None


@dataclass(frozen=True)
class Example:
    split: str
    language: str
    priority: str
    source: str
    text: str


def load_examples() -> list[Example]:
    with DATASET.open(encoding="utf-8", newline="") as stream:
        return [Example(**row) for row in csv.DictReader(stream, delimiter="\t")]


class LocalClassifier:
    def __init__(
        self,
        examples: list[Example],
        *,
        version: str | None = None,
        extra_training: list[tuple[str, str, str, float]] | None = None,
    ) -> None:
        self.dataset_sha256 = sha256(DATASET.read_bytes()).hexdigest()
        self.version = version or f"tfidf-logreg-v2-{self.dataset_sha256[:10]}"
        self.seed = RANDOM_SEED
        self.feature_schema = FEATURE_SCHEMA
        self.pipeline = make_pipeline(
            FeatureUnion(
                [
                    ("words", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
                    (
                        "characters",
                        TfidfVectorizer(
                            analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True
                        ),
                    ),
                ]
            ),
            LogisticRegression(C=8, random_state=self.seed, max_iter=500),
        )
        training = [example for example in examples if example.split == "train"]
        x_train = [
            features(
                norm := normalize(example.text),
                example.source,
                bool(ATTACHMENT_HINT.search(norm)),
            )
            for example in training
        ]
        y_train = [example.priority for example in training]
        weights = [1.0] * len(training)
        if extra_training:
            for text, source, label, weight in extra_training:
                if label in {"P1", "P2", "P3"}:
                    norm = normalize(text)
                    x_train.append(
                        features(norm, source, bool(ATTACHMENT_HINT.search(norm)))
                    )
                    y_train.append(label)
                    weights.append(float(weight))
        self.pipeline.fit(
            x_train,
            y_train,
            logisticregression__sample_weight=np.asarray(weights, dtype=float),
        )
        validation = [example for example in examples if example.split == "validation"]
        scores = self.pipeline.predict_proba(
            [
                features(
                    norm := normalize(example.text),
                    example.source,
                    bool(ATTACHMENT_HINT.search(norm)),
                )
                for example in validation
            ]
        )

        # Prefer review to a wrong priority, with a higher cost for missed P1 messages.
        def cost(threshold: float) -> float:
            total = 0.0
            for example, row in zip(validation, scores, strict=True):
                if row.max() < threshold:
                    total += 0.35 if example.priority == "P1" else 0.25
                elif self.pipeline.classes_[row.argmax()] != example.priority:
                    total += 2 if example.priority == "P1" else 1
            return total

        self.threshold = min((0.50, 0.55, 0.60, 0.65, 0.70, 0.75), key=cost)

    def to_safe_dict(self) -> dict:
        """Serialize linear model parameters as plain JSON (no pickle/joblib)."""
        union: FeatureUnion = self.pipeline.named_steps["featureunion"]
        logreg: LogisticRegression = self.pipeline.named_steps["logisticregression"]
        vectorizers = {}
        for name, vec in union.transformer_list:
            vectorizers[name] = {
                "vocabulary": {k: int(v) for k, v in vec.vocabulary_.items()},
                "idf": [float(x) for x in vec.idf_.tolist()],
            }
        return {
            "schema": SAFE_MODEL_SCHEMA,
            "version": self.version,
            "dataset_sha256": self.dataset_sha256,
            "seed": self.seed,
            "feature_schema": self.feature_schema,
            "threshold": float(self.threshold),
            "classes": [str(c) for c in logreg.classes_.tolist()],
            "coef": [[float(x) for x in row] for row in logreg.coef_.tolist()],
            "intercept": [float(x) for x in logreg.intercept_.tolist()],
            "vectorizers": vectorizers,
        }

    @classmethod
    def from_safe_dict(cls, data: dict) -> "LocalClassifier":
        """Reconstruct a verified linear classifier from JSON without pickle."""
        if (
            not isinstance(data, dict)
            or data.get("schema") != SAFE_MODEL_SCHEMA
            or data.get("feature_schema") != FEATURE_SCHEMA
        ):
            raise ValueError("Manifeste de modèle incompatible.")
        instance = cls.__new__(cls)
        instance.version = str(data["version"])
        instance.dataset_sha256 = str(data["dataset_sha256"])
        instance.seed = int(data["seed"])
        instance.feature_schema = str(data["feature_schema"])
        instance.threshold = float(data["threshold"])

        words_vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
        chars_vec = TfidfVectorizer(
            analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True
        )
        from scipy.sparse import spdiags

        for name, vec in (("words", words_vec), ("characters", chars_vec)):
            spec = data["vectorizers"][name]
            vocab = {str(k): int(v) for k, v in spec["vocabulary"].items()}
            idf = np.asarray(spec["idf"], dtype=float)
            if len(vocab) != len(idf):
                raise ValueError("Vocabulaire de modèle incohérent.")
            vec.vocabulary_ = vocab
            vec.idf_ = idf
            vec._tfidf.idf_ = idf
            vec._tfidf._idf_diag = spdiags(idf, 0, len(idf), len(idf))

        logreg = LogisticRegression(C=8, random_state=instance.seed, max_iter=500)
        logreg.classes_ = np.asarray(data["classes"], dtype=object)
        logreg.coef_ = np.asarray(data["coef"], dtype=float)
        logreg.intercept_ = np.asarray(data["intercept"], dtype=float)
        instance.pipeline = make_pipeline(
            FeatureUnion([("words", words_vec), ("characters", chars_vec)]),
            logreg,
        )
        return instance

    def _apply_keyword_rules(
        self,
        text: str,
        item: ClassifierInput,
        base_priority: Priority,
        confidence: float,
        urgency: Urgency,
        action: ActionType,
        language: str | None,
    ) -> Prediction | None:
        matched: list[KeywordRule] = []
        for rule in item.keyword_rules:
            kw = normalize(rule.keyword)
            if kw and kw in text:
                matched.append(rule)
        if not matched:
            return None
        priorities = {r.priority for r in matched}
        if len(priorities) > 1:
            return Prediction(
                "review",
                confidence,
                urgency,
                action,
                "Conflit entre plusieurs règles personnelles : à vérifier.",
                language,
            )
        target = matched[0].priority
        if target == "P3" and (urgency == "high" or item.vip or base_priority == "P1"):
            return Prediction(
                "review",
                confidence,
                urgency,
                action,
                f"Conflit entre règle personnelle « {matched[0].keyword} » (P3) et signal critique : à vérifier.",
                language,
            )
        return Prediction(
            target,
            max(confidence, 0.85),
            urgency,
            action,
            f"Règle personnelle appliquée (« {matched[0].keyword} » → {target}).",
            language,
        )

    def classify(self, item: ClassifierInput) -> Prediction:
        text = normalize(f"{item.subject}\n{item.content}")
        language = detect_language(text, item.language_hint)
        if item.source == "linkedin_notification":
            return self.classify_notification(item, language)
        if item.content_state != "content_available" or not normalize(item.content):
            return Prediction(
                "review",
                0.0,
                "normal",
                "none",
                "Contenu incomplet ou indisponible.",
                language,
            )

        urgency, action = signals(text)
        if len(re.findall(r"\w+", text)) < 6:
            return Prediction(
                "review",
                0.0,
                urgency,
                action,
                "Message trop court pour déterminer sa priorité.",
                language,
            )
        scores = self.pipeline.predict_proba(
            [features(text, item.source, item.has_attachment)]
        )[0]
        confidence = float(scores.max())
        priority: Priority = self.pipeline.classes_[scores.argmax()]

        rule_override = self._apply_keyword_rules(
            text, item, priority, confidence, urgency, action, language
        )
        if rule_override is not None:
            return rule_override

        if confidence < self.threshold or (urgency == "high" and priority == "P3"):
            return Prediction(
                "review",
                confidence,
                urgency,
                action,
                "Confiance insuffisante ou signes d’urgence contradictoires.",
                language,
            )
        if item.vip and priority == "P2":
            return Prediction(
                "P1",
                confidence,
                urgency,
                action,
                "Contact ou domaine VIP et message à traiter.",
                language,
            )
        reason = {
            "P1": "Le sujet et le texte indiquent une action prioritaire.",
            "P2": "Le sujet et le texte indiquent un suivi à prévoir.",
            "P3": "Le sujet et le texte évoquent principalement une information.",
        }[priority]
        return Prediction(priority, confidence, urgency, action, reason, language)

    @staticmethod
    def classify_notification(
        item: ClassifierInput, language: str | None
    ) -> Prediction:
        event = item.notification
        if event == "private_message":
            return Prediction(
                "P1" if item.vip else "P2",
                1.0,
                "normal",
                "reply",
                "LinkedIn signale un nouveau message privé.",
                language,
            )
        if event == "connection_request":
            return Prediction(
                "P1" if item.vip else "P2",
                1.0,
                "normal",
                "none",
                "LinkedIn signale une demande de connexion.",
                language,
            )
        if event in {"job_alert", "news", "connection_accepted"}:
            return Prediction(
                "P3",
                1.0,
                "low",
                "none",
                "Notification d’information LinkedIn.",
                language,
            )
        return Prediction(
            "review",
            0.0,
            "normal",
            "none",
            "Type de notification LinkedIn inconnu.",
            language,
        )


@lru_cache(maxsize=1)
def local_classifier() -> LocalClassifier:
    return LocalClassifier(load_examples())


def evaluate(
    classifier: LocalClassifier | None = None,
    cases: list[Example] | None = None,
) -> dict:
    clf = classifier or local_classifier()
    eval_cases = (
        cases
        if cases is not None
        else [example for example in load_examples() if example.split == "test"]
    )
    predicted = [
        clf.classify(
            ClassifierInput(example.source, "content_available", content=example.text)
        ).priority
        for example in eval_cases
    ]
    expected = [example.priority for example in eval_cases]
    by_language = {}
    for language in sorted({example.language for example in eval_cases}):
        pairs = [
            (example.priority, result)
            for example, result in zip(eval_cases, predicted, strict=True)
            if example.language == language
        ]
        by_language[language] = {
            "examples": len(pairs),
            "correct": sum(want == got for want, got in pairs),
            "review": sum(got == "review" for _, got in pairs),
            "p1_missed": sum(want == "P1" and got != "P1" for want, got in pairs),
        }
    by_source = {}
    for source in sorted({example.source for example in eval_cases}):
        pairs = [
            (example.priority, result)
            for example, result in zip(eval_cases, predicted, strict=True)
            if example.source == source
        ]
        by_source[source] = {
            "examples": len(pairs),
            "correct": sum(want == got for want, got in pairs),
            "review": sum(got == "review" for _, got in pairs),
            "p1_missed": sum(want == "P1" and got != "P1" for want, got in pairs),
        }
    report = classification_report(
        expected, predicted, labels=LABELS[:3], output_dict=True, zero_division=0
    )
    total = len(eval_cases)
    review_count = predicted.count("review")
    p1_total = sum(1 for want in expected if want == "P1")
    p1_fn = sum(
        1
        for want, got in zip(expected, predicted, strict=True)
        if want == "P1" and got != "P1"
    )
    p1_recall = round((p1_total - p1_fn) / p1_total, 4) if p1_total else 1.0
    return {
        "model": clf.version,
        "dataset_sha256": clf.dataset_sha256,
        "seed": clf.seed,
        "feature_schema": clf.feature_schema,
        "threshold": clf.threshold,
        "evaluation_messages": total,
        "correct": sum(
            want == got for want, got in zip(expected, predicted, strict=True)
        ),
        "review": review_count,
        "coverage": round(1 - (review_count / total), 4) if total else 0.0,
        "abstention_rate": round(review_count / total, 4) if total else 0.0,
        "p1_recall": p1_recall,
        "p1_false_negatives": p1_fn,
        "macro_f1": round(float(report.get("macro avg", {}).get("f1-score", 0.0)), 4),
        "labels": LABELS,
        "by_priority": report,
        "confusion_matrix": confusion_matrix(
            expected, predicted, labels=LABELS
        ).tolist(),
        "by_language": by_language,
        "by_source": by_source,
    }
