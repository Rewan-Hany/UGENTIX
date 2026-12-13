"""Browser Automation (Playwright). One BrowserSession per simulation, shared by the agents one after another."""
import os
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag

from .models import ClickResult, NavResult, Observation
from .security import UnsafeTarget, check_url

OBSERVE_JS = r"""
() => {
  const vis = (el) => { const r = el.getClientRects(); if (!r.length) return false;
    const s = getComputedStyle(el); return s.visibility !== 'hidden' && s.display !== 'none'; };
  const txt = (el) => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
  const nameOf = (el) => {
    const a = el.getAttribute('aria-label'); if (a && a.trim()) return a.trim();
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const t = lb.split(/\s+/).map(id => { const n = document.getElementById(id); return n ? txt(n) : ''; }).join(' ').trim(); if (t) return t; }
    if (el.labels && el.labels.length) { const t = Array.from(el.labels).map(txt).join(' ').trim(); if (t) return t; }
    const t = txt(el); if (t) return t;
    const img = el.querySelector('img[alt]'); if (img && img.alt.trim()) return img.alt.trim();
    const svgt = el.querySelector('svg title'); if (svgt && txt(svgt)) return txt(svgt);
    if (el.getAttribute('title')) return el.getAttribute('title').trim();
    if (el.tagName === 'INPUT' && ['submit','button','reset'].includes(el.type) && el.value) return el.value;
    if (el.tagName === 'IMG' && el.alt) return el.alt;
    return '';
  };
  const out = { url: location.href, title: document.title || '', lang: document.documentElement.lang || '',
    links: [], buttons: [], inputs: [], forms: [], headings: [], images_total: 0, images_missing_alt: [],
    unnamed_controls: [], unlabeled_inputs: [], zoom_blocked: false, text: '' };
  document.querySelectorAll('[data-ugx]').forEach(e => e.removeAttribute('data-ugx'));
  let n = 0;
  const desc = (el) => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.getAttribute('name') ? '[name=' + el.getAttribute('name') + ']' : '');
  document.querySelectorAll('a[href]').forEach(a => { if (!vis(a)) return; a.setAttribute('data-ugx', ++n);
    const name = nameOf(a); out.links.push({ i: n, text: txt(a), name, href: a.href });
    if (!name) out.unnamed_controls.push('link ' + (a.getAttribute('href') || '').slice(0, 80)); });
  document.querySelectorAll('button, [role=button], input[type=submit], input[type=button]').forEach(b => { if (!vis(b)) return;
    b.setAttribute('data-ugx', ++n); const name = nameOf(b);
    out.buttons.push({ i: n, text: txt(b) || b.value || '', name, disabled: !!b.disabled || b.getAttribute('aria-disabled') === 'true',
      type: (b.getAttribute('type') || (b.tagName === 'BUTTON' ? 'submit' : 'button')).toLowerCase() });
    if (!name) out.unnamed_controls.push('button ' + desc(b)); });
  document.querySelectorAll('input, select, textarea').forEach(f => { if (!vis(f)) return;
    const type = (f.getAttribute('type') || f.tagName.toLowerCase()).toLowerCase();
    if (['hidden','submit','button','reset','image'].includes(type)) return;
    f.setAttribute('data-ugx', ++n); const label = nameOf(f);
    const forms = Array.from(document.forms);
    out.inputs.push({ i: n, type, name: f.getAttribute('name') || f.id || '', label, placeholder: f.getAttribute('placeholder') || '',
      required: !!f.required, form: f.form ? forms.indexOf(f.form) : -1 });
    if (!label) out.unlabeled_inputs.push(desc(f)); });
  Array.from(document.forms).forEach((f, idx) => {
    const fields = Array.from(f.querySelectorAll('input, select, textarea')).filter(x => !['hidden','submit','button','reset'].includes(x.type));
    const sub = f.querySelector('[type=submit], button:not([type=button]):not([type=reset])');
    out.forms.push({ index: idx, field_count: fields.length, required_count: fields.filter(x => x.required).length,
      submit_i: sub && sub.getAttribute('data-ugx') ? Number(sub.getAttribute('data-ugx')) : null, action: f.getAttribute('action') || '' });
  });
  document.querySelectorAll('h1,h2,h3,h4,h5,h6').forEach(h => { if (vis(h)) out.headings.push(Number(h.tagName[1])); });
  document.querySelectorAll('img').forEach(im => { out.images_total++;
    const role = im.getAttribute('role'); if (role === 'presentation' || role === 'none' || im.getAttribute('aria-hidden') === 'true') return;
    if (!im.hasAttribute('alt')) out.images_missing_alt.push((im.getAttribute('src') || '').slice(0, 100)); });
  const vp = document.querySelector('meta[name=viewport]');
  out.zoom_blocked = !!(vp && /user-scalable\s*=\s*(no|0)|maximum-scale\s*=\s*1(\.0)?\b/i.test(vp.content || ''));
  out.text = (document.body ? document.body.innerText : '').replace(/\s+/g, ' ').trim().slice(0, 4000);
  return out;
}
"""

