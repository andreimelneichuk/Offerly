"""
Подгонка существующего резюме под вакансию для внешних источников Hirify (Telegram, Global и т.п.).

Модель не пишет резюме с нуля: она получает резюме с id у каждой строки и возвращает список правок
(заменить строку, переставить блок, добавить смежный навык). Применяет и проверяет правки этот модуль:
правка, которая вводит новые цифры или технологии, ссылается на несуществующую строку или добавляет
навык без близкого уже в резюме, отклоняется и показывается пользователю.
"""
import copy
import hashlib
import html
import json
import re
from typing import Any, Dict, List, Optional, Tuple


MAX_EDITS = 20
MAX_ADDED_SKILLS = 5
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
BULLET_RE = re.compile(r"^\s*[-•*–—]\s*")
# Новые слова в переформулированной строке должны уже встречаться в резюме: так модель не допишет навыки,
# обязанности и результаты, которых у кандидата нет. Слова сравниваются по началу (5 букв) — это покрывает падежи и формы.
WORD_RE = re.compile(r"[a-zа-яё0-9+#]+", re.I)
STOP_WORDS = set("и в во на с со по для до из от к о об а но что как это при за без через под над или его её их также".split())
NOVEL_WORDS_ALLOWED = 1


def _stems(text: str) -> Dict[str, str]:
    """Основа слова → само слово. Латиница и цифры — термины, их сравниваем целиком."""
    out = {}
    for word in WORD_RE.findall(str(text or "")):
        w = word.casefold()
        if w in STOP_WORDS or (len(w) < 3 and not re.search(r"[a-z0-9]", w)):
            continue
        # Латиница: «embeddings» = «embedding»; кириллица — по первым 4 буквам («опыт» = «опытом»)
        out.setdefault((re.sub(r"(?<=[a-z]{3})e?s$", "", w) if re.search(r"[a-z]", w) else w)
                       if re.search(r"[a-z0-9]", w) else w[:4], word)
    return out




def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


BLOCK_TAG_RE = re.compile(r"<\s*(?:br|/?p|/?ul|/?ol|/?div|/li|/?h\d)\b[^>]*>", re.I)
TAG_RE = re.compile(r"<[^>]+>")
# Строка целиком в <strong>/<b> или короткая строка с двоеточием на конце — подзаголовок внутри текста
WHOLE_BOLD_RE = re.compile(r"^\s*<(strong|b)>(.*?)</\1>\s*$", re.I | re.S)


