"""Группировка чатов по темам: TF-IDF + KMeans, число тем по силуэту.

Работает локально, без внешних API и без Flask.
"""

from __future__ import annotations

import re
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass

import numpy as np
from sklearn.cluster import KMeans
from sklearn.exceptions import ConvergenceWarning
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import silhouette_score

MIN_TOPICS, MAX_TOPICS = 2, 12
TOKEN = re.compile(r"[a-zа-яё][a-zа-яё0-9+#]{2,}")

STOP = set(
    """
    и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне
    было вот от меня еще нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до
    вас нибудь опять уж вам ведь там потом себя ничего ей может они тут где есть надо ней для мы
    тебя их чем была сам чтоб без будто чего раз тоже себе под будет ж тогда кто этот того потому
    этого какой совсем ним здесь этом один почти мой тем чтобы нее сейчас были куда зачем всех
    никогда можно при наконец два об другой хоть после над больше тот через эти нас про всего них
    какая много разве три эту моя впрочем хорошо свою этой перед иногда лучше чуть том нельзя такой
    им более всегда конечно всю между это как помоги помогите объясни сделай дай подскажи нужно
    пожалуйста спасибо привет вопрос можешь напиши расскажи почему зачем какие каким
    the and for you your with this that are how what can please help from not but have was use
    into about will would should could does did out all any also just like make get
    """.split()  # noqa: SIM905
)


@dataclass
class TopicResult:
    labels: list[int]  # номер темы для каждого текста
    keywords: list[list[str]]  # ключевые слова каждой темы


def _stem(token: str) -> str:
    return token[:6] if len(token) > 6 else token


def tokenize(text: str) -> list[str]:
    """Нижний регистр, слова от 3 букв, без стоп-слов, грубая основа (6 символов)."""
    return [_stem(t) for t in TOKEN.findall(text.lower().replace("ё", "е")) if t not in STOP]


def _surface_forms(texts: list[str]) -> dict[str, str]:
    """Основа → самая частая полная форма слова (для подписей)."""
    forms: dict[str, Counter] = defaultdict(Counter)
    for text in texts:
        for t in TOKEN.findall(text.lower().replace("ё", "е")):
            if t not in STOP:
                forms[_stem(t)][t] += 1
    return {s: c.most_common(1)[0][0] for s, c in forms.items()}


def cluster(
    texts: list[str], max_topics: int = MAX_TOPICS, exclude: set[str] | frozenset = frozenset()
) -> TopicResult:
    """Делит тексты на 2–12 тем; при < 4 текстах или пустом словаре — одна тема.

    exclude — слова, которых не должно быть в подписях (для подтем: слова родительской темы).
    """
    n = len(texts)
    if n == 0:
        return TopicResult([], [])
    vec = TfidfVectorizer(
        analyzer=tokenize, min_df=1, max_df=0.6 if n >= 10 else 1.0, sublinear_tf=True
    )
    try:
        x = vec.fit_transform(texts)
    except ValueError:  # пустой словарь
        return TopicResult([0] * n, [["разное"]])
    terms = np.array(vec.get_feature_names_out())
    forms = _surface_forms(texts)

    def label_of(weights: np.ndarray) -> list[str]:
        top = []
        for i in weights.argsort()[::-1]:
            if weights[i] <= 0 or len(top) == 3:
                break
            word = forms.get(terms[i], terms[i])
            if word not in exclude:
                top.append(word)
        return top or ["разное"]

    if n < 4 or x.shape[1] < 2:
        return TopicResult([0] * n, [label_of(np.asarray(x.sum(axis=0)).ravel())])

    best = None
    upper = min(max_topics, n - 1)
    for k in range(MIN_TOPICS, upper + 1):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ConvergenceWarning)
            km = KMeans(n_clusters=k, n_init=5, random_state=0).fit(x)
        if len(set(km.labels_)) < k:  # повторяющиеся тексты: тем меньше, чем k
            break
        score = silhouette_score(
            x, km.labels_, metric="cosine", sample_size=min(n, 2000), random_state=0
        )
        if best is None or score > best[0] + 1e-9:
            best = (score, km)
    if best is None:
        return TopicResult([0] * n, [label_of(np.asarray(x.sum(axis=0)).ravel())])
    km = best[1]
    # перенумеровать темы по размеру: 0 — самая большая
    order = [lab for lab, _ in Counter(km.labels_).most_common()]
    remap = {old: new for new, old in enumerate(order)}
    labels = [remap[int(lab)] for lab in km.labels_]
    keywords = [label_of(km.cluster_centers_[old]) for old in order]
    return TopicResult(labels, keywords)


def conversation_text(title: str, user_messages: list[str], limit: int = 3000) -> str:
    """Текст чата для тем: название дважды (оно информативнее) + реплики пользователя."""
    body = " ".join(user_messages)[:limit]
    return f"{title} {title} {body}"