SIGNATURE_JS = "() => location.href + '|' + (document.body ? document.body.innerText.length : 0) + '|' + document.querySelectorAll('*').length"

FOCUS_JS = r"""
() => { const e = document.activeElement; if (!e || e === document.body) return null;
  const s = getComputedStyle(e);
  const ow = parseFloat(s.outlineWidth || '0');
  const hasOutline = s.outlineStyle !== 'none' && ow > 0;
  const hasShadow = s.boxShadow && s.boxShadow !== 'none';
  return { key: e.tagName + '|' + (e.id || '') + '|' + (e.getAttribute('href') || e.getAttribute('name') || (e.innerText || '').slice(0, 30)),
           tag: e.tagName.toLowerCase(), indicator: !!(hasOutline || hasShadow), text: (e.innerText || e.value || e.getAttribute('aria-label') || '').slice(0, 40) }; }
"""


def normalize(url: str) -> str:
    return urldefrag(url)[0].rstrip("/") or url


def same_origin(a: str, b: str) -> bool:
    pa, pb = urlparse(a), urlparse(b)
    return pa.scheme in ("http", "https") and (pa.hostname or "").lower() == (pb.hostname or "").lower() and (pa.port or 0) == (pb.port or 0)


class BrowserSession:
    def __init__(self, allow_private: bool = False, nav_timeout_ms: int = 15000, headless: bool = True,
                 storage_state_path: str | None = None, evidence_dir: str | None = None):
        self.allow_private, self.nav_timeout_ms, self.headless = allow_private, nav_timeout_ms, headless
        #: Cookies/localStorage from a previous attempt of the same run, so a resume continues the session it had.
        self.storage_state_path = storage_state_path
        self.evidence_dir = Path(evidence_dir or os.environ.get("UGENTIX_EVIDENCE_DIR") or ".ugentix-evidence")
        self.storage_state_saved: str | None = None
        self._pw = self._browser = self._ctx = self.page = None
        self._dns_cache: dict[str, tuple[float, bool]] = {}  # host -> (expires_at, allowed); short TTL limits DNS rebinding
        # network evidence for the Performance Monitor / Issue Detector (drained by the caller)
        self.requests = 0
        self.failed_requests: list[dict] = []
        self.console_errors: list[str] = []
        self.page_errors: list[str] = []
        self.transfer_bytes = 0

    # --- lifecycle ---
    def __enter__(self):
        from playwright.sync_api import sync_playwright
        _check_interval = int(os.environ.get("UGENTIX_EVIDENCE_CLEANUP_DAYS", "30"))
        if self.evidence_dir.exists():
            cutoff = time.time() - _check_interval * 86400
            for old in self.evidence_dir.glob("*.png"):
                try:
                    if old.stat().st_mtime < cutoff: old.unlink()
                except OSError: pass
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        from .capabilities import chromium_executable
        try:
            self._browser = self._pw.chromium.launch(headless=self.headless, executable_path=chromium_executable())
        except Exception:
            self._pw.stop()
            raise
        restored = None
        if self.storage_state_path:
            try:
                if Path(self.storage_state_path).is_file():
                    restored = str(self.storage_state_path)
            except OSError:
                restored = None
        self._ctx = self._browser.new_context(viewport={"width": 1280, "height": 800}, user_agent="UGENTIX-Simulator/1.0 (+AI user simulation)", **({"storage_state": restored} if restored else {}))
        self._ctx.set_default_timeout(self.nav_timeout_ms)
        self._ctx.route("**/*", self._guard)
        self.page = self._ctx.new_page()
        self.page.on("console", lambda m: self.console_errors.append(f"{m.text[:200]} ({self.page.url})") if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.page_errors.append(f"{str(e)[:200]} ({self.page.url})"))
        self.page.on("request", lambda r: setattr(self, "requests", self.requests + 1))
        self.page.on("requestfailed", lambda r: self.failed_requests.append({"url": r.url, "status": 0, "reason": (r.failure or "failed")}))
        self.page.on("response", self._on_response)
        return self

    def capture_evidence(self, kind: str, detail: dict) -> dict | None:
        """Capture a screenshot and the observed offending markup from the page that triggered a check."""
        if self.page is None:
            return None
        import uuid
        selector = ""
        sample = str(detail.get("sample") or detail.get("element") or "")
        if sample.startswith("input#") or sample.startswith("textarea#") or sample.startswith("select#"):
            selector = sample
        elif sample.startswith("input[name=") or sample.startswith("textarea[name=") or sample.startswith("select[name="):
            selector = sample
        try:
            observed = self.page.evaluate("""({selector, kind}) => {
              document.querySelectorAll('[data-ugx-evidence]').forEach(e => { e.style.outline = e.dataset.ugxEvidenceOutline || ''; e.removeAttribute('data-ugx-evidence'); });
              let el = null;
              if (selector) { try { el = document.querySelector(selector); } catch {} }
              if (!el && kind === 'unlabeled_inputs') el = document.querySelector('input:not([aria-label]):not([id]),textarea:not([aria-label]):not([id]),select:not([aria-label]):not([id])');
              if (!el && kind === 'images_missing_alt') el = document.querySelector('img:not([alt])');
              if (!el && kind === 'unnamed_controls') el = Array.from(document.querySelectorAll('button,a')).find(e => !(e.innerText||e.getAttribute('aria-label')||e.getAttribute('title')||'').trim());
              if (!el && kind === 'failed_action') { el=document.activeElement; if (!el || el===document.body) el=document.elementFromPoint(innerWidth/2,innerHeight/2); }
              if (el) { el.dataset.ugxEvidence='1'; el.dataset.ugxEvidenceOutline=el.style.outline||''; el.style.outline='4px solid #e11d48'; el.style.outlineOffset='3px'; }
              if (!el) return {markup:'',text:''};
              const r = el.getBoundingClientRect();
              return {markup: el.outerHTML.slice(0,1200), text: (el.innerText||el.value||el.getAttribute('aria-label')||'').slice(0,300),
                      box: {x: Math.round(r.x + scrollX), y: Math.round(r.y + scrollY), w: Math.round(r.width), h: Math.round(r.height)},
                      viewport: {width: innerWidth, height: innerHeight}};
            }""", {"selector": selector, "kind": kind})
        except Exception:
            observed = {"markup": "", "text": ""}
        try:
            self.evidence_dir.mkdir(parents=True, exist_ok=True)
            name = f"{uuid.uuid4().hex}.png"
            self.page.screenshot(path=str(self.evidence_dir / name), full_page=False, animations="disabled")
            return {"type":"screenshot", "file":name, "page_url":self.page.url, "captured_at":time.time(),
                    "label":kind.replace("_"," "), "highlighted":bool(observed.get("markup")),
                    "box": observed.get("box"), "viewport": observed.get("viewport"), **observed}
        except Exception:
            return None

    def capture_fix_preview(self, kind: str, detail: dict) -> dict | None:
        """The same page with the change applied in memory, captured and then undone.

        This is a preview, not the site: the change lives in the loaded page for the length of one screenshot and is
        reverted immediately. Only changes that are safe to make in memory are made - removing an error styling
        class, giving an unlabelled field a name, describing an image - and the capture says which of them it was.
        """
        if self.page is None:
            return None
        import uuid
        selector = ""
        sample = str(detail.get("sample") or detail.get("element") or "")
        if sample.startswith(("input#", "textarea#", "select#", "input[name=", "textarea[name=", "select[name=")):
            selector = sample
        try:
            result = self.page.evaluate("""({selector, kind}) => {
              const undo = [];
              const find = () => {
                let el = null;
                if (selector) { try { el = document.querySelector(selector); } catch {} }
                // Prefer a field that is visibly marked as wrong right now: that state is the thing to remove.
                if (!el) el = Array.from(document.querySelectorAll('input,textarea,select')).find(e => /(^|[-_])(error|invalid|danger|has-error)([-_]|$)/i.test(e.className || '') || e.getAttribute('aria-invalid') === 'true');
                if (!el && kind === 'unlabeled_inputs') el = document.querySelector('input:not([aria-label]):not([id]),textarea:not([aria-label]):not([id]),select:not([aria-label]):not([id])');
                if (!el && kind === 'images_missing_alt') el = document.querySelector('img:not([alt])');
                if (!el && kind === 'unnamed_controls') el = Array.from(document.querySelectorAll('button,a')).find(e => !(e.innerText||e.getAttribute('aria-label')||e.getAttribute('title')||'').trim());
                if (!el) el = document.querySelector('[data-ugx-evidence="1"]');
                if (!el && kind === 'failed_action') { el = document.activeElement; if (!el || el === document.body) el = document.elementFromPoint(innerWidth/2, innerHeight/2); }
                return el;
              };
              const el = find();
              if (!el) return {changed: false, why: 'the element was not on the page any more'};
              let what = '';
              let code = '';
              const errorClasses = Array.from(el.classList).filter(c => /(^|[-_])(error|invalid|danger|has-error)([-_]|$)/i.test(c));
              if (errorClasses.length) {
                const before = el.className;
                el.classList.remove(...errorClasses);
                undo.push(() => { el.className = before; });
                what = 'removed the error styling: ' + errorClasses.join(', ')
                code = 'removed_error_class'
              } else if (kind === 'images_missing_alt' || (el.tagName === 'IMG' && !el.getAttribute('alt'))) {
                const alt = (el.getAttribute('src') || '').split('/').pop().replace(/[-_]/g, ' ').slice(0, 60) || 'صورة';
                const had = el.getAttribute('alt');
                el.setAttribute('alt', alt);
                undo.push(() => { had === null ? el.removeAttribute('alt') : el.setAttribute('alt', had); });
                what = 'described the image'
                code = 'image_alt'
              } else if (el.getAttribute('aria-label') === null) {
                const label = el.getAttribute('placeholder') || el.getAttribute('name') || (el.innerText || '').trim().slice(0, 40) || 'حقل';
                el.setAttribute('aria-label', label);
                undo.push(() => el.removeAttribute('aria-label'));
                what = 'gave the element a name'
                code = 'aria_label'
              }
              if (!what) return {changed: false, why: 'no safe change could be made in memory'};
              const had = el.style.outline, hadOff = el.style.outlineOffset;
              el.style.outline = '4px solid #16a34a'; el.style.outlineOffset = '3px';
              undo.push(() => { el.style.outline = had; el.style.outlineOffset = hadOff; });
              const r = el.getBoundingClientRect();
              window.__ugxUndoFix = () => { undo.reverse().forEach(f => { try { f(); } catch {} }); delete window.__ugxUndoFix; };
              return {changed: true, what, code,
                      box: {x: Math.round(r.x + scrollX), y: Math.round(r.y + scrollY), w: Math.round(r.width), h: Math.round(r.height)},
                      viewport: {width: innerWidth, height: innerHeight}};
            }""", {"selector": selector, "kind": kind})
        except Exception:
            return None
        if not result or not result.get("changed"):
            return None
        try:
            self.evidence_dir.mkdir(parents=True, exist_ok=True)
            name = f"{uuid.uuid4().hex}.png"
            self.page.screenshot(path=str(self.evidence_dir / name), full_page=False, animations="disabled")
            return {"type": "fix_preview", "file": name, "page_url": self.page.url, "captured_at": time.time(),
                    "label": "preview after the change", "preview": True, "change": result.get("what", ""),
                    "change_code": result.get("code", ""),
                    "box": result.get("box"), "viewport": result.get("viewport")}
        except Exception:
            return None
        finally:
            try:
                self.page.evaluate("() => { if (window.__ugxUndoFix) window.__ugxUndoFix(); }")
            except Exception:
                pass

    def save_storage_state(self, path: str | None = None) -> str | None:
        """Persist cookies/localStorage for a resume. Returns the path, or None when there is nothing to save."""
        target = path or self.storage_state_path
        if not target or self._ctx is None:
            return None
        try:
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            self._ctx.storage_state(path=str(target))
            self.storage_state_saved = str(target)
            return self.storage_state_saved
        except Exception:  # a browser that cannot export its state must not fail the simulation
            return None

    def current_url(self) -> str:
        try:
            return str(self.page.url) if self.page is not None else ""
        except Exception:
            return ""

    def __exit__(self, *exc):
        for closer in (lambda: self._ctx and self._ctx.close(), lambda: self._browser and self._browser.close(), lambda: self._pw and self._pw.stop()):
            try:
                closer()
            except Exception:
                pass

    _DNS_CACHE_TTL = 30.0  # seconds; re-resolve hosts regularly so a rebound DNS record is caught quickly

    def _guard(self, route):
        """Blocks requests to private hosts (also covers redirects and sub-resources).

        Hosts are re-resolved at most every _DNS_CACHE_TTL seconds instead of trusted forever: if a hostname is
        rebound to a private address mid-run, new requests are blocked within the TTL. (The residual window is the
        TTL plus the life of an already-open connection; fully closing it needs an egress-restricted runner, see
        DEPLOY.md.)
        """
        host = urlparse(route.request.url).hostname or ""
        if route.request.url.startswith(("data:", "blob:")):
            return route.continue_()
        cached = self._dns_cache.get(host)
        if cached is None or cached[0] < time.monotonic():
            try:
                check_url(route.request.url, self.allow_private)
                self._dns_cache[host] = (time.monotonic() + self._DNS_CACHE_TTL, True)
            except UnsafeTarget:
                self._dns_cache[host] = (time.monotonic() + self._DNS_CACHE_TTL, False)
            cached = self._dns_cache[host]
        if cached[1]:
            route.continue_()
        else:
            route.abort("blockedbyclient")

    def _on_response(self, resp):
        try:
            if resp.status >= 400 and resp.request.resource_type != "document":
                self.failed_requests.append({"url": resp.url, "status": resp.status, "reason": resp.status_text})
            size = resp.headers.get("content-length")
            if size and size.isdigit():
                self.transfer_bytes += int(size)
        except Exception:
            pass

    # --- actions ---
    def goto(self, url: str) -> NavResult:
        try:
            check_url(url, self.allow_private)
        except UnsafeTarget as e:
            return NavResult(False, url, error_code="BLOCKED_TARGET", message=str(e))
        t0 = time.perf_counter()
        try:
            resp = self.page.goto(url, wait_until="load", timeout=self.nav_timeout_ms)
        except Exception as e:  # timeout, DNS, connection refused, aborted
            msg = str(e).splitlines()[0][:200]
            code = "NAVIGATION_TIMEOUT" if "Timeout" in msg else "NAVIGATION_FAILED"
            return NavResult(False, url, load_ms=round((time.perf_counter() - t0) * 1000, 1), error_code=code, message=msg)
        self.settle()
        wall = round((time.perf_counter() - t0) * 1000, 1)
        load_ms, ttfb = self._timing(wall)
        status = resp.status if resp else None
        if status is not None and status >= 400:
            return NavResult(False, self.page.url, status, load_ms, ttfb, f"HTTP_{status}", f"The page responded with HTTP {status}.")
        return NavResult(True, self.page.url, status, load_ms, ttfb)

    def settle(self, timeout_ms: int = 3000) -> None:
        """Give JS-heavy pages (SPAs) a moment to render after load: wait for network to go quiet, then a beat.
        Never raises: a page that keeps polling just gets observed as-is."""
        try:
            self.page.wait_for_load_state("networkidle", timeout=timeout_ms)
        except Exception:
            pass
        try:
            self.page.wait_for_timeout(150)
        except Exception:
            pass

    def _timing(self, wall: float):
        try:
            t = self.page.evaluate("() => { const n = performance.getEntriesByType('navigation')[0]; return n ? {load: n.loadEventEnd, ttfb: n.responseStart} : null; }")
            if t and t["load"] > 0:
                return round(t["load"], 1), round(t["ttfb"], 1)
        except Exception:
            pass
        return wall, None

    def observe(self) -> Observation:
        data = self.page.evaluate(OBSERVE_JS)
        return Observation(**data)

    def signature(self) -> str:
        try:
            return self.page.evaluate(SIGNATURE_JS)
        except Exception:
            return ""

    def click(self, idx: int, timeout_ms: int = 4000) -> ClickResult:
        before_url, before = self.page.url, self.signature()
        loc = self.page.locator(f'[data-ugx="{idx}"]').first
        try:
            loc.scroll_into_view_if_needed(timeout=timeout_ms)
            loc.click(timeout=timeout_ms)
        except Exception as e:
            msg = str(e).splitlines()[0][:200]
            return ClickResult(False, url=self.page.url, error_code="ELEMENT_NOT_CLICKABLE" if "Timeout" in msg else "CLICK_FAILED", message=msg)
        try:
            self.page.wait_for_load_state("load", timeout=5000)
        except Exception:
            pass
        self.settle(2000)
        after_url, after = self.page.url, self.signature()
        navigated = normalize(after_url) != normalize(before_url)
        return ClickResult(True, changed=navigated or after != before, navigated=navigated, url=after_url)

    def fill(self, idx: int, value: str) -> tuple[bool, str | None]:
        try:
            self.page.locator(f'[data-ugx="{idx}"]').first.fill(value, timeout=3000)
            return True, None
        except Exception as e:
            return False, str(e).splitlines()[0][:200]

    def press(self, key: str) -> None:
        self.page.keyboard.press(key)

    def focus_info(self):
        try:
            return self.page.evaluate(FOCUS_JS)
        except Exception:
            return None

    def invalid_count(self) -> int:
        try:
            return self.page.evaluate("() => document.querySelectorAll(':invalid').length")
        except Exception:
            return 0

    def scroll_bottom(self) -> None:
        try:
            self.page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
            self.page.wait_for_timeout(200)
        except Exception:
            pass

    def back(self) -> str:
        try:
            self.page.go_back(wait_until="load", timeout=self.nav_timeout_ms)
        except Exception:
            pass
        return self.page.url

    def paint_timing(self) -> float | None:
        try:
            v = self.page.evaluate("() => { const p = performance.getEntriesByName('first-contentful-paint')[0]; return p ? p.startTime : null; }")
            return round(v, 1) if v else None
        except Exception:
            return None

    def drain_network(self) -> dict:
        d = {"failed_requests": list(self.failed_requests), "console_errors": list(self.console_errors), "page_errors": list(self.page_errors)}
        self.failed_requests.clear(); self.console_errors.clear(); self.page_errors.clear()
        return d

    def resolve(self, base: str, href: str) -> str:
        return urljoin(base, href)