def _lines(text: str) -> List[Dict[str, Any]]:
    """Текст резюме (простой или HTML, как отдаёт Hirify) → строки. Пункты списков — отдельные строки,
    подзаголовки помечены heading."""
    text = str(text or "")
    text = re.sub(r"<\s*li\b[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"(<\s*/\s*(?:strong|b)\s*>)(?=\s*<\s*(?:ul|ol)\b)", r"\1\n", text, flags=re.I)
    text = BLOCK_TAG_RE.sub("\n", text)
    out = []
    for raw in text.splitlines():
        bold = WHOLE_BOLD_RE.match(raw)
        line = BULLET_RE.sub("", html.unescape(TAG_RE.sub("", raw))).strip()
        if not line:
            continue
        heading = bool(bold) or (line.endswith(":") and len(line) <= 60)
        out.append({"text": line.rstrip(":") if heading else line, "heading": heading})
    return out


def build_document(resume: Dict[str, Any]) -> Dict[str, Any]:
    """Резюме (формат get_resume у клиентов площадок) → документ со стабильными id строк и блоков."""
    summary = [{"id": f"summary:{i}", **line} for i, line in enumerate(_lines(resume.get("skills")), 1)]
    skills = [s.get("name") if isinstance(s, dict) else str(s) for s in resume.get("key_skills") or []]
    blocks = []
    for n, exp in enumerate(resume.get("experience") or [], 1):
        header = " — ".join(x for x in (exp.get("position"), exp.get("company")) if x)
        blocks.append({
            "id": f"exp:{n}",
            "header": header or f"Место работы {n}",
            "period": exp.get("period") or "",
            "lines": [{"id": f"exp:{n}:{i}", **line} for i, line in enumerate(_lines(exp.get("description")), 1)],
        })
    name = " ".join(x for x in (resume.get("first_name"), resume.get("last_name")) if x)
    return {
        "name": name,
        "location": resume.get("location") or "",
        "headline": {"id": "headline", "text": resume.get("title") or ""},
        "sections": [
            {"id": "summary", "title": "О себе", "lines": summary},
            {"id": "experience", "title": "Опыт работы", "blocks": blocks},
            {"id": "skills", "title": "Навыки", "skills": [s for s in skills if s]},
        ],
    }


def document_hash(doc: Dict[str, Any]) -> str:
    return hashlib.sha1(json.dumps(doc, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _section(doc: Dict[str, Any], section_id: str) -> Dict[str, Any]:
    return next(s for s in doc["sections"] if s["id"] == section_id)


def _all_lines(doc: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    lines = {"headline": doc["headline"]}
    lines.update({l["id"]: l for l in _section(doc, "summary")["lines"]})
    for block in _section(doc, "experience")["blocks"]:
        lines.update({l["id"]: l for l in block["lines"]})
    return lines


def document_text(doc: Dict[str, Any]) -> str:
    """Весь текст резюме одной строкой — для проверки, упоминается ли в нём навык или число."""
    parts = [l["text"] for l in _all_lines(doc).values()] + _section(doc, "skills")["skills"]
    parts += [b["header"] for b in _section(doc, "experience")["blocks"]]
    return " \n ".join(parts)


LEADING_WORD_RE = re.compile(r"^(?:и|в|во|на|с|со|для|по|через|до|от|при|без|and|with|for|in|on|via|using|to|from)\s+", re.I)
# Предлоги направления: «с Oracle на PostgreSQL» нельзя перевернуть в «с PostgreSQL на Oracle»
DIRECTION_RE = re.compile(r"(?<!\w)(с|со|на|из|в|до|от|from|to|into)\s+([\w.+#-]+)", re.I)

# Границы частей строки: после знаков препинания, перед скобкой и тире, перед предлогами и союзами
FRAGMENT_SPLIT_RE = re.compile(
    r"(?<=[,;:])\s+|\s+(?=[(—–])|\s+(?=(?:и|в|во|на|с|со|для|по|через|до|от|при|без|and|with|for|in|on|via|using|to|from)\s)",
    re.I)


def fragments(text: str) -> List[str]:
    """Части строки для разбора: модель называет номера частей, а не печатает текст — так нечего выдумать.
    Часть из одного слова приклеивается к следующей (в конце строки — к предыдущей)."""
    out, carry = [], ""
    for part in FRAGMENT_SPLIT_RE.split(str(text or "").strip()):
        part = f"{carry} {part}".strip()
        carry = part if len(part.split()) < 2 else ""
        if part and not carry:
            out.append(part)
    if carry:
        out[-1:] = [f"{out[-1]} {carry}"] if out else [carry]
    return out


def _prompt_line(line: Dict[str, Any], numbered: bool = False) -> str:
    if line.get("heading"):
        return f"**{line['text']}**"
    parts = fragments(line["text"]) if numbered else []
    text = " ".join(f"{{{i}}} {p}" for i, p in enumerate(parts, 1)) if len(parts) > 1 else line["text"]
    return f"[{line['id']}] {text}"


def document_for_prompt(doc: Dict[str, Any], numbered: bool = False) -> str:
    """Резюме с id в квадратных скобках: модель ссылается на них в правках.
    numbered — части строк помечены {1}, {2}…: модель выбирает, что подсветить, по номерам."""
    out = [f"[headline] {doc['headline']['text']}"]
    for section in doc["sections"]:
        out.append(f"\n## [{section['id']}] {section['title']}")
        if section["id"] == "skills":
            out.append(", ".join(section["skills"]) or "(пусто)")
        elif section["id"] == "summary":
            out += [_prompt_line(l, numbered) for l in section["lines"]]
        else:
            for block in section["blocks"]:
                out.append(f"### [{block['id']}] {block['header']} ({block['period']})")
                out += [_prompt_line(l, numbered) for l in block["lines"]]
    return "\n".join(out)


def _contains_term(text: str, term: str) -> bool:
    """Термин встречается в тексте отдельным словом (C++ и Node.js тоже)."""
    t = _norm(term)
    return bool(t) and re.search(rf"(?<![\w]){re.escape(t)}(?![\w])", _norm(text)) is not None


def _mentions(text: str, term: str) -> bool:
    """Термин есть в тексте с точностью до формы слова: «логистическую регрессию» = «логистическая регрессия»."""
    if _contains_term(text, term):
        return True
    term_stems = set(_stems(term))
    return bool(term_stems) and term_stems <= set(_stems(text))


def _has_skill(resume_text: str, skills: List[str], name: str) -> bool:
    """Навык уже есть в резюме: в списке навыков или в тексте."""
    return any(_norm(s) == _norm(name) for s in skills) or _contains_term(resume_text, name)


def _line_context(doc: Dict[str, Any], line_id: str) -> str:
    """Текст места работы, к которому относится строка; для остальных строк — пусто."""
    if not line_id.startswith("exp:"):
        return ""
    block_id = ":".join(line_id.split(":")[:2])
    block = next((b for b in _section(doc, "experience")["blocks"] if b["id"] == block_id), None)
    return " ".join([block["header"]] + [l["text"] for l in block["lines"]]) if block else ""


def _check_replace(edit: Dict[str, Any], line: Dict[str, Any], tech_terms: List[str],
                   resume_stems: Optional[Dict[str, str]] = None, context: str = "") -> Optional[str]:
    """Причина отказа или None. Строка переформулируется только фактами своего места работы: без новых чисел,
    терминов и слов, которых нет в резюме, и без потери того, что в ней было."""
    new, old = (edit.get("new_text") or "").strip(), line["text"]
    if not new:
        return "пустой текст"
    if line.get("heading"):
        return "подзаголовок не правится"
    if [w.casefold() for w in WORD_RE.findall(new)] == [w.casefold() for w in WORD_RE.findall(old)]:
        return "текст не изменился"  # поменялись только знаки препинания — для читателя это та же строка
    for number in NUMBER_RE.findall(new):
        if number not in old:
            return f"число {number} не встречается в исходной строке"
    for term in tech_terms:
        # Технология из того же места работы — правда о нём, её можно вынести в эту строку
        if _contains_term(new, term) and not _mentions(old, term) and not _mentions(context, term):
            return f"«{term}» нет в этом месте работы" if context else f"«{term}» нет в этой строке"
        if _contains_term(old, term) and not _mentions(new, term):
            return f"из строки пропал «{term}»"
    for number in NUMBER_RE.findall(old):
        if number not in new:
            return f"из строки пропало число {number}"
    old_pairs = {(p.casefold(), w.casefold()) for p, w in DIRECTION_RE.findall(old)}
    old_words = {w for _, w in old_pairs}
    for p, w in DIRECTION_RE.findall(new):
        if w.casefold() in old_words and (p.casefold(), w.casefold()) not in old_pairs \
                and re.search(r"[A-ZА-ЯЁ]", w) and p.casefold() not in ("в",):
            return f"перевёрнут смысл: «{p} {w}»"
    # Названия и аббревиатуры (СФР, Revit, ГЭСН) — факты строки, при переформулировке они не теряются
    for name in re.findall(r"\b(?:[A-ZА-ЯЁ]{2,}|[A-Za-z][\w.+#-]*)\b", old):
        if not _mentions(new, name) and name.casefold() not in STOP_WORDS:
            return f"из строки пропал «{name}»"
    if resume_stems is not None:
        novel = [w for stem, w in _stems(new).items() if stem not in resume_stems]
        terms = [w for w in novel if re.search(r"[a-z0-9]", w, re.I) or (len(w) > 1 and w.isupper())]
        if terms:
            return f"«{terms[0]}» нет в резюме"
        if len(novel) > NOVEL_WORDS_ALLOWED:
            return f"новые слова, которых нет в резюме: {', '.join(novel[:4])}"
    if len(new) > max(len(old) * 1.6, len(old) + 120):
        return "строка выросла слишком сильно"
    return None


def _check_fact_line(new: str, answer: str, tech_terms: List[str], known_stems: Dict[str, str]) -> Optional[str]:
    """Строка из ответа кандидата: только его факты — без чисел, инструментов и слов, которых нет ни в ответе, ни в резюме."""
    new = (new or "").strip()
    if not new:
        return "пустой текст"
    for number in NUMBER_RE.findall(new):
        if number not in answer:
            return f"числа {number} нет в вашем ответе"
    for term in tech_terms:
        if _contains_term(new, term) and not _mentions(answer, term):
            return f"«{term}» нет в вашем ответе"
    novel = [w for stem, w in _stems(new).items() if stem not in known_stems]
    terms = [w for w in novel if re.search(r"[a-z0-9]", w, re.I) or (len(w) > 1 and w.isupper())]
    if terms:
        return f"«{terms[0]}» нет в вашем ответе"
    if len(novel) > NOVEL_WORDS_ALLOWED + 2:
        return f"новые слова, которых нет в ответе: {', '.join(novel[:4])}"
    if len(new) > max(len(answer) * 1.6, len(answer) + 80):
        return "строка длиннее ответа"
    return None


EVIDENCE_SPLIT_RE = re.compile(r"[,;/]|\s+или\s+|\s+and\s+")


def _evidence_parts(evidence: str) -> List[str]:
    """«Revit, [exp:2:3]» → ["Revit", "exp:2:3"]: модель пишет основание списком, с id и пометками в скобках."""
    parts = []
    for part in EVIDENCE_SPLIT_RE.split(str(evidence or "")):
        part = re.sub(r"\((?:навык|skill)[^)]*\)|[\[\]«»\"]|^\s*skills?\s*:", "", part, flags=re.I).strip(" .")
        if part:
            parts.append(part)
    return parts


def skills_from_requirements(requirements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Смежные навыки по разбору модели: требование «близко» с равноценной заменой из резюме."""
    return [{"op": "add_skill", "skill": (r.get("add_skill") or r.get("requirement") or "").strip(),
             "adjacent_to": r.get("evidence") or "", "reason": r.get("why") or ""}
            for r in requirements if _norm(r.get("status")) == "близко"
            and len((r.get("add_skill") or r.get("requirement") or "").split()) <= 3]


def apply_edits(doc: Dict[str, Any], edits: List[Dict[str, Any]], vacancy: Dict[str, Any],
                requirements: Optional[List[Dict[str, Any]]] = None) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Применяет правки к копии документа. Возвращает (новый документ, принятые, отклонённые).
    requirements — разбор требований от модели: по нему проверяется порядок мест работы."""
    result = copy.deepcopy(doc)
    resume_text = document_text(doc)
    vacancy_terms = [s for s in vacancy.get("skills") or [] if isinstance(s, str) and s.strip()]
    vacancy_text = " ".join([vacancy.get("title") or "", vacancy.get("description") or ""] + vacancy_terms)
    lines = _all_lines(result)
    skills = _section(result, "skills")["skills"]
    resume_stems = _stems(resume_text + " " + " ".join(l["text"] for l in _all_lines(doc).values()))
    tech_terms = [t for t in dict.fromkeys(vacancy_terms + list(skills))]
    blocks = _section(result, "experience")["blocks"]
    applied, rejected, touched = [], [], set()
    added_skills = 0

    def reject(edit, reason):
        if reason != "текст не изменился":  # модель вернула строку как была — она её не правила, это не отказ
            rejected.append({**edit, "reject_reason": reason})

    for edit in edits[:MAX_EDITS]:
        op, target = edit.get("op"), edit.get("target_id") or ""
        if op == "replace":
            line = lines.get(target)
            if not line:
                reject(edit, "строки с таким id нет")
            elif target in touched:
                reject(edit, "строка уже изменена")
            elif reason := _check_replace(edit, line, tech_terms, resume_stems, _line_context(doc, target)):
                reject(edit, reason)
            else:
                applied.append({**edit, "old_text": line["text"]})
                line["text"] = edit["new_text"].strip()
                touched.add(target)
        elif op == "move":
            pool = blocks if target.startswith("exp:") else result["sections"]
            index = next((i for i, item in enumerate(pool) if item["id"] == target), None)
            position = edit.get("position")
            if index is None:
                reject(edit, "блока с таким id нет")
            elif not isinstance(position, int) or not 1 <= position <= len(pool):
                reject(edit, "некорректная позиция")
            elif index == position - 1:
                continue  # блок уже на этом месте — правка ничего не меняет
            elif pool is blocks and (reason := _check_order(pool, index, position - 1, vacancy_terms, requirements)):
                reject(edit, reason)
            else:
                item = pool.pop(index)
                pool.insert(position - 1, item)
                title = item.get("header") or item.get("title")
                applied.append({**edit, "title": title, "from_position": index + 1})
        elif op == "add_skill":
            # Слабые модели кладут навык в new_text или target_id вместо skill
            skill = (edit.get("skill") or edit.get("new_text") or ("" if target in ("", "skills") else target)).strip()
            adjacent = (edit.get("adjacent_to") or "").strip()
            edit = {**edit, "skill": skill}
            if not skill:
                reject(edit, "пустой навык")
            elif _has_skill(resume_text, skills, skill):
                continue  # навык уже есть — правка ничего не меняет
            elif added_skills >= MAX_ADDED_SKILLS:
                reject(edit, "слишком много добавленных навыков")
            elif edit.get("fact"):  # кандидат сам подтвердил опыт — смежный навык в резюме не нужен
                skills.append(skill)
                added_skills += 1
                applied.append(edit)
            elif not any(_contains_term(resume_text, part) for part in _evidence_parts(adjacent)):
                reject(edit, f"в резюме нет близкого навыка{f' «{adjacent}»' if adjacent else ''}")
            elif not _contains_term(vacancy_text, skill):
                reject(edit, "навык не требуется в вакансии")
            else:
                skills.append(skill)
                added_skills += 1
                applied.append(edit)
        elif op == "add_line":
            # Кандидат отвечал на вопрос о требовании — его название тоже часть ответа
            answer = f"{edit.get('requirement') or ''} {edit.get('answer') or ''}".strip()
            known = {**resume_stems, **_stems(answer)}
            block = next((b for b in blocks if b["id"] == target), None)
            if target != "summary" and block is None:
                reject(edit, "блока с таким id нет")
            elif reason := _check_fact_line(edit.get("new_text"), answer, tech_terms, known):
                reject(edit, reason)
            else:
                line = {"id": edit.get("line_id") or f"{target}:new", "text": edit["new_text"].strip(), "heading": False}
                if block is not None:
                    block["lines"].append(line)
                else:  # в конец вступления «О себе», а не в его подразделы
                    summary = _section(result, "summary")["lines"]
                    summary.insert(len(_split_summary(summary)[0]), line)
                applied.append(edit)
        else:
            reject(edit, "неизвестная операция")
    return result, applied, rejected


COVERAGE_STATUS = {"есть": "ok", "частично": "partial", "близко": "adjacent", "нет": "missing"}


def _evidence_text(doc: Dict[str, Any], evidence: str) -> str:
    """Основание модели бывает ссылкой «summary:17:1» (строка 17, часть 1) — читателю показываем сам текст."""
    lines = _all_lines(doc)
    out = []
    for part in _evidence_parts(evidence):
        line_id, _, tail = part.partition(" ")
        pieces = line_id.split(":")
        while pieces and ":".join(pieces) not in lines:
            pieces.pop()
        line = lines.get(":".join(pieces)) if pieces else None
        if line is None or tail:
            out.append(part)
            continue
        extra = line_id.split(":")[len(pieces):]
        frags = fragments(line["text"])
        n = int(extra[0]) if extra and extra[0].isdigit() else 0
        out.append((frags[n - 1] if 0 < n <= len(frags) else line["text"]).strip(" ,;."))
    return ", ".join(dict.fromkeys(out))


def coverage(doc: Dict[str, Any], applied: List[Dict[str, Any]], vacancy: Dict[str, Any],
             requirements: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Требования вакансии против резюме. С разбором модели — её статусы (она понимает «AI-агенты» = «ai agents»);
    без него — стек вакансии по совпадению слов. «Близко» засчитывается, только если навык действительно добавлен."""
    added = {_norm(e["skill"]): e.get("adjacent_to") for e in applied if e.get("op") == "add_skill"}
    if requirements:
        out = []
        for r in requirements:
            status = COVERAGE_STATUS.get(_norm(r.get("status")), "missing")
            if status == "adjacent" and _norm(r.get("add_skill") or r.get("requirement")) not in added:
                status = "partial"
            out.append({"requirement": r.get("requirement") or "", "status": status,
                        "evidence": _evidence_text(doc, r.get("evidence")), "why": r.get("why") or "",
                        **({"adjacent_to": r.get("evidence")} if status == "adjacent" else {})})
        return out
    resume_text = document_text(doc)
    out = []
    for skill in vacancy.get("skills") or []:
        if not isinstance(skill, str) or not skill.strip():
            continue
        if _contains_term(resume_text, skill):
            out.append({"requirement": skill, "status": "ok"})
        elif _norm(skill) in added:
            out.append({"requirement": skill, "status": "adjacent", "adjacent_to": added[_norm(skill)]})
        else:
            out.append({"requirement": skill, "status": "missing"})
    return out


# «LLM и агенты: LangChain, LangGraph, MCP» — перечень под ярлыком: порядок в нём ничего не подсвечивает,
# а перестановка ломает ярлык («LangChain: LLM и агенты: …»)
SKILL_LIST_RE = re.compile(r"^[^:,]{1,40}:\s*[^,]+(?:,[^,]+){2,}$")
MAX_QUESTIONS = 4
QUESTION_STATUSES = ("нет", "частично", "близко")


def facts_for_prompt(facts: Optional[List[Dict[str, Any]]]) -> str:
    """Сохранённые ответы кандидата — строками [fact:N] для разбора; N совпадает с id строки, если ответ попадёт в резюме."""
    return "\n".join(
        f"[fact:{n}] требование «{f['requirement']}»: "
        + (f"ответ кандидата: {f['answer']}" if f.get("has_experience") and f.get("answer") else "такого опыта нет")
        for n, f in enumerate(facts or [], 1))


def pending_questions(doc: Dict[str, Any], requirements: List[Dict[str, Any]],
                      facts: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Вопросы модели о правдоподобном, но не указанном опыте — кроме тех, на которые кандидат уже ответил."""
    answered = {_norm(f["requirement"]) for f in facts or []}
    blocks = {b["id"] for b in _section(doc, "experience")["blocks"]}
    out = []
    for r in requirements:
        question = (r.get("question") or "").strip()
        if not question or _norm(r.get("status")) not in QUESTION_STATUSES or _norm(r.get("requirement")) in answered:
            continue
        where = next((w for w in re.findall(r"exp:\d+", r.get("where") or r.get("evidence") or "") if w in blocks), "")
        out.append({"requirement": r.get("requirement") or "", "question": question, "where": where})
    return list({_norm(q["requirement"]): q for q in out}.values())[:MAX_QUESTIONS]


def fact_edits(doc: Dict[str, Any], requirements: List[Dict[str, Any]], facts: Optional[List[Dict[str, Any]]],
               analyzer) -> List[Dict[str, Any]]:
    """Ответы кандидата, которые модель засчитала этой вакансии, — новые строки резюме его же словами."""
    referenced = {m for r in requirements for m in re.findall(r"fact:(\d+)", r.get("evidence") or "")}
    wanted = {_norm(r.get("requirement")) for r in requirements}
    items = []
    for n, f in enumerate(facts or [], 1):
        if f.get("has_experience") and (f.get("answer") or "").strip() and (str(n) in referenced or _norm(f["requirement"]) in wanted):
            items.append({"target_id": f"fact:{n}", "requirement": f["requirement"], "answer": f["answer"].strip(), "fact": f})
    if not items:
        return []
    phrased = analyzer.phrase_resume_facts([{k: i[k] for k in ("target_id", "requirement", "answer")} for i in items])
    # Модели пишут id по-разному («fact:1», «1»); при одном ответе id не важен
    texts = {}
    for p in phrased or []:
        tid = str(p.get("target_id") or "").strip()
        tid = f"fact:{tid}" if tid.isdigit() else tid
        texts[tid] = (p.get("new_text") or "").strip()
    if len(items) == 1 and len(texts) == 1:
        texts = {items[0]["target_id"]: next(iter(texts.values()))}
    blocks = {b["id"] for b in _section(doc, "experience")["blocks"]}
    edits = []
    for i in items:
        # ИИ недоступен — ответ как есть: это слова самого кандидата
        text = texts.get(i["target_id"], i["answer"] if phrased is None else "")
        if not text:
            continue
        where = i["fact"].get("where_id") if i["fact"].get("where_id") in blocks else "summary"
        edits.append({"op": "add_line", "target_id": where, "line_id": i["target_id"], "new_text": text,
                      "answer": i["answer"], "requirement": i["requirement"],
                      "reason": f"ваш ответ про «{i['requirement']}»"})
        if len(i["requirement"].split()) <= 3:
            edits.append({"op": "add_skill", "skill": i["requirement"], "fact": True,
                          "reason": f"ваш ответ про «{i['requirement']}»"})
    return edits


def tailor_with_ai(doc: Dict[str, Any], vacancy: Dict[str, Any], analyzer,
                   facts: Optional[List[Dict[str, Any]]] = None, ask: bool = False) -> Optional[Dict[str, Any]]:
    """Конвейер: модель разбирает резюме против вакансии (чего нет, что близко, какие строки подсветить, о чём
    спросить кандидата), затем переформулирует только выбранные строки, не видя вакансии. Порядок мест работы и
    навыки код берёт из разбора. ask — сначала вернуть вопросы, если они есть ({"questions": [...]}).
    facts — сохранённые ответы кандидата. None — ИИ недоступен."""
    analysis = analyzer.analyze_resume_fit(document_for_prompt(doc, numbered=True), vacancy, facts_for_prompt(facts))
    if analysis is None:
        return None
    requirements, highlights, provider, model = analysis
    if ask and (questions := pending_questions(doc, requirements, facts)):
        return {"questions": questions, "requirements": requirements, "provider": provider, "model": model}
    lines = _all_lines(doc)
    items = []
    for h in highlights:
        line = lines.get(h.get("target_id"))
        if not line or h["target_id"] == "headline" or line.get("heading") or SKILL_LIST_RE.match(line["text"]):
            continue
        parts = fragments(line["text"])
        chosen = sorted({n for n in h.get("parts") or [] if 1 <= n <= len(parts)})
        if chosen and 1 not in chosen:  # выбранное уже в начале строки — выносить нечего
            items.append({"target_id": h["target_id"], "text": line["text"], "requirement": h.get("requirement") or "",
                          "phrase": " … ".join(LEADING_WORD_RE.sub("", parts[n - 1].strip(" ,;:()")) for n in chosen)})
    items = list({i["target_id"]: i for i in items}.values())
    rewrites = analyzer.rewrite_resume_lines([{k: i[k] for k in ("target_id", "text", "phrase")} for i in items]) if items else []
    asked = {i["target_id"]: i for i in items}
    replaces = [{"op": "replace", "target_id": r["target_id"], "new_text": r["new_text"],
                 "reason": f"в начало строки: «{asked[r['target_id']]['phrase']}»"
                           + (f" — требование «{asked[r['target_id']]['requirement']}»" if asked[r['target_id']]['requirement'] else "")}
                for r in rewrites or [] if r.get("target_id") in asked]
    edits = (heuristic_edits(doc, vacancy, requirements) + replaces + fact_edits(doc, requirements, facts, analyzer)
             + skills_from_requirements(requirements))
    result, applied, rejected = apply_edits(doc, edits, vacancy, requirements)
    return {"document": result, "applied": applied, "rejected": rejected, "requirements": requirements,
            "provider": provider, "model": model}


def _clean(edit: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in edit.items() if k not in ("old_text", "title", "from_position")}


def _block_score(block: Dict[str, Any], terms: List[str], requirements: Optional[List[Dict[str, Any]]] = None) -> int:
    """Сколько требований вакансии подтверждает место работы. По разбору модели — требования «есть», в основании
    которых строки этого места работы (так работает для любой профессии и любых словоформ); без разбора или без ссылок на места работы (слабые модели их не ставят) — стек вакансии."""
    if requirements and any(re.search(r"\bexp:\d", f"{r.get('where') or ''} {r.get('evidence') or ''}") for r in requirements):
        ref = re.compile(rf"(?<![\w:]){re.escape(block['id'])}(?::\d+)?(?![\w:])")
        return sum(_norm(r.get("status")) == "есть"
                   and bool(ref.search(f"{r.get('where') or ''} {r.get('evidence') or ''}")) for r in requirements)
    text = " ".join([block["header"]] + [l["text"] for l in block["lines"]])
    return sum(_contains_term(text, t) for t in terms)


def _check_order(blocks: List[Dict[str, Any]], index: int, position: int, terms: List[str],
                 requirements: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    """Место работы встаёт выше другого, только если стек вакансии в нём есть и его не меньше. Проверяются все пары,
    которые поменялись местами: опустить основное место работы под стажировку — то же, что поднять стажировку."""
    moved = blocks[index]
    passed = blocks[position:index] if position < index else blocks[index + 1:position + 1]
    for other in passed:
        upper, lower = (moved, other) if position < index else (other, moved)
        upper_score, lower_score = _block_score(upper, terms, requirements), _block_score(lower, terms, requirements)
        if upper_score == 0:
            return f"в «{upper['header']}» нет требований вакансии — выше «{lower['header']}» не ставится"
        if upper_score < lower_score:
            return f"в «{lower['header']}» требований вакансии больше"
    return None


def _block_requirements(block: Dict[str, Any], terms: List[str],
                        requirements: Optional[List[Dict[str, Any]]] = None) -> List[str]:
    """Названия требований вакансии, которые подтверждает место работы, — для объяснения перестановки."""
    if requirements and any(re.search(r"\bexp:\d", f"{r.get('where') or ''} {r.get('evidence') or ''}") for r in requirements):
        ref = re.compile(rf"(?<![\w:]){re.escape(block['id'])}(?::\d+)?(?![\w:])")
        return [r.get("requirement") or "" for r in requirements if _norm(r.get("status")) == "есть"
                and ref.search(f"{r.get('where') or ''} {r.get('evidence') or ''}")]
    text = " ".join([block["header"]] + [l["text"] for l in block["lines"]])
    return [t for t in terms if _contains_term(text, t)]


def heuristic_edits(doc: Dict[str, Any], vacancy: Dict[str, Any],
                    requirements: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Места работы, где больше требований вакансии, поднимаются выше: по разбору модели или по стеку вакансии."""
    terms = [s for s in vacancy.get("skills") or [] if isinstance(s, str) and s.strip()]
    blocks = _section(doc, "experience")["blocks"]

    def score(block):
        return _block_score(block, terms, requirements)

    ranked = sorted(blocks, key=score, reverse=True)
    edits = []
    order = [b["id"] for b in blocks]
    by_id = {b["id"]: b for b in blocks}
    for position, block in enumerate(ranked, 1):
        if order[position - 1] != block["id"] and score(block) > 0:
            passed = by_id[order[position - 1]]
            found = _block_requirements(block, terms, requirements)
            edits.append({"op": "move", "target_id": block["id"], "position": position,
                          "reason": f"здесь требований вакансии {len(found)}: {', '.join(found)}; "
                                    f"в «{passed['header']}» — {score(passed)}"})
            order.remove(block["id"])
            order.insert(position - 1, block["id"])
    return edits


def _md_line(line: Dict[str, Any], bullet: bool) -> str:
    if line.get("heading"):
        return f"\n**{line['text']}**"
    return f"- {line['text']}" if bullet else line["text"]


def _split_summary(lines: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """«О себе» на Hirify — это и вступление, и подразделы («Проекты», навыки по группам, образование).
    Вступление — до первого подзаголовка после текста; остальное идёт после опыта, как в обычном резюме."""
    for i, line in enumerate(lines):
        if line.get("heading") and any(not l.get("heading") for l in lines[:i]):
            return lines[:i], lines[i:]
    return lines, []


def render_markdown(doc: Dict[str, Any]) -> str:
    out = []
    if doc.get("name"):
        out.append(f"# {doc['name']}")
    if doc["headline"]["text"]:
        out.append(f"**{doc['headline']['text']}**")
    if doc.get("location"):
        out.append(doc["location"])
    intro, rest = _split_summary(_section(doc, "summary")["lines"])
    for section in doc["sections"]:
        if section["id"] == "skills":
            if section["skills"]:
                out.append(f"\n## {section['title']}\n" + ", ".join(section["skills"]))
        elif section["id"] == "summary":
            if intro:
                out.append(f"\n## {section['title']}\n" + "\n".join(_md_line(l, bullet=False) for l in intro))
        elif section["blocks"]:
            out.append(f"\n## {section['title']}")
            for block in section["blocks"]:
                period = f" · {block['period']}" if block["period"] else ""
                out.append(f"\n### {block['header']}{period}")
                out += [_md_line(l, bullet=True) for l in block["lines"]]
            for line in rest:  # подразделы «О себе» — сразу после опыта
                out.append(f"\n## {line['text']}" if line.get("heading") else _md_line(line, bullet=True))
    if rest and not _section(doc, "experience")["blocks"]:
        out += [f"\n## {l['text']}" if l.get("heading") else _md_line(l, bullet=True) for l in rest]
    return "\n".join(out).strip() + "\n"
