"""Общий контракт (Protocol), типизированные ошибки и прерываемое ожидание для клиентов площадок."""
import time
from typing import Any, Callable, Dict, List, Optional, Protocol, Tuple, runtime_checkable


class SessionExpiredError(RuntimeError):
    """Сессия на площадке истекла (401/419 или редирект на вход) — требуется повторный вход."""


class CaptchaRequiredError(RuntimeError):
    """Площадка показала капчу / антибот-проверку — автоматическое сканирование нужно остановить."""


class StopRequestedError(RuntimeError):
    """Операция немедленно прервана по запросу пользователя (кнопка «Остановить»)."""


def sleep_interruptible(seconds: float, should_stop: Optional[Callable[[], bool]] = None) -> bool:
    """Спит указанное время, но мгновенно просыпается при запросе остановки.

    Возвращает True, если остановка была запрошена (до или во время ожидания).
    """
    if should_stop and should_stop():
        return True
    if seconds <= 0:
        return False
    if should_stop is None:
        time.sleep(seconds)
        return False
    event = getattr(should_stop, "event", None)
    if event is not None:
        return bool(event.wait(seconds) or should_stop())
    deadline = time.monotonic() + seconds
    while True:
        if should_stop():
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.05, remaining))


@runtime_checkable
class JobPlatformClient(Protocol):
    @classmethod
    def is_busy(cls) -> bool: ...

    def start(self, headless: bool = True, args: Optional[List[str]] = None) -> Any: ...

    def stop(self) -> Any: ...

    def open_login_browser(self) -> Any: ...

    def check_session_and_get_info(self, attempts: int = 2) -> Tuple[bool, Optional[Dict[str, Any]]]: ...

    def is_logged_in(self) -> bool: ...

    def get_my_resumes(self) -> List[Dict[str, Any]]: ...

    def get_applicant_profile(self) -> Dict[str, str]: ...

    def get_resume(self, resume_id: str = ...) -> Dict[str, Any]: ...

    def search_vacancies(
        self,
        query: str = ...,
        area_id: str = ...,
        period_days: int = 3,
        max_pages: int = 2,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> List[Dict[str, Any]]: ...

    def get_recommended_vacancies(
        self,
        resume_id: str,
        area_id: str = ...,
        period_days: int = 3,
        max_pages: int = 3,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> List[Dict[str, Any]]: ...

    def get_vacancy_details(self, vacancy_id: str) -> Dict[str, Any]: ...

    def get_vacancy_questions(self, vacancy_id: str) -> List[Dict[str, Any]]: ...

    def apply_to_vacancy(
        self,
        vacancy_id: str,
        resume_title_or_id: str,
        cover_letter: str,
        answers: Optional[Dict[str, Any]] = None,
        dry_run: bool = False,
    ) -> Tuple[bool, str]: ...
