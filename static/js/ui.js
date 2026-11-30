// Базовые UI-утилиты: экранирование HTML, уведомления, подтверждения, ссылки, анимации
import { ic } from "./icons.js";

export const PV_EASE = "cubic-bezier(.4, 0, .2, 1)";
export const motionOk = () => !window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function escapeHtml(unsafe) {
    if (unsafe === null || unsafe === undefined) return "";
    return String(unsafe)
         .replace(/&/g, "&amp;")
         .replace(/</g, "&lt;")
         .replace(/>/g, "&gt;")
         .replace(/"/g, "&quot;")
         .replace(/'/g, "&#039;");
}

export function showToast(message, type = "info") {
    const container = document.getElementById("toast-container");
    if (!container) return;
    
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.style.whiteSpace = "pre-line";
    toast.style.cursor = "pointer";
    toast.setAttribute("title", "Нажмите, чтобы скрыть");
    
    let icon = ic("info", "toast-ic");
    if (type === "success") icon = ic("check-circle", "toast-ic");
    if (type === "error") icon = ic("x-circle", "toast-ic");
    if (type === "warning") icon = ic("alert", "toast-ic");
    
    const cleanMsg = escapeHtml(message).replace(/&lt;br\s*\/?&gt;/gi, "\n");
    toast.innerHTML = `${icon}<span style="line-height: 1.4; flex: 1;">${cleanMsg}</span>`;
    
    const dismiss = () => {
        toast.classList.add("toast-fade-out");
        setTimeout(() => toast.remove(), 300);
    };

    toast.addEventListener("click", dismiss);
    container.appendChild(toast);
    
    setTimeout(dismiss, 5000);
}

export function showConfirm(message) {
    return new Promise((resolve) => {
        const modal = document.getElementById("confirm-modal");
        const msgEl = document.getElementById("confirm-message");
        const okBtn = document.getElementById("confirm-ok-btn");
        const cancelBtn = document.getElementById("confirm-cancel-btn");
        
        if (!modal || !msgEl || !okBtn || !cancelBtn) {
            resolve(confirm(message));
            return;
        }

        msgEl.textContent = message;
        modal.classList.remove("hide");
        
        let resolved = false;
        const cleanup = (result) => {
            if (resolved) return;
            resolved = true;
            modal.classList.add("hide");
            okBtn.removeEventListener("click", onOk);
            cancelBtn.removeEventListener("click", onCancel);
            document.removeEventListener("keydown", onKeyDown);
            modal.removeEventListener("click", onBackdrop);
            resolve(result);
        };
        
        const onOk = () => cleanup(true);
        const onCancel = () => cleanup(false);
        const onKeyDown = (e) => {
            if (e.key === "Escape") cleanup(false);
            else if (e.key === "Enter") cleanup(true);
        };
        const onBackdrop = (e) => {
            if (e.target === modal) cleanup(false);
        };
        
        okBtn.addEventListener("click", onOk, { once: true });
        cancelBtn.addEventListener("click", onCancel, { once: true });
        document.addEventListener("keydown", onKeyDown);
        modal.addEventListener("click", onBackdrop);
    });
}

export function insertAtCursor(textarea, text) {
    if (!textarea) return;
    const start = textarea.selectionStart || 0;
    const end = textarea.selectionEnd || 0;
    const val = textarea.value;
    textarea.value = val.substring(0, start) + text + val.substring(end);
    textarea.selectionStart = textarea.selectionEnd = start + text.length;
    textarea.focus();
}

export async function openExternal(url) {
    const response = await fetch("/api/open-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url })
    });
    if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error(result.detail || "неизвестная ошибка");
    }
}

export function initLiquidGlassInteractivity() {
    let lastMove = 0;
    document.addEventListener("pointermove", (e) => {
        const now = performance.now();
        if (now - lastMove < 32) return; // ~30fps throttle is visually seamless & zero CPU load
        lastMove = now;
        
        const target = (e.target && typeof e.target.closest === "function") 
            ? e.target.closest(".stat-card, .btn-primary, .modal-content, .auth-box") 
            : null;
        if (target) {
            target.style.setProperty("--mouse-x", `${e.offsetX}px`);
            target.style.setProperty("--mouse-y", `${e.offsetY}px`);
        }
    }, { passive: true });
}


export function autoFitTextarea(el) {
    if (!el) return;
    el.style.height = "auto";
    el.style.height = (el.scrollHeight + 2) + "px";
}

document.addEventListener("input", (e) => {
    if (e.target && (e.target.id === "modal-cover-letter-input" || e.target.id === "queries-input")) autoFitTextarea(e.target);
});
window.addEventListener("resize", () => {
    autoFitTextarea(document.getElementById("queries-input"));
    const vm = document.getElementById("vacancy-modal");
    if (vacancyModalRefit && vm && !vm.classList.contains("hide")) vacancyModalRefit();
});
